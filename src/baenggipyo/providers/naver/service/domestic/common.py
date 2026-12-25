"""국내선 검색·상세가 같이 쓰는 것: 1인 운임·합계, 결과 URL, 항공권 ID, 검색 요청 본문, 대표 운임, 항공권 변환, 검색 안내."""

from urllib.parse import urlencode

from baenggipyo.core.dates import (
    compact_datetime,
)
from baenggipyo.core.flight import (
    Journey,
    Segment,
)
from baenggipyo.providers.naver.api.models.request.common import (
    NaverBookingPersonModel,
    NaverFlightFilterModel,
)
from baenggipyo.providers.naver.api.models.request.domestic.common import (
    NaverDomesticItineraryModel,
    NaverFlightDomesticSearchFlightsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.response.domestic.common import (
    NaverDomesticFareModel,
    NaverDomesticFlightModel,
    NaverDomesticStatusModel,
)
from baenggipyo.providers.naver.service.common.constants import (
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
    incomplete_note,
)
from baenggipyo.providers.naver.service.domestic.constants import (
    CABIN_LETTER_BY_LABEL,
    CARD_DISCOUNT_TYPE_LABELS,
    DIRECTION_LABELS,
    DOMESTIC_SORT_BY_LABEL,
    DOMESTIC_WEB_DEFAULT_SORT,
    SEAT_CLASS_LABELS,
    SEAT_FILTER_BY_CABIN,
    DomesticDirection,
)
from baenggipyo.providers.naver.service.domestic.models.common import (
    NaverDomesticItinerary,
)


def fare_per_person(fare: NaverDomesticFareModel) -> tuple[int, int]:
    """(성인, 소아) 1인 총액. 사이트 계산식: 운임 + 유류할증료 + 세금 + 발권 수수료."""
    fee = fare.publish_fee or 0
    return fare.adult_fare + fare.a_fuel + fare.a_tax + fee, fare.child_fare + fare.c_fuel + fare.c_tax + fee


def fare_total(fare: NaverDomesticFareModel, conditions: NaverFlightConditions) -> int | None:
    """모든 승객 합계. 사이트도 유아 운임은 계산에 넣지 않아, 유아가 있으면 합계를 모른다(None)."""
    if conditions.infants:
        return None
    adult, child = fare_per_person(fare)
    if conditions.children and fare.child_fare == 0:
        # 소아 운임을 주지 않는 판매처다 (실측: 운임 0, 세금 0)
        return None
    return adult * conditions.adults + child * conditions.children


def domestic_results_url(legs: list[NaverLeg], conditions: NaverFlightConditions) -> str:
    """국내선 검색 결과 페이지 (`/flights/domestic/GMP-CJU-20261115/CJU-GMP-20261117?adult=1&fareType=YC`, 2026-10-11 실측).

    국제선 결과 페이지(`common.results_url`)와 경로·쿼리가 달라 따로 둔다.
    """
    routes = '/'.join(f'{leg.origin.code}-{leg.destination.code}-{leg.compact_date}' for leg in legs)
    query: dict[str, str | int] = {'adult': conditions.adults, 'fareType': 'YC'}
    if conditions.children:
        query['child'] = conditions.children
    if conditions.infants:
        query['infant'] = conditions.infants
    return f'{SITE_URL}/flights/domestic/{routes}?{urlencode(query)}'


def domestic_flight_id(legs: list[NaverLeg], conditions: NaverFlightConditions, flight: NaverDomesticFlightModel, direction: DomesticDirection) -> str:
    """`flight` 에 넘길 국내선 편 ID. 서버 캐시 키가 검색 조건이라 조건을 함께 담는다.

    형식: `D-<성인><소아><유아>-<Y|C|A>-<출발><도착><YYYYMMDD>[_…]~<departure|arrival>.<편 ID>.<좌석 등급>`.
    조건 칸의 A 는 좌석 전체로 찾은 검색이다. 그 편의 좌석 등급은 끝의 `<좌석 등급>` 에 따로 있다.
    예: `D-100-Y-GMPCJU20261115_CJUGMP20261117~departure.202611151910GMPCJUWE6503.L`.
    """
    leg_ids = '_'.join(f'{leg.origin.code}{leg.destination.code}{leg.compact_date}' for leg in legs)
    # 조건 칸은 검색 조건만 나타낸다 (좌석 전체로 찾았으면 A). 같은 검색의 두 편이 같은 조건으로 읽히도록 편의 좌석 등급은 쓰지 않는다.
    # 편의 좌석 등급은 끝 글자에 따로 있고 `flight` 는 편을 그 코드로 다시 찾는다
    cabin = 'A' if conditions.all_cabins else CABIN_LETTER_BY_LABEL[conditions.cabin]
    return (
        f'D-{conditions.adults}{conditions.children}{conditions.infants}-{cabin}-{leg_ids}'
        f'~{direction}.{flight.itinerary_id}.{flight.seat_class}'
    )


def search_payload(
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    *,
    direction: DomesticDirection,
    sort: NaverFlightSort | None,
    limit: int,
    initial: bool,
    version: int | None = None,
    seat_classes: list[str] | None = None,
    airlines: list[str] | None = None,
    arrival_after: str | None = None,
    skip: int = 0,
) -> NaverFlightDomesticSearchFlightsRequestPayloadModel:
    flight_filter: dict[str, object] = {'type': direction}
    # 좌석 전체(웹 기본)면 seatClass 를 보내지 않는다. 웹도 보내지 않아 같은 편의 특가석·할인석·일반석·비즈니스석이 모두 온다
    if seat_classes or not conditions.all_cabins:
        flight_filter['seatClass'] = seat_classes or SEAT_FILTER_BY_CABIN[conditions.cabin]
    if airlines:
        flight_filter['segment__airlineCode'] = airlines
    hours = conditions.depart_hours if direction == 'departure' else conditions.return_hours
    if hours is not None:
        flight_filter['segment__departure__time'] = hour_slots(hours)
    if arrival_after:
        # 같은 날 왕복의 오는 편은 가는 편 도착 뒤에 떠나는 편만 (웹이 넣는 조건과 같다)
        flight_filter['arrivalTypeTimeFilter'] = f'{arrival_after}-23:59'
    return NaverFlightDomesticSearchFlightsRequestPayloadModel(
        itineraries=[
            NaverDomesticItineraryModel(departure_airport=leg.origin.code, arrival_airport=leg.destination.code, departure_date=leg.compact_date)
            for leg in legs
        ],
        person=NaverBookingPersonModel(adult=conditions.adults, child=conditions.children, infant=conditions.infants),
        trip_type='RT' if len(legs) == 2 else 'OW',
        initial_request=initial,
        version=version,
        flight_filter=NaverFlightFilterModel(
            filter=flight_filter, limit=limit, skip=skip, sort=DOMESTIC_SORT_BY_LABEL[sort] if sort else DOMESTIC_WEB_DEFAULT_SORT[direction],
        ),
    )


def cheapest(flight: NaverDomesticFlightModel, partners: dict[str, str]) -> NaverDomesticFareModel | None:
    """대표 운임: 성인 1인 총액 최저. 같은 값이면 이름을 아는 판매처를 고른다."""
    return min(flight.fares, key=lambda fare: (fare_per_person(fare)[0], fare.agt_code not in partners), default=None)


def _discount_price(fare: NaverDomesticFareModel | None) -> int | None:
    """카드 할인 운임의 성인 1인 가격. 할인 운임이 없으면 None."""
    return fare.discount_fare.adult_discount_fare if fare and fare.discount_fare else None


def _card_discount(flight: NaverDomesticFlightModel, general: NaverDomesticFareModel | None) -> NaverDomesticFareModel | None:
    """대표 운임보다 싼 카드 할인 운임 중 최저가."""
    ceiling = fare_per_person(general)[0] if general else None
    candidates = [
        fare for fare in flight.fares
        if (price := _discount_price(fare)) is not None
        and (ceiling is None or price < ceiling)
    ]
    return min(candidates, key=lambda fare: _discount_price(fare) or 0, default=None)


def itinerary(
    flight: NaverDomesticFlightModel,
    status: NaverDomesticStatusModel,
    partners: dict[str, str],
    *,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    direction: DomesticDirection,
) -> NaverDomesticItinerary:
    segment = flight.segment
    op_code = segment.op_code or None
    journey = Journey(
        departure_airport=segment.departure.airport_code,
        arrival_airport=segment.arrival.airport_code,
        departure_at=compact_datetime(segment.departure.local_date_time),
        arrival_at=compact_datetime(segment.arrival.local_date_time),
        duration_minutes=flight.duration,
        stops=0,
        stopover_airports=[],
        segments=[Segment(
            airline_code=segment.airline_code,
            airline=status.airlines_code_map.get(segment.airline_code),
            flight_number=flight_number_of(segment.airline_code, segment.flight_number),
            operating_airline_code=op_code,
            operating_airline=status.op_code_map.get(op_code) if op_code else None,
            departure_airport=segment.departure.airport_code,
            arrival_airport=segment.arrival.airport_code,
            departure_at=compact_datetime(segment.departure.local_date_time),
            arrival_at=compact_datetime(segment.arrival.local_date_time),
            duration_minutes=segment.flight_duration,
        )],
    )
    general = cheapest(flight, partners)
    discount = _card_discount(flight, general)
    discount_info = discount.discount_fare.discount_info if discount and discount.discount_fare else None
    return NaverDomesticItinerary(
        source='naver',
        id=domestic_flight_id(legs, conditions, flight, direction),
        url=domestic_results_url(legs, conditions),
        trip_type='편도',
        cabin='비즈니스석' if flight.seat_class == 'C' else '일반석',
        journeys=[journey],
        total_price_krw=fare_total(general, conditions) if general else None,
        price_per_adult_krw=fare_per_person(general)[0] if general else None,
        seller_count=len({fare.agt_code for fare in flight.fares}),
        cheapest_seller=partners.get(general.agt_code) if general else None,
        # 수하물 유료 특가석만 알 수 있다. 나머지는 운임 정보에 수하물이 없다
        baggage_included=False if flight.seat_class == 'NB' else None,
        card_discount_price_per_adult_krw=_discount_price(discount),
        card_discount_name=discount_info.card_type.name if discount_info and discount_info.card_type else None,
        card_discount_category=CARD_DISCOUNT_TYPE_LABELS.get(discount_info.discount_type or '') if discount_info else None,
        direction=DIRECTION_LABELS[direction],
        seat_class=SEAT_CLASS_LABELS.get(flight.seat_class, flight.seat_class),
        seats_left=flight.seat_count,
        # 유아가 있으면 합계가 null 이라, 소아 요금이 없으면 유아를 뺀 금액도 알 수 없다 (2026-11-01 실사용 검증: 에이전트가 소아를 성인 요금으로
        # 추정했다). 소아 운임 0 은 그 판매처가 소아 운임을 주지 않는 것이다 (fare_total 과 같다)
        price_per_child_krw=fare_per_person(general)[1] if general and general.child_fare else None,
        with_children=bool(conditions.children),
    )


def search_note(status: NaverDomesticStatusModel | None, *, missing: str = '더 싼 항공권') -> list[str]:
    if status is None:
        return []
    return incomplete_note(status.is_complete, status.complete_partner_count, status.available_partner_count, missing=missing)
