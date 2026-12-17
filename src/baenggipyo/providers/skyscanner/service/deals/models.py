"""스카이스캐너 평소보다 싼 도시 결과 모델 (`deals`)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.flight import (
    FlightModel,
    TripType,
)

from typing import Annotated


class SkyscannerDeal(FlightModel):
    """평소보다 싼 도시 하나."""

    code: Annotated[
        str | None,
        Field(description='목적지 IATA 도시·공항 코드 (TYO, FUK). search flights 의 도착지로 넣을 수 있다. 모르면 null')
    ]
    city: Annotated[
        str | None,
        Field(description='도시 이름')
    ]
    country: Annotated[
        str | None,
        Field(description='나라 이름')
    ]
    indicative_price_per_adult_krw: Annotated[
        int,
        Field(description='그 달의 지표 가격 (원, 추정가. 성인 1명 기준, 왕복이면 왕복 합계). 그 달 최저가가 아니다 (explore 의 최저가와 다를 수 있다)')
    ]
    usual_price_per_adult_krw: Annotated[
        int | None,
        Field(description='스카이스캐너가 주는 평소 가격 (원). 모르면 null')
    ]
    cheaper_than_usual_per_adult_krw: Annotated[
        int | None,
        Field(description='평소 가격보다 얼마 싼지 (원, 성인 1명 기준). 스카이스캐너 웹이 "평소보다 더 저렴"으로 보여 주는 차이. 평소보다 쌀 때만 키가 있다')
    ] = None
    vibes: Annotated[
        list[str] | None,
        Field(description='스카이스캐너가 붙인 여행 분위기 태그 (food, beach, nightlife 등). 태그가 없으면 [], 응답에 태그 칸이 없으면(모름) null')
    ]

    def not_applicable_fields(self) -> frozenset[str]:
        # 평소 가격보다 싸지 않으면(같거나 비싸거나 평소 가격을 모르면) 해당 없음이라 키를 뺀다
        if self.cheaper_than_usual_per_adult_krw is None:
            return super().not_applicable_fields() | {'cheaper_than_usual_per_adult_krw'}
        return super().not_applicable_fields()


class SkyscannerDealsResult(BaseModel):
    """`deals` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='왕복 또는 편도')
    ]
    month: Annotated[
        str,
        Field(description='출발 달 (YYYY-MM)')
    ]
    direct: Annotated[
        bool,
        Field(description='직항만으로 물었는지')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 도시 수')
    ]
    destinations: Annotated[
        list[SkyscannerDeal],
        Field(description='스카이스캐너가 고른 도시를 지표 가격이 싼 순으로 (가장 싼 도시들을 고른 것이 아니다)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []
