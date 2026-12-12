from pydantic import Field

from baenggipyo.core.schema import ResponseModel

from typing import Annotated


class SkyscannerDealsPriceModel(ResponseModel):
    """금액. `unit` 이 `UNIT_WHOLE` 이면 `amount` 는 원 단위다."""

    currency_code: Annotated[
        str | None,
        Field(description='통화 (요청한 KRW)', alias='currencyCode')
    ] = None
    amount: Annotated[
        str | int | float | None,
        Field(description='금액. 실측은 글자로 왔다 ("319509"). 숫자로 와도 받는다 (`SkyscannerSonarPriceModel.amount` 와 같은 선언)')
    ] = None
    unit: Annotated[
        str | None,
        Field(description='금액 단위 (UNIT_WHOLE 이면 원 단위)')
    ] = None


class SkyscannerDealsPlaceModel(ResponseModel):
    entity_id: Annotated[
        str | None,
        Field(description='엔티티 ID', alias='entityId')
    ] = None
    name: Annotated[
        str | None,
        Field(description='도시 이름')
    ] = None
    iata_code: Annotated[
        str | None,
        Field(description='IATA 도시·공항 코드 (TYO, FUK)', alias='iataCode')
    ] = None


class SkyscannerDealsVibeModel(ResponseModel):
    tag_id: Annotated[
        str | None,
        Field(description='분위기 태그 (tag_food, tag_beach 등)', alias='tagId')
    ] = None


class SkyscannerDealsDestinationModel(ResponseModel):
    """추천 도시 하나."""

    destination: SkyscannerDealsPlaceModel | None = None
    country_name: Annotated[
        str | None,
        Field(description='나라 이름', alias='countryName')
    ] = None
    indicative_price: Annotated[
        SkyscannerDealsPriceModel | None,
        Field(description='그 달의 지표 가격 (추정가)', alias='indicativePrice')
    ] = None
    usual_price: Annotated[
        SkyscannerDealsPriceModel | None,
        Field(description='평소 가격', alias='usualPrice')
    ] = None
    vibes: Annotated[
        list[SkyscannerDealsVibeModel | None] | None,
        Field(description='여행 분위기 태그')
    ] = None


class SkyscannerExplorePricingServiceSuggestedDestinationsV1alphaResponseModel(ResponseModel):
    """`POST /g/explore-pricing-service/v1alpha/suggested-destinations` 응답."""

    destinations: Annotated[
        list[SkyscannerDealsDestinationModel | None] | None,
        Field(description='스카이스캐너가 고른 도시 (가격순이 아니다)')
    ] = None
