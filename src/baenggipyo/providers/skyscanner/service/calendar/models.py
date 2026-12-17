"""스카이스캐너 달력 결과 모델 (`calendar`)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.flight import (
    CalendarDay,
    CheapestDays,
    TripType,
)

from typing import (
    Annotated,
)


class SkyscannerCalendarResult(BaseModel):
    """`calendar` 결과 (편도만)."""

    model_config = ConfigDict(
        extra='forbid',
    )

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    destination: Annotated[
        str,
        Field(description='도착 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도 (스카이스캐너 달력은 편도만)')
    ] = '편도'
    month: Annotated[
        str,
        Field(description='조회한 달 (YYYY-MM)')
    ]
    returned: Annotated[
        int,
        Field(description='값이 있는 날 수')
    ]
    cheapest_days: CheapestDays
    days: Annotated[
        list[CalendarDay],
        Field(description='날짜별 추정 최저가와 가격 등급(`price_level`) (값이 있는 날만, 날짜 순)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []
