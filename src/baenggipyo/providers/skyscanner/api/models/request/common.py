"""두 기능 이상이 쓰는 요청 모델: 검색 API(`radar/api/v2/web-unified-search`)는 항공권 검색과 어디든지가 같이 쓴다."""

from pydantic import Field

from baenggipyo.core.schema import RequestModel

from typing import (
    Annotated,
    Literal,
)


SkyscannerCabinClass = Literal['ECONOMY', 'PREMIUM_ECONOMY', 'BUSINESS', 'FIRST']

MARKET: str = 'KR'
LOCALE: str = 'ko-KR'
CURRENCY: str = 'KRW'
# 스카이스캐너 요청 모델의 승객 유형별 상한. CLI 의 합계 상한(cli/common/options.py)·다른 소스와 값만 같고 뜻이 달라 일부러 따로 둔다
MAX_PASSENGERS: int = 9
# 성인 수 상한. 웹 승객 선택의 상한이고, 9명이면 서버가 0건을 준다 (2026-11-27)
MAX_ADULTS: int = 8


class SkyscannerPlaceModel(RequestModel):
    """구간의 출발·도착. 장소는 엔티티 ID(`GeoId`)로, 어디든지는 `{"@type": "everywhere"}` 로 보낸다."""

    type: Annotated[
        Literal['entity', 'everywhere'],
        Field(description='entity 또는 everywhere', alias='@type')
    ]
    entity_id: Annotated[
        str | None,
        Field(pattern=r'^\d+$', description='엔티티 ID (예: 인천 95673659)', alias='entityId')
    ] = None


class SkyscannerDateModel(RequestModel):
    """구간의 날짜. 어디든지는 달(`month`)이나 언제든(`anytime`)으로 보낸다."""

    type: Annotated[
        Literal['date', 'month', 'anytime'],
        Field(description='date, month, anytime', alias='@type')
    ]
    year: Annotated[
        str | None,
        Field(pattern=r'^\d{4}$', description='연도')
    ] = None
    month: Annotated[
        str | None,
        Field(pattern=r'^\d{2}$', description='월 (두 자리)')
    ] = None
    day: Annotated[
        str | None,
        Field(pattern=r'^\d{2}$', description='일 (두 자리, date 만)')
    ] = None


class SkyscannerSearchLegModel(RequestModel):
    """구간 하나."""

    leg_origin: Annotated[
        SkyscannerPlaceModel,
        Field(description='출발', alias='legOrigin')
    ]
    leg_destination: Annotated[
        SkyscannerPlaceModel,
        Field(description='도착', alias='legDestination')
    ]
    dates: Annotated[
        SkyscannerDateModel,
        Field(description='날짜')
    ]


class SkyscannerRadarOptionsModel(RequestModel):
    """검색 옵션. 웹 검색 폼의 "주변 공항 추가" 체크박스(출발·도착 따로)다. 켠 쪽만 true 로 보내고 끈 쪽은 키를 뺀다 (웹 FlightsDayView 번들).
    어디든지는 받을 목적지 수(`maxDestinations`)도 여기에 넣는다."""

    include_origin_nearby_airports: Annotated[
        bool | None,
        Field(description='출발지 주변 공항도 함께 찾을지. 웹은 켰을 때만 true 로 보내고 끄면 키를 뺀다', alias='includeOriginNearbyAirports')
    ] = None
    include_destination_nearby_airports: Annotated[
        bool | None,
        Field(description='도착지 주변 공항도 함께 찾을지. 웹은 켰을 때만 true 로 보내고 끄면 키를 뺀다', alias='includeDestinationNearbyAirports')
    ] = None
    max_destinations: Annotated[
        int | None,
        Field(ge=1, description='어디든지에서 받을 목적지 수 (광고 포함 결과 수). 빼면 서버 기본 100, 웹 어디든지 화면은 110, 서버 최대 200 (2026-12-19 실측)', alias='maxDestinations')
    ] = None


class SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel(RequestModel):
    """`POST /g/radar/api/v2/web-unified-search/` 본문 (사이트 FlightsDayView 번들과 같은 모양)."""

    cabin_class: Annotated[
        SkyscannerCabinClass,
        Field(description='좌석 등급', alias='cabinClass')
    ] = 'ECONOMY'
    child_ages: Annotated[
        list[int],
        Field(description='아이마다의 나이 0~17 (유아는 0~1)', alias='childAges')
    ] = []
    adults: Annotated[
        int,
        Field(ge=1, le=MAX_ADULTS, description='성인 수')
    ] = 1
    legs: Annotated[
        list[SkyscannerSearchLegModel],
        Field(min_length=1, description='구간 (편도 1, 왕복 2, 다구간 여럿)')
    ]
    options: Annotated[
        SkyscannerRadarOptionsModel | None,
        Field(description='검색 옵션. 주변 공항을 켰을 때나 어디든지(목적지 수)일 때만 보낸다')
    ] = None
    target_geo_level: Annotated[
        Literal['city'] | None,
        Field(description='어디든지 결과 단위. city 면 도시, 없으면 나라', alias='targetGeoLevel')
    ] = None


class SkyscannerRadarWebUnifiedSearchPollV2RequestParameterModel(RequestModel):
    """`GET /g/radar/api/v2/web-unified-search/{sessionId}` 경로 파라미터."""

    session_id: Annotated[
        str,
        Field(min_length=1, exclude=True, description='검색 POST 응답의 context.sessionId', alias='sessionId')
    ]
