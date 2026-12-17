from pydantic import Field

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.naver.api.models.request.common import (
    LOCATION_CODE_PATTERN,
    NaverTripCode,
)

from typing import Annotated


COUNTRY_CODE_PATTERN: str = r'^[A-Z]{2}$'

MIN_PRICES_BY_DESTINATION_QUERY: str = """
query minPricesByDestination($departureLocationCode: String, $departureMonths: [String!], $isDomestic: Boolean, $isNonstop: Boolean, $size: Int, $tripDays: [Int!], $tripType: String, $countryCodes: [String!], $duration: [Int!], $price: [Int!], $isMappable: Boolean) {
  minPricesByDestination(departureLocationCode: $departureLocationCode, departureMonths: $departureMonths, isDomestic: $isDomestic, isNonstop: $isNonstop, size: $size, tripDays: $tripDays, tripType: $tripType, countryCodes: $countryCodes, duration: $duration, price: $price, isMappable: $isMappable) {
    origin {
      airportCode
    }
    destination {
      airportCode
      cityName
      isDomestic
    }
    departureDate
    returnDate
    countryCode
    minPrice
    stops
    airlineCodes
    duration
    tripDays
    tripType
  }
}
"""


class NaverMinPricesByDestinationRequestPayloadModel(RequestModel):
    """GraphQL `minPricesByDestination`(어디든지) 변수. 결과는 가격순이 아니라 인기순이다 (2026-10-11 실측)."""

    departure_location_code: Annotated[
        str,
        Field(pattern=LOCATION_CODE_PATTERN, description='출발 IATA 공항·도시 코드', alias='departureLocationCode')
    ]
    trip_type: Annotated[
        NaverTripCode,
        Field(description='OW 또는 RT', alias='tripType')
    ]
    departure_months: Annotated[
        list[str] | None,
        Field(description='출발 달 (YYYYMM)', alias='departureMonths')
    ] = None
    trip_days: Annotated[
        list[int] | None,
        Field(description='여행 일수 [최소, 최대] (왕복). 가는 날과 오는 날을 모두 센다', alias='tripDays')
    ] = None
    is_nonstop: Annotated[
        bool | None,
        Field(description='직항만', alias='isNonstop')
    ] = None
    is_domestic: Annotated[
        bool | None,
        Field(description='국내선만(True)·국제선만(False)', alias='isDomestic')
    ] = None
    country_codes: Annotated[
        list[Annotated[str, Field(pattern=COUNTRY_CODE_PATTERN)]] | None,
        Field(description='목적지 나라 ISO 2자리 코드만 (2026-11-05 청주 출발 2027-01 4일 ["JP"] → 24곳 모두 JP)', alias='countryCodes')
    ] = None
    size: Annotated[
        int | None,
        Field(ge=1, description='목적지 수')
    ] = None
    duration: Annotated[
        list[int] | None,
        Field(description='소요시간 [최소, 최대] (시간). 웹 기본은 [1, 24] 로 24시간 넘는 목적지를 뺀다')
    ] = None
    price: Annotated[
        list[int] | None,
        Field(description='가격 [최소, 최대] (원). 웹 기본은 [10000, 3000000]')
    ] = None
    is_mappable: Annotated[
        bool | None,
        Field(description='지도에 놓을 수 있는 목적지만. 웹은 늘 true', alias='isMappable')
    ] = None
