"""어디든지 결과 모델 (`explore`)."""

from pydantic import Field

from baenggipyo.core.flight import (
    Destination,
    FlightModel,
    TripType,
)

from typing import Annotated


class NaverExploreResult(FlightModel):
    """`explore` 결과. 편도에는 여행 일수가 없어 `trip_days` 키를 뺀다 (해당 없음)."""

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
    returned: Annotated[
        int,
        Field(description='돌려준 목적지 수')
    ]
    destinations: Annotated[
        list[Destination],
        Field(description='목적지 (싼 순)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    def not_applicable_fields(self) -> frozenset[str]:
        return frozenset({'trip_days'}) if self.trip_type == '편도' else frozenset()
