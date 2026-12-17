"""국제선 판매처별 가격 요청 쿼리·파라미터·본문 (`flight`)."""

from pydantic import (
    Field,
)

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.naver.api.models.request.common import (
    NaverBookingItineraryModel,
    NaverBookingPersonModel,
    NaverSeatClass,
    NaverTripCode,
)

from typing import (
    Annotated,
    Literal,
)


# getOtaList(bookingOptions) 에서 쓰는 필드만 남겼다. 판매처 연락처·사업자 정보는 내보내지 않으므로 받지도 않는다.
# isCsCenter·isCsCenterEmail·isKoreanWebsite 는 웹이 해외업체에 붙이는 "한국어 CS·사이트" 안내용 참·거짓만 받는다 (연락처는 받지 않는다)
BOOKING_OPTIONS_QUERY: str = """
query getOtaList($curations: [String!]!, $device: DeviceType!, $isFareLoadCompleted: Boolean, $otaFares: [OtaFareInput!]!, $scheduleIds: [String!]!, $searchParams: SearchParamsInput!) {
  bookingOptions(input: {curations: $curations, device: $device, isFareLoadCompleted: $isFareLoadCompleted, otaFares: $otaFares, scheduleIds: $scheduleIds, searchParams: $searchParams, searchType: INTERNATIONAL}) {
    otaList {
      active(searchType: INTERNATIONAL) {
        realtime
      }
      bookingUrl
      expName
      fare
      fareType
      isCsCenter
      isCsCenterEmail
      isKoreanWebsite
      otaId
      otaType
      rank
      refundPolicy(searchType: INTERNATIONAL) {
        isFreeSameDayRefundable
      }
    }
  }
}
"""


class NaverBookingSearchParamsModel(RequestModel):
    """판매처 조회의 검색 조건 (`SearchParamsInput`)."""

    itinerary: Annotated[
        list[NaverBookingItineraryModel],
        Field(min_length=1, description='여정')
    ]
    person: Annotated[
        NaverBookingPersonModel,
        Field(description='승객 수')
    ]
    trip: Annotated[
        NaverTripCode,
        Field(description='OW·RT·MD')
    ]
    fare_type: Annotated[
        NaverSeatClass,
        Field(description='좌석 등급 코드', alias='fareType')
    ]


class NaverOtaFareModel(RequestModel):
    """판매처 조회에 넘기는 운임 하나 (`OtaFareInput`)."""

    ota_id: Annotated[
        str,
        Field(description='판매처 코드 (검색 운임의 partnerCode)', alias='otaId')
    ]
    fare: Annotated[
        int,
        Field(ge=0, description='모든 승객 합계 (원)')
    ]
    fare_type: Annotated[
        str,
        Field(description='운임 종류 코드 (A01, A01/B74 …)', alias='fareType')
    ]
    booking_url: Annotated[
        str,
        Field(description='검색 운임의 reservationUrl. 비어 있으면 서버가 판매처를 돌려주지 않는다', alias='bookingUrl')
    ]
    booking_url_sig: Annotated[
        str | None,
        Field(description='검색 운임의 reservationUrlSig. 빠지면 서버가 판매처를 돌려주지 않는다', alias='bookingUrlSig')
    ] = None


class NaverBookingOptionsRequestPayloadModel(RequestModel):
    """GraphQL `getOtaList`(bookingOptions, 국제선) 변수."""

    search_params: Annotated[
        NaverBookingSearchParamsModel,
        Field(description='검색 조건', alias='searchParams')
    ]
    ota_fares: Annotated[
        list[NaverOtaFareModel],
        Field(description='항공권의 판매처별 운임', alias='otaFares')
    ]
    device: Annotated[
        Literal['PC', 'MOBILE'],
        Field(description='DeviceType enum (소문자 pc 는 BAD_USER_INPUT)')
    ] = 'PC'
    schedule_ids: Annotated[
        list[str],
        Field(min_length=1, description='여정 ID (가는 편, 오는 편 …)', alias='scheduleIds')
    ]
    curations: Annotated[
        list[str],
        Field(description='검색 결과의 curation 라벨')
    ] = []
    is_fare_load_completed: Annotated[
        bool,
        Field(description='운임을 다 받았는지', alias='isFareLoadCompleted')
    ] = True
