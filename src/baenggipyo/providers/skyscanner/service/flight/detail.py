"""스카이스캐너 항공권 상세와 판매처별 가격 (`flight`)."""

from baenggipyo.core.errors import (
    BaenggipyoError,
    fare_missing_error,
)
from baenggipyo.core.flight import (
    shown_offers,
    url_omitted_notes,
)
from baenggipyo.core.notes import in_parens, limit_max_hint, note
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.service.common.models import (
    SkyscannerLeg,
    SkyscannerPlace,
)
from baenggipyo.providers.skyscanner.service.common.polling import (
    run_search,
)
from baenggipyo.providers.skyscanner.service.flight.common import (
    has_route,
    price_fields,
    reject_nearby_multi_city,
    route_fields,
    search_payload,
    shared_fields,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    CABIN_BY_LETTER,
    DEFAULT_OFFER_LIMIT,
    FLIGHT_ID_PATTERN,
    JOURNEY_SEPARATOR,
    LEG_ID_PARTS,
    MAX_OFFER_LIMIT,
    SELF_TRANSFER_WARNING,
    SKYSCANNER_JOURNEY_SEPARATOR,
    SONAR_STAGE,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
)
from baenggipyo.providers.skyscanner.service.flight.models.detail import (
    SkyscannerItineraryDetail,
)
from baenggipyo.providers.skyscanner.service.flight.sonar import (
    run_sonar,
    sonar_offers,
    sonar_segment_details,
    sonar_stopped_note,
)


def parse_flight_id(value: str) -> tuple[list[SkyscannerLeg], SkyscannerFlightConditions, str]:
    """`flight_id` 를 되돌린다.

    Raises:
        BaenggipyoError: 형식이 다를 때 (`INVALID_ARGUMENT`).
        pydantic.ValidationError: 나이가 17 을 넘거나 소아·유아 수와 맞지 않을 때. 감싸지 않는다 (`handle_errors` 가 요청 모델 검증 실패로 `INVALID_ARGUMENT` 를 낸다).
    """
    match = FLIGHT_ID_PATTERN.fullmatch(value.strip())
    if match is None:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message=f'스카이스캐너 항공권 ID 형식이 아닙니다: {value}',
            hint='skyscanner search flights 결과의 id 를 그대로 넣으세요',
        )
    legs = []
    for origin_entity, origin_sky, destination_entity, destination_sky, year, month, day in LEG_ID_PARTS.findall(match['legs']):
        legs.append(SkyscannerLeg(
            origin=_place_from_id(origin_entity, origin_sky),
            destination=_place_from_id(destination_entity, destination_sky),
            date=f'{year}-{month}-{day}',
        ))
    conditions = SkyscannerFlightConditions(
        adults=int(match['adults']),
        children=int(match['children']),
        infants=int(match['infants']),
        cabin=CABIN_BY_LETTER[match['cabin']],
        child_ages=[int(age) for age in match['ages'].split('.')] if match['ages'] else None,
        nearby_origin=match['nearby'][0] == '1' if match['nearby'] else False,
        nearby_destination=match['nearby'][1] == '1' if match['nearby'] else False,
    )
    return legs, conditions, match['itinerary_id'].replace(JOURNEY_SEPARATOR, SKYSCANNER_JOURNEY_SEPARATOR)


def _place_from_id(entity_id: str, sky_id: str) -> SkyscannerPlace:
    # 공항 스카이 ID 는 IATA 코드(3자)다. 도시는 4자 이상이고 IATA 로 되돌릴 수 없는 것도 있어(런던 LOND) 스카이 ID 를 그대로 코드로 쓴다
    return SkyscannerPlace(code=sky_id, type='airport' if len(sky_id) == 3 else 'city', sky_id=sky_id, entity_id=entity_id)


def get_flight(
    client: SkyscannerClient,
    value: str,
    *,
    offer_limit: int = DEFAULT_OFFER_LIMIT,
    url_limit: int | None = None,
) -> tuple[SkyscannerItineraryDetail, list[str]]:
    """항공권 하나의 판매처별 가격과 예약 링크. 같은 조건으로 다시 검색해 찾고(검색 1회 + 폴링), 판매처 가격은 웹 상세 화면처럼 sonar 로 받는다(상세 1회 + 폴링).

    여정·셀프 환승 여부는 검색 결과의 항공권에서, 판매처 운임과 대표 가격(`total_price_krw`·`price_per_adult_krw`·`cheapest_seller`·`seller_count`),
    구간별 기종(`aircraft`)·기내 정보(`amenities`)도 sonar 에서 받는다.
    그래서 `search flights` 와 같은 때 불러도 가격·판매처 수가 다를 수 있다 (웹도 목록과 상세 화면이 따로 받는다).
    `url_limit` 을 주면 앞의 그만큼 운임에만 예약 링크를 붙인다 (`shown_offers`).

    Raises:
        FareUnavailableError: 검색이 끝났는데 그 항공권이 없거나, 판매처 가격 조회가 끝났는데 가격 있는 판매처 운임이 없고 읽을 수 없는 운임도 없을 때 (매진·운항 변경).
        SearchIncompleteError: 검색이 시간 상한 안에 끝나지 않아 그 항공권을 아직 받지 못했거나, 판매처 가격 갱신이 시간 상한 안에 끝나지 않아 판매처 운임을 아직 받지 못했거나,
            판매처 가격 조회가 `itinerary` null 만 이어 줄 때 (`UPSTREAM_ERROR`, `reason: SEARCH_INCOMPLETE`).
        RateLimitedError: 검색이 요청 제한에 걸려 멈췄는데 그 항공권을 아직 받지 못했거나, 판매처 가격 첫 요청이 요청 제한에 걸렸거나 폴링이 걸려 멈췄는데 판매처 운임을 아직 받지 못했을 때.
        BaenggipyoError: 검색 응답에 세션 ID 가 없거나 진행 상태를 알 수 없어 더 묻지 못했는데 그 항공권을 아직 받지 못했을 때, 판매처 가격 응답에 세션 ID 가 없어 더 묻지 못했는데
            판매처 운임을 아직 받지 못했을 때 (`PARSE_ERROR`), 판매처 가격 응답의 금액을 읽을 수 없어 가격 있는 운임이 하나도 없을 때 (`PARSE_ERROR`, `reason: PRICE_UNREADABLE`).
        httpx.HTTPError: 판매처 가격 폴링 요청이 실패했는데(서버 오류 재시도 끝·전송 오류) 판매처 운임을 아직 받지 못했을 때. 원래 종류대로 올려 `handle_errors` 가 코드·힌트를 붙인다.
    """
    legs, conditions, itinerary_id = parse_flight_id(value)
    # search_flights 는 이런 ID 를 만들지 않는다. 손으로 고친 ID 에서만 온다
    reject_nearby_multi_city(legs, conditions, 'search flights 결과의 id 를 그대로 넣으세요')
    response, completed, stopped, session_id = run_search(client, search_payload(legs, conditions))
    found = response.itineraries.results if response.itineraries else []
    result = next((result for result in found if result.id == itinerary_id), None)
    # 여정·구간 정보가 없는 항공권은 search flights 도 빼므로 결과에 없는 것으로 낸다. ID 에는 직항·항공사 같은 거르는 조건이 없어 구조만 본다.
    # 판매처 가격은 sonar 로 받으므로 검색 응답의 판매처 운임이 비었다는 이유로는 막지 않는다
    if result is None or not has_route(result):
        if stopped is not None:
            # 요청 제한에 걸려 멈춘 검색이라 아직 팔고 있을 수 있다. 언제 다시 부를 수 있는지 알리는 요청 제한 에러로 낸다.
            # 세션 ID 가 없거나 진행 상태를 알 수 없어 멈췄으면 다시 불러도 같으므로 SEARCH_INCOMPLETE(잠시 뒤 다시) 대신 그 PARSE_ERROR 로 낸다
            raise stopped
        raise fare_missing_error('skyscanner', value, cut_short=not completed, reason='NOT_IN_RESULTS', alternative='naver')
    # 큰 검색 응답은 수백 MB 라 판매처 가격 폴링 동안 들고 있지 않는다
    del response, found
    sonar, sonar_completed, sonar_stopped, sonar_legs = run_sonar(client, legs, conditions, itinerary_id, session_id, value)
    groups, unpriced, unreadable, pending = sonar_offers(result, sonar, conditions)
    if not groups:
        # 가격 있는 판매처 운임을 하나도 받지 못했다. 멈춘 까닭(요청 제한·세션 ID 없음·null 이 이어짐·폴링 실패)이 있으면 그 에러로 내고,
        # 읽을 수 없는 금액이 있으면 PARSE_ERROR, 아니면 끝났는지에 따라 매진·늦게 끝남으로 낸다
        if sonar_stopped is not None:
            raise sonar_stopped
        if unreadable:
            raise BaenggipyoError(
                code='PARSE_ERROR',
                message=f'스카이스캐너 판매처 가격 응답의 금액을 원 단위로 읽을 수 없어 이 항공권의 가격을 확인하지 못했습니다: {value}',
                hint='비공식 API 응답 형식이 바뀌었을 수 있습니다. naver 로 찾으세요',
                details={'itinerary_id': value, 'reason': 'PRICE_UNREADABLE'},
            )
        # 리뷰 오탐 (2026-11-29): 매진(`FARE_UNAVAILABLE`)이 맞는 것은 판매처 가격 조회가 완료 표시(`pollingCompleted`)까지 끝났는데 가격 있는 운임이 없고
        # 가격을 읽을 수 없는 운임도 없을 때뿐이다. hint 가 '이 항공권은 빼고 다시 찾으세요'(`core/errors.py` `FareUnavailableError`)라도 웹 상세 화면에도 보여 줄 판매처가 없다.
        # `itinerary` null 이 이어진 경우는 `SEARCH_INCOMPLETE`, 읽을 수 없는 금액은 `PARSE_ERROR` 다 (2026-11-29 리뷰)
        raise fare_missing_error('skyscanner', value, cut_short=not sonar_completed, reason='NOT_IN_RESULTS', alternative='naver', stage=SONAR_STAGE)
    fares = [rows for _, rows, _ in groups]
    shown = shown_offers(fares, offer_limit, url_limit)
    # 검색이 끝나지 않았어도 찾은 항공권의 여정·셀프 환승 값은 맞고 판매처는 sonar 에서 오므로 그 때문에 notes 를 내지 않는다
    notes: list[str] = []
    if not sonar_completed:
        notes.append(sonar_stopped_note(sonar_stopped))
    if unpriced:
        notes.append(note('제외', f'가격을 읽을 수 없거나 가격 없음으로 온 판매처 운임 {unpriced}개는 뺐습니다'))
    if pending:
        # 리뷰 오탐 (2026-11-29): 어느 운임이 갱신 중인지 `offers[]` 에 표시하지 않는 것은 결함이 아니다. 안내는 sonar `updateStatus` 대로 센 사실이고,
        # 운임마다 표시를 더하는 것은 출력 계약을 넓히는 일이라 따로 정한다
        notes.append(f'가격 확인 중(갱신 전)인 판매처 운임 {pending}개가 섞여 있습니다')
    if any(offer.fare_name for offer in shown):
        notes.append('판매처 여러 곳에서 따로 예약하는 조합은 웹과 같은 순서 자리에 구간마다 한 줄씩 둡니다 (줄의 가격·url 은 fare_name 의 구간만이라 같은 조합의 줄을 모두 각 url 에서 따로 예약)')
    # 판매처 수는 서로 다른 판매처 열쇠 수다 (열쇠 없는 운임은 따로 하나씩). 같은 판매처가 원래 운임과 연결 운임을 함께 주면 운임 수와 다르다
    seller_count = len({key for _, _, key in groups if key is not None}) + sum(1 for _, _, key in groups if key is None)
    if len(fares) > offer_limit:
        if seller_count == len(fares):
            notes.append(note('일부', f'판매처 운임 {len(fares)}개 중 앞의 {offer_limit}개만 보여 줍니다{in_parens(limit_max_hint(offer_limit, MAX_OFFER_LIMIT))}'))
        else:
            notes.append(note('일부', f'판매처 {seller_count}곳의 운임 {len(fares)}개 중 앞의 {offer_limit}개만 보여 줍니다{in_parens(limit_max_hint(offer_limit, MAX_OFFER_LIMIT))}'))
    elif seller_count != len(fares):
        notes.append(f'판매처 {seller_count}곳이 운임 {len(fares)}개를 줍니다 (seller_count 는 판매처 수, offers 는 운임마다 따로)')
    notes.extend(url_omitted_notes(shown, url_limit))
    cheapest_total, cheapest_rows, _ = groups[0]
    # 대표 가격과 판매처는 sonar 가 준 원래 판매처 첫 운임이다 (웹 맨 윗줄. 실측에서는 가장 싼 운임. 모두 연결 운임이면 첫 연결 운임)
    fields = {
        **route_fields(result, legs=legs, conditions=conditions, shared=shared_fields(legs, conditions), details=sonar_segment_details(sonar_legs)),
        **price_fields(
            cheapest_total,
            conditions,
            seller_count=seller_count,
            cheapest_seller=' + '.join(row.seller for row in cheapest_rows if row.seller) or None,
        ),
    }
    detail = SkyscannerItineraryDetail.model_validate({**fields, 'offers': shown})
    if detail.self_transfer:
        notes.append(f'이 항공권은 {SELF_TRANSFER_WARNING}')
    return detail, notes
