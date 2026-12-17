"""달력 결과 모델 (`calendar`)."""

from pydantic import Field

from baenggipyo.core.flight import (
    CalendarDay,
    CheapestDays,
    FlightModel,
    TripType,
)

from typing import Annotated


class NaverCalendarResult(FlightModel):
    """`calendar` 결과. 세 모드가 있다: 달 조회(기본), 가는 날을 정한 조회(`--depart`), 전체 기간 조회(`--anytime`).

    해당 없는 키를 뺀다: 편도에는 `trip_days`, 가는 날을 정한 조회에는 `month`, 그 밖의 조회에는 `depart_date`.
    """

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
        Field(description='편도 또는 왕복')
    ]
    trip_days: Annotated[
        int | None,
        Field(description='왕복 여행 일수 (가는 날·오는 날 포함). 여행 일수를 정한 왕복일 때만 키가 있다')
    ] = None
    month: Annotated[
        str | None,
        Field(description='조회한 달 (YYYY-MM). 전체 기간(--anytime)이면 null, 가는 날을 정한 조회(--depart)면 키가 없다')
    ] = None
    depart_date: Annotated[
        str | None,
        Field(description='가는 날 (YYYY-MM-DD). 가는 날을 정한 조회(--depart)일 때만 키가 있다')
    ] = None
    direct: Annotated[
        bool,
        Field(description='직항만 찾았는지 (--direct). 날마다의 경유 횟수는 days[].stops')
    ]
    returned: Annotated[
        int,
        Field(description='값이 있는 날 수')
    ]
    cheapest_days: CheapestDays
    days: Annotated[
        list[CalendarDay],
        Field(description='날짜별 최저가 (값이 있는 날만). 달 조회는 날짜 순, 가는 날을 정한 조회는 오는 날 순, 전체 기간은 싼 순')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    def not_applicable_fields(self) -> frozenset[str]:
        omitted: set[str] = set()
        if self.trip_days is None:
            omitted.add('trip_days')
        if self.depart_date is None:
            omitted.add('depart_date')
        else:
            omitted.add('month')
        return frozenset(omitted)
