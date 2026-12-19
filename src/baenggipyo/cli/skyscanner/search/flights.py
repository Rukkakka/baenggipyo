"""`skyscanner search flights` 명령과 그 옵션 별칭."""

import re

import typer

from baenggipyo.cli.common.options import (
    CABIN_ALIASES,
    MAX_DURATION_MAX_HOURS,
    MAX_DURATION_MIN_HOURS,
    MAX_PASSENGERS,
    SORT_ALIASES,
    AirlineOption,
    BriefOption,
    CabinOption,
    ChildrenOption,
    DepartOption,
    DepartTimeOption,
    DestinationArgument,
    DirectOption,
    InfantsOption,
    LegOption,
    OriginArgument,
    PrettyOption,
    ReturnOption,
    ReturnTimeOption,
    one_of,
    parse_airlines,
    parse_leg_hours,
    parse_legs,
    parse_max_duration_minutes,
    parse_stop_counts,
    split_csv,
    validate_passengers,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.skyscanner.common import SOURCE
from baenggipyo.cli.skyscanner.search.common import search_app
from baenggipyo.core.flight import CABIN_CLASSES
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.common import MAX_ADULTS
from baenggipyo.providers.skyscanner.service.airport import (
    resolve_legs,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    ALLIANCE_NAME_KEYS,
    ALLIANCES,
    DEFAULT_LIMIT,
    FLIGHT_SORTS,
    MAX_LIMIT,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
)
from baenggipyo.providers.skyscanner.service.flight.search import search_flights

from typing import Annotated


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


def _parse_child_ages(values: list[str] | None) -> list[int] | None:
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


def _parse_layovers(values: list[str] | None) -> list[str]:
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
    child_ages = _parse_child_ages(child_age)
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
            excluded_layovers=_parse_layovers(exclude_layover),
            depart_hours=depart_hours,
            return_hours=return_hours,
        )
        legs = resolve_legs(client, raw_legs)
        result = search_flights(client, legs, conditions=conditions, sort=sort_by, limit=limit)
        emit(result, pretty, notes=result.notes, brief=brief)
