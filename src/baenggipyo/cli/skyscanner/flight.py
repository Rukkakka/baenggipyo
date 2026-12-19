"""`skyscanner flight` 명령."""

import typer

from baenggipyo.cli.common.options import (
    DEFAULT_OFFER_URLS,
    FlightIdArgument,
    OfferUrlsOption,
    PrettyOption,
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
from baenggipyo.providers.skyscanner.service.flight.constants import (
    DEFAULT_OFFER_LIMIT,
    MAX_OFFER_LIMIT,
)
from baenggipyo.providers.skyscanner.service.flight.detail import get_flight

from typing import Annotated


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
