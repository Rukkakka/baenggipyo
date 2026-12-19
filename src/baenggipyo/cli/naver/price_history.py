"""네이버 `price-history`: 지난 60일 가격 변동 명령."""

import typer

from baenggipyo.cli.common.options import (
    CABIN_ALIASES,
    CabinOption,
    PrettyOption,
    ReturnOption,
    one_of,
    parse_legs,
)
from baenggipyo.cli.common.output import (
    emit,
    handle_errors,
)
from baenggipyo.cli.naver.common import (
    SOURCE,
    app,
)
from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import CABIN_CLASSES
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.service.airport import (
    resolve_legs,
    route_kind,
)
from baenggipyo.providers.naver.service.price_graph.price_graph import get_price_history

from typing import Annotated


@app.command('price-history')
def price_history_command(
    origin: Annotated[
        str,
        typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름')
    ],
    destination: Annotated[
        str,
        typer.Argument(help='도착 IATA 공항·도시 코드 또는 이름')
    ],
    depart: Annotated[
        str,
        typer.Option('--depart', help='가는 날 YYYY-MM-DD')
    ],
    return_: ReturnOption = None,
    cabin: CabinOption = '일반석',
    direct: Annotated[
        bool,
        typer.Option('--direct', help='직항만의 최저가로 본다')
    ] = False,
    pretty: PrettyOption = None,
) -> None:
    """같은 일정의 지난 60일 가격 변동 (요청: 공항 해석 입력마다 1회 + 조회 1회). 국제선 편도·왕복만.

    날짜마다 그날 네이버에서 이 일정을 검색했을 때의 최저가와 기간 평균을 준다 (성인 1인, 왕복이면 왕복 합계). 지금 살 수 있는
    가격이 아니다. 지금 가격은 search flights 로 확인하고, 이 값은 평소보다 싼지 비싼지 견주는 데 쓴다.

    예: baenggipyo naver price-history ICN NRT --depart 2026-12-17 --return 2026-12-21
    """
    raw_legs = parse_legs(origin, destination, depart, return_, None)
    cabin_value = one_of(cabin, CABIN_CLASSES, '--cabin', CABIN_ALIASES)
    with handle_errors(SOURCE), NaverClient() as client:
        legs = resolve_legs(client, raw_legs)
        if route_kind(legs) == 'domestic':
            # 웹 국제선 결과·상세 화면의 그래프만 확인했다 (2026-12-05). 국내선 화면에 같은 그래프가 있는지 보지 못해 내지 않는다
            raise BaenggipyoError(
                code='INVALID_ARGUMENT',
                message='가격 변동은 국제선만 봅니다',
                hint='국내선은 calendar 로 날짜별 최저가를 보세요',
            )
        result = get_price_history(client, legs, cabin=cabin_value, direct=direct)
        emit(result, pretty, notes=result.notes)
