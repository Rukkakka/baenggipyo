from pydantic import Field

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.skyscanner.api.models.request.common import (
    CURRENCY,
    LOCALE,
    MARKET,
)

from typing import Annotated


class SkyscannerDealsEntityModel(RequestModel):
    """출발지. 도시·공항 엔티티 ID 를 모두 받는다 (2026-12-12 서울 27538638, 인천 95673659 실측)."""

    travel_entity_id: Annotated[
        str,
        Field(pattern=r'^\d+$', description='엔티티 ID', alias='travelEntityId')
    ]


class SkyscannerDealsMonthModel(RequestModel):
    """달 하나. 웹은 날짜 칸을 늘 0 으로 보낸다."""

    year: Annotated[
        int,
        Field(description='연')
    ]
    month: Annotated[
        int,
        Field(ge=1, le=12, description='월')
    ]
    day: Annotated[
        int,
        Field(description='웹이 늘 0 으로 보낸다 (달 전체)')
    ] = 0


class SkyscannerDealsOptionsModel(RequestModel):
    direct: Annotated[
        bool,
        Field(description='직항만')
    ] = False


class SkyscannerDealsLocalisationModel(RequestModel):
    locale: Annotated[
        str,
        Field(description='로캘')
    ] = LOCALE
    market: Annotated[
        str,
        Field(description='시장')
    ] = MARKET
    currency: Annotated[
        str,
        Field(description='통화')
    ] = CURRENCY


class SkyscannerExplorePricingServiceSuggestedDestinationsV1alphaRequestPayloadModel(RequestModel):
    """`POST /g/explore-pricing-service/v1alpha/suggested-destinations` 본문. 웹 첫 화면 '더 저렴한 항공권' 카드가 보내는 것과 같다.

    웹(`HomepageDealsRail`, 2026-12-11)은 `{origin: {travelEntityId}, departureDate: {year, month, day: 0}, returnDate: {year, month, day: 0}(왕복일 때만),
    options: {direct}, limit: 6, localisation: {locale, market, currency}}` 를 헤더 없이 보낸다. 왕복이면 `returnDate` 를 가는 달과 같은 연·월로 보내고
    편도면 뺀다. `preferenceLocations` 는 웹이 로그인·최근 검색에서 채우는 값이라 보내지 않는다.
    """

    origin: SkyscannerDealsEntityModel
    departure_date: Annotated[
        SkyscannerDealsMonthModel,
        Field(description='가는 달', alias='departureDate')
    ]
    return_date: Annotated[
        SkyscannerDealsMonthModel | None,
        Field(description='왕복이면 가는 달과 같은 연·월. 편도면 뺀다', alias='returnDate')
    ] = None
    options: Annotated[
        SkyscannerDealsOptionsModel,
        Field(description='직항 여부')
    ] = Field(default_factory=SkyscannerDealsOptionsModel)
    limit: Annotated[
        int,
        Field(ge=1, description='받을 도시 수. 웹은 늘 6')
    ] = 6
    localisation: Annotated[
        SkyscannerDealsLocalisationModel,
        Field(description='시장·통화·로캘')
    ] = Field(default_factory=SkyscannerDealsLocalisationModel)
