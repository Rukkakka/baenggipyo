"""네이버 `flight`: 항공권 판매처별 가격·예약 링크 명령."""

import typer

from baenggipyo.cli.common.options import (
    DEFAULT_OFFER_URLS,
    OfferUrlsOption,
    PrettyOption,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.naver.common import (
    SOURCE,
    CardOption,
    app,
)
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.common.constants import (
    DEFAULT_OFFER_LIMIT,
    MAX_OFFER_LIMIT,
)
from baenggipyo.providers.naver.service.domestic.detail import (
    get_domestic_flights,
    is_domestic_flight_id,
)
from baenggipyo.providers.naver.service.flight.detail import get_flight

from typing import Annotated


@app.command('flight')
def flight_command(
    flight_ids: Annotated[
        list[str],
        typer.Argument(metavar='flight_id...', help='search flights 결과의 id. 국내선 왕복은 가는 편·오는 편 id 를 함께 준다')
    ],
    limit: Annotated[
        int,
        typer.Option('--limit', min=1, max=MAX_OFFER_LIMIT, help='판매처 운임 수 (국제선은 네이버 순서: 광고 운임, 모든 결제수단 운임, 결제수단 조건 운임 차례. 국내선은 싼 순이고 광고 운임은 뒤. 대표 가격 운임과 가장 싼 운임은 늘 포함)')
    ] = DEFAULT_OFFER_LIMIT,
    offer_urls: OfferUrlsOption = DEFAULT_OFFER_URLS,
    card: CardOption = False,
    pretty: PrettyOption = None,
) -> None:
    """항공권의 판매처별 가격과 예약 링크 (요청 2~4회, 국제선은 판매처 운임 조건 조회가 출력 운임 수(--limit)까지 더해진다. 검색 뒤 15분이 지났으면 같은 조건으로 다시 검색한다).

    국제선은 id 하나, 국내선은 편 하나(편도) 또는 가는 편·오는 편 둘(왕복 예약 가격)을 받는다.
    국제선은 출력하는 판매처 운임의 운임 조건(수하물·환불)을 판매처·조회 주소마다 한 번씩, 많아야 --limit 회(기본 10) 더 묻는다.

    예: baenggipyo naver flight Y-100-0-ICNaNRTa20261115~20261115ICNNRTZE0605
    """
    domestic = [is_domestic_flight_id(value) for value in flight_ids]
    if any(domestic) and not all(domestic):
        raise typer.BadParameter('국내선 id 와 국제선 id 를 함께 줄 수 없습니다', param_hint='flight_id')
    if not any(domestic) and len(flight_ids) != 1:
        raise typer.BadParameter('국제선은 id 를 하나만 줍니다', param_hint='flight_id')
    if len(flight_ids) > 2:
        raise typer.BadParameter('국내선은 가는 편·오는 편 id 를 두 개까지 줍니다', param_hint='flight_id')
    with handle_errors(SOURCE), NaverClient() as client:
        if all(domestic):
            booking, booking_notes = get_domestic_flights(client, flight_ids, offer_limit=limit, url_limit=offer_urls)
            emit(booking, pretty, notes=booking_notes)
            return
        detail, notes = get_flight(client, flight_ids[0], offer_limit=limit, url_limit=offer_urls, card_benefit=card)
        emit(detail, pretty, notes=notes)
