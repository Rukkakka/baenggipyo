"""항공권 검색과 판매처별 가격 (`search flights`, `flight`)."""

import logging
import re
from collections.abc import Callable

from httpx import (
    HTTPStatusError,
    TransportError,
)
from pydantic import Field

from baenggipyo.core.dates import (
    compact_datetime,
    seconds_to_minutes,
)
from baenggipyo.core.errors import (
    BaenggipyoError,
    FareUnavailableError,
    fare_missing_error,
)
from baenggipyo.core.flight import (
    Journey,
    SearchLeg,
    SearchSummary,
    Segment,
    TechnicalStop,
)
from baenggipyo.core.ratelimit import RateLimitedError
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.request.common import (
    NaverBookingItineraryModel,
    NaverBookingPersonModel,
    NaverFlightFilterModel,
)
from baenggipyo.providers.naver.api.request.flight import (
    NaverBookingOptionsRequestPayloadModel,
    NaverBookingSearchParamsModel,
    NaverFlightInternationalSearchFlightsRequestPayloadModel,
    NaverOtaFareModel,
    NaverPriceTransparencyRequestPayloadModel,
    NaverSearchItineraryModel,
)
from baenggipyo.providers.naver.api.response.common import NaverOtaModel
from baenggipyo.providers.naver.api.response.flight import (
    NaverFareMappingModel,
    NaverFareModel,
    NaverFlightInternationalSearchFlightsResponseModel,
    NaverItineraryModel,
    NaverPassengerFareModel,
    NaverPriceTransparencyModel,
    NaverSearchStatusModel,
    NaverTransparencyBaggageModel,
    NaverTransparencyPolicyModel,
)
from baenggipyo.providers.naver.service.common import (
    CABIN_BY_SEAT_CLASS,
    CACHE_LATEST_VERSION,
    CARD_FARE_PREFIX,
    DEFAULT_LIMIT,
    DEFAULT_OFFER_LIMIT,
    GENERAL_FARE_TYPE,
    MAX_LIMIT,
    MAX_OFFER_LIMIT,
    OVERSEAS_OTA_TYPES,
    PRICE_SORT_FETCH_FACTOR,
    REFUND_MARK_MISSING_NOTE,
    SEAT_CLASS_BY_CABIN,
    SORT_BY_LABEL,
    TRIP_CODE_BY_TYPE,
    NaverFareRules,
    NaverFlightConditions,
    NaverFlightSearchResult,
    NaverFlightSort,
    NaverItinerary,
    NaverLeg,
    NaverLocation,
    NaverOffer,
    cut_short,
    flight_number_of,
    hour_slots,
    incomplete_note,
    is_ad_ota,
    no_sellers_error,
    partner_names,
    price_sort_key,
    results_url,
    same_day_free_cancel,
    seller_type_of,
    trip_type_of,
    unwrap_ota_list,
)

from typing import (
    Annotated,
    Literal,
)


logger = logging.getLogger(__name__)

# 운임 조건 조회가 성공 없이 이만큼 연달아 실패하면(5xx·400·GraphQL 에러) 서버가 계속 거절하는 것이라 남은 조회를 멈춘다
MAX_FARE_RULE_FAILURES_IN_A_ROW: int = 3


# 웹은 CHARGE·PARTIAL(일부 유료) 모두 "위탁수하물 불포함" 으로 보여 준다. UNKNOWN 은 모른다
BAGGAGE_BY_FEE_TYPE: dict[str, bool] = {
    'FREE': True,
    'CHARGE': False,
    'PARTIAL': False,
}


LEG_ID_PATTERN: str = r'[A-Z]{3}[ac][A-Z]{3}[ac]\d{8}'


FLIGHT_ID_PATTERN: re.Pattern[str] = re.compile(
    r'^(?P<seat>[YPCF])-(?P<adults>\d)(?P<children>\d)(?P<infants>\d)-(?P<direct>[01])-'
    rf'(?P<legs>{LEG_ID_PATTERN}(?:_{LEG_ID_PATTERN})*)~(?P<itinerary_ids>[0-9A-Z+-]+)$'
)


LEG_ID_PARTS: re.Pattern[str] = re.compile(r'([A-Z]{3})([ac])([A-Z]{3})([ac])(\d{4})(\d{2})(\d{2})')


LOCATION_TYPE_BY_LETTER: dict[str, Literal['airport', 'city']] = {
    'a': 'airport',
    'c': 'city',
}


CARD_ONLY_MISSING_HINT: str = (
    '매진됐거나 검색 결과가 만료된 항공권입니다. search flights 에 --card 를 줘서 찾은 항공권이면 flight 에도 --card 를 주고 다시 부르세요. '
    '아니면 이 항공권은 빼고 search flights 로 다시 찾으세요'
)


NO_RESULT_NOTE: str = (
    '조건에 맞는 항공권이 없습니다 (매진인지, 운항하지 않는지, 판매처가 결과를 주지 않았는지는 알 수 없습니다). '
    '잠시 뒤 같은 조건으로 다시 찾거나, 직항·경유 횟수·항공사·시각대·소요시간·가격대·좌석 등급 조건이나 날짜를 바꿔 찾아 보세요'
)


# 웹 결과 카드 배지(fareMappings[].curation 코드 → 라벨). 그리는 순서 (상세 번들 intl 목록): 예약 많은, 많이 찾는, 최저가, 직항 최저가, 최단 비행시간
BADGE_ORDER: tuple[str, ...] = ('TOP_BOOKING', 'TOP_CLICK', 'MIN_PRICE', 'NONSTOP_MIN_PRICE', 'MIN_DURATION')
BADGE_LABELS: dict[str, str] = {
    'TOP_BOOKING': '예약 많은',
    'TOP_CLICK': '많이 찾는',
    'MIN_PRICE': '최저가',
    'NONSTOP_MIN_PRICE': '직항 최저가',
    'MIN_DURATION': '최단 비행시간',
}


class NaverItineraryDetail(NaverItinerary):
    """`flight` 결과: 항공권 한 건과 판매처별 가격."""

    offers: Annotated[
        list[NaverOffer],
        Field(description='판매처별 가격. 네이버가 주는 순서로 광고 운임(ad)이 맨 위, 그다음 모든 결제수단 운임, 그다음 결제수단 조건이 있는 운임이다. '
            '가장 싼 운임은 --limit 에 잘려도 넣는다')
    ]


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


def _adult_fare(fare: NaverFareModel | None) -> int | None:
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


def _total_fare(fare: NaverFareModel, conditions: NaverFlightConditions) -> int | None:
    """모든 승객 합계 (할인 반영). 승객 유형의 1인 운임이 하나라도 없으면 None."""
    return _sum_fares(fare, conditions, _shown_fare)


def _regular_fields(fare: NaverFareModel | None, conditions: NaverFlightConditions) -> dict[str, object]:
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
    candidates = [fare for fare in fares if fare.fare_type == GENERAL_FARE_TYPE and _adult_fare(fare) is not None]
    return min(candidates, key=lambda fare: _adult_fare(fare) or 0, default=None)


def card_discount_fare(fares: list[NaverFareModel], general: NaverFareModel | None) -> NaverFareModel | None:
    """대표 운임보다 싼 카드·간편결제 할인 운임 중 최저가. 없으면 None."""
    ceiling = _adult_fare(general)
    candidates = [
        fare for fare in fares
        if fare.fare_type.startswith(CARD_FARE_PREFIX)
        and (price := _adult_fare(fare)) is not None
        and (ceiling is None or price < ceiling)
    ]
    return min(candidates, key=lambda fare: _adult_fare(fare) or 0, default=None)


def _baggage(fare: NaverFareModel | None) -> bool | None:
    return BAGGAGE_BY_FEE_TYPE.get(fare.baggage_fee_type or '') if fare is not None else None


def _tags(curation: list[str]) -> list[str]:
    """웹 결과 카드가 그리는 배지 라벨 (웹 번들의 그리는 순서). 웹은 직항 최저가를 최저가가 없을 때만 그리고, 모르는 코드는 그리지 않는다.

    2026-12-05 실측: 검색 60건 중 첫 묶음만 curation 이 TOP_CLICK·MIN_PRICE·MIN_DURATION·NONSTOP_MIN_PRICE 였고 나머지는 빈 목록이었다.
    """
    codes = set(curation)
    return [
        BADGE_LABELS[code] for code in BADGE_ORDER
        if code in codes and not (code == 'NONSTOP_MIN_PRICE' and 'MIN_PRICE' in codes)
    ]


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


def _cheapest_seller(
    general: NaverFareModel | None,
    fares: list[NaverFareModel],
    partners: dict[str, str],
    conditions: NaverFlightConditions,
) -> str | None:
    """대표 운임 `general`(`_price_fields`)의 판매처 이름 (`search flights`). `flight` 는 판매처 조회가 준 이름을 쓴다."""
    if general is None:
        return None
    if general.partner_code in partners:
        return partners[general.partner_code]
    # 판매처 이름표(bookingPartners)에 없는 판매처가 있다 (26곳뿐). 대표 운임과 성인 운임·승객 합계·수하물이 모두 같은 운임이
    # 이름을 아는 판매처에도 있으면 그 이름만 쓴다. 가격·수하물은 대표 운임 값 그대로다
    named = next(
        (fare for fare in fares if fare.fare_type == GENERAL_FARE_TYPE and fare.partner_code in partners
         and _adult_fare(fare) == _adult_fare(general) and _total_fare(fare, conditions) == _total_fare(general, conditions)
         and _baggage(fare) == _baggage(general)),
        None,
    )
    return partners[named.partner_code] if named else None


def _price_fields(
    fares: list[NaverFareModel],
    status: NaverSearchStatusModel,
    conditions: NaverFlightConditions,
) -> tuple[NaverFareModel | None, dict[str, object]]:
    """대표 운임(`general_fare`)과, 그 운임과 카드 할인 운임으로 채우는 `NaverItinerary` 가격 필드."""
    general = general_fare(fares)
    discount = card_discount_fare(fares, general)
    discount_info = status.fare_types_code_map.get(discount.fare_type) if discount else None
    return general, {
        'total_price_krw': _total_fare(general, conditions) if general else None,
        'price_per_adult_krw': _adult_fare(general),
        **_regular_fields(general, conditions),
        'baggage_included': _baggage(general),
        'card_discount_price_per_adult_krw': _adult_fare(discount),
        'card_discount_name': discount_info.name if discount_info else None,
        'card_discount_category': (discount_info.category or None) if discount_info else None,
    }


def _itinerary_fields(
    mapping: NaverFareMappingModel,
    itineraries: dict[str, NaverItineraryModel],
    status: NaverSearchStatusModel,
    *,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
) -> dict[str, object] | None:
    """운임 묶음 하나의 여정 필드. 여정이 응답에 없으면 None.

    가격(`_price_fields`)·판매처 필드는 부르는 쪽이 붙인다. `flight` 는 판매처 조회에 낸 운임만으로 가격을 정한다.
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


def _search_payload(
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    *,
    sort: NaverFlightSort,
    limit: int,
    initial: bool,
    version: int | None = None,
    selected: list[str] | None = None,
    descending: bool = False,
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
        flight_filter=NaverFlightFilterModel(filter=flight_filter, limit=limit, sort={key: value * direction for key, value in SORT_BY_LABEL[sort].items()}),
    )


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
) -> NaverFlightSearchResult[NaverItinerary]:
    """편도·왕복·다구간 항공권을 찾는다 (판매처 이름 1회 + 검색 SSE 1회, 10~20초).

    서버가 건 조건(직항·경유 횟수·좌석·항공사·소요시간·가격대)은 다시 거르지 않는다. `descending` 이면 서버 정렬을 내림차순으로 세운다 (합계 순은 안 된다). 대표 가격은 모든 결제수단 운임(A01) 최저가다. 가격순은 서버가 세운
    순서 그대로다 (`conditions.card_benefit` 이 꺼져 있으면 웹 카드혜택 끔과 같고 웹 기본은 켬이다). 합계 순만 `limit` 의 `PRICE_SORT_FETCH_FACTOR` 배를
    받아 모든 승객 합계로 다시 세운 뒤 자른다.
    """
    if sort == '합계' and descending:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='합계 순은 내림차순으로 세울 수 없습니다',
            hint='--desc 를 빼거나 --sort 가격 --desc 를 쓰세요',
        )
    conditions = conditions or NaverFlightConditions()
    # 성인만이고 카드혜택 끔이면 서버 가격순(할인 반영 성인 1인)이 합계 순서와 같아 더 받지 않는다 (2026-11-27 실측, 개발 가이드 정렬 항목)
    total_resort = sort == '합계' and bool(conditions.children or conditions.infants or conditions.card_benefit)
    fetch_limit = limit * PRICE_SORT_FETCH_FACTOR if total_resort else limit
    # 공항·도시 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (flight 는 ID 에서 만들어 입력 오류가 맞으니 감싸지 않는다)
    with built_from_response('네이버 항공권 검색'):
        payload = _search_payload(legs, conditions, sort=sort, limit=fetch_limit, initial=True, descending=descending)
    partners = partner_names(client)
    event = client.run_request_flight_international_search_flights(payload)
    status = event.status or NaverSearchStatusModel()
    notes = _search_note(event.status)
    itineraries = {itinerary.itinerary_id: itinerary for itinerary in event.itineraries}
    results: list[NaverItinerary] = []
    for mapping in event.fare_mappings:
        fields = _itinerary_fields(mapping, itineraries, status, legs=legs, conditions=conditions)
        if fields is None:
            continue
        general, price_fields = _price_fields(mapping.fares, status, conditions)
        results.append(NaverItinerary.model_validate({
            **fields,
            **price_fields,
            'seller_count': len({fare.partner_code for fare in mapping.fares}),
            'cheapest_seller': _cheapest_seller(general, mapping.fares, partners, conditions),
            'tags': _tags(mapping.curation) or None,
        }))
    missing = len(event.fare_mappings) - len(results)
    if missing:
        notes.append(f'여정 정보가 응답에 없는 항공권 {missing}개는 뺐습니다')
    # 받은 범위 밖에 더 있을 수 있는지(reached)와 limit 에 잘려 못 보여 주는지(cut)는 다른 사실이다
    reached = len(event.fare_mappings) >= fetch_limit
    cut = len(results) > limit
    unknown_total = sort == '합계' and bool(results) and all(itinerary.total_price_krw is None for itinerary in results)
    if sort == '합계':
        # 합계를 모르는 항공권(대표 가격 없음, 승객 유형 운임 빠짐)은 뒤로. 같은 값이면 서버 순서를 지킨다. 받은 묶음(limit 의 3배, 많아야 150개)을
        # 모두 출력 모델로 바꾼 뒤 세운다 (150개 5.9ms, 2026-10-23)
        results.sort(key=lambda itinerary: price_sort_key(itinerary.total_price_krw))
    results = results[:limit]
    no_general = [itinerary for itinerary in results if itinerary.price_per_adult_krw is None]
    card_only = sum(1 for itinerary in no_general if itinerary.card_discount_price_per_adult_krw is not None)
    # 가격 상한(minFare.max)을 걸면 서버가 항공권을 고를 뿐 아니라 항공권 안에서 상한을 넘는 판매처 운임도 뺀다 (2026-12-05 인천↔나리타
    # --max-price 480000: 판매처 23곳이던 항공권이 1곳으로 왔고, --card 를 함께 주면 모든 결제수단 운임 499,200원이 빠져 카드 할인 운임
    # 475,000원만 남았다). 하한은 항공권만 고른다 (--min-price 476000: 판매처 수 그대로). 그래서 상한을 걸었을 때는 판매처 수와 '카드로만 살 수 있다' 를 다르게 알린다
    capped = conditions.max_price_krw is not None
    if capped and results:
        notes.append(
            '가격 상한(--max-price)을 걸면 네이버가 상한을 넘는 판매처 운임을 빼고 줍니다. seller_count 는 상한 안의 판매처 수입니다. '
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
        notes.append(
            f'합계 순은 네이버 가격순 앞의 {fetch_limit}개 안에서 세웠습니다. 그 밖에 합계가 더 싼 항공권이 있을 수 있습니다 (--limit 최대 {MAX_LIMIT})'
        )
    elif reached or cut:
        notes.append(f'조건에 맞는 항공권이 더 있을 수 있습니다. 정렬 순서 앞의 {limit}개만 보여 줍니다 (--limit 최대 {MAX_LIMIT})')
    open_jaw = sum(1 for itinerary in results if _returns_to_other_airport(itinerary))
    if open_jaw:
        # 서버에는 isSameDepArrAirport 를 보내지 않아 서버 기본(false)대로 갈 때 내린 공항과 다른 공항에서 돌아오는 항공권도 온다. 웹은 기본으로 뺀다
        notes.append(
            f'갈 때 내린 공항과 다른 공항에서 돌아오거나 다른 공항으로 돌아오는 항공권 {open_jaw}개가 섞여 있습니다 (네이버 웹은 기본으로 빼고 보여 줍니다). '
            'journeys 의 공항 코드를 확인하세요'
        )
    if not results:
        # 빈 목록만 오면 왜 없는지 몰라 헤맨다. 이유는 응답으로 가릴 수 없다: 2026-11-05 인천↔호놀룰루 2027-02 --airline OZ 는 비즈니스석이 세 번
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
    return NaverFlightSearchResult[NaverItinerary](search=summary, returned=len(results), itineraries=results, notes=notes)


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
        _search_payload(legs, conditions, sort='가격', limit=1, initial=False, version=version, selected=journey_ids)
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
    운임에만 예약 링크를 붙인다. 낸 판매처 운임에는 웹처럼 판매처가 알린 운임 조건(`fare_rules`)을 붙인다 (`_with_fare_rules`). `card_benefit` 이 꺼져 있으면(웹 상세 기본 화면 '성인/모든 결제수단') 모든 결제수단 운임만 나온다.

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
            _search_payload(legs, conditions, sort='가격', limit=1, initial=True, selected=journey_ids)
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
    fields = _itinerary_fields(mapping, itineraries, status, legs=legs, conditions=conditions)
    if fields is None:
        raise FareUnavailableError('naver', value, reason='NO_ITINERARY')
    offers, offer_keys, shown_fares, sellers, ad_sellers, unbookable = _offers(
        client, mapping, status, legs=legs, conditions=conditions, journeys=[itineraries[i] for i in journey_ids], notes=notes
    )
    # 대표 가격은 offers 의 실시간 운임으로 정한다. 광고 운임(실시간이 아님)이나 판매처 조회에 넘기지 못한 운임이 가장 싸면, 검색 운임
    # 전체로 정한 가격은 그 값에 살 수 있는지 모른다
    general, price_fields = _price_fields(shown_fares, status, conditions)
    if unbookable:
        notes.append(
            f'예약 링크나 승객 유형(소아·유아) 운임이 응답에 없는 판매처 운임 {unbookable}개는 판매처 조회에 넘기지 못해 뺐습니다'
            + (' (남은 운임이 없어 offers 가 비었습니다)' if not offers else '')
        )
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
    shown, rules_notes = _with_fare_rules(client, [(offer, fare_by_key.get(offer_keys[i])) for i, offer in picked])
    # 대표 운임 줄에 운임 조건이 붙었으면 맨 위 baggage_included 도 그 줄 값으로 맞춘다 (웹 상세는 운임 조건이 있으면 줄의 위탁 수하물 태그를 그 값으로 그린다)
    for (i, _), row in zip(picked, shown):
        if i == general_row and row.fare_rules is not None:
            price_fields['baggage_included'] = row.baggage_included
    if len(offers) > offer_limit:
        # 판매처 수와 운임 수를 함께 쓴다. 운임 수만 쓰면 seller_count 와 다른 수(판매처 23곳, 운임 133개)라 둘을 섞어 말하기 쉽다
        notes.append(
            f'판매처 {len(sellers)}곳의 운임 {len(offers)}개 중 {offer_limit}개만 보여 줍니다 (네이버 순서, 대표 가격 운임과 가장 싼 운임은 늘 포함, --limit 최대 {MAX_OFFER_LIMIT})'
        )
    # 리뷰 오탐 (2026-11-28): core url_omitted_notes 의 '앞의 운임' 문구와 다른 것은 의도다. 이 소스는 offers 를 네이버 순서로 내고 링크는 가장 싼 운임(조건 없는 운임 먼저)부터 붙인다 (_shown_offers)
    if url_limit and any(offer.url_omitted for offer in shown):
        # 뺀 링크는 키가 없어 출력 규약대로 읽으면 '해당 없음' 이다. 알리지 않으면 나머지 판매처엔 예약 링크가 없다고 여기기 쉽다
        notes.append(f'예약 링크(url)는 가장 싼 운임(결제수단 조건 없는 운임 먼저) {url_limit}개에만 붙였습니다. 다른 판매처는 맨 위 url(원 사이트)에서 고르거나 --offer-urls 를 늘려 다시 부르세요')
    notes += rules_notes
    # seller_count 는 offers 에 낸 판매처 수다(광고 운임 판매처 포함, search flights 와 같은 셈). 판매처마다 운임(A01·카드)이 여럿이라 offers 행 수와
    # 다르다 (ZE605 판매처 19곳 운임 116개)
    detail = NaverItineraryDetail.model_validate({
        **fields,
        **price_fields,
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
        # 리뷰 오탐 (2026-11-28): 할인가 합(_total_fare)을 보내는 것이 웹과 같다. 웹 상세 번들 `_app` 모듈 99101 의 `O`·`x` 가 승객 유형마다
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
            if fare.reservation_url and (total := _total_fare(fare, conditions)) is not None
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
            price_per_adult_krw=_adult_fare(fare),
            **_regular_fields(fare, conditions),
            fare_name=info.name if info else ota.fare_type,
            payment_condition=(info.category or None) if info else None,
            baggage_included=_baggage(fare),
            ad=True if ad else None,
            same_day_free_cancel=same_day_free_cancel(ota, eligible=fare is not None and fare.is_free_same_day_refundable is True),
            url=ota.booking_url,
        ), (ota.ota_id, ota.fare_type or '')))
    # 웹처럼 광고 운임을 맨 위에, 그다음 모든 결제수단 운임을 둔다. 묶음 안은 판매처 조회가 준 순서 그대로다 (정렬이 안정적이다). 웹도 받은 순서를 그대로
    # 보여 주고 항공사 공식 판매처를 가격과 상관없이 맨 위에 둔다 (2026-11-27 ICN↔NRT 왕복). 광고 운임은 응답에서 가격 순 자리(9번째)에 와도 웹은
    # 판매사 목록 맨 위 광고 칸에 둔다 (2026-11-28 7C1109 '제주항공 공식 146,500원 제공')
    keyed.sort(key=lambda pair: (not pair[0].ad, pair[0].payment_condition is not None))
    return [offer for offer, _ in keyed], [key for _, key in keyed], shown_fares, sellers, len(ad_sellers), unbookable


def _kg(baggage: NaverTransparencyBaggageModel | None, pieces: int | None) -> int | float | None:
    """수하물 무게 (kg). 개수를 모르면(None) null, 무게가 0 이하이거나 없으면 null, 정수 값이면 int, 소수면 그대로."""
    if pieces is None or baggage is None or baggage.weight is None or baggage.weight <= 0:
        return None
    weight = baggage.weight
    return int(weight) if float(weight).is_integer() else weight


def _pieces(baggage: NaverTransparencyBaggageModel | None) -> int | None:
    """무료 수하물 개수. 판매처가 확인하지 않았으면(`identified` 가 참이 아니거나 칸이 null) None, 확인했는데 없다고 했거나 개수가 없으면 0 (웹 "불포함")."""
    if baggage is None or baggage.identified is not True:
        return None
    if baggage.available is True and baggage.quantity is not None and baggage.quantity > 0:
        return baggage.quantity
    return 0


# 리뷰 오탐 (2026-12-01): 웹 상세 번들 detail.js 의 환불·일정변경 태그가 identified 가 참이면 available 이 거짓·null 일 때 "환불불가"·"일정변경불가" 로 그린다. 그래서 (False, None) 이 웹과 같다
def _permission(policy: NaverTransparencyPolicyModel | None) -> tuple[bool | None, bool | None]:
    """취소·변경의 (되는지, 수수료가 드는지). 확인하지 않았으면 (None, None), 안 되면 (False, None)."""
    if policy is None or policy.identified is not True:
        return None, None
    if policy.available is True:
        return True, policy.is_fee_needed
    return False, None


def fare_rules_of(transparency: NaverPriceTransparencyModel) -> NaverFareRules | None:
    """판매처 운임 조건 응답을 출력으로. 상세규정(`detail`)이 비었거나 없으면 None (웹이 태그를 그리지 않는다).

    웹은 `detail` 이 비면 `tag` 에 값이 와 있어도 보여 주지 않는다 (2026-12-01 BX265 ICN→NRT: 하나투어·롯데관광·트래블버킷·투어비스는 `detail: []` 인데
    `tag.cancel` 이 "환불 가능·수수료 없음" 으로 왔다). 그 값을 내면 웹에 없는 "환불가능" 을 말하게 된다.
    """
    if not transparency.detail:
        return None
    tag = transparency.tag
    checked = tag.checked if tag else None
    cabin = tag.cabin if tag else None
    checked_pieces = _pieces(checked)
    cabin_pieces = _pieces(cabin)
    refundable, refund_fee = _permission(tag.cancel if tag else None)
    changeable, change_fee = _permission(tag.change if tag else None)
    return NaverFareRules(
        checked_baggage_pieces=checked_pieces,
        checked_baggage_kg=_kg(checked, checked_pieces),
        cabin_baggage_pieces=cabin_pieces,
        cabin_baggage_kg=_kg(cabin, cabin_pieces),
        refundable=refundable,
        refund_fee_needed=refund_fee,
        changeable=changeable,
        change_fee_needed=change_fee,
        # 웹은 이 두 칸이 참일 때만 '마일리지 적립가능'·'사전좌석지정 무료' 태그를 그리고 거짓이면 아무것도 그리지 않는다 (detail.js).
        # 거짓은 판매처가 알리지 않은 것이다: 2026-12-01 BX265 판매처 7곳 중 6곳이 false 였는데 4곳은 detail 이 비었고 2곳은
        # detail.policy.mileage·additionalServices 가 null 이었다 (마일리지가 안 된다고 알린 판매처는 없었다). 그래서 참일 때만 낸다
        mileage_earnable=True if tag and tag.is_mileage_available is True else None,
        free_seat_selection=True if tag and tag.is_seat_selection_available is True else None,
    )


def _fetch_fare_rules(client: NaverClient, fare: NaverFareModel) -> NaverFareRules | None:
    """판매처 하나의 운임 조건 (`getPriceTransparency`). 상세규정이 없으면 None.

    Raises:
        ValueError: GraphQL 에러가 있거나 결과(`priceTransparency`)가 null 일 때. 응답 검증 실패(`ValidationError`)도 `ValueError` 다.
    """
    # 부르는 쪽(`_with_fare_rules`)이 운임 조건 주소가 있는 운임만 넘긴다
    response = client.run_request_price_transparency(NaverPriceTransparencyRequestPayloadModel(
        ota_id=fare.partner_code,
        price_transparency_url=fare.price_transparency_url or '',
        price_transparency_url_sig=fare.price_transparency_url_sig,
    ))
    transparency = response.data.price_transparency if response.data else None
    if response.errors or transparency is None:
        raise ValueError('네이버 운임 조건 조회가 에러를 주었거나 결과가 비었습니다')
    return fare_rules_of(transparency)


def _with_fare_rules(client: NaverClient, pairs: list[tuple[NaverOffer, NaverFareModel | None]]) -> tuple[list[NaverOffer], list[str]]:
    """출력에 나갈 판매처 운임마다 운임 조건(`fare_rules`)을 붙인다 (판매처마다 요청 1번, 같은 판매처·주소는 한 번만).

    웹 상세는 판매사 목록의 판매처마다 `getPriceTransparency` 를 물어 수하물·환불 태그를 보여 준다. 광고 운임과 운임 조건 주소(`priceTransparencyUrl`)가
    비어 있는 운임(웹도 묻지 않는다)은 묻지 않는다. 판매처 목록은 이미 받았으므로 조회가 실패해도 명령은 실패시키지 않고 그 운임을 `fare_rules` 없이 내고 알린다.
    응답 상태 오류·형식 오류·GraphQL 에러는 그 판매처만 건너뛰고 계속하되, 성공 없이 연달아 3번 나면 서버가 계속 거절하는 것이라 남은 조회를 멈춘다.
    요청 제한·전송 오류(연결·시간 초과)·브라우저 오류(`BaenggipyoError`, 재시도가 첫 화면을 다시 열다 나는 에러)는 같은 길로 더 보내도 같으므로 바로 멈춘다.
    멈추면 받은 것까지 내고 알린다. `fare_rules` 가 붙은 운임은 웹처럼 `baggage_included` 를 위탁 수하물 개수로 정한다.

    Returns:
        tuple[list[NaverOffer], list[str]]: 운임 조건을 붙인 판매처 운임(받은 순서 그대로)과 조회하지 못한 판매처를 알리는 안내.
    """
    targets: dict[tuple[str, str], NaverFareModel] = {}
    for offer, fare in pairs:
        if not offer.ad and fare is not None and fare.price_transparency_url:
            targets.setdefault((fare.partner_code, fare.price_transparency_url), fare)
    rules: dict[tuple[str, str], NaverFareRules | None] = {}
    skipped: set[tuple[str, str]] = set()
    stop_cause: str | None = None
    stop_tail = ''
    # 멈췄을 때 아직 묻지 않은 (판매처, 주소). 멈추게 한 요청이 답을 못 받았으면 그것도 든다
    not_asked: list[tuple[str, str]] = []
    failures_in_a_row = 0
    keys = list(targets)
    for index, key in enumerate(keys):
        try:
            rules[key] = _fetch_fare_rules(client, targets[key])
            failures_in_a_row = 0
        except RateLimitedError as exc:
            logger.warning('요청 제한에 닿아 운임 조건 조회를 멈춥니다: %s', exc.message)
            stop_cause = '요청 제한에 닿아'
            retry_after = exc.details.get('retry_after_seconds') if exc.details else None
            if isinstance(retry_after, int):
                stop_tail = f' ({retry_after}초 뒤 다시 부르면 받을 수 있습니다)'
            not_asked = keys[index:]
        except BaenggipyoError as exc:
            logger.warning('브라우저 오류로 운임 조건 조회를 멈춥니다: %s', exc.message)
            stop_cause = '브라우저 오류로'
            not_asked = keys[index:]
        except TransportError as exc:
            logger.warning('전송 오류로 운임 조건 조회를 멈춥니다: %s', exc)
            stop_cause = '연결 오류·시간 초과로'
            not_asked = keys[index:]
        except (HTTPStatusError, ValueError) as exc:
            logger.warning('판매처 %s 의 운임 조건을 받지 못해 건너뜁니다: %s', key[0], type(exc).__name__)
            skipped.add(key)
            failures_in_a_row += 1
            if failures_in_a_row >= MAX_FARE_RULE_FAILURES_IN_A_ROW:
                stop_cause = '조회가 연달아 실패해'
                not_asked = keys[index + 1:]
        if stop_cause:
            break
    notes: list[str] = []
    # 안내의 수는 출력하는 운임 줄로 센다. 한 판매처에 조회 주소가 둘이고 하나만 실패하면 다른 주소의 줄은 fare_rules 가 붙어 있다
    rows = [(fare.partner_code, fare.price_transparency_url) for offer, fare in pairs if not offer.ad and fare is not None and fare.price_transparency_url]
    skipped_rows = sum(key in skipped for key in rows)
    unasked_rows = sum(key in not_asked for key in rows)
    if skipped_rows:
        notes.append(f'판매처 운임 {skipped_rows}개의 조건(수하물·환불)을 받지 못해 fare_rules 없이 냈습니다')
    if stop_cause and unasked_rows:
        notes.append(f'{stop_cause} 판매처 운임 {unasked_rows}개의 조건(수하물·환불)은 받지 못했습니다{stop_tail}')
    shown: list[NaverOffer] = []
    for offer, fare in pairs:
        found = None if offer.ad or fare is None else rules.get((fare.partner_code, fare.price_transparency_url or ''))
        if found is None:
            shown.append(offer)
            continue
        pieces = found.checked_baggage_pieces
        shown.append(offer.model_copy(update={'fare_rules': found, 'baggage_included': None if pieces is None else pieces > 0}))
    return shown, notes
