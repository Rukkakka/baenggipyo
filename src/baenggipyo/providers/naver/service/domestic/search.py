"""국내선 항공권 검색 (`search flights` 의 국내선)."""

from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.flight import (
    SearchLeg,
    SearchSummary,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.response.domestic.common import (
    NaverDomesticStatusModel,
)
from baenggipyo.providers.naver.service.common.constants import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    NaverFlightSort,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
    NaverLeg,
    NaverLocation,
)
from baenggipyo.providers.naver.service.common.search import (
    price_sort_key,
    trip_type_of,
)
from baenggipyo.providers.naver.service.common.sellers import (
    partner_names,
)
from baenggipyo.providers.naver.service.domestic.common import (
    domestic_results_url,
    itinerary,
    search_note,
    search_payload,
)
from baenggipyo.providers.naver.service.domestic.constants import (
    DIRECTION_LABELS,
    SEAT_FILTER_BY_CABIN,
    DomesticDirection,
)
from baenggipyo.providers.naver.service.domestic.models.search import (
    NaverDomesticLegResult,
    NaverDomesticOneWayResult,
    NaverDomesticRoundTripResult,
)


def _airport(location: NaverLocation) -> str:
    """국내선 API 는 공항 코드만 받는다. 공항이 하나뿐인 도시(CJU, PUS)는 그 공항으로 바꾼다."""
    if location.type == 'airport':
        return location.code
    if location.airports and len(location.airports) == 1:
        return location.airports[0]
    raise BaenggipyoError(
        code='INVALID_ARGUMENT',
        message=f"국내선은 공항 코드로 찾습니다. 공항이 여럿인 도시입니다: {location.code} ({', '.join(location.airports or [])})",
        hint='공항 코드로 다시 주세요 (예: 서울은 GMP, 부산은 PUS)',
    )


def _legs_with_airports(legs: list[NaverLeg]) -> list[NaverLeg]:
    return [
        NaverLeg(
            origin=NaverLocation(code=_airport(leg.origin), type='airport', name=leg.origin.name, domestic=True),
            destination=NaverLocation(code=_airport(leg.destination), type='airport', name=leg.destination.name, domestic=True),
            date=leg.date,
        )
        for leg in legs
    ]


def _summary(legs: list[NaverLeg], conditions: NaverFlightConditions) -> SearchSummary:
    return SearchSummary(
        trip_type=trip_type_of(legs),
        legs=[SearchLeg(origin=leg.origin.code, destination=leg.destination.code, date=leg.date) for leg in legs],
        cabin='전체' if conditions.all_cabins else conditions.cabin,
        adults=conditions.adults,
        children=conditions.children,
        infants=conditions.infants,
        direct=True,
        url=domestic_results_url(legs, conditions),
    )


def check_domestic_conditions(conditions: NaverFlightConditions) -> None:
    """국내선에 없는 좌석 등급을 요청 전에 막는다.

    Raises:
        BaenggipyoError: 프리미엄일반석·일등석일 때 (`INVALID_ARGUMENT`).
    """
    if not conditions.all_cabins and conditions.cabin not in SEAT_FILTER_BY_CABIN:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message=f'네이버 국내선에는 {conditions.cabin}이 없습니다',
            hint='--cabin 일반석 또는 비즈니스석으로 찾으세요',
        )


def search_domestic_flights(
    client: NaverClient,
    legs: list[NaverLeg],
    *,
    conditions: NaverFlightConditions | None = None,
    sort: NaverFlightSort | None = None,
    limit: int = DEFAULT_LIMIT,
) -> NaverDomesticOneWayResult | NaverDomesticRoundTripResult:
    """국내선 편도·왕복 편 목록 (판매처 이름 1회 + 검색 SSE 1회, 왕복이면 오는 편 캐시 조회 1회 더).

    좌석 등급·항공사·정렬은 서버가 건다. `sort` 가 None 이면 웹 기본 정렬(가는 편 출발시각 빠른 순, 오는 편 늦은 순)이다. 국내선은 모두 직항이다. 편도는 국제선과 같은 모양, 왕복은 방향마다 목록이다.
    """
    conditions = conditions or NaverFlightConditions()
    check_domestic_conditions(conditions)
    legs = _legs_with_airports(legs)
    partners = partner_names(client)
    directions: list[DomesticDirection] = ['departure', 'arrival'] if len(legs) == 2 else ['departure']
    notes: list[str] = []
    results: list[NaverDomesticLegResult] = []
    cut: list[str] = []
    total_cut: list[str] = []
    version: int | None = None
    same_day = len(legs) == 2 and legs[0].date == legs[1].date
    arrival_after: str | None = None
    for index, direction in enumerate(directions):
        # 공항 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (flight 는 ID 에서 만들어 입력 오류가 맞으니 감싸지 않는다)
        with built_from_response('네이버 국내선 검색'):
            payload = search_payload(
                legs, conditions, direction=direction, sort=sort, limit=limit, initial=index == 0, version=version,
                airlines=conditions.airlines, arrival_after=arrival_after if index == 1 else None,
            )
            fresh_payload = search_payload(
                legs, conditions, direction=direction, sort=sort, limit=limit, initial=True, airlines=conditions.airlines,
                arrival_after=arrival_after if index == 1 else None,
            )
        event = client.run_request_flight_domestic_search_flights(payload)
        if event.is_expired:
            # 가는 편을 받은 직후라 만료될 일이 거의 없지만, 그러면 새로 검색한다
            event = client.run_request_flight_domestic_search_flights(fresh_payload)
        status = event.status or NaverDomesticStatusModel()
        # 오는 편은 같은 검색의 version 으로 묻는다. __v 가 없으면 None(가장 새 캐시)으로 묻는다. version 0 은 인기 노선에서 먼저
        # 만료돼 다시 검색하게 된다 (김포→제주가 v32 일 때 v0 은 isExpired, 생략하면 v32, 2026-10-11 실측)
        version = status.version
        # 왕복은 방향마다 따로 끊길 수 있어 어느 목록이 덜 받았는지 붙인다 (flight 와 같다). 편도는 목록이 하나다
        label = f'{DIRECTION_LABELS[direction]}: ' if len(legs) == 2 else ''
        notes += [f'{label}{note}' for note in search_note(event.status)]
        if index == 1 and arrival_after:
            notes.append(f'오는 편: 가는 날과 오는 날이 같아, 위 가는 편 중 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다 (네이버 웹에서 그 가는 편을 고른 것과 같은 조건)')
        if same_day and index == 0:
            # 시각은 HHmm. 도착 시각을 아는 가는 편이 없으면 조건을 걸지 않는다
            arrivals = [flight.segment.arrival.time for flight in event.flights if flight.segment.arrival.time]
            if arrivals:
                earliest = min(arrivals)
                arrival_after = f'{earliest[:2]}:{earliest[2:]}'
        leg = legs[index]
        # 서버가 limit 만큼 준 편을 그대로 낸다. 운임 없는 편·남은 좌석 0·같은 ID 는 없었다 (2026-11-01 김포↔제주 11/20·22 왕복 limit 50: 50+50편)
        itineraries = [
            itinerary(flight, status, partners, legs=legs, conditions=conditions, direction=direction)
            for flight in event.flights
        ]
        total_unknown = False
        if sort == '합계':
            itineraries.sort(key=lambda item: price_sort_key(item.total_price_krw))
            if itineraries and all(item.total_price_krw is None for item in itineraries):
                # 합계로 세우지 못해 네이버 가격순이다. 아래 일반 잘림 안내로 간다
                total_unknown = True
                if conditions.infants:
                    reason = '유아 운임은 네이버가 계산에 넣지 않음'
                elif conditions.children:
                    reason = '소아 운임을 주지 않는 판매처 운임뿐'
                else:
                    reason = '가격을 모르는 편뿐'
                notes.append(f'{label}합계를 몰라({reason}) 합계 순으로 세우지 못해 네이버 가격순입니다')
            elif unknown := sum(1 for item in itineraries if item.total_price_krw is None):
                # 소아 운임을 주지 않는 판매처 운임이 대표 운임인 편 등은 합계를 몰라 맨 뒤로 간다. 알리지 않으면 비싼 편으로 읽힌다
                notes.append(f'{label}합계를 모르는 편 {unknown}편(total_price_krw 가 null)은 합계 순 맨 뒤에 두었습니다')
        results.append(NaverDomesticLegResult(
            direction=DIRECTION_LABELS[direction],
            origin=leg.origin.code,
            destination=leg.destination.code,
            date=leg.date,
            returned=len(itineraries),
            itineraries=itineraries,
        ))
        if len(event.flights) >= limit:
            # 소아·유아가 없으면 합계는 성인 수 × 성인 1인 요금이라 네이버 가격순과 같아 합계 전용 안내가 뜻이 없다
            # (2026-11-28 실측: GMP CJU --adults 2 --sort 가격 --limit 40 의 서버 순서가 total_price_krw 오름차순과 같았다)
            if sort == '합계' and (conditions.children or conditions.infants) and not total_unknown:
                total_cut.append(DIRECTION_LABELS[direction])
            else:
                cut.append(DIRECTION_LABELS[direction] if len(legs) == 2 else '조건에 맞는 편')
    if total_cut:
        # 국제선과 달리 3배가 아니라 받은 limit 편 안에서 세운다 (2026-11-28 실측). 방향마다 같은 문장이라 한 줄로 낸다
        prefix = f"{'·'.join(total_cut)}: " if len(legs) == 2 else ''
        notes.append(
            f'{prefix}합계 순은 네이버 가격순 앞의 {limit}편 안에서 세웠습니다. 그 밖에 합계가 더 싼 편이 있을 수 있습니다 (--limit 최대 {MAX_LIMIT})'
        )
    if cut:
        # 왕복은 두 방향이 다 잘리는 일이 많아 한 줄로 낸다 (방향마다 같은 문장 두 줄이었다)
        notes.append(f"{'·'.join(cut)}이 더 있을 수 있습니다. 정렬 순서 앞의 {limit}편만 받았습니다 (--limit 최대 {MAX_LIMIT})")
    if len(legs) == 2:
        notes.append(
            '국내선 왕복은 가는 편과 오는 편을 하나씩 고릅니다. 가격은 편마다 따로이고, 두 편의 id 를 함께 flight 에 넣으면 왕복 예약 가격이 나옵니다'
        )
    if conditions.infants:
        notes.append(
            '유아 운임은 네이버가 계산에 넣지 않아 total_price_krw 가 null 입니다'
            + (' (성인·소아 1인 요금은 price_per_adult_krw·price_per_child_krw)' if conditions.children else ' (price_per_adult_krw 는 성인 1인 요금)')
        )
    summary = _summary(legs, conditions)
    if len(legs) == 1:
        return NaverDomesticOneWayResult(search=summary, returned=results[0].returned, itineraries=results[0].itineraries, notes=notes)
    return NaverDomesticRoundTripResult(search=summary, legs=results, notes=notes)
