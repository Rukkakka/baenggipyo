"""네이버 `calendar`: 날짜별 최저가 명령."""

import typer

from baenggipyo.cli.common.options import (
    DirectOption,
    MonthOption,
    PrettyOption,
    TripDaysOption,
    parse_date,
    parse_month,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.naver.common import (
    SOURCE,
    app,
)
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    resolve_locations,
)
from baenggipyo.providers.naver.service.calendar.calendar import get_calendar
from baenggipyo.providers.naver.service.calendar.constants import (
    CALENDAR_ANYTIME_DEFAULT_LIMIT,
    CALENDAR_ANYTIME_MAX_LIMIT,
)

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
