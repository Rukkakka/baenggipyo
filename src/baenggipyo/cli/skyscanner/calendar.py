"""`skyscanner calendar` 명령."""

import typer

from baenggipyo.cli.common.options import (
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
from baenggipyo.providers.skyscanner.service.calendar.calendar import get_calendar

from typing import Annotated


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
