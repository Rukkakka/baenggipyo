"""가격 변동 결과 모델 (`price-history`)."""

from pydantic import Field

from baenggipyo.core.flight import (
    CabinClass,
    FlightModel,
    TripType,
)

from typing import Annotated


class NaverPriceHistoryDay(FlightModel):
    """날짜 하나의 최저가."""

    date: Annotated[
        str,
        Field(description='검색한 날짜 (YYYY-MM-DD, 한국 날짜)')
    ]
    lowest_price_per_adult_krw: Annotated[
        int,
        Field(description='그날 네이버에서 이 일정을 검색한 결과의 최저가 (원, 성인 1인. 왕복이면 왕복 합계)')
    ]


class NaverPriceHistoryResult(FlightModel):
    """`price-history` 결과. 편도에는 오는 날이 없어 `return_date` 키를 뺀다 (해당 없음)."""

    origin: Annotated[
        str,
        Field(description='첫 구간 출발 코드')
    ]
    destination: Annotated[
        str,
        Field(description='첫 구간 도착 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도 또는 왕복')
    ]
    depart_date: Annotated[
        str,
        Field(description='가는 날 (YYYY-MM-DD)')
    ]
    return_date: Annotated[
        str | None,
        Field(description='오는 날 (YYYY-MM-DD). 왕복일 때만 키가 있다')
    ] = None
    cabin: Annotated[
        CabinClass,
        Field(description='좌석 등급')
    ]
    direct: Annotated[
        bool,
        Field(description='직항만의 최저가로 물었는지 (--direct)')
    ]
    period_days: Annotated[
        int,
        Field(description='지난 며칠을 보는지 (네이버 웹과 같은 60)')
    ]
    average_price_per_adult_krw: Annotated[
        int | None,
        Field(description='기간 평균 최저가 (원, 성인 1인. 왕복이면 왕복 합계). 네이버가 준 평균을 원 단위로 반올림했다. days 가격의 평균이 아니라 다를 수 있다. 모르면 null')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 날 수 (가격이 기록된 날)')
    ]
    days: Annotated[
        list[NaverPriceHistoryDay],
        Field(description='검색한 날짜별 최저가 (날짜 순). 가격이 기록된 날만 낸다 (기록이 없는 날은 없다)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    def not_applicable_fields(self) -> frozenset[str]:
        return frozenset({'return_date'}) if self.trip_type == '편도' else frozenset()
