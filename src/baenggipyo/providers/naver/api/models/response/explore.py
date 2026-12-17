from pydantic import Field

from baenggipyo.core.schema import ResponseModel
from baenggipyo.providers.naver.api.models.response.common import (
    NaverGraphQLResponseModel,
)

from typing import Annotated


class NaverExploreLocationModel(ResponseModel):
    airport_code: Annotated[
        str,
        Field(description='목적지 공항 코드', alias='airportCode')
    ]
    city_name: Annotated[
        str | None,
        Field(description='도시 이름', alias='cityName')
    ] = None
    is_domestic: Annotated[
        bool | None,
        Field(description='국내인지', alias='isDomestic')
    ] = None


class NaverExploreOriginModel(ResponseModel):
    airport_code: Annotated[
        str | None,
        Field(description='최저가 항공편이 떠나는 공항 IATA 코드', alias='airportCode')
    ] = None


class NaverMinPriceByDestinationModel(ResponseModel):
    """목적지 하나의 최저가. 달력처럼 최근 검색에서 모은 값이다."""

    origin: Annotated[
        NaverExploreOriginModel | None,
        Field(description='최저가 항공편의 출발 공항. 출발지를 도시(SEL)로 물으면 그 도시의 어느 공항인지 온다 (2026-12-05 실측 ICN)')
    ] = None
    destination: Annotated[
        NaverExploreLocationModel,
        Field(description='목적지')
    ]
    departure_date: Annotated[
        str | None,
        Field(description='최저가의 출발 날짜 (YYYYMMDD)', alias='departureDate')
    ] = None
    return_date: Annotated[
        str | None,
        Field(description='최저가의 오는 날짜 (왕복만)', alias='returnDate')
    ] = None
    country_code: Annotated[
        str | None,
        Field(description='나라 코드', alias='countryCode')
    ] = None
    min_price: Annotated[
        int | None,
        Field(description='성인 1명 최저가 (원, 최근 검색에서 모은 값). 왕복이면 왕복 합계 (2026-11-06 편도와 비교)', alias='minPrice')
    ] = None
    stops: Annotated[
        int | None,
        Field(description='경유 횟수')
    ] = None
    airline_codes: Annotated[
        list[str] | None,
        Field(description='최저가 항공편의 항공사 IATA 코드', alias='airlineCodes')
    ] = None
    duration: Annotated[
        int | None,
        Field(description='최저가 항공편의 한 방향 소요시간 (초). 왕복이어도 한 방향 값이다 (2026-12-05 서울↔도쿄 왕복 9300)')
    ] = None
    trip_days: Annotated[
        int | None,
        Field(description='여행 일수 (왕복만)', alias='tripDays')
    ] = None


class NaverMinPricesByDestinationDataModel(ResponseModel):
    min_prices_by_destination: Annotated[
        list[NaverMinPriceByDestinationModel] | None,
        Field(description='목적지별 최저가 (인기순)', alias='minPricesByDestination')
    ] = None


class NaverMinPricesByDestinationResponseModel(NaverGraphQLResponseModel):
    """GraphQL `minPricesByDestination` 응답."""

    data: Annotated[
        NaverMinPricesByDestinationDataModel | None,
        Field(description='결과. 에러면 null')
    ] = None
