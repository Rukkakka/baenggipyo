"""스카이스캐너 어디든지 결과 모델 (`explore`)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from baenggipyo.core.flight import (
    Destination,
    TripType,
)
from baenggipyo.providers.skyscanner.service.explore.constants import (
    SkyscannerContinent,
    SkyscannerTheme,
)

from typing import (
    Annotated,
)


class SkyscannerDestination(Destination):
    """스카이스캐너 목적지. IATA 코드를 주지 않아 `code` 는 null 이고, 스카이스캐너 도시 코드를 `sky_code` 로 따로 준다.

    도시 코드(CJUA·CYNT·JHSG)는 IATA 와 꼴이 비슷해 `code` 에 두면 IATA 로 읽혀 검색에 그대로 들어간다. 스카이스캐너 'CJUA'(제주)
    자동완성은 청주·청두를 돌려줘 엉뚱한 곳을 권하게 된다 (2026-10-20 실측). 규칙으로 IATA 를 만들지도 않는다 (CYNT 는 옌타이 YNT).
    """

    sky_code: Annotated[
        str | None,
        Field(description='스카이스캐너 도시 코드 (예: CJUA). IATA 가 아니라 검색에 쓸 수 없다. 모르면 null')
    ] = None
    continent: Annotated[
        str | None,
        Field(description='대륙 이름 (스카이스캐너가 준 그대로. 예: 아시아. 스카이스캐너가 이름을 비워 주면 --continent 옵션 낱말). 모르면 null')
    ] = None
    themes: Annotated[
        list[str] | None,
        Field(description='스카이스캐너가 이 도시에 붙인 테마 (웹 어디든지 화면의 테마 칩 이름 그대로. 예: 해변, 맛있는 음식. 스카이스캐너가 이름을 비워 주면 --theme 옵션 낱말이나 스카이스캐너 테마 ID). 없으면 [], 응답에 테마 묶음이 없으면(모름) null. --theme 으로 거른다')
    ] = None


class SkyscannerExploreResult(BaseModel):
    """`explore` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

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
        Field(description='출발 달 (YYYY-MM). 주지 않았으면 언제든')
    ] = None
    themes: Annotated[
        list[SkyscannerTheme],
        Field(description='고른 테마 (모두에 드는 도시만). 준 검색에만 키가 있다')
    ] = []
    continents: Annotated[
        list[SkyscannerContinent],
        Field(description='고른 대륙 (그 가운데 하나에 드는 도시). 준 검색에만 키가 있다')
    ] = []
    max_price_krw: Annotated[
        int | None,
        Field(description='고른 가격 상한 (원, 성인 1인 지표 가격. --round-trip 이면 왕복 합계, --direct 면 직항 지표 가격에 건다). 준 검색에만 키가 있다')
    ] = None
    returned: Annotated[
        int,
        Field(description='돌려준 목적지 수')
    ]
    destinations: Annotated[
        list[SkyscannerDestination],
        Field(description='목적지 (싼 순, 가격을 모르는 도시는 맨 뒤)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    @model_serializer(mode='wrap')
    def drop_unused(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if not self.themes:
            data.pop('themes', None)
        if not self.continents:
            data.pop('continents', None)
        if self.max_price_krw is None:
            data.pop('max_price_krw', None)
        return data
