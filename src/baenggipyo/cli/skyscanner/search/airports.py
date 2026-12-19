"""`skyscanner search airports` 명령."""

from baenggipyo.cli.common.options import (
    AirportLimitOption,
    AirportQueryArgument,
    PrettyOption,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.skyscanner.common import SOURCE
from baenggipyo.cli.skyscanner.search.common import search_app
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.service.airport import (
    search_airports,
)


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
