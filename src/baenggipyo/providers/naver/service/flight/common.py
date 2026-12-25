"""국제선 검색·상세가 같이 쓰는 것: 운임 고르기·합계, 구간·가격 칸, 항공권 ID, 검색 요청 본문, 결과 페이지 URL."""

from collections.abc import Callable
from urllib.parse import urlencode

from baenggipyo.core.dates import (
    compact_datetime,
    seconds_to_minutes,
)
from baenggipyo.core.flight import (
    CabinClass,
    Journey,
    Segment,
    TechnicalStop,
)
from baenggipyo.providers.naver.api.models.request.common import (
    NaverFlightFilterModel,
)
from baenggipyo.providers.naver.api.models.request.flight.common import (
    NaverFlightInternationalSearchFlightsRequestPayloadModel,
    NaverSearchItineraryModel,
)
from baenggipyo.providers.naver.api.models.response.flight.common import (
    NaverFareMappingModel,
    NaverFareModel,
    NaverItineraryModel,
    NaverPassengerFareModel,
    NaverSearchStatusModel,
)
from baenggipyo.providers.naver.service.common.constants import (
    SEAT_CLASS_BY_CABIN,
    SITE_URL,
    NaverFlightSort,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
    NaverLeg,
)
from baenggipyo.providers.naver.service.common.search import (
    flight_number_of,
    hour_slots,
    trip_type_of,
)
from baenggipyo.providers.naver.service.flight.constants import (
    BAGGAGE_BY_FEE_TYPE,
    CARD_FARE_PREFIX,
    GENERAL_FARE_TYPE,
    SORT_BY_LABEL,
    TRIP_CODE_BY_TYPE,
)


def results_url(
    legs: list[NaverLeg],
    *,
    adults: int,
    children: int,
    infants: int,
    cabin: CabinClass,
    direct: bool,
    selected: list[str] | None = None,
) -> str:
    """사이트 URL. `selected`(구간별 여정 ID)를 주면 그 항공권의 상세 화면, 안 주면 검색 결과 페이지다.

    상세 링크는 사이트가 쓰는 꼴로 `/flights/international/detail/<구간>?selectedFlight=1:<여정 ID>:A01:HK:N,2:<여정 ID>:A01:HK:N` 이다
    (구간마다 순번 1부터). 사이트의 마지막 칸은 인기 항공권 목록에서 열면 P 이고 아니면 N 이라 늘 N 을 쓴다 (2026-11-27 왕복 실제로
    열어 상세가 열렸다. 옛 `selectedFlight=<여정 ID>` 만 붙인 결과 페이지 링크는 상세가 열리지 않았다).
    """
    routes = '/'.join(
        f'{leg.origin.code}:{leg.origin.type}-{leg.destination.code}:{leg.destination.type}-{leg.compact_date}'
        for leg in legs
    )
    query: dict[str, str | int] = {'adult': adults, 'fareType': SEAT_CLASS_BY_CABIN[cabin]}
    if children:
        query['child'] = children
    if infants:
        query['infant'] = infants
    if direct:
        query['isDirect'] = 'true'
    if selected:
        query['selectedFlight'] = ','.join(f'{index}:{journey_id}:A01:HK:N' for index, journey_id in enumerate(selected, 1))
    path = 'detail/' if selected else ''
    return f'{SITE_URL}/flights/international/{path}{routes}?{urlencode(query)}'


def _shown_fare(passenger: NaverPassengerFareModel | None) -> int | None:
    """승객 유형 하나의 1인 운임. 웹처럼 이벤트 할인 뒤 운임(`promotionTotalFare`)이 0 보다 크면 그 값, 아니면(0·null·키 없음) `totalFare`.

    소아·유아는 할인이 없어도 0 으로 오는 일이 많다 (2026-11-27 ICN↔NRT: 성인 totalFare 288600·promotionTotalFare 268600, 소아 0).
    """
    if passenger is None:
        return None
    if passenger.promotion_total_fare is not None and passenger.promotion_total_fare > 0:
        return passenger.promotion_total_fare
    return passenger.total_fare


def _regular_fare(passenger: NaverPassengerFareModel | None) -> int | None:
    return passenger.total_fare if passenger is not None else None


def adult_fare(fare: NaverFareModel | None) -> int | None:
    return _shown_fare(fare.adult) if fare is not None else None


def _sum_fares(
    fare: NaverFareModel,
    conditions: NaverFlightConditions,
    pick: Callable[[NaverPassengerFareModel | None], int | None],
) -> int | None:
    """인원이 있는 승객 유형의 (1인 운임 × 인원) 합. 1인 운임이 하나라도 없으면 None (추측하지 않는다)."""
    total = 0
    for passenger, count in ((fare.adult, conditions.adults), (fare.child, conditions.children), (fare.infant, conditions.infants)):
        if count == 0:
            continue
        price = pick(passenger)
        if price is None:
            return None
        total += price * count
    return total


def total_fare(fare: NaverFareModel, conditions: NaverFlightConditions) -> int | None:
    """모든 승객 합계 (할인 반영). 승객 유형의 1인 운임이 하나라도 없으면 None."""
    return _sum_fares(fare, conditions, _shown_fare)


def regular_fields(fare: NaverFareModel | None, conditions: NaverFlightConditions) -> dict[str, object]:
    """이벤트 할인 전 정가 필드. 인원이 있는 승객 유형 중 할인(`promotionTotalFare` > 0)을 쓴 유형이 없으면 해당 없음이라 빈 dict (키를 뺀다)."""
    if fare is None:
        return {}
    passengers = ((fare.adult, conditions.adults), (fare.child, conditions.children), (fare.infant, conditions.infants))
    if not any(count and passenger is not None and (passenger.promotion_total_fare or 0) > 0 for passenger, count in passengers):
        return {}
    return {
        'regular_price_per_adult_krw': _regular_fare(fare.adult),
        'regular_total_price_krw': _sum_fares(fare, conditions, _regular_fare),
    }


def general_fare(fares: list[NaverFareModel]) -> NaverFareModel | None:
    """대표 운임: 모든 결제수단(A01) 운임 중 성인 1인 최저가. 조건이 붙은 할인 운임은 대표로 쓰지 않는다."""
    # 소아가 있어도 성인 1인 최저가로 고른다. 판매처마다 소아 운임이 달라도 성인 최저가 판매처가 합계로도 가장 쌌다 (2026-11-01 ICN→NRT
    # 11/20·23 성인 1·소아 1 MM642: Agoda 소아 440,633원·트립닷컴 439,200원, 합계는 Agoda 가 쌌다). 둘이 갈리는 응답은 아직 보지 못했다
    candidates = [fare for fare in fares if fare.fare_type == GENERAL_FARE_TYPE and adult_fare(fare) is not None]
    return min(candidates, key=lambda fare: adult_fare(fare) or 0, default=None)


def card_discount_fare(fares: list[NaverFareModel], general: NaverFareModel | None) -> NaverFareModel | None:
    """대표 운임보다 싼 카드·간편결제 할인 운임 중 최저가. 없으면 None."""
    ceiling = adult_fare(general)
    candidates = [
        fare for fare in fares
        if fare.fare_type.startswith(CARD_FARE_PREFIX)
        and (price := adult_fare(fare)) is not None
        and (ceiling is None or price < ceiling)
    ]
    return min(candidates, key=lambda fare: adult_fare(fare) or 0, default=None)


def baggage(fare: NaverFareModel | None) -> bool | None:
    return BAGGAGE_BY_FEE_TYPE.get(fare.baggage_fee_type or '') if fare is not None else None


def _journey(itinerary: NaverItineraryModel, airlines: dict[str, str]) -> Journey:
    # 국제선은 항공사·공항 코드를 빈 값 없이 준다 (2026-10-23 ICN→NRT 285여정 523구간 모두). 공동운항이 아니면 빈 문자열로 오는 국내선 opCode 와
    # 달라 null 로 바꾸지 않는다. 발권 전용 항공사(H1)는 운항 항공사도 자기 자신으로 와서 키가 빠지지만, 목록으로 null 을 만들지 않는다
    # (docs/development/providers/naver.md '발권 전용 항공사 편')
    segments = [
        Segment(
            airline_code=segment.marketing_carrier.airline_code,
            airline=airlines.get(segment.marketing_carrier.airline_code),
            flight_number=flight_number_of(segment.marketing_carrier.airline_code, segment.marketing_carrier.flight_number),
            operating_airline_code=segment.operating_carrier.airline_code if segment.operating_carrier else None,
            operating_airline=airlines.get(segment.operating_carrier.airline_code) if segment.operating_carrier else None,
            departure_airport=segment.departure.airport_code,
            arrival_airport=segment.arrival.airport_code,
            departure_at=compact_datetime(segment.departure.local_date_time),
            arrival_at=compact_datetime(segment.arrival.local_date_time),
            duration_minutes=seconds_to_minutes(segment.flight_duration),
            # 기종을 모르면 빈 문자열로 준다 (2026-10-15 ICN→KIX 10편 중 5편). 모름은 null 로 낸다
            aircraft=segment.aircraft_code or None,
            # 한 구간 안에서 내렸다 뜨는 경유. 웹은 경유 횟수에 센다 (2026-12-05 인천→아디스아바바 CZ338+CZ8095 웹 '경유 2', 숨은 경유 없이 세면 1)
            technical_stops=[
                TechnicalStop(airport=stop.airport_code or None, duration_minutes=seconds_to_minutes(stop.duration))
                for stop in segment.hidden_stops or []
            ] or None,
        )
        for segment in itinerary.segments
    ]
    # 지나는 순서대로: 구간 안의 숨은 경유, 그다음 (마지막 구간이 아니면) 그 구간의 도착 공항
    stopover_airports: list[str | None] = []
    for index, segment in enumerate(segments):
        stopover_airports.extend(stop.airport for stop in segment.technical_stops or [])
        if index < len(segments) - 1:
            stopover_airports.append(segment.arrival_airport)
    return Journey(
        departure_airport=segments[0].departure_airport,
        arrival_airport=segments[-1].arrival_airport,
        departure_at=segments[0].departure_at,
        arrival_at=segments[-1].arrival_at,
        duration_minutes=seconds_to_minutes(itinerary.duration),
        stops=len(stopover_airports),
        stopover_airports=stopover_airports,
        segments=segments,
    )


def price_fields(
    fares: list[NaverFareModel],
    status: NaverSearchStatusModel,
    conditions: NaverFlightConditions,
) -> tuple[NaverFareModel | None, dict[str, object]]:
    """대표 운임(`general_fare`)과, 그 운임과 카드 할인 운임으로 채우는 `NaverItinerary` 가격 필드."""
    general = general_fare(fares)
    discount = card_discount_fare(fares, general)
    discount_info = status.fare_types_code_map.get(discount.fare_type) if discount else None
    return general, {
        'total_price_krw': total_fare(general, conditions) if general else None,
        'price_per_adult_krw': adult_fare(general),
        **regular_fields(general, conditions),
        'baggage_included': baggage(general),
        'card_discount_price_per_adult_krw': adult_fare(discount),
        'card_discount_name': discount_info.name if discount_info else None,
        'card_discount_category': (discount_info.category or None) if discount_info else None,
    }


def itinerary_fields(
    mapping: NaverFareMappingModel,
    itineraries: dict[str, NaverItineraryModel],
    status: NaverSearchStatusModel,
    *,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
) -> dict[str, object] | None:
    """운임 묶음 하나의 여정 필드. 여정이 응답에 없으면 None.

    가격(`price_fields`)·판매처 필드는 부르는 쪽이 붙인다. `flight` 는 판매처 조회에 낸 운임만으로 가격을 정한다.
    """
    journey_ids = mapping.itinerary_ids.split('-')
    if any(journey_id not in itineraries or not itineraries[journey_id].segments for journey_id in journey_ids):
        return None
    return {
        'source': 'naver',
        'id': flight_id(legs, conditions, mapping.itinerary_ids),
        'url': results_url(legs, adults=conditions.adults, children=conditions.children, infants=conditions.infants,
                           cabin=conditions.cabin, direct=conditions.direct, selected=journey_ids),
        'trip_type': trip_type_of(legs),
        'cabin': conditions.cabin,
        'journeys': [_journey(itineraries[journey_id], status.airlines_code_map) for journey_id in journey_ids],
    }


def flight_id(legs: list[NaverLeg], conditions: NaverFlightConditions, itinerary_ids: str) -> str:
    """`flight` 에 넘길 항공권 ID. 서버 캐시는 검색 조건이 키라서 조건을 함께 담는다.

    형식: `<좌석>-<성인><소아><유아>-<직항 0|1>-<구간>[_<구간>…]~<여정 ID>`, 구간은 `<출발><a|c><도착><a|c><YYYYMMDD>`
    (a 공항, c 도시). 예: `Y-100-0-ICNaNRTa20261115~20261115ICNNRTZE0605`.
    """
    leg_ids = '_'.join(
        f'{leg.origin.code}{leg.origin.type[0]}{leg.destination.code}{leg.destination.type[0]}{leg.compact_date}'
        for leg in legs
    )
    seat = SEAT_CLASS_BY_CABIN[conditions.cabin]
    return f'{seat}-{conditions.adults}{conditions.children}{conditions.infants}-{int(conditions.direct)}-{leg_ids}~{itinerary_ids}'


def search_payload(
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    *,
    sort: NaverFlightSort,
    limit: int,
    initial: bool,
    version: int | None = None,
    selected: list[str] | None = None,
    descending: bool = False,
    skip: int = 0,
) -> NaverFlightInternationalSearchFlightsRequestPayloadModel:
    # 웹의 카드혜택 끔/켬. 웹은 검색 요청에 hasCardBenefit 를 늘 넣어 보내고 기본은 true 다 (_app 번들 hasCardBenefitFilter 기본 true,
    # 662 청크 hasCardBenefit:D). 2026-11-27 ICN↔NRT 40건: 켜면 카드 운임이 40건 모두 오고 순서가 카드 할인가 기준, 끄면 0건이고
    # 서버가 모든 결제수단 운임의 할인 반영 성인 1인 운임으로 가격순을 세운다. baenggipyo 기본은 끔이다 (이유는 개발 가이드 '웹과 다른 점')
    flight_filter: dict[str, object] = {'hasCardBenefit': conditions.card_benefit}
    if conditions.airlines:
        flight_filter['airlines'] = conditions.airlines
    leg_hours = conditions.leg_hours(len(legs))
    if any(leg_hours):
        flight_filter['departureTime'] = [hour_slots(hours) for hours in leg_hours]
    # 서버 필터 (2026-12-05 실측): viaCount 는 숨은 경유도 센다(2 는 2회 이상), flightDurationSeconds 는 구간마다 상한 초, minFare 는 성인 1인 모든 결제수단
    # 운임 기준 {min, max}(한쪽만 줘도 됨), isSameAirlines 는 모든 구간 항공사가 같은 항공권만. 준 조건만 보낸다
    if conditions.stop_counts:
        flight_filter['viaCount'] = conditions.stop_counts
    if conditions.max_duration_minutes is not None:
        flight_filter['flightDurationSeconds'] = [conditions.max_duration_minutes * 60] * len(legs)
    if conditions.min_price_krw is not None or conditions.max_price_krw is not None:
        fare_range: dict[str, int] = {}
        if conditions.min_price_krw is not None:
            fare_range['min'] = conditions.min_price_krw
        if conditions.max_price_krw is not None:
            fare_range['max'] = conditions.max_price_krw
        flight_filter['minFare'] = fare_range
    if conditions.same_airline:
        flight_filter['isSameAirlines'] = True
    if selected:
        flight_filter['selectedItineraries'] = selected
    direction = -1 if descending else 1
    return NaverFlightInternationalSearchFlightsRequestPayloadModel(
        trip_type=TRIP_CODE_BY_TYPE[trip_type_of(legs)],
        seat_class=SEAT_CLASS_BY_CABIN[conditions.cabin],
        adult_count=conditions.adults,
        child_count=conditions.children,
        infant_count=conditions.infants,
        is_nonstop=conditions.direct,
        initial_request=initial,
        version=version,
        itineraries=[
            NaverSearchItineraryModel(
                departure_location_code=leg.origin.code,
                departure_location_type=leg.origin.type,
                arrival_location_code=leg.destination.code,
                arrival_location_type=leg.destination.type,
                departure_date=leg.compact_date,
            )
            for leg in legs
        ],
        flight_filter=NaverFlightFilterModel(filter=flight_filter, limit=limit, skip=skip, sort={key: value * direction for key, value in SORT_BY_LABEL[sort].items()}),
    )
