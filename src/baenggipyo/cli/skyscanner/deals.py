"""`skyscanner deals` 명령."""

import typer

from baenggipyo.cli.common.options import (
    DirectOption,
    MonthOption,
    PrettyOption,
    parse_month,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.skyscanner.common import (
    SOURCE,
    app,
)
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.service.airport import (
    resolve_places,
)
from baenggipyo.providers.skyscanner.service.deals.constants import (
    DEALS_DEFAULT_LIMIT,
    DEALS_MAX_LIMIT,
)
from baenggipyo.providers.skyscanner.service.deals.deals import get_deals

from typing import Annotated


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
    스카이스캐너가 고른 도시만 오므로 가장 싼 도시가 빠져 있을 수 있다. 더 많은 도시(출발지마다 최대 약 200곳)의 최저가는 search destinations 로 본다 (같은 달 --month 를 주고, 왕복은 --round-trip, 직항만이면 --direct 도 함께 준다).

    예: baenggipyo skyscanner deals SEL --month 2027-01
    """
    month_value = parse_month(month, '--month')
    with handle_errors(SOURCE), SkyscannerClient() as client:
        [origin_place] = resolve_places(client, origin)
        result = get_deals(client, origin_place, month=month_value, round_trip=not one_way, direct=direct, limit=limit)
        emit(result, pretty)
