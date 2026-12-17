"""국제선 검색 요청 본문과 여정 모델 (`search flights`, `flight`)."""

from pydantic import (
    Field,
    ValidationInfo,
    field_validator,
)

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.naver.api.models.request.common import (
    DATE_DIGITS_PATTERN,
    LOCATION_CODE_PATTERN,
    MAX_PASSENGERS,
    NaverFlightFilterModel,
    NaverLocationType,
    NaverSeatClass,
    NaverTripCode,
)

from typing import (
    Annotated,
    Literal,
)


class NaverSearchItineraryModel(RequestModel):
    """검색할 여정 한 구간."""

    departure_location_code: Annotated[
        str,
        Field(pattern=LOCATION_CODE_PATTERN, description='출발 IATA 공항·도시 코드', alias='departureLocationCode')
    ]
    departure_location_type: Annotated[
        NaverLocationType,
        Field(description='출발지가 공항인지 도시인지', alias='departureLocationType')
    ]
    arrival_location_code: Annotated[
        str,
        Field(pattern=LOCATION_CODE_PATTERN, description='도착 IATA 공항·도시 코드', alias='arrivalLocationCode')
    ]
    arrival_location_type: Annotated[
        NaverLocationType,
        Field(description='도착지가 공항인지 도시인지', alias='arrivalLocationType')
    ]
    departure_date: Annotated[
        str,
        Field(pattern=DATE_DIGITS_PATTERN, description='출발 날짜 (YYYYMMDD)', alias='departureDate')
    ]


class NaverFlightInternationalSearchFlightsRequestPayloadModel(RequestModel):
    """`POST /flight/international/searchFlights` 본문 (사이트 번들의 zod 스키마와 같은 필드)."""

    trip_type: Annotated[
        NaverTripCode,
        Field(description='OW 편도, RT 왕복, MD 다구간', alias='tripType')
    ]
    device: Annotated[
        Literal['pc', 'mobile'],
        Field(description='기기')
    ] = 'pc'
    seat_class: Annotated[
        NaverSeatClass,
        Field(description='Y 일반석, P 프리미엄일반석, C 비즈니스석, F 일등석', alias='seatClass')
    ] = 'Y'
    adult_count: Annotated[
        int,
        Field(ge=1, le=MAX_PASSENGERS, description='성인 수', alias='adultCount')
    ] = 1
    child_count: Annotated[
        int,
        Field(ge=0, le=MAX_PASSENGERS, description='소아 수', alias='childCount')
    ] = 0
    infant_count: Annotated[
        int,
        Field(ge=0, le=MAX_PASSENGERS, description='유아 수', alias='infantCount')
    ] = 0
    is_nonstop: Annotated[
        bool,
        Field(description='직항만', alias='isNonstop')
    ] = False
    open_return_days: Annotated[
        int,
        Field(ge=0, description='사이트가 늘 0 으로 보낸다', alias='openReturnDays')
    ] = 0
    initial_request: Annotated[
        bool,
        Field(description='새 검색이면 True, 서버 캐시 조회면 False', alias='initialRequest')
    ] = True
    version: Annotated[
        int | None,
        Field(description='캐시 조회에 쓰는 검색 결과 버전 (status.__v)')
    ] = None
    itineraries: Annotated[
        list[NaverSearchItineraryModel],
        Field(min_length=1, description='여정 (편도 1, 왕복 2, 다구간 여럿)')
    ]
    flight_filter: Annotated[
        NaverFlightFilterModel,
        Field(description='서버 필터·정렬·페이지', alias='flightFilter')
    ] = Field(default_factory=NaverFlightFilterModel)

    @field_validator('infant_count')
    @classmethod
    def infants_need_adults(cls, value: int, info: ValidationInfo) -> int:
        adults = info.data.get('adult_count', 1)
        if value > adults:
            raise ValueError(f'유아는 성인 수({adults})보다 많을 수 없습니다')
        return value
