from pydantic import Field

from baenggipyo.core.schema import ResponseModel
from baenggipyo.providers.naver.api.models.response.common import (
    NaverGraphQLResponseModel,
)

from typing import Annotated


class NaverPriceGraphFareModel(ResponseModel):
    """날짜 하나의 최저가."""

    lowest_fare: Annotated[
        int | float | None,
        Field(description='그날 검색된 최저가 (원, 성인 1인. 왕복이면 왕복 합계). 그날 값이 없으면 null (2026-12-05 비즈니스석)', alias='lowestFare')
    ] = None
    search_date: Annotated[
        str | None,
        Field(description='검색한 날짜 (YYYY-MM-DD)', alias='searchDate')
    ] = None


class NaverPriceGraphModel(ResponseModel):
    average_lowest_fare: Annotated[
        int | float | None,
        Field(description='기간 평균 (원). 소수로 올 수 있다', alias='averageLowestFare')
    ] = None
    fares: Annotated[
        list[NaverPriceGraphFareModel] | None,
        Field(description='날짜별 최저가 (날짜 오름차순 60개, 2026-12-05 실측)')
    ] = None


class NaverPriceGraphDataModel(ResponseModel):
    price_graph: Annotated[
        NaverPriceGraphModel | None,
        Field(description='가격 변동 그래프', alias='priceGraph')
    ] = None


class NaverPriceGraphResponseModel(NaverGraphQLResponseModel):
    """GraphQL `priceGraph` 응답."""

    data: Annotated[
        NaverPriceGraphDataModel | None,
        Field(description='결과. 에러면 null')
    ] = None
