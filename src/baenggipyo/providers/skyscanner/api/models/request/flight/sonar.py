from pydantic import Field

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.skyscanner.api.models.request.common import (
    CURRENCY,
    LOCALE,
    MARKET,
    SkyscannerCabinClass,
)

from typing import Annotated


class SkyscannerSonarDateModel(RequestModel):
    """구간의 날짜. radar 와 달리 `@type` 없이 정수 연·월·일로 보낸다."""

    year: Annotated[
        int,
        Field(ge=2000, le=2100, description='연도')
    ]
    month: Annotated[
        int,
        Field(ge=1, le=12, description='월')
    ]
    day: Annotated[
        int,
        Field(ge=1, le=31, description='일')
    ]


class SkyscannerSonarLegModel(RequestModel):
    """항공권 구간 하나."""

    origin_entity_id: Annotated[
        str,
        Field(pattern=r'^\d+$', description='출발 엔티티 ID (예: 인천 95673659)', alias='originEntityId')
    ]
    add_alternative_origins: Annotated[
        bool | None,
        Field(description='검색이 출발지 주변 공항을 켰는지. 웹은 구간마다 검색의 값을 붙인다. 주변 공항을 켠 검색의 항공권에만 보낸다', alias='addAlternativeOrigins')
    ] = None
    destination_entity_id: Annotated[
        str,
        Field(pattern=r'^\d+$', description='도착 엔티티 ID', alias='destinationEntityId')
    ]
    add_alternative_destinations: Annotated[
        bool | None,
        Field(description='검색이 도착지 주변 공항을 켰는지 (출발 쪽과 같다)', alias='addAlternativeDestinations')
    ] = None
    date: Annotated[
        SkyscannerSonarDateModel,
        Field(description='출발 날짜')
    ]


class SkyscannerSonarSearchRequestDetailsModel(RequestModel):
    """항공권을 찾은 검색 조건. radar 검색 요청과 같은 값을 넣는다."""

    adults: Annotated[
        int,
        Field(ge=1, description='성인 수')
    ] = 1
    child_ages: Annotated[
        list[int],
        Field(description='아이마다의 나이 0~17 (유아는 0~1)', alias='childAges')
    ] = []
    cabin_class: Annotated[
        SkyscannerCabinClass,
        Field(description='좌석 등급', alias='cabinClass')
    ] = 'ECONOMY'
    legs: Annotated[
        list[SkyscannerSonarLegModel],
        Field(min_length=1, description='구간 (편도 1, 왕복 2, 다구간 여럿)')
    ]


class SkyscannerSonarOptionsModel(RequestModel):
    """상세 조회 옵션."""

    enable_linked_itineraries: Annotated[
        bool,
        Field(
            description='공동운항편을 다른 편명으로 파는 운임도 받을지. 다른 항공권으로 오지 않고 같은 `pricingOptions` 안의 운임에 `linkedItinerary` 표시로 온다. 웹은 true 로 보낸다',
            alias='enableLinkedItineraries',
        )
    ] = True


class SkyscannerSonarUserPreferencesModel(RequestModel):
    """시장·통화·로캘. sonar 는 radar 와 달리 헤더가 아니라 본문으로 받는다."""

    market: Annotated[
        str,
        Field(description='시장')
    ] = MARKET
    currency_code: Annotated[
        str,
        Field(description='통화', alias='currencyCode')
    ] = CURRENCY
    locale: Annotated[
        str,
        Field(description='로캘')
    ] = LOCALE


class SkyscannerSonarItineraryDetailsV3RequestPayloadModel(RequestModel):
    """`POST /g/sonar/v3/itinerary/details` 본문 (웹 상세 패널과 같은 키·순서).

    `searchSessionId` 는 항공권을 찾은 radar 검색의 세션 ID 라 출력에 내지 않는다. 빼고 보내도 판매처가 왔지만 (2026-11-29) 웹이 보내므로 보낸다.
    """

    itinerary_id: Annotated[
        str,
        Field(min_length=1, description='항공권 ID (radar 결과의 id 그대로, 왕복은 여정 ID 를 |로 이은 값)', alias='itineraryId')
    ]
    search_session_id: Annotated[
        str | None,
        Field(description='항공권을 찾은 radar 검색의 context.sessionId. 없으면 키를 뺀다', alias='searchSessionId')
    ] = None
    features_enabled: Annotated[
        list[str],
        Field(description='웹이 늘 보내는 기능 표시', alias='featuresEnabled')
    ] = ['FEATURES_ENABLED_LEGACY_PLACES']
    options: Annotated[
        SkyscannerSonarOptionsModel,
        Field(description='옵션')
    ] = Field(default_factory=SkyscannerSonarOptionsModel)
    search_request_details: Annotated[
        SkyscannerSonarSearchRequestDetailsModel,
        Field(description='항공권을 찾은 검색 조건', alias='searchRequestDetails')
    ]
    user_preferences: Annotated[
        SkyscannerSonarUserPreferencesModel,
        Field(description='시장·통화·로캘', alias='userPreferences')
    ] = Field(default_factory=SkyscannerSonarUserPreferencesModel)


class SkyscannerSonarItineraryDetailsPollV3RequestPayloadModel(RequestModel):
    """`POST /g/sonar/v3/itinerary/details/poll` 본문. 상세 응답의 `bookingSessionId` 로 이어 받는다."""

    itinerary_id: Annotated[
        str,
        Field(min_length=1, description='상세 요청과 같은 항공권 ID', alias='itineraryId')
    ]
    booking_session_id: Annotated[
        str,
        Field(min_length=1, description='상세 응답의 bookingSessionId (세션 값이라 출력에 내지 않는다)', alias='bookingSessionId')
    ]
    features_enabled: Annotated[
        list[str],
        Field(description='웹이 늘 보내는 기능 표시', alias='featuresEnabled')
    ] = ['FEATURES_ENABLED_LEGACY_PLACES']
    options: Annotated[
        SkyscannerSonarOptionsModel,
        Field(description='옵션')
    ] = Field(default_factory=SkyscannerSonarOptionsModel)
