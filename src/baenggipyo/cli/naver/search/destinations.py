"""네이버 `search destinations`: 목적지별 최저가 명령."""

import typer

from baenggipyo.cli.common.options import (
    DirectOption,
    PrettyOption,
    TripDaysOption,
    parse_countries,
    parse_month,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.naver.common import SOURCE
from baenggipyo.cli.naver.search.common import search_app
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    resolve_locations,
)
from baenggipyo.providers.naver.service.explore.constants import (
    EXPLORE_DEFAULT_LIMIT,
    EXPLORE_MAX_LIMIT,
)
from baenggipyo.providers.naver.service.explore.explore import explore

from typing import Annotated


@search_app.command('destinations')
def destinations_command(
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

    예: baenggipyo naver search destinations SEL --month 2026-11 --trip-days 4 --country JP
    """
    month_value = parse_month(month, '--month') if month is not None else None
    countries = parse_countries(country)
    with handle_errors(SOURCE), NaverClient() as client:
        [origin_location] = resolve_locations(client, origin)
        result = explore(
            client, origin_location.code, month=month_value, trip_days=trip_days, direct=direct, countries=countries, limit=limit,
        )
        emit(result, pretty)
