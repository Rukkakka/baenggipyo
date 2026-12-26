"""`skyscanner search destinations` 명령과 그 옵션 별칭."""

import typer

from baenggipyo.cli.common.options import (
    DirectOption,
    PrettyOption,
    parse_month,
    split_csv,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.skyscanner.common import SOURCE
from baenggipyo.cli.skyscanner.search.common import search_app
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.service.airport import (
    resolve_places,
)
from baenggipyo.providers.skyscanner.service.explore.constants import (
    EXPLORE_CONTINENTS,
    EXPLORE_DEFAULT_LIMIT,
    EXPLORE_MAX_LIMIT,
    EXPLORE_THEMES,
)
from baenggipyo.providers.skyscanner.service.explore.explore import explore

from typing import Annotated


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
    typer.Option('--price-max', min=0, help='성인 1인 지표 가격 상한 (원). --round-trip 이면 왕복 합계, --direct 면 직항 지표 가격에 건다. 지표 가격이 없는 도시는 남는다')
]


@search_app.command('destinations')
def destinations_command(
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

    도시마다 대륙(continent)과 테마(themes)가 붙고, --theme·--continent·--price-max 로 받은 결과를 거른다 (웹 어디든지 화면의 필터와 같은 기준).

    예: baenggipyo skyscanner search destinations SEL --month 2026-11 --round-trip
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
        emit(result, pretty)
