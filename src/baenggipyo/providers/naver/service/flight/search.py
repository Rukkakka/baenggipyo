"""국제선 항공권 검색 (`search flights`)."""

from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.flight import (
    SearchLeg,
    SearchSummary,
)
from baenggipyo.core.notes import in_parens, limit_max_hint, note
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.response.flight.common import (
    NaverFareModel,
    NaverSearchStatusModel,
)
from baenggipyo.providers.naver.service.common.constants import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    NaverFlightSort,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
    NaverFlightSearchResult,
    NaverItinerary,
    NaverLeg,
)
from baenggipyo.providers.naver.service.common.search import (
    check_next_sort,
    incomplete_note,
    next_batch_hint,
    next_expired_error,
    next_last_note,
    next_retry_hint,
    next_token,
    next_version_missing_error,
    price_sort_key,
    read_next,
    total_sort_widen_hint,
    trip_type_of,
)
from baenggipyo.providers.naver.service.common.sellers import (
    partner_names,
)
from baenggipyo.providers.naver.service.flight.common import (
    adult_fare,
    baggage,
    itinerary_fields,
    price_fields,
    results_url,
    search_payload,
    total_fare,
)
from baenggipyo.providers.naver.service.flight.constants import (
    BADGE_LABELS,
    BADGE_ORDER,
    GENERAL_FARE_TYPE,
    NO_RESULT_NOTE,
    PRICE_SORT_FETCH_FACTOR,
)


def _tags(curation: list[str]) -> list[str]:
    """웹 결과 카드가 그리는 배지 라벨 (웹 번들의 그리는 순서). 웹은 직항 최저가를 최저가가 없을 때만 그리고, 모르는 코드는 그리지 않는다.

    2026-12-05 실측: 검색 60건 중 첫 묶음만 curation 이 TOP_CLICK·MIN_PRICE·MIN_DURATION·NONSTOP_MIN_PRICE 였고 나머지는 빈 목록이었다.
    """
    codes = set(curation)
    return [
        BADGE_LABELS[code] for code in BADGE_ORDER
        if code in codes and not (code == 'NONSTOP_MIN_PRICE' and 'MIN_PRICE' in codes)
    ]


def _cheapest_seller(
    general: NaverFareModel | None,
    fares: list[NaverFareModel],
    partners: dict[str, str],
    conditions: NaverFlightConditions,
) -> str | None:
    """대표 운임 `general`(`price_fields`)의 판매처 이름 (`search flights`). `flight` 는 판매처 조회가 준 이름을 쓴다."""
    if general is None:
        return None
    if general.partner_code in partners:
        return partners[general.partner_code]
    # 판매처 이름표(bookingPartners)에 없는 판매처가 있다 (26곳뿐). 대표 운임과 성인 운임·승객 합계·수하물이 모두 같은 운임이
    # 이름을 아는 판매처에도 있으면 그 이름만 쓴다. 가격·수하물은 대표 운임 값 그대로다
    named = next(
        (fare for fare in fares if fare.fare_type == GENERAL_FARE_TYPE and fare.partner_code in partners
         and adult_fare(fare) == adult_fare(general) and total_fare(fare, conditions) == total_fare(general, conditions)
         and baggage(fare) == baggage(general)),
        None,
    )
    return partners[named.partner_code] if named else None


def _returns_to_other_airport(itinerary: NaverItinerary) -> bool:
    """왕복에서 갈 때 내린 공항과 오는 편 출발 공항이 다르거나, 처음 떠난 공항과 오는 편 도착 공항이 다른지. 비교할 값이 없으면 그 비교는 세지 않는다."""
    if itinerary.trip_type != '왕복' or len(itinerary.journeys) != 2:
        return False
    outbound, inbound = itinerary.journeys
    return any(
        first and second and first != second
        for first, second in (
            (outbound.arrival_airport, inbound.departure_airport),
            (outbound.departure_airport, inbound.arrival_airport),
        )
    )


def _search_note(status: NaverSearchStatusModel | None) -> list[str]:
    if status is None:
        return []
    return incomplete_note(status.is_completed, status.completed_partner_count, status.requested_partner_count)


def search_flights(
    client: NaverClient,
    legs: list[NaverLeg],
    *,
    conditions: NaverFlightConditions | None = None,
    sort: NaverFlightSort = '가격',
    limit: int = DEFAULT_LIMIT,
    descending: bool = False,
    next_page: str | None = None,
) -> NaverFlightSearchResult[NaverItinerary]:
    """편도·왕복·다구간 항공권을 찾는다 (판매처 이름 1회 + 검색 SSE 1회, 10~20초).

    서버가 건 조건(직항·경유 횟수·좌석·항공사·소요시간·가격대)은 다시 거르지 않는다. `descending` 이면 서버 정렬을 내림차순으로 세운다 (합계 순은 안 된다). 대표 가격은 모든 결제수단 운임(A01) 최저가다. 가격순은 서버가 세운
    순서 그대로다 (`conditions.card_benefit` 이 꺼져 있으면 웹 카드혜택 끔과 같고 웹 기본은 켬이다). 합계 순만 `limit` 의 `PRICE_SORT_FETCH_FACTOR` 배를
    받아(최대 `MAX_LIMIT`) 모든 승객 합계로 다시 세운 뒤 자른다.

    `next_page` 는 앞 검색 결과의 `next` 값이다. 주면 같은 검색의 서버 캐시 목록을 그 다음 자리부터 받는다 (합계 순과는 함께 못 쓴다).
    """
    # 요청 전에 막는다 (CLI 도 같은 검사를 하지만 서비스를 바로 부르는 쪽도 막는다)
    check_next_sort(sort, next_page)
    if sort == '합계' and descending:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='합계 순은 내림차순으로 세울 수 없습니다',
            hint='--desc 를 빼거나 --sort 가격 --desc 를 쓰세요',
        )
    conditions = conditions or NaverFlightConditions()
    page = read_next(next_page, 'i', legs, conditions, sort, descending) if next_page is not None else None
    skip = page.skip if page else 0
    # 성인만이고 카드혜택 끔이면 서버 가격순(할인 반영 성인 1인)이 합계 순서와 같아 더 받지 않는다 (2026-11-27 실측, 개발 가이드 정렬 항목)
    total_resort = sort == '합계' and bool(conditions.children or conditions.infants or conditions.card_benefit)
    fetch_limit = min(limit * PRICE_SORT_FETCH_FACTOR, MAX_LIMIT) if total_resort else limit
    # 공항·도시 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (flight 는 ID 에서 만들어 입력 오류가 맞으니 감싸지 않는다)
    with built_from_response('네이버 항공권 검색'):
        payload = search_payload(
            legs, conditions, sort=sort, limit=fetch_limit, initial=page is None, version=page.version if page else None,
            skip=skip, descending=descending,
        )
    partners = partner_names(client)
    event = client.run_request_flight_international_search_flights(payload)
    if page and event.is_expired is not True and (event.status is None or event.status.version is None):
        # 국제선은 만료를 __v 로만 가린다 (아래). __v 가 없으면 만료인지도, 처음 묶음과 같은 목록인지도 몰라 결과를 내지 않는다. 만료가 아니라
        # 응답 형식이 바뀐 것이라 PARSE_ERROR 다 (실측에서는 이어 받은 응답에 늘 __v 가 왔다, 리뷰 수정 2026-12-20)
        raise next_version_missing_error()
    if page and (event.is_expired is True or event.status is None or event.status.version != page.version):
        # 만료된 version 으로 이어 받으면 에러도 isExpired 도 없이 새 검색이 돌아 응답 status.__v 가 보낸 version 과 다르게 오고 순서가 처음 묶음과 맞지
        # 않는다 (v1 을 보냈는데 v3, 2026-12-19 실측). 그 응답은 쓰지 않는다
        raise next_expired_error()
    status = event.status or NaverSearchStatusModel()
    notes = _search_note(event.status)
    incomplete = bool(notes)
    # 완료 표시가 없으면(null) 끊겼는지 몰라 안내는 없지만, 다 받았다고도 단정하지 않는다 (total·has_more 를 null 로, 리뷰 수정 2026-12-19)
    end_unknown = status.is_completed is None
    itineraries = {itinerary.itinerary_id: itinerary for itinerary in event.itineraries}
    results: list[NaverItinerary] = []
    for mapping in event.fare_mappings:
        fields = itinerary_fields(mapping, itineraries, status, legs=legs, conditions=conditions)
        if fields is None:
            continue
        general, prices = price_fields(mapping.fares, status, conditions)
        results.append(NaverItinerary.model_validate({
            **fields,
            **prices,
            'seller_count': len({fare.partner_code for fare in mapping.fares}),
            'cheapest_seller': _cheapest_seller(general, mapping.fares, partners, conditions),
            'tags': _tags(mapping.curation) or None,
        }))
    missing = len(event.fare_mappings) - len(results)
    if missing:
        notes.append(note('제외', f'여정 정보가 응답에 없는 항공권 {missing}개는 뺐습니다'))
    # 받은 범위 밖에 더 있을 수 있는지(reached)와 limit 에 잘려 못 보여 주는지(cut)는 다른 사실이다
    reached = len(event.fare_mappings) >= fetch_limit
    found = len(results)
    cut = found > limit
    # 받은 수가 limit 에 찼고 서버 검색이 끝났으면 같은 version 의 다음 자리부터 이어 받을 수 있다. 합계 순은 받은 묶음 안에서 다시 세워 이어 받으면 빠지거나 겹쳐 막는다
    next_value = (
        next_token('i', status.version, skip + limit, legs, conditions, sort, descending)
        if reached and status.is_completed is True and sort != '합계' and status.version is not None else None
    )
    unknown_total = sort == '합계' and bool(results) and all(itinerary.total_price_krw is None for itinerary in results)
    if sort == '합계':
        # 합계를 모르는 항공권(대표 가격 없음, 승객 유형 운임 빠짐)은 뒤로. 같은 값이면 서버 순서를 지킨다. 받은 묶음(limit 의 3배, 많아야 200개(`MAX_LIMIT`))을
        # 모두 출력 모델로 바꾼 뒤 세운다 (150개 5.9ms, 2026-10-23)
        results.sort(key=lambda itinerary: price_sort_key(itinerary.total_price_krw))
    results = results[:limit]
    no_general = [itinerary for itinerary in results if itinerary.price_per_adult_krw is None]
    card_only = sum(1 for itinerary in no_general if itinerary.card_discount_price_per_adult_krw is not None)
    # 가격 상한(minFare.max)을 걸면 서버가 항공권을 고를 뿐 아니라 항공권 안에서 상한을 넘는 판매처 운임도 뺀다 (2026-12-05 인천↔나리타
    # --price-max 480000: 판매처 23곳이던 항공권이 1곳으로 왔고, --card 를 함께 주면 모든 결제수단 운임 499,200원이 빠져 카드 할인 운임
    # 475,000원만 남았다). 하한은 항공권만 고른다 (--price-min 476000: 판매처 수 그대로). 그래서 상한을 걸었을 때는 판매처 수와 '카드로만 살 수 있다' 를 다르게 알린다
    capped = conditions.max_price_krw is not None
    if capped and results:
        notes.append(
            '가격 상한(--price-max)을 걸면 네이버가 상한을 넘는 판매처 운임을 빼고 줍니다. seller_count 는 상한 안의 판매처 수입니다. '
            '모든 판매처는 flight 로 확인하세요'
        )
    if card_only and capped:
        notes.append(
            f'대표 가격이 null 인 항공권 {card_only}개는 가격 상한 안에 card_discount_* 의 카드 할인 운임만 있습니다. '
            '모든 결제수단 운임은 상한을 넘어 빠졌을 수 있으니 flight 에 --card 를 줘서 확인하세요 (주지 않으면 카드 운임을 받지 않습니다)'
        )
    elif card_only:
        notes.append(
            f'모든 결제수단으로 살 수 있는 운임이 없는 항공권 {card_only}개는 대표 가격이 null 입니다. '
            'card_discount_* 의 결제수단으로만 살 수 있습니다. flight 로 볼 때도 --card 를 주세요 (주지 않으면 카드 운임을 받지 않아 찾지 못합니다)'
        )
    if len(no_general) > card_only:
        # 성인 운임이 빠졌거나 A01·카드 할인이 아닌 운임(장애인 할인 등)만 있다. 어떤 가격인지 모르므로 가격을 만들지 않는다
        notes.append(
            f'모든 결제수단 운임도 카드 할인 운임도 없는 항공권 {len(no_general) - card_only}개는 가격이 null 입니다. '
            '판매처별 운임은 flight 로 확인하세요'
        )
    if unknown_total:
        notes.append('합계를 아는 항공권이 없어 합계 순으로 세우지 못해 네이버 가격순입니다')
    elif sort == '합계' and (unknown := sum(1 for itinerary in results if itinerary.total_price_krw is None)):
        # 대표 가격이 없거나 승객 유형 운임이 빠진 항공권은 합계를 몰라 맨 뒤로 간다. 알리지 않으면 비싼 항공권으로 읽힌다
        notes.append(f'합계를 모르는 항공권 {unknown}개(total_price_krw 가 null)는 합계 순 맨 뒤에 두었습니다')
    if total_resort and reached and not unknown_total:
        notes.append(note(
            '일부',
            f'합계 순은 네이버 가격순 앞의 {fetch_limit}개 안에서 세웠습니다. 그 밖에 합계가 더 싼 항공권이 있을 수 있습니다'
            + total_sort_widen_hint(fetch_limit, '개'),
        ))
    elif next_value is not None:
        notes.append(note(
            '일부',
            f'조건에 맞는 항공권이 더 있을 수 있습니다. 정렬 순서 {skip + 1}~{skip + limit}번째를 보여 줍니다. '
            + next_batch_hint(next_value, limit),
        ))
    elif page is None:
        if reached or cut:
            notes.append(note('일부', f'조건에 맞는 항공권이 더 있을 수 있습니다. 정렬 순서 앞의 {limit}개만 보여 줍니다{in_parens(limit_max_hint(limit, MAX_LIMIT))}'))
    elif reached:
        # 실측으로는 일어나지 않았다 (이어 받은 응답에도 완료 표시와 version 이 온다). 값을 못 만든 원인은 일시적인 것(검색이 덜 끝남·완료 표시 없음)으로 보고
        # 같은 --next 값으로 다시 부르게 한다 (이어 받기에서는 version 이 늘 있어 그 밖의 원인은 없다). 처음부터 다시 찾으라고 하면 이어 받은 묶음이
        # 201번째를 넘을 때 --limit 상한 때문에 그 자리에 닿지 못한다 (리뷰 수정 2026-12-19)
        notes.append(note(
            '일부',
            f'앞 검색에 이어 정렬 순서 {skip + 1}~{skip + limit}번째를 보여 줍니다. 더 있을 수 있지만 이어 받을 값을 만들지 못했습니다. '
            + next_retry_hint(),
        ))
    elif not incomplete and not end_unknown:
        # 완료 표시가 없으면(has_more 가 null) 마지막이라고 단정하지 않는다
        notes.append(next_last_note(skip, has_items=bool(results), noun='항공권', ordinal='번째'))
    open_jaw = sum(1 for itinerary in results if _returns_to_other_airport(itinerary))
    if open_jaw:
        # 서버에는 isSameDepArrAirport 를 보내지 않아 서버 기본(false)대로 갈 때 내린 공항과 다른 공항에서 돌아오는 항공권도 온다. 웹은 기본으로 뺀다
        notes.append(note(
            '범위',
            f'갈 때 내린 공항과 다른 공항에서 돌아오거나 다른 공항으로 돌아오는 항공권 {open_jaw}개가 섞여 있습니다 (네이버 웹은 기본으로 빼고 보여 줍니다). '
            'journeys 의 공항 코드를 확인하세요',
        ))
    if not results and page is None:
        # 이어 받기 묶음은 앞 묶음에 결과가 있었으니 내지 않는다. 빈 목록만 오면 왜 없는지 몰라 헤맨다. 이유는 응답으로 가릴 수 없다: 2026-11-05 인천↔호놀룰루 2027-02 --airline OZ 는 비즈니스석이 세 번
        # 모두 0건, 일반석은 처음 0건(검색 완료로 옴)이다가 25분 뒤 두 번 모두 판매처 1곳의 3건이었다
        notes.append(NO_RESULT_NOTE)
    summary = SearchSummary(
        trip_type=trip_type_of(legs),
        legs=[SearchLeg(origin=leg.origin.code, destination=leg.destination.code, date=leg.date) for leg in legs],
        cabin=conditions.cabin,
        adults=conditions.adults,
        children=conditions.children,
        infants=conditions.infants,
        direct=conditions.direct,
        url=results_url(legs, adults=conditions.adults, children=conditions.children, infants=conditions.infants,
                        cabin=conditions.cabin, direct=conditions.direct),
    )
    return NaverFlightSearchResult[NaverItinerary](
        search=summary,
        total=None if page or reached or incomplete or end_unknown else found,
        limit=limit,
        has_more=True if reached or cut or incomplete else None if end_unknown else False,
        next=next_value,
        items=results,
        notes=notes,
    )
