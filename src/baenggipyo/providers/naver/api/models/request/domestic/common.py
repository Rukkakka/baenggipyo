"""국내선 검색 요청 본문과 운임 종류 (`search flights`, `flight` 의 국내선)."""

from pydantic import Field

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.naver.api.models.request.common import (
    DATE_DIGITS_PATTERN,
    LOCATION_CODE_PATTERN,
    NaverBookingPersonModel,
    NaverFlightFilterModel,
    NaverTripCode,
)

from typing import (
    Annotated,
    Literal,
)


# 국내선 좌석 조건 (번들 zod 스키마). YC 전체, Y 할인·일반·특가석, C 비즈니스석. 서버 캐시 키는 늘 YC 라(실측)
# 좌석은 flightFilter.filter.seatClass 로 건다
NaverDomesticFareType = Literal['YC', 'C', 'Y', 'D', 'L', 'NR', 'NB']


class NaverDomesticItineraryModel(RequestModel):
    """국내선 검색 구간 하나. 국내선은 공항 코드만 받는다."""

    departure_airport: Annotated[
        str,
        Field(pattern=LOCATION_CODE_PATTERN, description='출발 공항 코드', alias='departureAirport')
    ]
    arrival_airport: Annotated[
        str,
        Field(pattern=LOCATION_CODE_PATTERN, description='도착 공항 코드', alias='arrivalAirport')
    ]
    departure_date: Annotated[
        str,
        Field(pattern=DATE_DIGITS_PATTERN, description='출발 날짜 (YYYYMMDD)', alias='departureDate')
    ]


class NaverFlightDomesticSearchFlightsRequestPayloadModel(RequestModel):
    """`POST /flight/domestic/searchFlights` 본문 (번들 zod 스키마와 같은 필드).

    왕복은 가는 편(`flight_filter.filter.type = departure`)과 오는 편(`arrival`) 목록을 따로 받는다.
    """

    type: Annotated[
        Literal['domestic'],
        Field(description='늘 domestic')
    ] = 'domestic'
    device: Annotated[
        Literal['pc', 'mobile'],
        Field(description='기기')
    ] = 'pc'
    fare_type: Annotated[
        NaverDomesticFareType,
        Field(description='좌석 조건. 서버 캐시 키는 늘 YC 라 YC 로 보내고 좌석은 필터로 건다', alias='fareType')
    ] = 'YC'
    itineraries: Annotated[
        list[NaverDomesticItineraryModel],
        Field(min_length=1, max_length=2, description='구간 (편도 1, 왕복 2)')
    ]
    person: Annotated[
        NaverBookingPersonModel,
        Field(description='승객 수')
    ]
    trip_type: Annotated[
        NaverTripCode,
        Field(description='OW 또는 RT', alias='tripType')
    ]
    initial_request: Annotated[
        bool,
        Field(description='새 검색이면 True, 서버 캐시 조회면 False', alias='initialRequest')
    ] = True
    version: Annotated[
        int | None,
        Field(description='캐시 조회에 쓰는 결과 버전 (status.__v)')
    ] = None
    flight_filter: Annotated[
        NaverFlightFilterModel,
        Field(description='서버 필터 (type, seatClass, segment__airlineCode …)·정렬·페이지', alias='flightFilter')
    ] = Field(default_factory=NaverFlightFilterModel)
