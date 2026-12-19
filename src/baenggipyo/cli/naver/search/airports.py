"""네이버 `search airports`: 공항·도시 코드 찾기 명령."""

from baenggipyo.cli.common.options import (
    AirportLimitOption,
    AirportQueryArgument,
    PrettyOption,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.naver.common import SOURCE
from baenggipyo.cli.naver.search.common import search_app
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    search_airports,
)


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
