"""어디든지 결과 모델 (`search destinations`)."""

from pydantic import Field

from baenggipyo.core.flight import (
    Destination,
    FlightModel,
    TripType,
)
from baenggipyo.core.result import PageFields

from typing import Annotated


class NaverExploreResult(PageFields, FlightModel):
    """`search destinations` 결과. 편도에는 여행 일수가 없어 `trip_days` 키를 뺀다 (해당 없음)."""

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도 또는 왕복')
    ]
    month: Annotated[
        str | None,
        Field(description='출발 달 (YYYY-MM). 주지 않았으면 null')
    ] = None
    trip_days: Annotated[
        int | None,
        Field(description='왕복 여행 일수. 왕복일 때만 키가 있다')
    ] = None
    items: Annotated[
        list[Destination],
        Field(description='목적지 (싼 순)')
    ]

    def not_applicable_fields(self) -> frozenset[str]:
        return frozenset({'trip_days'}) if self.trip_type == '편도' else frozenset()
