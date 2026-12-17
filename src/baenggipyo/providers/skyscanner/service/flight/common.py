"""스카이스캐너 항공권 검색·상세가 같이 쓰는 것: 항공권 ID, 검색 요청 본문, 결과 페이지 URL, 구간 변환, 가격 고르기·가격 칸, 주변 공항 다구간 거절 (`search flights`·`flight`)."""

from urllib.parse import urlencode

from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.flight import (
    CabinClass,
    Journey,
    Segment,
    SegmentAmenities,
    TripType,
    trip_type_of,
)
from baenggipyo.providers.skyscanner.api.models.request.common import (
    SkyscannerDateModel,
    SkyscannerPlaceModel,
    SkyscannerRadarOptionsModel,
    SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel,
    SkyscannerSearchLegModel,
)
from baenggipyo.providers.skyscanner.api.models.response.common import (
    SkyscannerItineraryModel,
    SkyscannerLegModel,
    SkyscannerPricingOptionModel,
    SkyscannerSegmentModel,
)
from baenggipyo.providers.skyscanner.service.common.models import (
    SkyscannerLeg,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    CABIN_CLASS_BY_LABEL,
    CABIN_LETTER_BY_LABEL,
    CHILD_AGE,
    INFANT_AGE,
    JOURNEY_SEPARATOR,
    MULTI_CITY_SORTS,
    SITE_URL,
    SKYSCANNER_JOURNEY_SEPARATOR,
    SORT_BY_PARAM,
    SkyscannerFlightSort,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
)


def leg_trip_type(legs: list[SkyscannerLeg]) -> TripType:
    return trip_type_of([(leg.origin.code, leg.destination.code) for leg in legs])


def child_ages(children: int, infants: int) -> list[int]:
    return [CHILD_AGE] * children + [INFANT_AGE] * infants


def passenger_ages(children: int, infants: int, ages: list[int] | None) -> list[int]:
    """요청에 넣을 아이 나이. `ages` 를 주면 그대로, 없으면 소아·유아 대표 나이로 채운다."""
    return list(ages) if ages is not None else child_ages(children, infants)


def results_url(
    legs: list[SkyscannerLeg],
    *,
    adults: int,
    children: int,
    infants: int,
    cabin: CabinClass,
    ages: list[int] | None,
    nearby_origin: bool,
    nearby_destination: bool,
    sort: str | None = None,
    prefer_directs: bool = False,
) -> str:
    """사이트 검색 결과 페이지 URL (홈 번들의 URL 생성 규칙).

    편도·왕복은 `/transport/flights/{출발}/{도착}/{YYMMDD}[/{YYMMDD}]/`, 다구간은 `/transport/d/{출발}/{YYYY-MM-DD}/{도착}/…/`.
    웹 결과 화면 주소는 주변 공항을 `outboundaltsenabled`(출발)·`inboundaltsenabled`(도착), 아이 나이를 `childrenv2`(`|` 로 이은 값)로 담고,
    다구간 주소에는 주변 공항·`rtn` 을 붙이지 않는다 (FlightsSearchControls·FlightsDayView 번들, 2026-12-12).

    Args:
        sort: 결과 순서(`--sort` 값). 주면 `sortby` 로 담아 웹도 같은 순서로 연다 (`SORT_BY_PARAM`). 다구간은 웹 정렬 메뉴에 있는 것만 담는다.
        prefer_directs: 직항만이면 `preferdirects=true` 로 웹이 경유 필터를 직항만 켠 채로 열게 한다. 편도·왕복만 (2316 청크 `prefer_directs`, 2026-12-12).
    """
    query: dict[str, str | int] = {
        'adultsv2': adults,
        'cabinclass': CABIN_CLASS_BY_LABEL[cabin].lower().replace('_', ''),
        'childrenv2': '|'.join(str(age) for age in passenger_ages(children, infants, ages)),
    }
    trip_type = leg_trip_type(legs)
    if trip_type == '다구간':
        path = ''.join(f'/{leg.origin.sky_id.lower()}/{leg.date}/{leg.destination.sky_id.lower()}' for leg in legs)
        if sort in MULTI_CITY_SORTS:
            query['sortby'] = SORT_BY_PARAM[sort]
        return f'{SITE_URL}/transport/d{path}/?{urlencode(query)}'
    first = legs[0]
    path = f'/{first.origin.sky_id.lower()}/{first.destination.sky_id.lower()}/{first.date.replace("-", "")[2:]}'
    if trip_type == '왕복':
        path += f'/{legs[1].date.replace("-", "")[2:]}'
    query['rtn'] = 1 if trip_type == '왕복' else 0
    if nearby_origin:
        query['outboundaltsenabled'] = 'true'
    if nearby_destination:
        query['inboundaltsenabled'] = 'true'
    if prefer_directs:
        query['preferdirects'] = 'true'
    if sort is not None:
        query['sortby'] = SORT_BY_PARAM[sort]
    return f'{SITE_URL}/transport/flights{path}/?{urlencode(query)}'


def flight_id(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, itinerary_id: str) -> str:
    """`flight` 에 넘길 항공권 ID. 같은 조건으로 다시 검색해 찾으므로 조건을 함께 담는다.

    형식: `<좌석>-<성인><소아><유아>-[a<나이를 . 로 이은 값>-][n<출발 0|1><도착 0|1>-]<구간>[_<구간>…]~<항공권 ID>`,
    구간은 `<출발 엔티티>.<출발 스카이 ID>.<도착 엔티티>.<도착 스카이 ID>.<YYYYMMDD>`. `a` 칸은 --child-age 로 나이를 준 검색에만,
    `n` 칸은 주변 공항을 켠 검색에만 있다 (예: `Y-110-a15-n11-95673659.ICN.128668889.NRT.20270112~11876-2701120815--32184-0-12234-2701121020`).
    두 칸이 없는 ID 는 나이를 주지 않고 주변 공항을 끈 검색이다.
    스카이스캐너 항공권 ID 는 장소·시각·항공사로 만든 값이라 다시 검색해도 같다. 여정 사이의 '|' 는 셸에서 안전한 '_' 로 바꾼다.
    """
    leg_ids = '_'.join(
        f'{leg.origin.entity_id}.{leg.origin.sky_id}.{leg.destination.entity_id}.{leg.destination.sky_id}.{leg.date.replace("-", "")}'
        for leg in legs
    )
    letter = CABIN_LETTER_BY_LABEL[conditions.cabin]
    shell_safe_id = itinerary_id.replace(SKYSCANNER_JOURNEY_SEPARATOR, JOURNEY_SEPARATOR)
    ages = f"a{'.'.join(str(age) for age in conditions.child_ages)}-" if conditions.child_ages else ''
    nearby = f'n{int(conditions.nearby_origin)}{int(conditions.nearby_destination)}-' if conditions.nearby_origin or conditions.nearby_destination else ''
    return f'{letter}-{conditions.adults}{conditions.children}{conditions.infants}-{ages}{nearby}{leg_ids}~{shell_safe_id}'


def search_payload(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions) -> SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel:
    return SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel(
        cabin_class=CABIN_CLASS_BY_LABEL[conditions.cabin],
        child_ages=passenger_ages(conditions.children, conditions.infants, conditions.child_ages),
        adults=conditions.adults,
        legs=[
            SkyscannerSearchLegModel(
                leg_origin=SkyscannerPlaceModel(type='entity', entity_id=leg.origin.entity_id),
                leg_destination=SkyscannerPlaceModel(type='entity', entity_id=leg.destination.entity_id),
                dates=SkyscannerDateModel(type='date', year=leg.date[:4], month=leg.date[5:7], day=leg.date[8:]),
            )
            for leg in legs
        ],
        options=SkyscannerRadarOptionsModel(
            include_origin_nearby_airports=True if conditions.nearby_origin else None,
            include_destination_nearby_airports=True if conditions.nearby_destination else None,
        ) if conditions.nearby_origin or conditions.nearby_destination else None,
    )


def local_minute(value: str | None) -> str | None:
    # 스카이스캐너는 YYYY-MM-DDTHH:MM:SS 로 준다. 출력 규칙(YYYY-MM-DDTHH:MM)에 맞춰 초를 뗀다
    return value[:16] if value else None


def _segment(segment: SkyscannerSegmentModel, details: dict[str, tuple[str | None, SegmentAmenities | None]] | None = None) -> Segment:
    marketing = segment.marketing_carrier
    operating = segment.operating_carrier
    # 모르는 코드는 빈 문자열이 아니라 None(모름)으로 둔다. 코드나 편 번호 중 하나라도 없으면 편명도 모른다
    code = (marketing.display_code or marketing.alternate_id or None) if marketing else None
    extra: dict[str, object] = {}
    if details is not None:
        # 상세: 값이 없어도 키를 넘겨 null 로 낸다 (검색은 넘기지 않아 amenities 키가 없다)
        aircraft, amenities = details.get(segment.id or '', (None, None))
        extra = {'aircraft': aircraft, 'amenities': amenities}
    return Segment(
        airline_code=code,
        airline=marketing.name if marketing else None,
        flight_number=f'{code}{segment.flight_number}' if code and segment.flight_number else None,
        operating_airline_code=(operating.display_code or operating.alternate_id or None) if operating else None,
        operating_airline=operating.name if operating else None,
        departure_airport=segment.origin.display_code or None,
        arrival_airport=segment.destination.display_code or None,
        departure_at=local_minute(segment.departure),
        arrival_at=local_minute(segment.arrival),
        duration_minutes=segment.duration_in_minutes,
        **extra,
    )


def _journey(leg: SkyscannerLegModel, details: dict[str, tuple[str | None, SegmentAmenities | None]] | None = None) -> Journey:
    segments = [_segment(segment, details) for segment in leg.segments]
    return Journey(
        departure_airport=segments[0].departure_airport,
        arrival_airport=segments[-1].arrival_airport,
        departure_at=local_minute(leg.departure),
        arrival_at=local_minute(leg.arrival),
        duration_minutes=leg.duration_in_minutes,
        stops=leg.stop_count if leg.stop_count is not None else len(segments) - 1,
        stopover_airports=[segment.arrival_airport for segment in segments[:-1]],
        segments=segments,
    )


def priced_options(result: SkyscannerItineraryModel) -> list[SkyscannerPricingOptionModel]:
    """가격을 준 판매처 운임. 가격 없음 표시(`unpricedType`)가 있는 운임은 가격이 0 으로 와서 살 수 있는 값이 아니다."""
    return [option for option in result.pricing_options if option.unpriced_type is None]


def cheapest_option(result: SkyscannerItineraryModel) -> SkyscannerPricingOptionModel | None:
    """대표 가격(`price`)의 판매처 운임. 운임 ID 로만 찾는다.

    대표 가격에 운임 ID 가 없으면 어느 운임인지 모르므로 None 이다. ID 가 없는 운임끼리 None == None 으로 짝지으면 다른 판매처를 대표 판매처로 낸다.
    """
    option_id = result.price.pricing_option_id if result.price else None
    if option_id is None:
        return None
    return next((option for option in result.pricing_options if option.pricing_option_id == option_id), None)


def search_url(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, sort: SkyscannerFlightSort | None = None) -> str:
    """검색 조건의 사이트 결과 페이지 주소. `search.url` 과 항공권 `url` 이 같은 값이다.

    `sort` 를 주면 웹도 같은 순서로 열고, 직항만(`--direct`·`--stops 0`)이면 웹이 경유 필터를 직항만 켠 채로 연다.
    """
    return results_url(
        legs,
        adults=conditions.adults,
        children=conditions.children,
        infants=conditions.infants,
        cabin=conditions.cabin,
        ages=conditions.child_ages,
        nearby_origin=conditions.nearby_origin,
        nearby_destination=conditions.nearby_destination,
        sort=sort,
        prefer_directs=conditions.direct or set(conditions.stop_counts) == {0},
    )


def shared_fields(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, sort: SkyscannerFlightSort | None = None) -> dict[str, object]:
    """검색 조건만으로 정해져 결과의 모든 항공권이 같은 값인 키. 검색마다 한 번 만든다."""
    return {
        'source': 'skyscanner',
        'url': search_url(legs, conditions, sort),
        'trip_type': leg_trip_type(legs),
        'cabin': conditions.cabin,
    }


def per_adult(total: int | None, conditions: SkyscannerFlightConditions) -> int | None:
    # 스카이스캐너 가격은 모든 승객 합계다. 성인 1명만 찾았을 때만 1인 요금과 같다 (나눗셈으로 만들지 않는다)
    return total if conditions.only_one_adult else None


def route_fields(
    result: SkyscannerItineraryModel,
    *,
    legs: list[SkyscannerLeg],
    conditions: SkyscannerFlightConditions,
    shared: dict[str, object],
    details: dict[str, tuple[str | None, SegmentAmenities | None]] | None = None,
) -> dict[str, object]:
    """가격과 상관없이 항공권 자체로 정해지는 키 (ID·여정·셀프 환승)."""
    return {
        **shared,
        'id': flight_id(legs, conditions, result.id),
        'journeys': [_journey(leg, details) for leg in result.legs],
        'baggage_included': None,
        'self_transfer': result.is_self_transfer,
    }


def price_fields(
    total: int | None,
    conditions: SkyscannerFlightConditions,
    *,
    seller_count: int,
    cheapest_seller: str | None,
) -> dict[str, object]:
    """대표 가격 키 (총액·1인 요금·판매처 수·대표 판매처)."""
    return {
        'total_price_krw': total,
        'price_per_adult_krw': per_adult(total, conditions),
        'seller_count': seller_count,
        'cheapest_seller': cheapest_seller,
    }


def has_route(result: SkyscannerItineraryModel) -> bool:
    """여정·구간이 있어 보여 줄 수 있는 항공권인지."""
    return bool(result.legs) and all(leg.segments for leg in result.legs)


def reject_nearby_multi_city(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, hint: str) -> None:
    """다구간에 주변 공항 조건이 붙었으면 막는다. 웹 다구간 주소에는 주변 공항 매개변수가 없다.

    검색(`search_flights`)과 상세(`get_flight`, 손으로 고친 ID 의 `n` 칸)가 함께 쓴다.

    Raises:
        BaenggipyoError: 다구간인데 주변 공항이 켜졌을 때 (`INVALID_ARGUMENT`).
    """
    if (conditions.nearby_origin or conditions.nearby_destination) and leg_trip_type(legs) == '다구간':
        raise BaenggipyoError(code='INVALID_ARGUMENT', message='주변 공항 포함은 편도·왕복 검색에만 씁니다', hint=hint)
