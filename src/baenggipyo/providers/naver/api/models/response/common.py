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
    path: Annotated[
        list[str | int] | None,
        Field(description='에러가 난 칸의 경로 (GraphQL 표준). 없으면 null')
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


class NaverRefundPolicyModel(ResponseModel):
    """판매처의 환불 정책 (`refundPolicy(searchType: …)`)."""

    is_free_same_day_refundable: Annotated[
        bool | None,
        Field(description='판매처가 결제당일 무료취소를 지원하는지. 웹은 이것과 운임별 표시가 모두 참일 때만 "결제당일 무료취소" 를 보여 준다', alias='isFreeSameDayRefundable')
    ] = None


class NaverOtaModel(ResponseModel):
    """판매처 하나의 운임. 국제선 `otaList`·국내선 `otaList`·`combined` 가 함께 쓴다."""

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
    refund_policy: Annotated[
        NaverRefundPolicyModel | None,
        Field(description='판매처의 환불 정책. 빠지거나 null 이면 모른다', alias='refundPolicy')
    ] = None
    is_korean_website: Annotated[
        bool | None,
        Field(description='한국어 사이트를 운영하는지. 국제선 판매처 조회만 묻는다 (국내선은 늘 null). 국내 판매처는 false 로 온다', alias='isKoreanWebsite')
    ] = None
    is_cs_center: Annotated[
        bool | None,
        Field(description='한국어 고객센터(전화)가 있는지. 국제선 판매처 조회만 묻는다 (국내선은 늘 null)', alias='isCsCenter')
    ] = None
    is_cs_center_email: Annotated[
        bool | None,
        Field(description='한국어 고객센터(이메일)가 있는지. 국제선 판매처 조회만 묻는다 (국내선은 늘 null)', alias='isCsCenterEmail')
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
