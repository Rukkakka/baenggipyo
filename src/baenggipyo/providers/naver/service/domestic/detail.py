"""국내선 항공권 ID 해석과 판매처별 가격 (`flight` 의 국내선)."""

from baenggipyo.core.errors import (
    BaenggipyoError,
    fare_missing_error,
)
from baenggipyo.core.flight import (
    shown_offers,
    url_omitted_notes,
)
from baenggipyo.core.notes import (
    in_parens,
    limit_max_hint,
    note,
    prefixed,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.request.common import (
    NaverBookingItineraryModel,
    NaverBookingPersonModel,
)
from baenggipyo.providers.naver.api.models.request.domestic.detail import (
    NaverBookingOptionsDomesticRequestPayloadModel,
    NaverDomesticBookingParamsModel,
    NaverDomesticBookingSearchParamsModel,
    NaverDomesticOtaFareModel,
)
from baenggipyo.providers.naver.api.models.response.common import NaverOtaModel
from baenggipyo.providers.naver.api.models.response.domestic.common import (
    NaverDomesticFareModel,
    NaverDomesticFlightModel,
    NaverDomesticStatusModel,
)
from baenggipyo.providers.naver.service.common.constants import (
    CACHE_LATEST_VERSION,
    DEFAULT_OFFER_LIMIT,
    MAX_OFFER_LIMIT,
    REFUND_MARK_MISSING_NOTE,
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
)
from baenggipyo.providers.naver.service.common.sellers import (
    is_ad_ota,
    no_sellers_error,
    partner_names,
    same_day_free_cancel,
    seller_type_of,
)
from baenggipyo.providers.naver.service.domestic.common import (
    cheapest,
    domestic_results_url,
    fare_per_person,
    fare_total,
    itinerary,
    search_note,
    search_payload,
)
from baenggipyo.providers.naver.service.domestic.constants import (
    CABIN_BY_LETTER,
    DETAIL_FETCH_LIMIT,
    DIRECTION_LABELS,
    DOMESTIC_FLIGHT_ID_PATTERN,
    DOMESTIC_LEG_ID_PARTS,
    ITINERARY_AIRLINE_PATTERN,
    NON_REFUNDABLE_SEAT_CLASS,
    SEAT_CLASS_GONE_HINT,
    DomesticDirection,
)
from baenggipyo.providers.naver.service.domestic.models.detail import (
    NaverDomesticBooking,
)


def is_domestic_flight_id(value: str) -> bool:
    return value.strip().startswith('D-')


def parse_domestic_flight_id(value: str) -> tuple[list[NaverLeg], NaverFlightConditions, DomesticDirection, str, str]:
    """`domestic_flight_id` 를 되돌린다.

    Raises:
        BaenggipyoError: 형식이 다를 때 (`INVALID_ARGUMENT`).
    """
    match = DOMESTIC_FLIGHT_ID_PATTERN.fullmatch(value.strip())
    if match is None:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message=f'네이버 국내선 편 ID 형식이 아닙니다: {value}',
            hint='naver search flights 결과의 id 를 그대로 넣으세요 (예: D-100-Y-GMPCJU20261115~departure.202611151910GMPCJUWE6503.L)',
        )
    legs = [
        NaverLeg(
            origin=NaverLocation(code=origin, type='airport', domestic=True),
            destination=NaverLocation(code=destination, type='airport', domestic=True),
            date=f'{year}-{month}-{day}',
        )
        for origin, destination, year, month, day in DOMESTIC_LEG_ID_PARTS.findall(match['legs'])
    ]
    people = {'adults': int(match['adults']), 'children': int(match['children']), 'infants': int(match['infants'])}
    # A 는 좌석 전체로 찾은 검색이라 cabin 을 쓰지 않는다 (CabinClass 에 '전체' 가 없어 표에 넣지 않는다)
    if match['cabin'] == 'A':
        conditions = NaverFlightConditions(**people, all_cabins=True)
    else:
        conditions = NaverFlightConditions(**people, cabin=CABIN_BY_LETTER[match['cabin']])
    direction: DomesticDirection = 'departure' if match['direction'] == 'departure' else 'arrival'
    return legs, conditions, direction, match['itinerary_id'], match['seat_class']


def _find_flight(
    client: NaverClient,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    direction: DomesticDirection,
    itinerary_id: str,
    seat_class: str,
    value: str,
) -> tuple[NaverDomesticFlightModel, NaverDomesticStatusModel, bool]:
    """캐시에서 편 하나를 다시 받는다. 캐시가 없거나 만료됐으면 같은 조건으로 다시 검색한다.

    같은 항공사·좌석 등급으로 좁혀 받고 편 ID 로 찾는다. 편 ID 는 출발 일시(12자리)·출발·도착 공항 다음이 항공사 코드다.
    에러에는 사용자가 넣은 baenggipyo ID(`value`)를 싣는다. 네이버 편 ID 만 실으면 에이전트가 어느 후보인지 맞춰 보지 못한다.

    Returns:
        tuple[편, 검색 상태, 다시 검색했는지]: 캐시가 만료돼 다시 검색했으면 True (가격이 바뀌었을 수 있다고 알린다).

    Raises:
        FareUnavailableError: 다시 찾아도 편이 없을 때.
        SearchIncompleteError: 검색이 시간 상한에 끊겨 편을 확인하지 못했을 때.
    """
    match = ITINERARY_AIRLINE_PATTERN.match(itinerary_id)
    airlines = [match.group(1)] if match else None
    event = client.run_request_flight_domestic_search_flights(search_payload(
        legs, conditions, direction=direction, sort='가격', limit=DETAIL_FETCH_LIMIT, initial=False, version=CACHE_LATEST_VERSION,
        seat_classes=[seat_class], airlines=airlines,
    ))
    researched = bool(event.is_expired)
    if researched:
        event = client.run_request_flight_domestic_search_flights(search_payload(
            legs, conditions, direction=direction, sort='가격', limit=DETAIL_FETCH_LIMIT, initial=True,
            seat_classes=[seat_class], airlines=airlines,
        ))
    # 다시 찾은 편에 운임이 하나도 없는 경우는 따로 거르지 않는다. 검색 결과 편은 모두 운임이 있었다 (2026-11-01 김포↔제주 왕복 50+50편)
    flight = next((flight for flight in event.flights if flight.itinerary_id == itinerary_id and flight.seat_class == seat_class), None)
    if flight is None:
        # 시간 상한에 끊긴 검색에 없는 것은 매진이 아니다 (국제선 get_flight 와 같다)
        incomplete = event.status is not None and cut_short(event.status.is_complete)
        raise fare_missing_error(
            'naver', value, cut_short=incomplete, reason='NOT_IN_RESULTS', alternative='skyscanner', unavailable_hint=SEAT_CLASS_GONE_HINT,
        )
    return flight, event.status or NaverDomesticStatusModel(), researched


def _booking_params(flight: NaverDomesticFlightModel, fare: NaverDomesticFareModel) -> NaverDomesticBookingParamsModel:
    """번들의 판매처 조회 값과 같게: 편 정보와 운임 필드를 옮긴다."""
    segment = flight.segment
    return NaverDomesticBookingParamsModel(
        airline_code=segment.airline_code,
        fit_name=segment.flight_number or '',
        dep_city=segment.departure.airport_code,
        arr_city=segment.arrival.airport_code,
        departure_date_time=segment.departure.local_date_time or '',
        arrival_date_time=segment.arrival.local_date_time or '',
        seat_class=fare.booking_class,
        etc=fare.etc,
        seat_cnt=flight.seat_count,
        adult_fare=fare.adult_fare + fare.a_tax + fare.a_fuel,
        child_fare=fare.child_fare + fare.c_tax + fare.c_fuel,
        a_fuel=fare.a_fuel,
        c_fuel=fare.c_fuel,
        a_tax=fare.a_tax,
        c_tax=fare.c_tax,
        publish_fee=fare.publish_fee,
    )


def _pairs_total(pairs: list[tuple[NaverDomesticFlightModel, NaverDomesticFareModel]], conditions: NaverFlightConditions) -> int | None:
    """판매처 하나에서 고른 편 전부를 살 때 모든 승객 합계. 한 편이라도 합계를 모르면 None (`fare_total`)."""
    total = 0
    for _, fare in pairs:
        fare_sum = fare_total(fare, conditions)
        if fare_sum is None:
            return None
        total += fare_sum
    return total


def _ota_fare(pairs: list[tuple[NaverDomesticFlightModel, NaverDomesticFareModel]], conditions: NaverFlightConditions) -> NaverDomesticOtaFareModel:
    # 판매처 조회에는 사이트가 보내는 값을 그대로 보낸다 (유아는 빼고, 소아 운임이 없는 판매처도 그대로 더한다). 서버는 이 값을
    # otaList 의 fare 로 돌려주므로(2026-10-11 실측), 합계를 모르는 판매처의 출력 가격은 _pairs_total 로 다시 가린다
    total = 0
    for _, fare in pairs:
        adult, child = fare_per_person(fare)
        total += adult * conditions.adults + child * conditions.children
    return NaverDomesticOtaFareModel(
        ota_id=pairs[0][1].agt_code,
        support_n_pay=all(fare.support_n_pay for _, fare in pairs),
        fare=total,
        orig_fare=total,
        booking_params=[_booking_params(flight, fare) for flight, fare in pairs],
    )


def _offer(ota: NaverOtaModel, fare_name: str, per_adult: int | None, *, total_known: bool, refundable_seats: bool) -> NaverOffer:
    """판매처 운임 한 줄. `refundable_seats` 는 이 줄이 파는 편의 좌석이 모두 환불불가(`NON_REFUNDABLE_SEAT_CLASS`)가 아니라는 것이다."""
    return NaverOffer(
        seller=ota.exp_name,
        seller_type=seller_type_of(ota.ota_type),
        # ota.fare 는 보낸 합계를 그대로 돌려준 값이라, 유아가 있거나 소아 운임이 없으면 일부 승객이 빠진 값이다
        total_price_krw=ota.fare if total_known else None,
        price_per_adult_krw=per_adult,
        fare_name=fare_name,
        ad=True if is_ad_ota(ota) else None,
        same_day_free_cancel=same_day_free_cancel(ota, eligible=refundable_seats),
        url=ota.booking_url,
    )


def get_domestic_flights(
    client: NaverClient,
    values: list[str],
    *,
    offer_limit: int = DEFAULT_OFFER_LIMIT,
    url_limit: int | None = None,
) -> tuple[NaverDomesticBooking, list[str]]:
    """고른 국내선 편(편도 1개 또는 가는 편 + 오는 편)의 판매처별 가격과 예약 링크.

    편마다 캐시 조회 1회(만료됐으면 검색 1회 더) + 판매처 조회 1회. 판매처마다 고른 편 전부를 파는 운임을 묶고(사이트와 같다),
    왕복에서 두 편의 최저가 판매처가 다르면 그 조합도 넘긴다. `url_limit` 을 주면 앞의 그만큼 운임에만 예약 링크를 붙인다 (`shown_offers`).

    Raises:
        BaenggipyoError: ID 가 서로 다른 검색이거나, 같은 방향을 두 번 줬거나, 왕복 검색의 편을 하나만 줬을 때,
            같은 날 왕복에서 오는 편이 가는 편 도착보다 먼저 떠날 때 (`INVALID_ARGUMENT`).
        FareUnavailableError: 다시 찾아도 편이 없을 때.
        SearchIncompleteError: 검색이 시간 상한에 끊겨 편을 확인하지 못했을 때 (`UPSTREAM_ERROR`, `reason: SEARCH_INCOMPLETE`).
    """
    # 에러에 넣은 ID 를 그대로 싣도록 원래 값을 끝에 붙여 둔다
    parsed = [(*parse_domestic_flight_id(value), value) for value in values]
    legs, conditions = parsed[0][0], parsed[0][1]
    if any(item[0] != legs or item[1] != conditions for item in parsed) or len({item[2] for item in parsed}) != len(parsed):
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='국내선 편 ID 는 같은 검색의 가는 편 하나와 오는 편 하나만 함께 넣을 수 있습니다',
            hint='naver search flights 결과의 legs 에서 가는 편·오는 편 id 를 하나씩 고르세요',
        )
    if len(parsed) != len(legs):
        # 왕복 검색의 편 하나만 주면 왕복 캐시의 편을 편도로 묻게 되어 결과 페이지(왕복)와 예약 조회(편도)가 섞인다
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message=f'왕복으로 검색한 편 ID 는 가는 편·오는 편 둘을 함께 넣어야 합니다 (받은 ID {len(parsed)}개)',
            hint='같은 검색 결과의 legs 에서 오는 편 id 도 골라 함께 넣거나, 한 편만 보려면 --return 없이 편도로 다시 검색하세요',
        )
    parsed.sort(key=lambda item: item[2] != 'departure')
    partners = partner_names(client)
    notes: list[str] = []
    found = [_find_flight(client, legs, conditions, direction, itinerary_id, seat_class, value)
             for _, _, direction, itinerary_id, seat_class, value in parsed]
    if any(researched for _, _, researched in found):
        notes.append('검색 결과가 만료돼(검색 뒤 약 15분) 같은 조건으로 다시 검색했습니다. 가격이 바뀌었을 수 있습니다')
    for (_, status, _), (_, _, direction, _, _, _) in zip(found, parsed):
        # 끊긴 캐시 조회·다시 검색에서 찾은 편은 응답한 판매처의 운임만 담겨 있다. 판매처 목록과 가격이 일부 판매처만으로 정해진다
        notes += [prefixed(f'{DIRECTION_LABELS[direction]}: ', text) for text in search_note(status, missing='더 싼 판매처 운임')]
    flights = [flight for flight, _, _ in found]
    if len(flights) == 2 and legs[0].date == legs[1].date:
        arrive, depart = flights[0].segment.arrival.local_date_time, flights[1].segment.departure.local_date_time
        # 같은 시각은 웹 조건(도착-23:59)이 포함하므로 허용한다. 시각을 모르면 검사하지 않는다
        if arrive and depart and depart < arrive:
            raise BaenggipyoError(
                code='INVALID_ARGUMENT',
                message=f'오는 편(출발 {depart[8:10]}:{depart[10:12]})이 가는 편 도착({arrive[8:10]}:{arrive[10:12]})보다 먼저 떠나 함께 탈 수 없습니다',
                hint='오는 편은 가는 편 도착 뒤에 떠나는 편을 고르세요',
            )
    # 판매처마다 고른 편 전부를 파는 운임 (편마다 그 판매처의 최저 운임)
    per_agent: dict[str, list[tuple[NaverDomesticFlightModel, NaverDomesticFareModel]]] = {}
    for flight in flights:
        cheapest_by_agent: dict[str, NaverDomesticFareModel] = {}
        for fare in flight.fares:
            if fare.agt_code not in cheapest_by_agent or fare_per_person(fare)[0] < fare_per_person(cheapest_by_agent[fare.agt_code])[0]:
                cheapest_by_agent[fare.agt_code] = fare
        for agt_code, fare in cheapest_by_agent.items():
            per_agent.setdefault(agt_code, []).append((flight, fare))
    whole = {agt: pairs for agt, pairs in per_agent.items() if len(pairs) == len(flights)}
    # 운임·편 정보는 검색 응답 값이라 검증 실패는 입력 오류가 아니다
    with built_from_response('네이버 국내선 판매처 조회'):
        ota_fares = [_ota_fare(pairs, conditions) for pairs in whole.values()]
        combined_bests: list[NaverDomesticFareModel] = []
        if len(flights) == 2:
            # 사이트처럼 두 편의 최저가 판매처가 다를 때만 따로 예약하는 조합을 넘긴다
            bests = [best for flight in flights if (best := cheapest(flight, partners)) is not None]
            if len(bests) == 2 and bests[0].agt_code != bests[1].agt_code:
                combined_bests = bests
        combined_fares = [_ota_fare([(flight, best)], conditions) for flight, best in zip(flights, combined_bests)]
        payload = NaverBookingOptionsDomesticRequestPayloadModel(
            search_params=NaverDomesticBookingSearchParamsModel(
                itinerary=[
                    NaverBookingItineraryModel(
                        departure_airport=flight.segment.departure.airport_code,
                        arrival_airport=flight.segment.arrival.airport_code,
                        departure_date=flight.segment.departure.date or '',
                    )
                    for flight in flights
                ],
                person=NaverBookingPersonModel(adult=conditions.adults, child=conditions.children, infant=conditions.infants),
                trip='RT' if len(flights) == 2 else 'OW',
            ),
            ota_fares=ota_fares,
            combined_fares=combined_fares,
            schedule_ids=[
                '-'.join([flight.segment.airline_code, flight.segment.flight_number or '', flight.segment.departure.local_date_time or '', flight.seat_class])
                for flight in flights
            ],
        )
    response = client.run_request_booking_options_domestic(payload)
    options, refund_missing = unwrap_ota_list(response, response.data.booking_options if response.data else None, '국내선 판매처')
    if refund_missing:
        notes.append(REFUND_MARK_MISSING_NOTE)
    if (ota_fares or combined_fares) and not options.ota_list and not options.combined:
        raise no_sellers_error(len(ota_fares) + len(combined_fares), '국내선 판매처 조회')
    per_adult = {agt: sum(fare_per_person(fare)[0] for _, fare in pairs) for agt, pairs in whole.items()}
    total_known = {agt: _pairs_total(pairs, conditions) is not None for agt, pairs in whole.items()}
    # 웹의 "결제당일 무료취소": 판매처 한 곳이 모든 편을 파는 운임은 고른 편이 모두, 따로 예약하는 조합 줄은 그 줄의 편이 환불불가(NR) 좌석이 아니어야 한다
    all_refundable_seats = all(flight.seat_class != NON_REFUNDABLE_SEAT_CLASS for flight in flights)
    offers = [
        _offer(ota, '성인/모든 결제수단', per_adult.get(ota.ota_id), total_known=total_known.get(ota.ota_id, False), refundable_seats=all_refundable_seats)
        for ota in options.ota_list
    ]
    # 따로 예약하는 조합은 편마다 한 줄씩 온다. 넘긴 순서(가는 편, 오는 편)와 판매처로 어느 편인지 붙인다
    direction_by_agent = {fare.ota_id: label for fare, label in zip(combined_fares, ('가는 편', '오는 편'))}
    # 조합 줄의 편도 같은 순서(`flights`)다. 표에 없는 줄은 어느 편인지 몰라 태그를 달지 않는다
    refundable_seat_by_agent = {fare.ota_id: flight.seat_class != NON_REFUNDABLE_SEAT_CLASS for fare, flight in zip(combined_fares, flights)}
    combined_known = {best.agt_code: fare_total(best, conditions) is not None for best in combined_bests}
    # 줄마다 그 편의 성인 1인 요금. 유아가 있으면 합계가 null 이라 이 값이 없으면 가장 싼 조합의 가격이 offers 에 없다
    combined_per_adult = {best.agt_code: fare_per_person(best)[0] for best in combined_bests}
    combined = [
        _offer(ota, f"{direction_by_agent.get(ota.ota_id, '한 편')}만 (다른 편은 다른 판매처에서 따로 예약)", combined_per_adult.get(ota.ota_id),
               total_known=combined_known.get(ota.ota_id, False), refundable_seats=refundable_seat_by_agent.get(ota.ota_id, False))
        for ota in options.combined if not is_ad_ota(ota)
    ]
    # 판매처 운임을 (광고인지, 합계, 성인 1인 요금, 조합인지, 줄) 로 묶어 싼 순으로 세운다. 합계를 모르면(유아, 소아 운임 없는 판매처) 성인 1인 요금으로
    # 세워 --limit 이 1인 요금이 싼 판매처를 남기게 한다. 같은 값이면 한 판매처 운임을 앞에 둔다. 광고 운임은 그 값에 살 수 있는지 몰라 실시간 운임 뒤에 둔다
    groups: list[tuple[bool, int | None, int | None, bool, list[NaverOffer]]] = [
        (bool(offer.ad), offer.total_price_krw, offer.price_per_adult_krw, False, [offer]) for offer in offers
    ]
    # 따로 예약하는 조합은 두 줄을 모두 예약해야 하는 운임 하나다. --limit 이 줄을 가르지 않게 묶어 세고, 실시간이 아닌 줄이 섞인 조합은
    # 내지 않는다 (합계를 실시간 가격으로 말할 수 없다) (남은 줄만으로는 다른 편을 어디서 사는지 모른다). 조합은 두 편 최저가의 합이라 대개 가장 싸고 대표 가격(total_price_krw)과
    # 같으므로, 뒤에 따로 두지 않고 조합 합계로 함께 세운다 (뒤에 두면 --limit 에 잘려 대표 가격의 운임이 offers 에 없다. 스카이스캐너 `flight` 는 다시 세우지 않고 서버 순서를 따른다)
    if combined and len(combined) == len(combined_fares):
        combined_total = None if any(offer.total_price_krw is None for offer in combined) else sum(offer.total_price_krw or 0 for offer in combined)
        groups.append((False, combined_total, sum(fare_per_person(best)[0] for best in combined_bests), True, combined))
    groups.sort(key=lambda group: (group[0], group[1] is None, group[1] or 0, group[2] is None, group[2] or 0, group[3]))
    fares = [rows for *_, rows in groups]
    # 광고 운임을 낸 판매처 수와 실시간이 아닌 줄이 섞여 뺀 조합을 알린다 (국제선과 같다)
    hidden = {ota.ota_id for ota in [*options.ota_list, *options.combined] if is_ad_ota(ota)}
    ad_sellers = len({ota.ota_id for ota in options.ota_list if is_ad_ota(ota)})
    if any(is_ad_ota(ota) for ota in options.combined):
        notes.append(note('제외', '따로 예약하는 조합에 실시간이 아닌 가격이 섞여 그 조합은 뺐습니다' + (' (남은 판매처가 없어 offers 가 비었습니다)' if not fares else '')))
    # 편의 대표 가격·cheapest_seller·카드 할인도 광고 운임 없이 정한다 (국제선 get_flight 와 같다). 광고 운임이 가장 싸면 그 가격에
    # 살 수 있는지 모른다. 국내선에서 실시간이 아닌 판매처는 2026-11-01 편 6개(판매처 1~14곳)에 없어 가짜 응답으로 확인했다
    itineraries = [
        itinerary(
            flight.model_copy(update={'fares': [fare for fare in flight.fares if fare.agt_code not in hidden]}),
            status, partners, legs=legs, conditions=conditions, direction=direction,
            # 판매처 수는 광고 판매처도 세어 search flights·국제선 flight 와 같다
        ).model_copy(update={'seller_count': len({fare.agt_code for fare in flight.fares})})
        for (flight, status, _), (_, _, direction, _, _, _) in zip(found, parsed)
    ]
    if len(fares) > offer_limit:
        notes.append(note('일부', f'판매처 운임 {len(fares)}개 중 앞의 {offer_limit}개만 보여 줍니다{in_parens(limit_max_hint(offer_limit, MAX_OFFER_LIMIT))}'))
    shown = shown_offers(fares, offer_limit, url_limit)
    # 광고 운임은 실시간 운임 뒤라 --limit 에 잘릴 수 있다. 잘렸는데 'ad: true 로 표시했다' 고 하면 그 줄을 찾지 못한다 (2026-11-29 리뷰)
    if any(offer.ad for offer in offers):
        notes.append(
            (f'판매처 {ad_sellers}곳의 운임은 웹이 광고 칸에 보여 주는 실시간이 아닌 가격이라 ad: true 로 표시해 실시간 운임 뒤에 두었습니다 (그 값에 살 수 있는지 모릅니다)'
             if any(offer.ad for offer in shown) else
             f'판매처 {ad_sellers}곳의 운임은 웹이 광고 칸에 보여 주는 실시간이 아닌 가격이라 실시간 운임 뒤에 두어 --limit 에 잘렸습니다')
            + '. 대표 가격은 실시간 운임으로 정해 search flights 의 가격과 다를 수 있습니다'
        )
    notes.extend(url_omitted_notes(shown, url_limit))
    totals = [item.total_price_krw for item in itineraries]
    if conditions.infants:
        notes.append(
            '유아 운임은 네이버가 주지 않아 total_price_krw 가 null 입니다'
            + (' (성인·소아 1인 요금은 flights[] 의 price_per_adult_krw·price_per_child_krw)' if conditions.children
               else ' (price_per_adult_krw 는 성인 1인 요금)')
        )
    booking = NaverDomesticBooking(
        trip_type='왕복' if len(flights) == 2 else '편도',
        url=domestic_results_url(legs, conditions),
        flights=itineraries,
        total_price_krw=None if any(total is None for total in totals) else sum(total or 0 for total in totals),
        # 따로 예약하는 조합은 판매처가 둘이어도(그 둘이 한 판매처 운임에도 있어도) 운임 하나로 센다 (필드 description, docs/common.md)
        seller_count=len(fares),
        offers=shown,
    )
    return booking, notes
