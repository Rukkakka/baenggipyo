"""네이버 `search flights`: 항공권 검색 명령과 그 명령만 쓰는 옵션."""

import typer

from baenggipyo.cli.common.options import (
    CABIN_ALIASES,
    MAX_DURATION_MAX_HOURS,
    MAX_DURATION_MIN_HOURS,
    SORT_ALIASES,
    AdultsOption,
    AirlineOption,
    BriefOption,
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
    validate_passengers,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.naver.common import (
    SOURCE,
    CardOption,
)
from baenggipyo.cli.naver.search.common import search_app
from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import CABIN_CLASSES
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    resolve_legs,
    route_kind,
)
from baenggipyo.providers.naver.service.common.constants import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    NEXT_TTL_MINUTES,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
)
from baenggipyo.providers.naver.service.common.search import (
    check_next_shape,
    trip_type_of,
)
from baenggipyo.providers.naver.service.domestic.search import search_domestic_flights
from baenggipyo.providers.naver.service.flight.constants import FLIGHT_SORTS
from baenggipyo.providers.naver.service.flight.search import search_flights

from typing import Annotated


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

NextOption = Annotated[
    str | None,
    typer.Option(
        '--next',
        help=f'앞 검색 결과의 next 값 (국내선 왕복은 legs[].next). 처음 검색과 같은 조건으로 주면 다음 묶음을 받는다 (처음 검색 뒤 약 {NEXT_TTL_MINUTES}분 안). '
        '--sort 합계 와는 함께 쓸 수 없다',
        show_default=False,
    ),
]

RETURN_SORTS: tuple[str, ...] = ('오는편출발시각', '오는편소요시간')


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
        typer.Option('--limit', min=1, max=MAX_LIMIT, help='돌려줄 항공권 수 (국내선 왕복은 방향마다)')
    ] = DEFAULT_LIMIT,
    next_page: NextOption = None,
    brief: BriefOption = True,
    pretty: PrettyOption = None,
) -> None:
    """편도·왕복·다구간 항공권 (요청: 공항 해석 입력마다 1회 + 판매처 이름 1회 + 검색 1~2회(국내선 같은 날 왕복은 1회 더), 국제선 10~20초·국내선 수 초).

    대표 가격(price_per_adult_krw, total_price_krw)은 어떤 결제수단으로도 받을 수 있는 운임의 최저가다. 이벤트 할인이 있으면 할인
    뒤 가격이고 할인 전 정가는 regular_* (--full) 로 준다. 특정 카드로만 받는 더 싼 가격은 --card 를 줄 때만 card_discount_* 로 따로
    준다. 국내선 왕복(김포↔제주 등)은 결과 모양이 다르다: items 대신 가는 편·오는 편
    목록(legs[])에서 하나씩 고른다. 국내선 다구간과 국내·국제가 섞인 노선은 찾지 않는다.
    --stops·--max-duration·--min-price·--max-price·--same-airline 은 네이버 서버가 거르는 국제선 조건이다.

    예: baenggipyo naver search flights ICN NRT --depart 2026-11-15 --return 2026-11-20
    """
    # 셸 복사로 앞뒤 공백·개행이 붙어 올 수 있다 (빈 글자는 모양 검사가 그대로 막는다)
    if next_page is not None:
        next_page = next_page.strip()
    raw_legs = parse_legs(origin, destination, depart, return_, leg)
    hours = parse_leg_hours(raw_legs, depart_time, return_time)
    sort_by = one_of(sort, FLIGHT_SORTS, '--sort', SORT_ALIASES) if sort is not None else None
    stop_counts = parse_stop_counts(stops, direct=direct)
    if min_price is not None and max_price is not None and min_price > max_price:
        raise typer.BadParameter('--min-price 가 --max-price 보다 큽니다', param_hint='--min-price')
    max_duration_minutes = parse_max_duration_minutes(max_duration)
    if desc and sort_by == '합계':
        raise typer.BadParameter('--desc 는 --sort 합계 와 함께 쓸 수 없습니다', param_hint='--desc')
    if next_page is not None and sort_by == '합계':
        raise typer.BadParameter('--next 는 --sort 합계 와 함께 쓸 수 없습니다', param_hint='--next')
    if sort_by in RETURN_SORTS and len(raw_legs) != 2:
        raise typer.BadParameter('오는 편 정렬은 왕복에만 씁니다', param_hint='--sort')
    with handle_errors(SOURCE), NaverClient() as client:
        # 값의 모양은 공항 해석 요청(입력마다 1회) 전에 막는다. NaverClient() 는 만들 때 요청을 보내지 않는다 (브라우저는 첫 요청 때 뜬다)
        if next_page is not None:
            check_next_shape(next_page)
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
            domestic = search_domestic_flights(client, legs, conditions=conditions, sort=sort_by, limit=limit, next_page=next_page)
            emit(domestic, pretty, brief=brief)
            return
        if sort_by in RETURN_SORTS and trip_type_of(legs) != '왕복':
            # 구간이 둘이어도 왕복이 아닐 수 있다 (--leg ICN-NRT-… --leg KIX-ICN-… 는 다구간). 오는 편은 왕복에만 있다
            raise BaenggipyoError(
                code='INVALID_ARGUMENT',
                message='오는 편 정렬은 왕복에만 씁니다',
                hint='--return 으로 왕복을 찾거나 --sort 를 가격·출발시각·소요시간으로 바꾸세요',
            )
        result = search_flights(client, legs, conditions=conditions, sort=sort_by or '가격', limit=limit, descending=desc, next_page=next_page)
        emit(result, pretty, brief=brief)
