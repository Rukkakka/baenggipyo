"""`baenggipyo naver` 하위 명령. 사용법은 docs/naver.md, 구현 메모는 docs/development/providers/naver.md."""

import typer

from baenggipyo.cli.options import (
    CABIN_ALIASES,
    DEFAULT_OFFER_URLS,
    SORT_ALIASES,
    AdultsOption,
    AirlineOption,
    AirportLimitOption,
    AirportQueryArgument,
    BriefOption,
    ChildrenOption,
    DepartOption,
    DepartTimeOption,
    DestinationArgument,
    DirectOption,
    InfantsOption,
    LegOption,
    MonthOption,
    OfferUrlsOption,
    OriginArgument,
    PrettyOption,
    ReturnOption,
    ReturnTimeOption,
    TripDaysOption,
)
from baenggipyo.cli.output import (
    emit,
    handle_errors,
    one_of,
    parse_airlines,
    parse_countries,
    parse_leg_hours,
    parse_legs,
    parse_month,
    validate_passengers,
)
from baenggipyo.core.flight import CABIN_CLASSES
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    resolve_legs,
    resolve_locations,
    route_kind,
    search_airports,
)
from baenggipyo.providers.naver.service.calendar import get_calendar
from baenggipyo.providers.naver.service.common import (
    DEFAULT_LIMIT,
    DEFAULT_OFFER_LIMIT,
    FLIGHT_SORTS,
    MAX_LIMIT,
    MAX_OFFER_LIMIT,
    NaverFlightConditions,
)
from baenggipyo.providers.naver.service.domestic import (
    get_domestic_flights,
    is_domestic_flight_id,
    search_domestic_flights,
)
from baenggipyo.providers.naver.service.explore import (
    EXPLORE_DEFAULT_LIMIT,
    EXPLORE_MAX_LIMIT,
    explore,
)
from baenggipyo.providers.naver.service.flight import (
    get_flight,
    search_flights,
)

from typing import Annotated


SOURCE: str = 'naver'

NaverSortOption = Annotated[
    str | None,
    typer.Option(
        '--sort',
        help='정렬: 가격(price), 출발시각(departure), 소요시간(duration), 합계(total, 소아·유아까지 모든 승객 합계 순). '
        '기본은 국제선 가격(네이버 웹의 카드혜택 끔 가격순. 웹 기본은 카드혜택 켬이라 --card 를 주면 그 순서), 국내선은 웹 기본과 같이 가는 편 출발시각 빠른 순, 오는 편 늦은 순 (--sort 출발시각 을 주면 두 방향 모두 빠른 순)',
        show_default=False,
    ),
]
NaverCabinOption = Annotated[
    str | None,
    typer.Option(
        '--cabin',
        help='좌석 등급: 일반석(economy), 프리미엄일반석(premium_economy), 비즈니스석(business), 일등석(first). '
        '기본은 네이버 웹 기본과 같다: 국제선 일반석, 국내선 전체 (특가석부터 비즈니스석까지 모두)',
        show_default=False,
    ),
]
CardOption = Annotated[
    bool,
    typer.Option(
        '--card',
        help='카드·간편결제 할인 운임도 받는다 (네이버 웹의 카드혜택 켬. 웹 기본은 켬이고 baenggipyo 기본은 끔). 주면 가격순이 카드 할인가 기준이 되고 card_discount_* 와 결제수단 조건 판매처 운임이 나온다. '
        '국제선만, 국내선은 늘 카드 할인을 따로 낸다',
    ),
]


app = typer.Typer(
    help='네이버 항공권 (flight.naver.com) 국제선·국내선 조회. 금액은 원, 시각은 각 공항 현지 시각.',
    no_args_is_help=True,
)
search_app = typer.Typer(help='공항·도시 코드 또는 항공권을 찾는다', no_args_is_help=True)
app.add_typer(search_app, name='search')


@search_app.command('airports')
def search_airports_command(
    query: AirportQueryArgument,
    limit: AirportLimitOption = 10,
    pretty: PrettyOption = None,
) -> None:
    """공항·도시 IATA 코드 찾기 (요청 1회). 도시 코드(TYO)는 그 도시의 모든 공항을 찾는다.

    예: baenggipyo naver search airports 오사카
    """
    with handle_errors(SOURCE), NaverClient() as client:
        emit(search_airports(client, query, limit=limit), pretty)


def _conditions(
    adults: int,
    children: int,
    infants: int,
    cabin: str | None,
    direct: bool,
    airline: list[str] | None,
    hours: tuple[tuple[int, int] | None, tuple[int, int] | None] = (None, None),
    card: bool = False,
) -> NaverFlightConditions:
    validate_passengers(adults, children, infants)
    return NaverFlightConditions(
        adults=adults,
        children=children,
        infants=infants,
        cabin=one_of(cabin, CABIN_CLASSES, '--cabin', CABIN_ALIASES) if cabin is not None else '일반석',
        direct=direct,
        airlines=parse_airlines(airline),
        depart_hours=hours[0],
        return_hours=hours[1],
        card_benefit=card,
    )


@search_app.command('flights')
def search_flights_command(
    origin: OriginArgument = None,
    destination: DestinationArgument = None,
    depart: DepartOption = None,
    return_: ReturnOption = None,
    leg: LegOption = None,
    adults: AdultsOption = 1,
    children: ChildrenOption = 0,
    infants: InfantsOption = 0,
    cabin: NaverCabinOption = None,
    direct: DirectOption = False,
    airline: AirlineOption = None,
    depart_time: DepartTimeOption = None,
    return_time: ReturnTimeOption = None,
    sort: NaverSortOption = None,
    card: CardOption = False,
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=MAX_LIMIT, help='돌려줄 항공권 수')
    ] = DEFAULT_LIMIT,
    brief: BriefOption = True,
    pretty: PrettyOption = None,
) -> None:
    """편도·왕복·다구간 항공권 (요청: 공항 해석 입력마다 1회 + 판매처 이름 1회 + 검색 1~2회, 국제선 10~20초·국내선 수 초).

    대표 가격(price_per_adult_krw, total_price_krw)은 어떤 결제수단으로도 받을 수 있는 운임의 최저가다. 이벤트 할인이 있으면 할인
    뒤 가격이고 할인 전 정가는 regular_* (--full) 로 준다. 특정 카드로만 받는 더 싼 가격은 --card 를 줄 때만 card_discount_* 로 따로
    준다. 국내선 왕복(김포↔제주 등)은 결과 모양이 다르다: itineraries 대신 가는 편·오는 편
    목록(legs[])에서 하나씩 고른다. 국내선 다구간과 국내·국제가 섞인 노선은 찾지 않는다.

    예: baenggipyo naver search flights ICN NRT --depart 2026-11-15 --return 2026-11-20
    """
    raw_legs = parse_legs(origin, destination, depart, return_, leg)
    hours = parse_leg_hours(raw_legs, depart_time, return_time)
    sort_by = one_of(sort, FLIGHT_SORTS, '--sort', SORT_ALIASES) if sort is not None else None
    with handle_errors(SOURCE), NaverClient() as client:
        conditions = _conditions(adults, children, infants, cabin, direct, airline, hours, card)
        legs = resolve_legs(client, raw_legs)
        if route_kind(legs) == 'domestic':
            # 웹 국내선 기본은 좌석 전체·출발시각순이다 (국제선은 일반석·가격순). 고르지 않은 값은 소스 웹 기본을 따른다
            if cabin is None:
                conditions = conditions.model_copy(update={'all_cabins': True})
            domestic = search_domestic_flights(client, legs, conditions=conditions, sort=sort_by, limit=limit)
            emit(domestic, pretty, notes=domestic.notes, brief=brief)
            return
        result = search_flights(client, legs, conditions=conditions, sort=sort_by or '가격', limit=limit)
        emit(result, pretty, notes=result.notes, brief=brief)


@app.command('flight')
def flight_command(
    flight_ids: Annotated[
        list[str],
        typer.Argument(metavar='ID...', help='search flights 결과의 id. 국내선 왕복은 가는 편·오는 편 id 를 함께 준다')
    ],
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=MAX_OFFER_LIMIT, help='판매처 운임 수 (국제선은 네이버 순서: 광고 운임, 모든 결제수단 운임, 결제수단 조건 운임 차례. 국내선은 싼 순이고 광고 운임은 뒤. 대표 가격 운임과 가장 싼 운임은 늘 포함)')
    ] = DEFAULT_OFFER_LIMIT,
    offer_urls: OfferUrlsOption = DEFAULT_OFFER_URLS,
    card: CardOption = False,
    pretty: PrettyOption = None,
) -> None:
    """항공권의 판매처별 가격과 예약 링크 (요청 2~4회, 국제선은 판매처 운임 조건 조회가 출력 운임 수(--limit)까지 더해진다. 검색 뒤 15분이 지났으면 같은 조건으로 다시 검색한다).

    국제선은 id 하나, 국내선은 편 하나(편도) 또는 가는 편·오는 편 둘(왕복 예약 가격)을 받는다.
    국제선은 출력하는 판매처 운임의 운임 조건(수하물·환불)을 판매처·조회 주소마다 한 번씩, 많아야 --limit 회(기본 10) 더 묻는다.

    예: baenggipyo naver flight Y-100-0-ICNaNRTa20261115~20261115ICNNRTZE0605
    """
    domestic = [is_domestic_flight_id(value) for value in flight_ids]
    if any(domestic) and not all(domestic):
        raise typer.BadParameter('국내선 id 와 국제선 id 를 함께 줄 수 없습니다', param_hint='ID')
    if not any(domestic) and len(flight_ids) != 1:
        raise typer.BadParameter('국제선은 id 를 하나만 줍니다', param_hint='ID')
    if len(flight_ids) > 2:
        raise typer.BadParameter('국내선은 가는 편·오는 편 id 를 두 개까지 줍니다', param_hint='ID')
    with handle_errors(SOURCE), NaverClient() as client:
        if all(domestic):
            booking, booking_notes = get_domestic_flights(client, flight_ids, offer_limit=limit, url_limit=offer_urls)
            emit(booking, pretty, notes=booking_notes)
            return
        detail, notes = get_flight(client, flight_ids[0], offer_limit=limit, url_limit=offer_urls, card_benefit=card)
        emit(detail, pretty, notes=notes)


@app.command('calendar')
def calendar_command(
    origin: Annotated[
        str,
        typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름')
    ],
    destination: Annotated[
        str,
        typer.Argument(help='도착 IATA 공항·도시 코드 또는 이름')
    ],
    month: MonthOption = None,
    trip_days: TripDaysOption = None,
    direct: DirectOption = False,
    pretty: PrettyOption = None,
) -> None:
    """한 달의 날짜별 최저가 (요청 3회: 공항 해석 2회 + 달력 1회). 실시간이 아닌 추정가다.

    가격(min_price_per_adult_krw)은 성인 1명 기준이다. --trip-days 를 주면 출발일마다 그 일수의 왕복 합계 최저가다.

    예: baenggipyo naver calendar ICN NRT --month 2026-11 --trip-days 4
    """
    month_value = parse_month(month, '--month')
    with handle_errors(SOURCE), NaverClient() as client:
        origin_location, destination_location = resolve_locations(client, origin, destination)
        result = get_calendar(client, origin_location, destination_location, month=month_value, trip_days=trip_days, direct=direct)
        emit(result, pretty, notes=result.notes)


@app.command('explore')
def explore_command(
    origin: Annotated[
        str,
        typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름 (예: SEL, ICN)')
    ],
    month: Annotated[
        str | None,
        typer.Option('--month', help='출발 달 YYYY-MM (주지 않으면 네이버 기본 범위)')
    ] = None,
    trip_days: TripDaysOption = None,
    direct: DirectOption = False,
    country: Annotated[
        list[str] | None,
        typer.Option('--country', help='목적지 나라 ISO 2자리 코드만 (예: JP, VN, 영국 GB). 반복하거나 쉼표로 구분')
    ] = None,
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=EXPLORE_MAX_LIMIT, help='목적지 수')
    ] = EXPLORE_DEFAULT_LIMIT,
    pretty: PrettyOption = None,
) -> None:
    """어디든지: 국제선 목적지별 최저가를 싼 순으로 (요청 2회: 공항 해석 + 조회). 실시간이 아닌 추정가다.

    가격(min_price_per_adult_krw)은 성인 1명 기준이고, --trip-days 를 주면 왕복 합계다. 날짜는 목적지마다 그 달(--month 가 없으면 네이버
    기본 범위, 여러 달)에서 가장 싼 하루다.

    예: baenggipyo naver explore SEL --month 2026-11 --trip-days 4 --country JP
    """
    month_value = parse_month(month, '--month') if month is not None else None
    countries = parse_countries(country)
    with handle_errors(SOURCE), NaverClient() as client:
        [origin_location] = resolve_locations(client, origin)
        result = explore(
            client, origin_location.code, month=month_value, trip_days=trip_days, direct=direct, countries=countries, limit=limit,
        )
        emit(result, pretty, notes=result.notes)
