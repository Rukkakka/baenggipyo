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
    CabinOption,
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
    MAX_DURATION_MAX_HOURS,
    MAX_DURATION_MIN_HOURS,
    emit,
    handle_errors,
    one_of,
    parse_airlines,
    parse_countries,
    parse_date,
    parse_leg_hours,
    parse_legs,
    parse_max_duration_minutes,
    parse_month,
    parse_stop_counts,
    validate_passengers,
)
from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import CABIN_CLASSES
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    resolve_legs,
    resolve_locations,
    route_kind,
    search_airports,
)
from baenggipyo.providers.naver.service.calendar.calendar import get_calendar
from baenggipyo.providers.naver.service.calendar.constants import (
    CALENDAR_ANYTIME_DEFAULT_LIMIT,
    CALENDAR_ANYTIME_MAX_LIMIT,
)
from baenggipyo.providers.naver.service.common.constants import (
    DEFAULT_LIMIT,
    DEFAULT_OFFER_LIMIT,
    MAX_LIMIT,
    MAX_OFFER_LIMIT,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
)
from baenggipyo.providers.naver.service.common.search import (
    trip_type_of,
)
from baenggipyo.providers.naver.service.domestic.detail import (
    get_domestic_flights,
    is_domestic_flight_id,
)
from baenggipyo.providers.naver.service.domestic.search import search_domestic_flights
from baenggipyo.providers.naver.service.explore.constants import (
    EXPLORE_DEFAULT_LIMIT,
    EXPLORE_MAX_LIMIT,
)
from baenggipyo.providers.naver.service.explore.explore import explore
from baenggipyo.providers.naver.service.flight.constants import FLIGHT_SORTS
from baenggipyo.providers.naver.service.flight.detail import get_flight
from baenggipyo.providers.naver.service.flight.search import search_flights
from baenggipyo.providers.naver.service.price_graph.price_graph import get_price_history

from typing import Annotated


SOURCE: str = 'naver'

NaverSortOption = Annotated[
    str | None,
    typer.Option(
        '--sort',
        help='정렬: 가격(price), 출발시각(departure), 소요시간(duration), 합계(total, 소아·유아까지 모든 승객 합계 순), '
        '오는편출발시각(return_departure)·오는편소요시간(return_duration, 왕복 국제선만). '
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
StopsOption = Annotated[
    list[str] | None,
    typer.Option(
        '--stops',
        help='경유 횟수만: 0(직항), 1(1회), 2(2회 이상). 반복하거나 쉼표로 구분 (예: --stops 0,1). 한 구간 안에서 갈아타지 않고 내렸다 뜨는 경유도 센다. 국제선만',
    ),
]
MaxDurationOption = Annotated[
    float | None,
    typer.Option(
        '--max-duration',
        min=MAX_DURATION_MIN_HOURS,
        max=MAX_DURATION_MAX_HOURS,
        help=f'구간마다 소요시간 상한 (시간, {MAX_DURATION_MIN_HOURS:g}~{MAX_DURATION_MAX_HOURS:g}, 경유 대기 포함. 예: 10, 10.5). 왕복이면 가는 편·오는 편 각각에 건다. 국제선만',
    ),
]
MinPriceOption = Annotated[int | None, typer.Option('--min-price', min=0, help='성인 1인 가격 하한 (원). 국제선만')]
MaxPriceOption = Annotated[int | None, typer.Option('--max-price', min=0, help='성인 1인 가격 상한 (원). 국제선만')]
SameAirlineOption = Annotated[
    bool,
    typer.Option(
        '--same-airline',
        help='모든 구간의 항공사가 같은 항공권만 (네이버 웹 항공사 필터의 "동일한 항공사 조합만 보기"). 국제선만',
    ),
]
DescOption = Annotated[
    bool,
    typer.Option(
        '--desc',
        help='정렬을 내림차순으로 (가격 높은 순, 출발 늦은 순, 소요시간 긴 순). 국제선만, --sort 합계 와는 함께 쓸 수 없다',
    ),
]

RETURN_SORTS: tuple[str, ...] = ('오는편출발시각', '오는편소요시간')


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
    stop_counts: list[int] | None = None,
    max_duration_minutes: int | None = None,
    min_price_krw: int | None = None,
    max_price_krw: int | None = None,
    same_airline: bool = False,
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
        stop_counts=stop_counts or [],
        max_duration_minutes=max_duration_minutes,
        min_price_krw=min_price_krw,
        max_price_krw=max_price_krw,
        same_airline=same_airline,
    )


def _domestic_unsupported(
    stop_counts: list[int],
    max_duration: float | None,
    min_price: int | None,
    max_price: int | None,
    same_airline: bool,
    desc: bool,
    sort_by: str | None,
) -> list[str]:
    """국내선 검색에 쓸 수 없는 국제선 전용 옵션 중 사용자가 준 것 (옵션 표 순서, 오는 편 정렬은 값까지 맨 뒤)."""
    given = [
        name for name, used in (
            ('--stops', bool(stop_counts)),
            ('--max-duration', max_duration is not None),
            ('--min-price', min_price is not None),
            ('--max-price', max_price is not None),
            ('--same-airline', same_airline),
            ('--desc', desc),
        ) if used
    ]
    if sort_by in RETURN_SORTS:
        given.append(f'--sort {sort_by}')
    return given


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
    desc: DescOption = False,
    stops: StopsOption = None,
    max_duration: MaxDurationOption = None,
    min_price: MinPriceOption = None,
    max_price: MaxPriceOption = None,
    same_airline: SameAirlineOption = False,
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
    --stops·--max-duration·--min-price·--max-price·--same-airline 은 네이버 서버가 거르는 국제선 조건이다.

    예: baenggipyo naver search flights ICN NRT --depart 2026-11-15 --return 2026-11-20
    """
    raw_legs = parse_legs(origin, destination, depart, return_, leg)
    hours = parse_leg_hours(raw_legs, depart_time, return_time)
    sort_by = one_of(sort, FLIGHT_SORTS, '--sort', SORT_ALIASES) if sort is not None else None
    stop_counts = parse_stop_counts(stops, direct=direct)
    if min_price is not None and max_price is not None and min_price > max_price:
        raise typer.BadParameter('--min-price 가 --max-price 보다 큽니다', param_hint='--min-price')
    max_duration_minutes = parse_max_duration_minutes(max_duration)
    if desc and sort_by == '합계':
        raise typer.BadParameter('--desc 는 --sort 합계 와 함께 쓸 수 없습니다', param_hint='--desc')
    if sort_by in RETURN_SORTS and len(raw_legs) != 2:
        raise typer.BadParameter('오는 편 정렬은 왕복에만 씁니다', param_hint='--sort')
    with handle_errors(SOURCE), NaverClient() as client:
        conditions = _conditions(
            adults, children, infants, cabin, direct, airline, hours, card,
            stop_counts=stop_counts,
            max_duration_minutes=max_duration_minutes,
            min_price_krw=min_price,
            max_price_krw=max_price,
            same_airline=same_airline,
        )
        legs = resolve_legs(client, raw_legs)
        if route_kind(legs) == 'domestic':
            unsupported = _domestic_unsupported(stop_counts, max_duration, min_price, max_price, same_airline, desc, sort_by)
            if unsupported:
                raise BaenggipyoError(
                    code='INVALID_ARGUMENT',
                    message=f'국내선 검색에는 쓸 수 없는 옵션입니다: {", ".join(unsupported)}',
                    hint='--stops·--max-duration·--min-price·--max-price·--same-airline·--desc 와 오는 편 정렬(--sort 오는편출발시각·오는편소요시간)은 국제선에만 겁니다. 이 옵션을 빼고 다시 부르세요',
                )
            # 웹 국내선 기본은 좌석 전체·출발시각순이다 (국제선은 일반석·가격순). 고르지 않은 값은 소스 웹 기본을 따른다
            if cabin is None:
                conditions = conditions.model_copy(update={'all_cabins': True})
            domestic = search_domestic_flights(client, legs, conditions=conditions, sort=sort_by, limit=limit)
            emit(domestic, pretty, notes=domestic.notes, brief=brief)
            return
        if sort_by in RETURN_SORTS and trip_type_of(legs) != '왕복':
            # 구간이 둘이어도 왕복이 아닐 수 있다 (--leg ICN-NRT-… --leg KIX-ICN-… 는 다구간). 오는 편은 왕복에만 있다
            raise BaenggipyoError(
                code='INVALID_ARGUMENT',
                message='오는 편 정렬은 왕복에만 씁니다',
                hint='--return 으로 왕복을 찾거나 --sort 를 가격·출발시각·소요시간으로 바꾸세요',
            )
        result = search_flights(client, legs, conditions=conditions, sort=sort_by or '가격', limit=limit, descending=desc)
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
    depart: Annotated[
        str | None,
        typer.Option(
            '--depart',
            help='가는 날 YYYY-MM-DD 를 정하고 오는 날별 왕복 최저가를 본다 (--month·--trip-days·--anytime 과 함께 쓸 수 없다)',
        )
    ] = None,
    anytime: Annotated[
        bool,
        typer.Option(
            '--anytime',
            help='달을 정하지 않고 네이버가 주는 범위(약 1년)에서 싼 순으로 본다 (--month·--depart 와 함께 쓸 수 없다. --trip-days 를 주면 그 일수의 왕복)',
        )
    ] = False,
    limit: Annotated[
        int | None,
        typer.Option('--limit', min=1, max=CALENDAR_ANYTIME_MAX_LIMIT, help='--anytime 으로 볼 날 수 (기본 20)', show_default=False)
    ] = None,
    pretty: PrettyOption = None,
) -> None:
    """날짜별 최저가 (요청 3회: 공항 해석 2회 + 달력 1회). 실시간이 아닌 추정가다.

    기본은 한 달의 날짜별 최저가다. --depart 는 가는 날을 정하고 오는 날별 왕복 최저가를, --anytime 은 달을 정하지 않고 약 1년
    범위에서 싼 순으로 보여 준다. 날마다 최저가 항공편의 항공사 코드(airline_codes)·경유 횟수(stops)가 붙는다.

    가격(min_price_per_adult_krw)은 성인 1명 기준이다. --trip-days 를 주면 출발일마다 그 일수의 왕복 합계 최저가다.

    예: baenggipyo naver calendar ICN NRT --month 2026-11 --trip-days 4
    """
    # 사용법 오류는 공항 해석(서버 호출)보다 먼저 낸다
    if depart is not None and (month is not None or trip_days is not None or anytime):
        raise typer.BadParameter('--depart 는 --month·--trip-days·--anytime 과 함께 쓸 수 없습니다', param_hint='--depart')
    if anytime and month is not None:
        raise typer.BadParameter('--anytime 은 --month 와 함께 쓸 수 없습니다', param_hint='--anytime')
    if limit is not None and not anytime:
        raise typer.BadParameter('--limit 은 --anytime 과 함께만 씁니다', param_hint='--limit')
    depart_value = parse_date(depart, '--depart') if depart is not None else None
    month_value = parse_month(month, '--month') if depart is None and not anytime else None
    with handle_errors(SOURCE), NaverClient() as client:
        origin_location, destination_location = resolve_locations(client, origin, destination)
        result = get_calendar(
            client, origin_location, destination_location,
            month=month_value, trip_days=trip_days, direct=direct,
            depart_date=depart_value, anytime=anytime, limit=limit or CALENDAR_ANYTIME_DEFAULT_LIMIT,
        )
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
    목적지마다 최저가 항공편의 출발 공항(origin_airport)·항공사 코드(airline_codes)·경유 횟수(stops)·한 방향 소요시간(duration_minutes)을 붙인다.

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


@app.command('price-history')
def price_history_command(
    origin: Annotated[
        str,
        typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름')
    ],
    destination: Annotated[
        str,
        typer.Argument(help='도착 IATA 공항·도시 코드 또는 이름')
    ],
    depart: Annotated[
        str,
        typer.Option('--depart', help='가는 날 YYYY-MM-DD')
    ],
    return_: ReturnOption = None,
    cabin: CabinOption = '일반석',
    direct: Annotated[
        bool,
        typer.Option('--direct', help='직항만의 최저가로 본다')
    ] = False,
    pretty: PrettyOption = None,
) -> None:
    """같은 일정의 지난 60일 가격 변동 (요청: 공항 해석 입력마다 1회 + 조회 1회). 국제선 편도·왕복만.

    날짜마다 그날 네이버에서 이 일정을 검색했을 때의 최저가와 기간 평균을 준다 (성인 1인, 왕복이면 왕복 합계). 지금 살 수 있는
    가격이 아니다. 지금 가격은 search flights 로 확인하고, 이 값은 평소보다 싼지 비싼지 견주는 데 쓴다.

    예: baenggipyo naver price-history ICN NRT --depart 2026-12-17 --return 2026-12-21
    """
    raw_legs = parse_legs(origin, destination, depart, return_, None)
    cabin_value = one_of(cabin, CABIN_CLASSES, '--cabin', CABIN_ALIASES)
    with handle_errors(SOURCE), NaverClient() as client:
        legs = resolve_legs(client, raw_legs)
        if route_kind(legs) == 'domestic':
            # 웹 국제선 결과·상세 화면의 그래프만 확인했다 (2026-12-05). 국내선 화면에 같은 그래프가 있는지 보지 못해 내지 않는다
            raise BaenggipyoError(
                code='INVALID_ARGUMENT',
                message='가격 변동은 국제선만 봅니다',
                hint='국내선은 calendar 로 날짜별 최저가를 보세요',
            )
        result = get_price_history(client, legs, cabin=cabin_value, direct=direct)
        emit(result, pretty, notes=result.notes)
