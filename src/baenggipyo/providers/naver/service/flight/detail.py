"""국제선 항공권 ID 해석과 판매처별 가격 (`flight`)."""

from baenggipyo.core.errors import (
    BaenggipyoError,
    FareUnavailableError,
    fare_missing_error,
)
from baenggipyo.core.notes import in_parens, limit_max_hint, note
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.request.common import (
    NaverBookingItineraryModel,
    NaverBookingPersonModel,
)
from baenggipyo.providers.naver.api.models.request.flight.detail import (
    NaverBookingOptionsRequestPayloadModel,
    NaverBookingSearchParamsModel,
    NaverOtaFareModel,
)
from baenggipyo.providers.naver.api.models.response.common import NaverOtaModel
from baenggipyo.providers.naver.api.models.response.flight.common import (
    NaverFareMappingModel,
    NaverFareModel,
    NaverFlightInternationalSearchFlightsResponseModel,
    NaverItineraryModel,
    NaverSearchStatusModel,
)
from baenggipyo.providers.naver.service.common.constants import (
    CACHE_LATEST_VERSION,
    DEFAULT_OFFER_LIMIT,
    MAX_OFFER_LIMIT,
    REFUND_MARK_MISSING_NOTE,
    SEAT_CLASS_BY_CABIN,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
    NaverLeg,
    NaverLocation,
    NaverOffer,
)
from baenggipyo.providers.naver.service.common.response import unwrap_ota_list
from baenggipyo.providers.naver.service.common.search import (
    cut_short,
    incomplete_note,
    price_sort_key,
    trip_type_of,
)
from baenggipyo.providers.naver.service.common.sellers import (
    is_ad_ota,
    no_sellers_error,
    same_day_free_cancel,
    seller_type_of,
)
from baenggipyo.providers.naver.service.flight.common import (
    adult_fare,
    baggage,
    itinerary_fields,
    price_fields,
    regular_fields,
    search_payload,
    total_fare,
)
from baenggipyo.providers.naver.service.flight.constants import (
    CABIN_BY_SEAT_CLASS,
    CARD_ONLY_MISSING_HINT,
    FLIGHT_ID_PATTERN,
    LEG_ID_PARTS,
    LOCATION_TYPE_BY_LETTER,
    OVERSEAS_OTA_TYPES,
    TRIP_CODE_BY_TYPE,
)
from baenggipyo.providers.naver.service.flight.fare_rules import with_fare_rules
from baenggipyo.providers.naver.service.flight.models import NaverItineraryDetail


def parse_flight_id(value: str) -> tuple[list[NaverLeg], NaverFlightConditions, str]:
    """`flight_id` 를 되돌린다.

    Raises:
        BaenggipyoError: 형식이 다를 때 (`INVALID_ARGUMENT`).
    """
    match = FLIGHT_ID_PATTERN.fullmatch(value.strip())
    if match is None:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message=f'네이버 항공권 ID 형식이 아닙니다: {value}',
            hint='naver search flights 결과의 id 를 그대로 넣으세요 (예: Y-100-0-ICNaNRTa20261115~20261115ICNNRTZE0605)',
        )
    legs = []
    for origin, origin_type, destination, destination_type, year, month, day in LEG_ID_PARTS.findall(match['legs']):
        legs.append(NaverLeg(
            origin=NaverLocation(code=origin, type=LOCATION_TYPE_BY_LETTER[origin_type]),
            destination=NaverLocation(code=destination, type=LOCATION_TYPE_BY_LETTER[destination_type]),
            date=f'{year}-{month}-{day}',
        ))
    conditions = NaverFlightConditions(
        adults=int(match['adults']),
        children=int(match['children']),
        infants=int(match['infants']),
        cabin=CABIN_BY_SEAT_CLASS[match['seat']],
        direct=match['direct'] == '1',
    )
    return legs, conditions, match['itinerary_ids']


def _cached_search(
    client: NaverClient,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    journey_ids: list[str],
    version: int | None,
) -> NaverFlightInternationalSearchFlightsResponseModel:
    """서버 캐시 조회. `version` 이 None 이면 그 조건의 가장 새 검색 결과를 준다 (`CACHE_LATEST_VERSION`)."""
    # selectedItineraries 는 고른 여정 묶음과 똑같은 것만 준다. 그래서 limit 1 이어도 가는 편이 같은 더 싼 왕복이 자리를 차지하지 않는다
    # (2026-11-01 ICN→NRT 11/20·23: 가장 싼 ZG46|ZG43 이 있어도 ZG46|ZG45 를 찾았다)
    return client.run_request_flight_international_search_flights(
        search_payload(legs, conditions, sort='가격', limit=1, initial=False, version=version, selected=journey_ids)
    )


def get_flight(
    client: NaverClient,
    value: str,
    *,
    offer_limit: int = DEFAULT_OFFER_LIMIT,
    url_limit: int | None = None,
    card_benefit: bool = False,
) -> tuple[NaverItineraryDetail, list[str]]:
    """항공권 하나의 판매처별 가격과 예약 링크 (검색 캐시 조회 1회 + 판매처 1회 + 출력할 판매처마다 운임 조건 1회. 캐시가 만료됐으면 검색 1회 더).

    판매처 운임은 네이버가 주는 순서로 `offer_limit` 개를 내되 대표 가격 운임과 가장 싼 운임은 늘 넣는다 (`_shown_offers`). `url_limit` 을 주면 가장 싼(결제수단 조건 없는 운임 먼저) 그만큼
    운임에만 예약 링크를 붙인다. 낸 판매처 운임에는 웹처럼 판매처가 알린 운임 조건(`fare_rules`)을 붙인다 (`with_fare_rules`). `card_benefit` 이 꺼져 있으면(웹 상세 기본 화면 '성인/모든 결제수단') 모든 결제수단 운임만 나온다.

    Returns:
        tuple[NaverItineraryDetail, list[str]]: 항공권과 판매처 목록, 결과에 붙일 안내.

    Raises:
        FareUnavailableError: 다시 검색해도 그 항공권이 없을 때 (매진·판매 종료).
        SearchIncompleteError: 검색이 시간 상한에 끊겨 그 항공권을 확인하지 못했을 때 (`UPSTREAM_ERROR`, `reason: SEARCH_INCOMPLETE`).
    """
    legs, conditions, itinerary_ids = parse_flight_id(value)
    # 캐시 조회와 다시 검색이 같은 조건(카드혜택)으로 물어야 같은 검색 결과를 찾는다
    conditions = conditions.model_copy(update={'card_benefit': card_benefit})
    journey_ids = itinerary_ids.split('-')
    notes: list[str] = []
    event = _cached_search(client, legs, conditions, journey_ids, version=CACHE_LATEST_VERSION)
    statuses = [event.status]
    if event.is_expired:
        # 서버 캐시는 검색 뒤 약 15분이다. 같은 조건으로 다시 검색해 캐시를 만든 뒤 다시 묻는다
        notes.append('검색 결과가 만료돼(검색 뒤 약 15분) 같은 조건으로 다시 검색했습니다. 가격이 바뀌었을 수 있습니다')
        fresh = client.run_request_flight_international_search_flights(
            search_payload(legs, conditions, sort='가격', limit=1, initial=True, selected=journey_ids)
        )
        event = _cached_search(client, legs, conditions, journey_ids, version=fresh.status.version if fresh.status else CACHE_LATEST_VERSION)
        statuses = [fresh.status, event.status]
    # 진행 중인 검색의 캐시를 물으면 서버가 끝날 때까지 이어 보내므로(2026-10-11 실측 5초 뒤 완료) 끊긴 것은 시간 상한에 닿은 것뿐이다.
    # 다시 검색과 캐시 조회 중 먼저 끊긴 것을 본다
    cut = next((status for status in statuses if status is not None and cut_short(status.is_completed)), None)
    if event.is_expired:
        # 스트림을 끊으면 서버가 그 검색을 버려 바로 뒤 캐시 조회가 만료로 온다 (2026-10-11 실측: 2초에 끊은 검색, 판매처 11/20곳).
        # 그때는 매진이 아니라 늦게 끝난 것이다
        raise fare_missing_error('naver', value, cut_short=cut is not None, reason='SEARCH_EXPIRED', alternative='skyscanner')
    mapping = next((mapping for mapping in event.fare_mappings if mapping.itinerary_ids == itinerary_ids), None)
    if mapping is None or not mapping.fares:
        raise fare_missing_error(
            'naver', value, cut_short=cut is not None, reason='NOT_IN_RESULTS', alternative='skyscanner',
            unavailable_hint=None if card_benefit else CARD_ONLY_MISSING_HINT,
        )
    if cut is not None:
        # 끊긴 검색에서 찾은 항공권은 응답한 판매처의 운임만 담겨 있다. 판매처 목록과 대표 가격이 일부 판매처만으로 정해진다
        notes += incomplete_note(cut.is_completed, cut.completed_partner_count, cut.requested_partner_count, missing='더 싼 판매처 운임')
    status = event.status or NaverSearchStatusModel()
    itineraries = {itinerary.itinerary_id: itinerary for itinerary in event.itineraries}
    # 판매처 이름표(partner_names)는 받지 않는다 (요청 1회를 아낀다). 판매처 필드(cheapest_seller·seller_count)는 아래 판매처 조회로 채운다
    fields = itinerary_fields(mapping, itineraries, status, legs=legs, conditions=conditions)
    if fields is None:
        raise FareUnavailableError('naver', value, reason='NO_ITINERARY')
    offers, offer_keys, shown_fares, sellers, ad_sellers, unbookable = _offers(
        client, mapping, status, legs=legs, conditions=conditions, journeys=[itineraries[i] for i in journey_ids], notes=notes
    )
    # 대표 가격은 offers 의 실시간 운임으로 정한다. 광고 운임(실시간이 아님)이나 판매처 조회에 넘기지 못한 운임이 가장 싸면, 검색 운임
    # 전체로 정한 가격은 그 값에 살 수 있는지 모른다
    general, prices = price_fields(shown_fares, status, conditions)
    if unbookable:
        notes.append(note(
            '제외',
            f'예약 링크나 승객 유형(소아·유아) 운임이 응답에 없는 판매처 운임 {unbookable}개는 판매처 조회에 넘기지 못해 뺐습니다'
            + (' (남은 운임이 없어 offers 가 비었습니다)' if not offers else ''),
        ))
    if ad_sellers:
        notes.append(
            f'판매처 {ad_sellers}곳의 운임은 웹이 광고 칸에 보여 주는 실시간이 아닌 가격이라 ad: true 로 표시했습니다 (그 값에 살 수 있는지 모릅니다). '
            '대표 가격과 가장 싼 운임은 실시간 운임으로 정해 search flights 의 가격과 다를 수 있습니다'
        )
    # 대표 운임 줄은 --limit 에 잘려도 넣는다. 소아·유아가 있으면 대표 운임(성인 1인 최저)과 합계 최저 운임이 다른 판매처일 수 있어, 합계 최저만
    # 넣으면 대표 가격·cheapest_seller 의 운임이 offers 에 없다 (2026-11-29 리뷰: 성인 100,000·소아 200,000 판매처와 110,000·120,000 판매처)
    general_row = next(
        (i for i, key in enumerate(offer_keys) if general is not None and not offers[i].ad and key == (general.partner_code, general.fare_type)), None
    )
    picked = _shown_offers(offers, offer_limit, url_limit, general_row)
    fare_by_key = _fare_by_key(mapping)
    shown, rules_notes = with_fare_rules(client, [(offer, fare_by_key.get(offer_keys[i])) for i, offer in picked])
    # 대표 운임 줄에 운임 조건이 붙었으면 맨 위 baggage_included 도 그 줄 값으로 맞춘다 (웹 상세는 운임 조건이 있으면 줄의 위탁 수하물 태그를 그 값으로 그린다)
    for (i, _), row in zip(picked, shown):
        if i == general_row and row.fare_rules is not None:
            prices['baggage_included'] = row.baggage_included
    if len(offers) > offer_limit:
        # 판매처 수와 운임 수를 함께 쓴다. 운임 수만 쓰면 seller_count 와 다른 수(판매처 23곳, 운임 133개)라 둘을 섞어 말하기 쉽다
        notes.append(note(
            '일부',
            f'판매처 {len(sellers)}곳의 운임 {len(offers)}개 중 {offer_limit}개만 보여 줍니다'
            f'{in_parens("네이버 순서, 대표 가격 운임과 가장 싼 운임은 늘 포함", limit_max_hint(offer_limit, MAX_OFFER_LIMIT))}',
        ))
    # 리뷰 오탐 (2026-11-28): core url_omitted_notes 의 '앞의 운임' 문구와 다른 것은 의도다. 이 소스는 offers 를 네이버 순서로 내고 링크는 가장 싼 운임(조건 없는 운임 먼저)부터 붙인다 (_shown_offers)
    if url_limit and any(offer.url_omitted for offer in shown):
        # 뺀 링크는 키가 없어 출력 규약대로 읽으면 '해당 없음' 이다. 알리지 않으면 나머지 판매처엔 예약 링크가 없다고 여기기 쉽다
        notes.append(f'예약 링크(url)는 가장 싼 운임(결제수단 조건 없는 운임 먼저) {url_limit}개에만 붙였습니다. 다른 판매처는 맨 위 url(원 사이트)에서 고르거나 --offer-urls 를 늘려 다시 부르세요')
    notes += rules_notes
    # seller_count 는 offers 에 낸 판매처 수다(광고 운임 판매처 포함, search flights 와 같은 셈). 판매처마다 운임(A01·카드)이 여럿이라 offers 행 수와
    # 다르다 (ZE605 판매처 19곳 운임 116개)
    detail = NaverItineraryDetail.model_validate({
        **fields,
        **prices,
        'seller_count': len(sellers),
        'cheapest_seller': sellers.get(general.partner_code) if general else None,
        'offers': shown,
    })
    return detail, notes


def _fare_by_key(mapping: NaverFareMappingModel) -> dict[tuple[str, str], NaverFareModel]:
    """검색 운임을 (판매처 코드, 운임 종류) 로 찾는 표. 판매처 조회의 판매처 운임과 이어 붙일 때 쓴다."""
    return {(fare.partner_code, fare.fare_type): fare for fare in mapping.fares}


def _shown_offers(offers: list[NaverOffer], offer_limit: int, url_limit: int | None, general_row: int | None = None) -> list[tuple[int, NaverOffer]]:
    """네이버 순서의 앞 `offer_limit` 개를 고르되 대표 가격 운임과 가장 싼 운임은 늘 넣고, 예약 링크는 고른 운임 중 가장 싼 `url_limit` 개에만 남긴다.

    웹은 판매처 목록을 받은 순서(항공사 공식 판매처가 맨 위)로 보여 주지만, 앞에서만 자르면 대표 가격 운임이나 가장 싼 운임이 빠질 수 있다.
    대표 가격 운임은 `general_row` 번째 운임(대표 가격·`cheapest_seller` 를 정한 운임)이다. 가장 싼 운임은 광고 운임(`ad`)을 뺀 모든 결제수단 운임(조건 없음)
    중 합계 최소(같으면 대표 가격 운임, 그다음 서버 순서 앞)이고, 그런 운임이 없으면 광고 운임을 뺀 전체 중 최소다. 소아·유아가 있으면 대표 가격 운임(성인
    1인 최저)과 가장 싼 운임이 다를 수 있다. 앞 `offer_limit` 개에 없는 운임은 뒤에서부터 빼고 넣는다 (순서는 서버 순서를 지키고, 자리가 하나뿐이면
    대표 가격 운임을 넣는다). 링크는 고른 운임 중 광고 운임을 맨 뒤, 결제수단 조건 운임을 그 앞에 두고 싼 순(같으면 서버 순서)으로 `url_limit` 개에만
    남긴다. 링크 개수 0 이면 모두 빼고, None 이면 모두 남긴다.

    Returns:
        list[tuple[int, NaverOffer]]: 고른 운임과 그 운임의 `offers` 안 순번 (판매처 운임 조건 조회가 어느 검색 운임인지 찾는 데 쓴다).
    """
    indices = list(range(min(offer_limit, len(offers))))
    live = [i for i, offer in enumerate(offers) if not offer.ad]
    cheapest: int | None = None
    for pool in ([i for i in live if offers[i].payment_condition is None], live):
        priced = [i for i in pool if offers[i].total_price_krw is not None]
        if priced:
            cheapest = min(priced, key=lambda i: (offers[i].total_price_krw or 0, i != general_row, i))
            break
    pinned = list(dict.fromkeys(i for i in (general_row, cheapest) if i is not None))[:offer_limit]
    if any(i not in indices for i in pinned):
        rest = [i for i in indices if i not in pinned][:offer_limit - len(pinned)]
        indices = sorted(rest + pinned)
    picked = [offers[i] for i in indices]
    if url_limit is None:
        return list(zip(indices, picked))
    keep = set(sorted(range(len(picked)), key=lambda i: (bool(picked[i].ad), picked[i].payment_condition is not None, *price_sort_key(picked[i].total_price_krw), i))[:url_limit])
    return [(index, offer if i in keep else offer.model_copy(update={'url_omitted': True})) for i, (index, offer) in enumerate(zip(indices, picked))]


def _overseas_fields(ota: NaverOtaModel) -> dict[str, bool | None]:
    """웹 판매사 목록의 "해외업체" 안내와 한국어 사이트·고객센터. 해외업체(`GLOBAL_OTA`·`GLOBAL_AIRLINE`)에만 웹이 한국어 안내를 그리므로 그때만 낸다.

    판매처 유형을 모르면 `overseas_seller` 가 null 이고 나머지 키는 없다. 고객센터는 전화·이메일 중 하나라도 참이면 true, 둘 다 null 이면 모름.
    """
    if not ota.ota_type:
        return {'overseas_seller': None}
    if ota.ota_type not in OVERSEAS_OTA_TYPES:
        return {'overseas_seller': False}
    cs_unknown = ota.is_cs_center is None and ota.is_cs_center_email is None
    return {
        'overseas_seller': True,
        'korean_website': ota.is_korean_website,
        'korean_cs': None if cs_unknown else bool(ota.is_cs_center or ota.is_cs_center_email),
    }


def _offers(
    client: NaverClient,
    mapping: NaverFareMappingModel,
    status: NaverSearchStatusModel,
    *,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    journeys: list[NaverItineraryModel],
    notes: list[str],
) -> tuple[list[NaverOffer], list[tuple[str, str]], list[NaverFareModel], dict[str, str | None], int, int]:
    """판매처별 가격 (getOtaList). 실시간이 아닌 판매처(`active.realtime` false)는 웹처럼 함께 내되 `ad` 를 붙인다 (웹은 광고 칸에 보여 준다).

    Returns:
        tuple[list[NaverOffer], list[tuple[str, str]], list[NaverFareModel], dict[str, str | None], int, int]: 판매처 운임, 그 운임마다
            (판매처 코드, 운임 종류), 실시간 운임의 검색 운임(대표 가격을 정할 때 쓴다),
            낸 판매처 코드 → 이름, 광고 운임을 낸 판매처 수, 예약 URL·승객 합계가 없어 판매처 조회에 넘기지 못한 운임 수.
            판매처는 이름이 아니라 코드로 센다.

    결제당일 무료취소 표시(`refundPolicy`) 칸만 에러가 나면 판매처 목록은 그대로 쓰고 `notes` 에 알림을 더한다.

    Raises:
        BaenggipyoError: 판매처 목록(`bookingOptions`)이 빠졌거나 운임을 넘겼는데 판매처가 하나도 없을 때 (`UPSTREAM_ERROR`).
    """
    # 운임·여정 날짜는 검색 응답 값이라 검증 실패는 입력 오류가 아니다
    with built_from_response('네이버 판매처 조회'):
        # 리뷰 오탐 (2026-11-28): 할인가 합(total_fare)을 보내는 것이 웹과 같다. 웹 상세 번들 `_app` 모듈 99101 의 `O`·`x` 가 승객 유형마다
        # promotionTotalFare 가 참이면 그 값, 아니면 totalFare 에 인원을 곱해 더한다 (TW0247 상세 화면 캡처: 판매처 22곳의 fare 가 이 합과 같았다)
        ota_fares = [
            NaverOtaFareModel(
                ota_id=fare.partner_code,
                fare=total,
                fare_type=fare.fare_type,
                booking_url=fare.reservation_url,
                booking_url_sig=fare.reservation_url_sig,
            )
            for fare in mapping.fares
            # 합계를 모르는 운임(승객 유형 운임이 빠짐)과 예약 URL 이 없는 운임은 판매처 조회에 넘기지 않는다
            if fare.reservation_url and (total := total_fare(fare, conditions)) is not None
        ]
        # 소아·유아 1명씩 넣은 ICN→NRT 캐시 조회에서는 128개 모두 URL·합계가 있었다 (2026-10-12 실측). 빠지면 get_flight 가 notes 로 알린다.
        # 모두 빠져 offers 가 비어도 에러로 바꾸지 않는다. 판매처가 0곳으로 온 것(no_sellers_error)과 달리 까닭(링크·승객 유형 운임 없음)을 notes 로 말할 수 있다
        unbookable = len(mapping.fares) - len(ota_fares)
        if not ota_fares:
            return [], [], [], {}, 0, unbookable
        payload = NaverBookingOptionsRequestPayloadModel(
            search_params=NaverBookingSearchParamsModel(
                itinerary=[
                    NaverBookingItineraryModel(
                        departure_airport=journey.segments[0].departure.airport_code,
                        arrival_airport=journey.segments[-1].arrival.airport_code,
                        departure_date=(journey.segments[0].departure.local_date_time or '')[:8],
                    )
                    for journey in journeys
                ],
                person=NaverBookingPersonModel(adult=conditions.adults, child=conditions.children, infant=conditions.infants),
                trip=TRIP_CODE_BY_TYPE[trip_type_of(legs)],
                fare_type=SEAT_CLASS_BY_CABIN[conditions.cabin],
            ),
            ota_fares=ota_fares,
            schedule_ids=[journey.itinerary_id for journey in journeys],
            curations=mapping.curation,
        )
    response = client.run_request_booking_options(payload)
    # 판매처 목록이 빠진 응답을 빈 offers 로 내면 파는 곳이 없다고 읽힌다. 국내선 판매처 조회처럼 에러로 낸다
    options, refund_missing = unwrap_ota_list(response, response.data.booking_options if response.data else None, '판매처')
    if refund_missing:
        notes.append(REFUND_MARK_MISSING_NOTE)
    if not options.ota_list:
        raise no_sellers_error(len(ota_fares), '판매처 조회')
    fare_by_key = _fare_by_key(mapping)
    keyed: list[tuple[NaverOffer, tuple[str, str]]] = []
    shown_fares: list[NaverFareModel] = []
    sellers: dict[str, str | None] = {}
    ad_sellers: set[str] = set()
    for ota in options.ota_list:
        ad = is_ad_ota(ota)
        sellers[ota.ota_id] = ota.exp_name
        fare = fare_by_key.get((ota.ota_id, ota.fare_type or ''))
        if ad:
            ad_sellers.add(ota.ota_id)
        elif fare is not None:
            shown_fares.append(fare)
        # 결제수단 조건은 운임 종류 표의 category 로 가린다. category 가 빈 운임(장애인 운임 A07 등 대상이 정해진 운임)이 조건 없이 섞일 수 있다는
        # 지적이 있었지만 실측 판매처 운임은 모든 결제수단·카드·간편결제뿐이었다 (2026-11-01 ICN→NRT 왕복·ICN→KIX 편도 상세)
        info = status.fare_types_code_map.get(ota.fare_type or '')
        keyed.append((NaverOffer(
            seller=ota.exp_name,
            seller_type=seller_type_of(ota.ota_type),
            **_overseas_fields(ota),
            total_price_krw=ota.fare,
            price_per_adult_krw=adult_fare(fare),
            **regular_fields(fare, conditions),
            fare_name=info.name if info else ota.fare_type,
            payment_condition=(info.category or None) if info else None,
            baggage_included=baggage(fare),
            ad=True if ad else None,
            same_day_free_cancel=same_day_free_cancel(ota, eligible=fare is not None and fare.is_free_same_day_refundable is True),
            url=ota.booking_url,
        ), (ota.ota_id, ota.fare_type or '')))
    # 웹처럼 광고 운임을 맨 위에, 그다음 모든 결제수단 운임을 둔다. 묶음 안은 판매처 조회가 준 순서 그대로다 (정렬이 안정적이다). 웹도 받은 순서를 그대로
    # 보여 주고 항공사 공식 판매처를 가격과 상관없이 맨 위에 둔다 (2026-11-27 ICN↔NRT 왕복). 광고 운임은 응답에서 가격 순 자리(9번째)에 와도 웹은
    # 판매사 목록 맨 위 광고 칸에 둔다 (2026-11-28 7C1109 '제주항공 공식 146,500원 제공')
    keyed.sort(key=lambda pair: (not pair[0].ad, pair[0].payment_condition is not None))
    return [offer for offer, _ in keyed], [key for _, key in keyed], shown_fares, sellers, len(ad_sellers), unbookable
