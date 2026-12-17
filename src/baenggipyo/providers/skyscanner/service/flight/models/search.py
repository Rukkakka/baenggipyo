"""스카이스캐너 항공권 검색 결과 모델: 요약, 정차 횟수별 최저가, 검색 결과 (`search flights`)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from baenggipyo.core.flight import (
    SearchSummary,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    SkyscannerAlliance,
    SkyscannerFlightSort,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerItinerary,
)

from typing import (
    Annotated,
)


class SkyscannerStopPrice(BaseModel):
    """경유 횟수 한 칸의 최저가."""

    model_config = ConfigDict(
        extra='forbid',
    )

    stops: Annotated[
        int,
        Field(description='경유 횟수: 0 직항·1 1회·2 2회 이상 (--stops 값과 같다)')
    ]
    min_total_price_krw: Annotated[
        int | None,
        Field(description='그 칸의 최저가 (모든 승객 합계, 원). 그런 항공권은 있는데 스카이스캐너가 가격을 주지 않으면(0원 포함) null')
    ]


class SkyscannerSearchSummary(SearchSummary):
    """어떤 조건으로 찾았는지. 스카이스캐너가 준 항공권 수를 함께 준다."""

    total_count: Annotated[
        int,
        Field(description='스카이스캐너가 준 항공권 수 (조건을 걸기 전)')
    ]
    sort: Annotated[
        SkyscannerFlightSort,
        Field(description='결과 순서')
    ]
    stop_counts: Annotated[
        list[int],
        Field(description='경유 횟수 조건 (0 직항·1 1회·2 2회 이상). --stops 를 준 검색에만 키가 있다')
    ] = []
    max_duration_minutes: Annotated[
        int | None,
        Field(description='소요시간 상한 (분). --max-duration 을 준 검색에만 키가 있다')
    ] = None
    alliances: Annotated[
        list[SkyscannerAlliance],
        Field(description='항공 동맹 조건. --alliance 를 준 검색에만 키가 있다')
    ] = []
    excluded_layovers: Annotated[
        list[str],
        Field(description='뺀 경유 공항 코드. --exclude-layover 를 준 검색에만 키가 있다')
    ] = []
    min_prices_by_stops: Annotated[
        list[SkyscannerStopPrice] | None,
        Field(description='스카이스캐너가 준 경유 횟수별 최저가 (조건을 걸기 전 받은 결과 전체 기준, 모든 승객 합계). 웹 경유 필터 옆에 보이는 값. 그런 항공권이 없는 칸은 줄이 없다. 검색이 덜 끝났거나(받은 데까지만 센 값이라 줄이 없어도 그런 항공권이 없다는 뜻이 아니다) 응답에 없거나 일부 칸이 빠져 오면 null')
    ] = None
    child_ages: Annotated[
        list[int] | None,
        Field(description='아이마다의 나이. --child-age 로 준 검색에만 키가 있다')
    ] = None
    nearby_origin: Annotated[
        bool,
        Field(description='출발지 주변 공항도 함께 찾았는지. 켠 검색에만 키가 있다')
    ] = False
    nearby_destination: Annotated[
        bool,
        Field(description='도착지 주변 공항도 함께 찾았는지. 켠 검색에만 키가 있다')
    ] = False

    @model_serializer(mode='wrap')
    def drop_unused(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if not self.stop_counts:
            data.pop('stop_counts', None)
        if self.max_duration_minutes is None:
            data.pop('max_duration_minutes', None)
        if not self.alliances:
            data.pop('alliances', None)
        if not self.excluded_layovers:
            data.pop('excluded_layovers', None)
        if self.child_ages is None:
            data.pop('child_ages', None)
        if not self.nearby_origin:
            data.pop('nearby_origin', None)
        if not self.nearby_destination:
            data.pop('nearby_destination', None)
        return data


class SkyscannerFlightSearchResult(BaseModel):
    """`search flights` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

    search: Annotated[
        SkyscannerSearchSummary,
        Field(description='검색 조건')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 항공권 수')
    ]
    itineraries: Annotated[
        list[SkyscannerItinerary],
        Field(description='항공권')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []
