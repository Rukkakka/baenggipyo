"""두 기능 이상이 쓰는 응답 모델."""

from pydantic import Field

from baenggipyo.core.schema import ResponseModel

from typing import (
    Annotated,
    Any,
)


class NaverGraphQLErrorModel(ResponseModel):
    """GraphQL 에러 한 건. 잘못된 변수도 HTTP 200 에 `extensions.code: BAD_USER_INPUT` 으로 온다."""

    message: Annotated[
        str | None,
        Field(description='에러 메시지')
    ] = None
    extensions: Annotated[
        dict[str, Any] | None,
        Field(description='에러 코드 등 (code: BAD_USER_INPUT, GRAPHQL_VALIDATION_FAILED …)')
    ] = None


class NaverGraphQLResponseModel(ResponseModel):
    """GraphQL 응답 공통 봉투. 실패도 HTTP 200 에 `errors` 로 온다."""

    errors: Annotated[
        list[NaverGraphQLErrorModel],
        Field(description='에러. 없으면 []')
    ] = []


class NaverOtaActiveModel(ResponseModel):
    realtime: Annotated[
        bool | None,
        Field(description='실시간 가격인지. false 인 판매처(항공사 공식 등)는 웹이 판매사 목록의 광고 칸에 가격과 함께 보여 준다 (응답에 ad: true 도 온다, 2026-11-28 7C1109)')
    ] = None


class NaverOtaModel(ResponseModel):
    """판매처 하나의 운임."""

    ota_id: Annotated[
        str,
        Field(description='판매처 코드', alias='otaId')
    ]
    exp_name: Annotated[
        str | None,
        Field(description='판매처 이름', alias='expName')
    ] = None
    fare: Annotated[
        int | None,
        Field(description='넘긴 운임 (모든 승객 합계, 원)')
    ] = None
    fare_type: Annotated[
        str | None,
        Field(description='운임 종류 코드', alias='fareType')
    ] = None
    ota_type: Annotated[
        str | None,
        Field(description='KR_OTA, GLOBAL_OTA, KR_AIRLINE, GLOBAL_AIRLINE', alias='otaType')
    ] = None
    rank: Annotated[
        int | None,
        Field(description='사이트 표시 순위')
    ] = None
    active: Annotated[
        NaverOtaActiveModel | None,
        Field(description='노출 여부')
    ] = None
    booking_url: Annotated[
        str | None,
        Field(description='네이버를 거쳐 판매처로 가는 예약 링크 (tivan.naver.com)', alias='bookingUrl')
    ] = None


class NaverBookingPartnerModel(ResponseModel):
    ota_id: Annotated[
        str,
        Field(description='판매처 코드', alias='otaId')
    ]
    exp_name: Annotated[
        str | None,
        Field(description='판매처 이름', alias='expName')
    ] = None


class NaverBookingPartnersDataModel(ResponseModel):
    booking_partners: Annotated[
        list[NaverBookingPartnerModel] | None,
        Field(description='판매처 코드 → 이름', alias='bookingPartners')
    ] = None


class NaverBookingPartnersResponseModel(NaverGraphQLResponseModel):
    """GraphQL `bookingPartners` 응답."""

    data: Annotated[
        NaverBookingPartnersDataModel | None,
        Field(description='결과. 에러면 null')
    ] = None
