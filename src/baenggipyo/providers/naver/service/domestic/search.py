"""국내선 항공권 검색 (`search flights` 의 국내선)."""

import logging

from httpx import (
    HTTPStatusError,
    TransportError,
)

from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.flight import (
    SearchLeg,
    SearchSummary,
)
from baenggipyo.core.notes import (
    in_parens,
    limit_max_hint,
    note,
    prefixed,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.response.domestic.common import (
    NaverDomesticFlightModel,
    NaverDomesticStatusModel,
    NaverFlightDomesticSearchFlightsResponseModel,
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
    check_next_sort,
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
from baenggipyo.providers.naver.service.domestic.common import (
    domestic_results_url,
    itinerary,
    search_note,
    search_payload,
)
from baenggipyo.providers.naver.service.domestic.constants import (
    DIRECTION_LABELS,
    EARLIEST_ARRIVAL_PROBE_LIMIT,
    SEAT_FILTER_BY_CABIN,
    DomesticDirection,
)
from baenggipyo.providers.naver.service.domestic.models.search import (
    NaverDomesticLegResult,
    NaverDomesticOneWayResult,
    NaverDomesticRoundTripResult,
)

from typing import (
    Literal,
)


logger = logging.getLogger(__name__)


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

# 같은 날 왕복 오는 편 기준 시각을 어디까지 확인했는지. all: 가는 편 전체 / cut: 출발이 이른 받은 가는 편까지(조회 안 함) /
# cut_probed: 출발시각순 조회한 가는 편과 받은 가는 편까지 / received: 받은 가는 편만(확인 조회가 실패·만료돼도 같다) /
# probe_failed: received 와 같지만 확인 조회가 예외로 실패해서(덤 조회 실패라 [실패] 로 알린다) /
# page: 이어 받기 값에 담긴 처음 검색의 것(처음 범위가 all) / page_unconfirmed: 같은 것인데 처음 범위가 all 이 아니라 이어 받은 가는 편 중 기준보다 일찍 도착하는 편이 있을 수 있다
SameDayScope = Literal['all', 'cut', 'cut_probed', 'received', 'probe_failed', 'page', 'page_unconfirmed']


def _same_day_arrival_after(
    client: NaverClient,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    flights: list[NaverDomesticFlightModel],
    status: NaverDomesticStatusModel,
    *,
    sort: NaverFlightSort | None,
    limit: int,
) -> tuple[str | None, SameDayScope | None, int]:
    """같은 날 왕복의 오는 편 기준 시각(`HH:MM`)과 그것이 가는 편 어디까지 본 값인지, 확인 조회로 받은 가는 편 수(조회하지 않았으면 0). 시각은 HHmm 글자끼리 견준다.

    웹은 가장 일찍 도착하는 가는 편을 고른 것과 같은 조건을 오는 편에 건다. 받은 `--limit` 편 밖에 더 일찍 도착하는 편이 있을 수 있어,
    받은 편이 전부이거나 출발시각순으로 받아 뒤 편이 더 일찍 도착할 수 없음을 알면 받은 편으로 정하고, 모르면 같은 검색의 캐시에서
    가는 편을 출발시각순으로 `EARLIEST_ARRIVAL_PROBE_LIMIT` 편 받아 본다 (요청 1회). 확인 조회가 실패해도 받은 가는 편으로 정한다.
    도착 시각을 아는 가는 편이 없으면 `(None, None, 0)` 이다.
    """
    times = [(flight.segment.departure.time, flight.segment.arrival.time) for flight in flights if flight.segment.arrival.time]
    arrivals = [arrival for _, arrival in times if arrival]
    if not arrivals:
        return None, None, 0
    earliest = min(arrivals)
    departures = [departure for departure, _ in times if departure]
    scope: SameDayScope
    probe_count = 0
    if status.is_complete is True and len(flights) < limit:
        scope = 'all'
    elif status.is_complete is not True or status.version is None:
        scope = 'received'
    elif sort in (None, '출발시각') and departures and max(departures) >= earliest:
        scope = 'all'
    elif sort in (None, '출발시각') and limit >= EARLIEST_ARRIVAL_PROBE_LIMIT:
        scope = 'cut'
    else:
        with built_from_response('네이버 국내선 검색'):
            payload = search_payload(
                legs, conditions, direction='departure', sort='출발시각', limit=EARLIEST_ARRIVAL_PROBE_LIMIT, initial=False,
                version=status.version, airlines=conditions.airlines,
            )
        # 확인 조회는 덤이라 실패해도 이미 받은 가는 편을 버리지 않고 그것으로 기준을 정한다 (안내가 확인하지 못했다고 알린다)
        probe: NaverFlightDomesticSearchFlightsResponseModel | None = None
        probe_failed = False
        try:
            probe = client.run_request_flight_domestic_search_flights(payload)
        except (BaenggipyoError, TransportError, HTTPStatusError, ValueError) as exc:
            probe_failed = True
            logger.warning(
                '같은 날 왕복의 가는 편 확인 조회가 실패해 받은 가는 편으로 기준을 정합니다: %s',
                exc.message if isinstance(exc, BaenggipyoError) else type(exc).__name__,
            )
        probe_times = [(flight.segment.departure.time, flight.segment.arrival.time) for flight in probe.flights if flight.segment.arrival.time] if probe else []
        # 다른 version 이 오거나 status·__v 가 없으면 같은 검색의 가는 편인지 알 수 없어 쓰지 않는다 (이어 받기가 version 이 다르면 막고
        # 없으면 NEXT_VERSION_MISSING 으로 막는 것과 같은 까닭. 여기는 덤 조회라 에러 대신 받은 가는 편으로 정한다) (리뷰 수정 2026-12-25)
        unmatched_version = probe is not None and (probe.status is None or probe.status.version != status.version)
        if probe_failed:
            scope = 'probe_failed'
        elif probe is None or probe.is_expired or unmatched_version or not probe_times:
            scope = 'received'
        else:
            probe_count = len(probe.flights)
            earliest = min(earliest, *(arrival for _, arrival in probe_times if arrival))
            probe_departures = [departure for departure, _ in probe_times if departure]
            complete = probe.status is not None and probe.status.is_complete is True
            all_seen = len(probe.flights) < EARLIEST_ARRIVAL_PROBE_LIMIT or (bool(probe_departures) and max(probe_departures) >= earliest)
            scope = 'all' if complete and all_seen else 'cut_probed'
    return f'{earliest[:2]}:{earliest[2:]}', scope, probe_count


def _same_day_note(scope: SameDayScope, arrival_after: str, cut_count: int, earlier_count: int = 0) -> str:
    """오는 편 기준 시각 안내. 감시(`scripts/monitor/api_check.py`)가 '가장 이른 도착(HH:MM)' 꼴로 읽는다.

    `[일부]` 가 아니라 `[참고]` 인 까닭: `[일부]` 는 `has_more: true` 와 짝인데, 오는 편 목록 자체는 기준 시각 뒤 편을 서버가 다 줘 `has_more` 가
    false 일 수 있다. 빠질 수 있는 것은 같은 조건의 다음 편이 아니라 더 이른 가는 편과의 짝이다.

    확인 조회가 예외로 실패한 `probe_failed` 는 덤으로 하는 조회가 실패한 것이라 `[실패]` 로 낸다 (만료·다른 version·version 없음·도착 시각 없음은 실패가 아니라 `[참고]`).

    `cut_count` 는 `cut`·`cut_probed` 에서 기준을 정한 가는 편 수, `earlier_count` 는 `page_unconfirmed`(처음 검색이 가는 편 전체를 확인하지 못함)에서
    이번 묶음의 가는 편 중 기준보다 일찍 도착하는 편 수다.
    """
    if scope == 'all':
        return note('참고', f'오는 편: 가는 날과 오는 날이 같아, 가는 편 전체 중 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다. 위 가는 편 중에는 이 오는 편과 시간이 맞지 않는 편이 있을 수 있어, 고른 가는 편의 도착 뒤에 떠나는 오는 편을 고르세요 (네이버 웹에서 가장 일찍 도착하는 가는 편을 고른 것과 같은 조건)')
    if scope in ('cut', 'cut_probed'):
        head = f'출발이 이른 가는 편 {cut_count}편과 위 가는 편 중' if scope == 'cut_probed' else f'출발이 이른 위 가는 편 {cut_count}편 중'
        return note('참고', f'오는 편: 가는 날과 오는 날이 같아, {head} 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다. 그보다 일찍 도착하는 가는 편이 있으면 그 편과 맞는 오는 편이 빠졌을 수 있습니다. 고른 가는 편의 도착 뒤에 떠나는 오는 편을 고르세요')
    if scope == 'received':
        return note('참고', f'오는 편: 가는 날과 오는 날이 같아, 위 가는 편 중 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다. 가는 편 전체의 가장 이른 도착을 확인하지 못해 그보다 일찍 도착하는 가는 편과 맞는 오는 편이 빠졌을 수 있습니다')
    if scope == 'probe_failed':
        return note('실패', f'오는 편: 가는 날과 오는 날이 같아, 위 가는 편 중 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다. 가는 편 전체의 가장 이른 도착을 확인하는 조회가 실패해 그보다 일찍 도착하는 가는 편과 맞는 오는 편이 빠졌을 수 있습니다')
    if scope == 'page_unconfirmed':
        earlier = f' (이 묶음의 가는 편 중 {earlier_count}편이 그보다 일찍 도착합니다)' if earlier_count else ''
        return note('참고', f'오는 편: 가는 날과 오는 날이 같아, 처음 검색에서 정한 가는 편 중 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다. 처음 검색에서 가는 편 전체의 가장 이른 도착을 확인하지 못해, 그보다 일찍 도착하는 가는 편이 있으면 그 편과 맞는 오는 편이 빠졌을 수 있습니다. 고른 가는 편의 도착 뒤에 떠나는 오는 편을 고르세요{earlier}')
    return note('참고', f'오는 편: 가는 날과 오는 날이 같아, 처음 검색에서 정한 가는 편 중 가장 이른 도착({arrival_after}) 뒤에 떠나는 편만 받았습니다. 고른 가는 편의 도착 뒤에 떠나는 오는 편을 고르세요')


def _earlier_count(outbound_arrivals: list[str], arrival_after: str) -> int:
    """이번 묶음의 가는 편(도착 시각 HHmm) 중 기준 시각(`HH:MM`)보다 일찍 도착하는 편 수."""
    return sum(1 for time in outbound_arrivals if time < arrival_after.replace(':', ''))


def search_domestic_flights(
    client: NaverClient,
    legs: list[NaverLeg],
    *,
    conditions: NaverFlightConditions | None = None,
    sort: NaverFlightSort | None = None,
    limit: int = DEFAULT_LIMIT,
    next_page: str | None = None,
) -> NaverDomesticOneWayResult | NaverDomesticRoundTripResult:
    """국내선 편도·왕복 편 목록 (판매처 이름 1회 + 검색 SSE 1회, 왕복이면 오는 편 캐시 조회 1회 더, 같은 날 왕복이면 가는 편 캐시 조회 1회 더: 받은 가는 편으로 가장 이른 도착이 정해지면 하지 않는다).

    좌석 등급·항공사·정렬은 서버가 건다. `sort` 가 None 이면 웹 기본 정렬(가는 편 출발시각 빠른 순, 오는 편 늦은 순)이다. 국내선은 모두 직항이다. 편도는 국제선과 같은 모양, 왕복은 방향마다 목록이다.

    `next_page` 는 앞 검색 결과의 `next` 값(왕복은 `legs[].next`)이다. 주면 같은 검색의 서버 캐시 목록을 그 다음 자리부터 꽉 찼던 방향만 받는다 (합계 순과는 함께 못 쓴다).
    """
    # 요청 전에 막는다 (CLI 도 같은 검사를 하지만 서비스를 바로 부르는 쪽도 막는다)
    check_next_sort(sort, next_page)
    conditions = conditions or NaverFlightConditions()
    check_domestic_conditions(conditions)
    legs = _legs_with_airports(legs)
    page = read_next(next_page, 'd', legs, conditions, sort, False) if next_page is not None else None
    skip = page.skip if page else 0
    partners = partner_names(client)
    directions: list[DomesticDirection] = ['departure', 'arrival'] if len(legs) == 2 else ['departure']
    notes: list[str] = []
    results: list[NaverDomesticLegResult] = []
    cut: list[str] = []
    total_cut: list[str] = []
    # 이어 받기면 두 방향 모두 이어 받기 값의 version 으로 묻는다. 처음 검색이면 가는 편 응답의 version 으로 오는 편을 묻는다
    version: int | None = page.version if page else None
    base_version: int | None = version
    same_day = len(legs) == 2 and legs[0].date == legs[1].date
    # 같은 날 왕복의 오는 편 조건은 이어 받기 값에서 가져온다. 처음 검색과 같은 조건이어야 같은 캐시 목록이다
    arrival_after: str | None = page.arrival_after if page and same_day else None
    scope: SameDayScope | None = ('page_unconfirmed' if page and page.arrival_unconfirmed else 'page') if arrival_after else None
    cut_count = 0
    # 이어 받기에서 이번 묶음 가는 편의 도착 시각(HHmm). 처음 검색이 가는 편 전체를 확인하지 못했을 때 기준보다 이른 편을 센다
    outbound_arrivals: list[str] = []
    full: list[bool] = []
    incompletes: list[bool] = []
    completes: list[bool] = []
    return_refreshed = False
    for index, direction in enumerate(directions):
        if page and page.only and (direction == 'departure') != (page.only == 'g'):
            # 앞 검색에서 이미 다 받은 방향은 묻지 않는다. 지금 이어 받기에서 다 받은 방향을 물었을 때와 같은 빈 목록을 낸다
            # (initial·version 은 이어 받기면 방향 순서와 상관없이 같다: initial 은 거짓, version 은 이어 받기 값의 것) (리뷰 수정 2026-12-19)
            skipped = legs[index]
            notes.append(note('참고', f'{DIRECTION_LABELS[direction]}: 앞 검색에서 이미 다 받아 이번에는 묻지 않았습니다 (빈 items 는 편이 없다는 뜻이 아닙니다)'))
            if index == 1 and arrival_after and scope:
                # 오는 편을 묻지 않아도 오는 편 목록의 기준 시각 안내는 붙인다 (가는 편만 이어 받은 묶음의 이른 도착 수도 센다)
                notes.append(_same_day_note(scope, arrival_after, cut_count, _earlier_count(outbound_arrivals, arrival_after)))
            results.append(NaverDomesticLegResult(
                direction=DIRECTION_LABELS[direction],
                origin=skipped.origin.code,
                destination=skipped.destination.code,
                date=skipped.date,
                total=None,
                limit=limit,
                has_more=False,
                items=[],
            ))
            full.append(False)
            incompletes.append(False)
            completes.append(True)
            continue
        # 공항 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (flight 는 ID 에서 만들어 입력 오류가 맞으니 감싸지 않는다)
        with built_from_response('네이버 국내선 검색'):
            payload = search_payload(
                legs, conditions, direction=direction, sort=sort, limit=limit, initial=index == 0 and page is None, version=version,
                skip=skip, airlines=conditions.airlines, arrival_after=arrival_after if index == 1 else None,
            )
            fresh_payload = search_payload(
                legs, conditions, direction=direction, sort=sort, limit=limit, initial=True, airlines=conditions.airlines,
                arrival_after=arrival_after if index == 1 else None,
            )
        event = client.run_request_flight_domestic_search_flights(payload)
        if page and not event.is_expired and (event.status is None or event.status.version is None):
            # 번호(__v)가 없으면 앞 묶음에 이어진 목록인지 몰라 결과를 내지 않는다. 만료는 isExpired: true 와 빈 status 로 와서 이 검사보다 아래 만료 검사가 맡는다
            # (2026-12-19 실측). 만료가 아니라 응답 형식이 바뀐 것이라 PARSE_ERROR 다
            raise next_version_missing_error()
        if page and (
            event.is_expired or (event.status and event.status.version is not None and event.status.version != page.version)
        ):
            # 국제선과 달리 만료되면 isExpired: true 와 빈 status 가 와서(2026-12-19 실측) status 가 비었다는 것만으로는 만료를 따로 가릴 필요가 없다.
            # 다시 검색하지 않는다 (순서가 처음 묶음과 맞지 않는다). version 이 다르게 오는 것은 만나지 못했지만 같은 까닭으로 막는다
            raise next_expired_error()
        if event.is_expired:
            # 가는 편을 받은 직후라 만료될 일이 거의 없지만, 그러면 새로 검색한다
            event = client.run_request_flight_domestic_search_flights(fresh_payload)
            if index == 1:
                return_refreshed = True
        status = event.status or NaverDomesticStatusModel()
        # 오는 편은 같은 검색의 version 으로 묻는다. __v 가 없으면 None(가장 새 캐시)으로 묻는다. version 0 은 인기 노선에서 먼저
        # 만료돼 다시 검색하게 된다 (김포→제주가 v32 일 때 v0 은 isExpired, 생략하면 v32, 2026-10-11 실측)
        # 리뷰 오탐 (2026-12-20): 이어 받기가 인기 노선에서 15분 전에 만료된다는 지적. 캐시는 version 마다 만든 때부터 약 15분
        # (status.expireAt - createdAt = 15분, 2026-12-20 실측)이라, 처음 검색의 version 으로 묻는 이어 받기는 다른 사람의 검색으로
        # version 이 올라가도 그 검색 뒤 약 15분 남는다. v0 이 먼저 사라지는 것은 가장 먼저 만든 캐시라서다
        if page is None:
            version = status.version
            if index == 0:
                base_version = version
        # 왕복은 방향마다 따로 끊길 수 있어 어느 목록이 덜 받았는지 붙인다 (flight 와 같다). 편도는 목록이 하나다
        label = f'{DIRECTION_LABELS[direction]}: ' if len(legs) == 2 else ''
        incomplete = search_note(event.status)
        notes += [prefixed(label, text) for text in incomplete]
        if index == 1 and arrival_after and scope:
            # 이어 받기(scope 'page')의 arrival_after 는 이어 받기 값에 담긴 처음 검색의 것이라 이 묶음 가는 편의 도착이 아니다.
            # 처음 검색은 가는 편 전체의 가장 이른 도착을 찾아 어디까지 확인했는지 안내에 적는다
            notes.append(_same_day_note(scope, arrival_after, cut_count, _earlier_count(outbound_arrivals, arrival_after)))
        if same_day and index == 0 and page is None:
            # 시각은 HHmm. 도착 시각을 아는 가는 편이 없으면 조건을 걸지 않는다
            arrival_after, scope, probe_count = _same_day_arrival_after(client, legs, conditions, event.flights, status, sort=sort, limit=limit)
            # 확인 조회가 50편보다 적게 왔으면 받은 수만큼만 댄다
            cut_count = probe_count if scope == 'cut_probed' else len(event.flights)
        elif same_day and index == 0 and scope == 'page_unconfirmed':
            outbound_arrivals = [flight.segment.arrival.time for flight in event.flights if flight.segment.arrival.time]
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
        # 서버가 limit 만큼 줬으면 더 있을 수 있어 총 수를 모른다. 검색이 끝나기 전에 끊어도 모른다.
        # 완료 표시가 없으면(null) 끊겼는지 몰라 다 받았다고 단정하지 않는다 (total·has_more 를 null 로, 리뷰 수정 2026-12-19)
        leg_more = len(event.flights) >= limit or bool(incomplete)
        end_unknown = status.is_complete is None
        full.append(len(event.flights) >= limit)
        incompletes.append(bool(incomplete))
        completes.append(status.is_complete is True)
        results.append(NaverDomesticLegResult(
            direction=DIRECTION_LABELS[direction],
            origin=leg.origin.code,
            destination=leg.destination.code,
            date=leg.date,
            total=None if page or leg_more or end_unknown else len(itineraries),
            limit=limit,
            has_more=True if leg_more else None if end_unknown else False,
            items=itineraries,
        ))
        if full[-1]:
            # 소아·유아가 없으면 합계는 성인 수 × 성인 1인 요금이라 네이버 가격순과 같아 합계 전용 안내가 뜻이 없다
            # (2026-11-28 실측: GMP CJU --adults 2 --sort 가격 --limit 40 의 서버 순서가 total_price_krw 오름차순과 같았다)
            if sort == '합계' and (conditions.children or conditions.infants) and not total_unknown:
                total_cut.append(DIRECTION_LABELS[direction])
            else:
                cut.append(DIRECTION_LABELS[direction] if len(legs) == 2 else '조건에 맞는 편')
    # 어느 방향이든 limit 만큼 받았고 모든 방향의 검색이 끝났으면 같은 version 의 다음 자리부터 이어 받을 수 있다. 합계 순은 받은 묶음 안에서
    # 다시 세워 이어 받으면 빠지거나 겹쳐 막는다. 값은 하나이고 꽉 찬 방향에만 붙인다 (다 받은 방향은 이어 받을 게 없다).
    # 왕복에서 한 방향만 꽉 찼으면 값 끝에 그 방향(`-g`·`-o`)을 적어, 이어 받을 때 다 받은 방향을 다시 묻지 않는다
    # 처음 검색에서 오는 편을 새로 검색했으면 오는 편 캐시의 version 이 가는 편(base_version)과 달라 오는 편은 이어 받을 수 없다.
    # 가는 편만 꽉 찼으면 가는 편 값(`-g`)을 내고, 오는 편이 꽉 찼으면 값을 내지 않는다. 두 방향 모두 꽉 찬 때 가는 편 값만 내면
    # 안내가 오는 편도 이어 받을 수 있는 것처럼 읽히기 때문이다 (리뷰 수정 2026-12-19)
    only: Literal['g', 'o'] | None = ('g' if full[0] else 'o') if len(legs) == 2 and sum(full) == 1 else None
    next_value = (
        next_token(
            'd', base_version, skip + limit, legs, conditions, sort, False, arrival_after=arrival_after, only=only,
            # 이어 받기에서 scope 는 늘 page 라 처음 검색의 표시를 그대로 잇는다. 처음 검색은 범위가 all 이 아니면 확인하지 못한 것이다
            arrival_unconfirmed=page.arrival_unconfirmed if page else scope not in (None, 'all'),
        )
        if any(full) and not any(incompletes) and all(completes) and sort != '합계' and base_version is not None
        and not (return_refreshed and full[1]) else None
    )
    if next_value is not None:
        results = [result.model_copy(update={'next': next_value}) if is_full else result for result, is_full in zip(results, full)]
    if total_cut:
        # 국제선과 달리 3배가 아니라 받은 limit 편 안에서 세운다 (2026-11-28 실측). 방향마다 같은 문장이라 한 줄로 낸다
        prefix = f"{'·'.join(total_cut)}: " if len(legs) == 2 else ''
        notes.append(note(
            '일부',
            f'{prefix}합계 순은 네이버 가격순 앞의 {limit}편 안에서 세웠습니다. 그 밖에 합계가 더 싼 편이 있을 수 있습니다{total_sort_widen_hint(limit, "편")}',
        ))
    if cut and next_value is not None:
        notes.append(note(
            '일부',
            f"{'·'.join(cut)}이 더 있을 수 있습니다. 정렬 순서 {skip + 1}~{skip + limit}번째 편을 받았습니다. "
            + next_batch_hint(next_value, limit),
        ))
    elif cut and page is not None:
        # 실측으로는 일어나지 않았다 (이어 받은 응답에도 완료 표시와 version 이 온다). 값을 못 만든 원인은 일시적인 것(검색이 덜 끝남·완료 표시 없음)으로 보고
        # 같은 --next 값으로 다시 부르게 한다 (이어 받기에서는 version 이 늘 있어 그 밖의 원인은 없다). 처음부터 다시 찾으라고 하면 이어 받은 묶음이
        # 201번째를 넘을 때 --limit 상한 때문에 그 자리에 닿지 못한다 (리뷰 수정 2026-12-19)
        notes.append(note(
            '일부',
            f"{'·'.join(cut)}이 더 있을 수 있지만 이어 받을 값을 만들지 못했습니다. 앞 검색에 이어 정렬 순서 {skip + 1}~{skip + limit}번째 편을 받았습니다. "
            + next_retry_hint(),
        ))
    elif cut:
        # 왕복은 두 방향이 다 잘리는 일이 많아 한 줄로 낸다 (방향마다 같은 문장 두 줄이었다)
        notes.append(note('일부', f"{'·'.join(cut)}이 더 있을 수 있습니다. 정렬 순서 앞의 {limit}편만 받았습니다{in_parens(limit_max_hint(limit, MAX_LIMIT))}"))
    elif page is not None and not any(full) and not any(incompletes) and all(completes):
        # 완료 표시가 없는 방향이 있으면(has_more 가 null) 마지막이라고 단정하지 않는다
        # 이어 받기 묶음의 끝. 왕복에서 한쪽만 0편이어도 마지막 안내만 낸다 (그 방향 items 는 [], has_more 는 false)
        notes.append(next_last_note(skip, has_items=any(result.items for result in results), noun='편', ordinal='번째 편'))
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
        return NaverDomesticOneWayResult(
            search=summary,
            total=results[0].total,
            limit=results[0].limit,
            has_more=results[0].has_more,
            next=results[0].next,
            items=results[0].items,
            notes=notes,
        )
    return NaverDomesticRoundTripResult(search=summary, legs=results, notes=notes)
