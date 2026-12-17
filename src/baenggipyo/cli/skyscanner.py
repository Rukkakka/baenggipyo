"""`baenggipyo skyscanner` 하위 명령. 사용법은 docs/skyscanner.md, 구현 메모는 docs/development/providers/skyscanner.md."""

import re

import typer

from baenggipyo.cli.options import (
    CABIN_ALIASES,
    DEFAULT_OFFER_URLS,
    SORT_ALIASES,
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
    FlightIdArgument,
    InfantsOption,
    LegOption,
    MonthOption,
    OfferUrlsOption,
    OriginArgument,
    PrettyOption,
    ReturnOption,
    ReturnTimeOption,
)
from baenggipyo.cli.output import (
    MAX_DURATION_MAX_HOURS,
    MAX_DURATION_MIN_HOURS,
    MAX_PASSENGERS,
    emit,
    handle_errors,
    one_of,
    parse_airlines,
    parse_leg_hours,
    parse_legs,
    parse_max_duration_minutes,
    parse_month,
    parse_stop_counts,
    split_csv,
    validate_passengers,
)
from baenggipyo.core.flight import CABIN_CLASSES
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.common import MAX_ADULTS
from baenggipyo.providers.skyscanner.service.airport import (
    resolve_legs,
    resolve_places,
    search_airports,
)
from baenggipyo.providers.skyscanner.service.calendar.calendar import get_calendar
from baenggipyo.providers.skyscanner.service.deals.constants import (
    DEALS_DEFAULT_LIMIT,
    DEALS_MAX_LIMIT,
)
from baenggipyo.providers.skyscanner.service.deals.deals import get_deals
from baenggipyo.providers.skyscanner.service.explore.constants import (
    EXPLORE_CONTINENTS,
    EXPLORE_DEFAULT_LIMIT,
    EXPLORE_MAX_LIMIT,
    EXPLORE_THEMES,
)
from baenggipyo.providers.skyscanner.service.explore.explore import explore
from baenggipyo.providers.skyscanner.service.flight.constants import (
    ALLIANCE_NAME_KEYS,
    ALLIANCES,
    DEFAULT_LIMIT,
    DEFAULT_OFFER_LIMIT,
    FLIGHT_SORTS,
    MAX_LIMIT,
    MAX_OFFER_LIMIT,
)
from baenggipyo.providers.skyscanner.service.flight.detail import get_flight
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
)
from baenggipyo.providers.skyscanner.service.flight.search import search_flights

from typing import Annotated


SOURCE: str = 'skyscanner'
# 한국어 이름 → 이름 열쇠 표(`ALLIANCE_NAME_KEYS`)를 뒤집고 입력 전용 별칭 `star` 만 더한다
ALLIANCE_ALIASES: dict[str, str] = {key: str(name) for name, key in ALLIANCE_NAME_KEYS.items()} | {'star': '스타얼라이언스'}
# 두 소스 공용 AdultsOption 은 1~9 로 보이는데 스카이스캐너는 8명까지다. max 를 주면 네이버를 안내하는 BadParameter 가 사라져 주지 않는다
SkyscannerAdultsOption = Annotated[
    int,
    typer.Option('--adults', min=1, help=f'성인 수 (만 12세 이상, {MAX_ADULTS}명까지. --child-age 로 12~17세를 따로 주면 그 아이는 넣지 않는다)')
]
ChildAgeOption = Annotated[
    list[str] | None,
    typer.Option('--child-age', help='아이마다의 나이 0~17 (만 나이). 반복하거나 쉼표로 구분 (예: --child-age 15,8). 주면 그 나이 그대로 찾고 --children·--infants 와 함께 쓸 수 없다. 2세 미만은 유아로 센다')
]
NearbyOriginOption = Annotated[
    bool,
    typer.Option('--nearby-origin', help='출발지 주변 공항도 함께 찾는다 (스카이스캐너 웹의 "주변 공항 추가". 예: 인천이면 김포도). 편도·왕복만')
]
SkyscannerSortOption = Annotated[
    str,
    typer.Option('--sort', help='정렬: 가격(price), 추천(best, 스카이스캐너 웹의 기본 순서), 출발시각(departure), 소요시간(duration), 오는편출발시각(return_departure, 왕복만)')
]
StopsOption = Annotated[
    list[str] | None,
    typer.Option('--stops', help='경유 횟수만: 0(직항), 1(1회), 2(2회 이상). 반복하거나 쉼표로 구분 (예: --stops 0,1). 왕복·다구간은 경유가 가장 많은 구간으로 가린다 (웹 경유 필터와 같다)')
]
MaxDurationOption = Annotated[
    float | None,
    typer.Option('--max-duration', min=MAX_DURATION_MIN_HOURS, max=MAX_DURATION_MAX_HOURS, help=f'구간마다 소요시간 상한 (시간, {MAX_DURATION_MIN_HOURS:g}~{MAX_DURATION_MAX_HOURS:g}, 경유 대기 포함. 예: 10, 10.5). 왕복이면 가는 편·오는 편 각각에, 다구간은 모든 구간 합계에 건다 (웹과 같다)')
]
AllianceOption = Annotated[
    list[str] | None,
    typer.Option('--alliance', help='항공 동맹만: 스카이팀(skyteam), 스타얼라이언스(staralliance), 원월드(oneworld). 반복하거나 쉼표로 구분. 모든 구간의 판매 항공사가 고른 동맹에 들어야 한다')
]
ExcludeLayoverOption = Annotated[
    list[str] | None,
    typer.Option('--exclude-layover', help='이 공항에서 갈아타는 항공권은 뺀다. IATA 공항 코드를 반복하거나 쉼표로 구분 (예: --exclude-layover KIX,NGO). 도시 코드(TYO)는 공항과 맞지 않아 아무것도 빼지 않는다')
]
NearbyDestinationOption = Annotated[
    bool,
    typer.Option('--nearby-destination', help='도착지 주변 공항도 함께 찾는다 (예: 나리타면 하네다도). 편도·왕복만')
]

app = typer.Typer(
    help='스카이스캐너 (skyscanner.co.kr) 항공권 조회 (국내선 포함). 금액은 원, 시각은 각 공항 현지 시각.',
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
    """공항·도시 IATA 코드 찾기 (요청 1회).

    예: baenggipyo skyscanner search airports 도쿄
    """
    with handle_errors(SOURCE), SkyscannerClient() as client:
        emit(search_airports(client, query, limit=limit), pretty)


def parse_child_ages(values: list[str] | None) -> list[int] | None:
    """`--child-age 15,8` / `--child-age 15 --child-age 8` 을 나이 목록으로. 주지 않았으면 None."""
    if values is None:
        return None
    ages = []
    for value in values:
        for part in value.split(','):
            part = part.strip()
            if not part:
                continue
            if not part.isascii() or not part.isdigit() or int(part) > 17:
                raise typer.BadParameter(f'아이 나이는 0~17 로 주세요: {part}', param_hint='--child-age')
            ages.append(int(part))
    if not ages:
        raise typer.BadParameter('아이 나이를 주세요 (예: --child-age 15,8)', param_hint='--child-age')
    return ages


def parse_layovers(values: list[str] | None) -> list[str]:
    """`--exclude-layover KIX,NGO` / `--exclude-layover KIX --exclude-layover NGO` 을 IATA 공항 코드 목록으로. 중복은 한 번만, 준 순서대로."""
    codes: list[str] = []
    for value in values or []:
        for part in value.split(','):
            part = part.strip().upper()
            if not part:
                continue
            if re.fullmatch(r'[A-Z0-9]{3}', part) is None:
                raise typer.BadParameter(f'경유 공항은 IATA 공항 코드 3자로 주세요: {part}', param_hint='--exclude-layover')
            if part not in codes:
                codes.append(part)
    return codes


@search_app.command('flights')
def search_flights_command(
    origin: OriginArgument = None,
    destination: DestinationArgument = None,
    depart: DepartOption = None,
    return_: ReturnOption = None,
    leg: LegOption = None,
    adults: SkyscannerAdultsOption = 1,
    children: ChildrenOption = 0,
    infants: InfantsOption = 0,
    child_age: ChildAgeOption = None,
    nearby_origin: NearbyOriginOption = False,
    nearby_destination: NearbyDestinationOption = False,
    cabin: CabinOption = '일반석',
    direct: DirectOption = False,
    stops: StopsOption = None,
    max_duration: MaxDurationOption = None,
    airline: AirlineOption = None,
    alliance: AllianceOption = None,
    exclude_layover: ExcludeLayoverOption = None,
    depart_time: DepartTimeOption = None,
    return_time: ReturnTimeOption = None,
    sort: SkyscannerSortOption = '가격',
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=MAX_LIMIT, help='돌려줄 항공권 수')
    ] = DEFAULT_LIMIT,
    brief: BriefOption = True,
    pretty: PrettyOption = None,
) -> None:
    """편도·왕복·다구간 항공권, 국내선 포함 (요청: 공항 해석 입력마다 1회 + 검색 1회 + 폴링, 보통 10~25초).

    가격은 모든 승객 합계다 (성인 1명이면 1인 요금과 같다). 직항·경유 횟수·소요시간·항공사·동맹·경유 공항 제외·출발 시각대 조건과 정렬은 받은 결과에서 baenggipyo 가 한다 (스카이스캐너 웹 결과 화면의 필터·정렬과 같은 기준).
    기본 정렬은 가격순이다 (웹 기본 순서는 --sort 추천).
    스카이스캐너는 성인 8명까지다 (웹과 같다).
    --child-age 를 주지 않으면 소아는 8세, 유아는 1세로 찾는다. 주변 공항(--nearby-origin·--nearby-destination)을 켜면 journeys 의 공항이 입력과 다를 수 있다.

    예: baenggipyo skyscanner search flights GMP CJU --depart 2026-11-15 --return 2026-11-17
    """
    raw_legs = parse_legs(origin, destination, depart, return_, leg)
    depart_hours, return_hours = parse_leg_hours(raw_legs, depart_time, return_time)
    child_ages = parse_child_ages(child_age)
    if child_ages is not None:
        if children or infants:
            raise typer.BadParameter('--child-age 는 --children·--infants 와 함께 쓸 수 없습니다', param_hint='--child-age')
        children = sum(1 for age in child_ages if age >= 2)
        infants = len(child_ages) - children
        # validate_passengers 의 문구는 쓰지 않은 --children·--infants 를 가리킨다. --child-age 로 준 검색은 그 옵션으로 알린다
        if adults + len(child_ages) > MAX_PASSENGERS:
            raise typer.BadParameter(
                f'승객은 모두 {MAX_PASSENGERS}명까지입니다 (성인 {adults}명 + 아이 {len(child_ages)}명)', param_hint='--adults/--child-age',
            )
        if infants > adults:
            raise typer.BadParameter(
                f'2세 미만 아이(유아로 셉니다) {infants}명은 성인 수({adults})보다 많을 수 없습니다', param_hint='--child-age',
            )
    else:
        validate_passengers(adults, children, infants)
    if (nearby_origin or nearby_destination) and len(raw_legs) > 2:
        raise typer.BadParameter('주변 공항 포함은 편도·왕복 검색에만 씁니다', param_hint='--nearby-origin/--nearby-destination')
    if adults > MAX_ADULTS:
        raise typer.BadParameter(
            f'스카이스캐너는 성인 {MAX_ADULTS}명까지 찾을 수 있습니다. 성인 {MAX_ADULTS}명 이하로 나눠 찾거나, 성인 9명까지 받는 네이버로 찾으세요',
            param_hint='--adults',
        )
    stop_counts = parse_stop_counts(stops, direct=direct)
    max_duration_minutes = parse_max_duration_minutes(max_duration)
    sort_by = one_of(sort, FLIGHT_SORTS, '--sort', SORT_ALIASES)
    if sort_by == '오는편출발시각' and len(raw_legs) != 2:
        raise typer.BadParameter('오는 편 정렬은 왕복에만 씁니다', param_hint='--sort')
    with handle_errors(SOURCE), SkyscannerClient() as client:
        conditions = SkyscannerFlightConditions(
            adults=adults,
            children=children,
            infants=infants,
            child_ages=child_ages,
            nearby_origin=nearby_origin,
            nearby_destination=nearby_destination,
            cabin=one_of(cabin, CABIN_CLASSES, '--cabin', CABIN_ALIASES),
            direct=direct,
            airlines=parse_airlines(airline),
            stop_counts=stop_counts,
            max_duration_minutes=max_duration_minutes,
            alliances=split_csv(alliance, ALLIANCES, '--alliance', ALLIANCE_ALIASES),
            excluded_layovers=parse_layovers(exclude_layover),
            depart_hours=depart_hours,
            return_hours=return_hours,
        )
        legs = resolve_legs(client, raw_legs)
        result = search_flights(client, legs, conditions=conditions, sort=sort_by, limit=limit)
        emit(result, pretty, notes=result.notes, brief=brief)


@app.command('flight')
def flight_command(
    flight_id: FlightIdArgument,
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=MAX_OFFER_LIMIT, help='판매처 운임 수 (웹 상세 화면 순서: 스카이스캐너가 준 순서(보통 싼 순)이고 연결 운임은 뒤. 판매처 여러 곳의 조합은 줄이 여럿이어도 운임 하나로 센다)')
    ] = DEFAULT_OFFER_LIMIT,
    offer_urls: OfferUrlsOption = DEFAULT_OFFER_URLS,
    pretty: PrettyOption = None,
) -> None:
    """항공권 하나의 판매처별 가격과 예약 링크. 같은 조건으로 다시 검색해 찾고(검색 1회 + 폴링), 판매처 가격은 웹 상세 화면처럼 따로 받는다(상세 1회 + 폴링).

    구간마다 기종(aircraft)과 기내 정보(amenities: 좌석 배열·간격·기내식·와이파이·엔터테인먼트·전원)가 붙는다. 스카이스캐너가 주지 않은 값은 null 이다.

    예: baenggipyo skyscanner flight <search flights 결과의 id>
    """
    with handle_errors(SOURCE), SkyscannerClient() as client:
        detail, notes = get_flight(client, flight_id, offer_limit=limit, url_limit=offer_urls)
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
    pretty: PrettyOption = None,
) -> None:
    """한 달의 편도 날짜별 최저가 (요청 3회: 공항 해석 2회 + 달력 1회). 실시간이 아닌 추정가이고 편도만 된다.

    가격(min_price_per_adult_krw)은 성인 1명 기준이다. 날마다 가격 등급(price_level: 낮음·보통·높음)이 붙는다.

    예: baenggipyo skyscanner calendar ICN NRT --month 2026-11
    """
    month_value = parse_month(month, '--month')
    with handle_errors(SOURCE), SkyscannerClient() as client:
        origin_place, destination_place = resolve_places(client, origin, destination)
        result = get_calendar(client, origin_place, destination_place, month=month_value)
        emit(result, pretty, notes=result.notes)


THEME_ALIASES: dict[str, str] = {
    'beach': '해변',
    'outdoor': '야외',
    'outdoors': '야외',
    'food': '음식',
    'culture': '문화',
    'underrated': '저평가',
    'nightlife': '나이트라이프',
    '야외에서 즐기는 모험': '야외',
    '맛있는 음식': '음식',
    '예술과 문화': '문화',
    '저평가된 여행지': '저평가',
    '나이트라이프 및 엔터테인먼트': '나이트라이프',
}
CONTINENT_ALIASES: dict[str, str] = {
    'asia': '아시아',
    'europe': '유럽',
    'north_america': '북아메리카',
    'south_america': '남아메리카',
    'oceania': '오세아니아',
    'africa': '아프리카',
    '북미': '북아메리카',
    '남미': '남아메리카',
}
ThemeOption = Annotated[
    list[str] | None,
    typer.Option('--theme', help='테마: 해변(beach), 야외(outdoor), 음식(food), 문화(culture), 저평가(underrated), 나이트라이프(nightlife). 반복하거나 쉼표로 구분. 여러 개면 모두에 드는 도시만 (스카이스캐너 웹의 테마 칩)')
]
ContinentOption = Annotated[
    list[str] | None,
    typer.Option('--continent', help='대륙: 아시아(asia), 유럽(europe), 북아메리카(north_america), 남아메리카(south_america), 오세아니아(oceania), 아프리카(africa). 반복하거나 쉼표로 구분. 여러 개면 그 가운데 하나에 드는 도시')
]
ExploreMaxPriceOption = Annotated[
    int | None,
    typer.Option('--max-price', min=0, help='성인 1인 지표 가격 상한 (원). --round-trip 이면 왕복 합계, --direct 면 직항 지표 가격에 건다. 지표 가격이 없는 도시는 남는다')
]


@app.command('explore')
def explore_command(
    origin: Annotated[
        str,
        typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름 (예: SEL, ICN)')
    ],
    month: Annotated[
        str | None,
        typer.Option('--month', help='출발 달 YYYY-MM (주지 않으면 언제든)')
    ] = None,
    round_trip: Annotated[
        bool,
        typer.Option('--round-trip', help='같은 달 안의 왕복 최저가 (여행 일수는 정할 수 없다)')
    ] = False,
    direct: DirectOption = False,
    theme: ThemeOption = None,
    continent: ContinentOption = None,
    max_price: ExploreMaxPriceOption = None,
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=EXPLORE_MAX_LIMIT, help='도시 수')
    ] = EXPLORE_DEFAULT_LIMIT,
    pretty: PrettyOption = None,
) -> None:
    """어디든지: 도시별 최저가를 싼 순으로 (가격을 모르는 도시는 맨 뒤), 국내 포함 (요청 2회: 공항 해석 + 조회). 지표 가격(추정가)이고 날짜는 주지 않는다.

    가격(min_price_per_adult_krw)은 성인 1명 기준이고, --round-trip 이면 왕복 합계다.

    도시마다 대륙(continent)과 테마(themes)가 붙고, --theme·--continent·--max-price 로 받은 결과를 거른다 (웹 어디든지 화면의 필터와 같은 기준).

    예: baenggipyo skyscanner explore SEL --month 2026-11 --round-trip
    """
    month_value = parse_month(month, '--month') if month is not None else None
    themes = split_csv(theme, EXPLORE_THEMES, '--theme', THEME_ALIASES)
    continents = split_csv(continent, EXPLORE_CONTINENTS, '--continent', CONTINENT_ALIASES)
    with handle_errors(SOURCE), SkyscannerClient() as client:
        [origin_place] = resolve_places(client, origin)
        result = explore(
            client,
            origin_place,
            month=month_value,
            round_trip=round_trip,
            direct=direct,
            themes=themes,
            continents=continents,
            max_price_krw=max_price,
            limit=limit,
        )
        emit(result, pretty, notes=result.notes)


@app.command('deals')
def deals_command(
    origin: Annotated[
        str,
        typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름 (예: SEL, ICN)')
    ],
    month: MonthOption = None,
    one_way: Annotated[
        bool,
        typer.Option('--one-way', help='편도 가격으로 본다 (기본은 스카이스캐너 웹처럼 같은 달 안의 왕복)')
    ] = False,
    direct: DirectOption = False,
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=DEALS_MAX_LIMIT, help='스카이스캐너에 청하는 도시 수 (웹은 6. 받는 수는 이보다 적을 수 있다)')
    ] = DEALS_DEFAULT_LIMIT,
    pretty: PrettyOption = None,
) -> None:
    """평소보다 싼 도시: 스카이스캐너가 고른 도시의 그 달 지표 가격과 평소 가격을 싼 순으로 (요청 2회: 공항 해석 + 조회). 지표 가격(추정가)이고 날짜는 주지 않는다.

    지표 가격(indicative_price_per_adult_krw)은 성인 1명 기준이고 왕복이면 왕복 합계다. 그 달 최저가가 아니다. 평소 가격(usual_price_per_adult_krw)보다 쌀 때만 그 차이(cheaper_than_usual_per_adult_krw)가 붙는다.
    스카이스캐너가 고른 도시만 오므로 가장 싼 도시가 빠져 있을 수 있다. 모든 도시의 최저가는 explore 로 본다 (같은 달 --month 를 주고, 왕복은 --round-trip, 직항만이면 --direct 도 함께 준다).

    예: baenggipyo skyscanner deals SEL --month 2027-01
    """
    month_value = parse_month(month, '--month')
    with handle_errors(SOURCE), SkyscannerClient() as client:
        [origin_place] = resolve_places(client, origin)
        result = get_deals(client, origin_place, month=month_value, round_trip=not one_way, direct=direct, limit=limit)
        emit(result, pretty, notes=result.notes)
