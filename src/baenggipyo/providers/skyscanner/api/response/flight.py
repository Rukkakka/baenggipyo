from pydantic import Field

from baenggipyo.core.schema import ResponseModel

from typing import Annotated


class SkyscannerSonarPriceModel(ResponseModel):
    """sonar 금액. 단위(`unit`)가 `UNIT_CENTI` 면 `amount` 는 원의 100배다 (`16630000` → 166,300원)."""

    currency_code: Annotated[
        str | None,
        Field(description='통화 (요청한 KRW)', alias='currencyCode')
    ] = None
    amount: Annotated[
        str | int | float | None,
        Field(description='금액. 문자열 정수로 온다 (2026-11-29 실측). 단위 `unit` 기준')
    ] = None
    unit: Annotated[
        str | None,
        Field(description='금액 단위 (UNIT_CENTI: 100분의 1 원)')
    ] = None


class SkyscannerSonarAgentRatingModel(ResponseModel):
    """판매처 평점. 웹 상세 패널이 판매처마다 평점·후기 수를 보여 준다."""

    value: Annotated[
        float | None,
        Field(description='평점 (0~5)')
    ] = None
    count: Annotated[
        int | None,
        Field(description='후기 수')
    ] = None


class SkyscannerSonarAgentModel(ResponseModel):
    """판매처."""

    id: Annotated[
        str | None,
        Field(description='판매처 ID')
    ] = None
    name: Annotated[
        str | None,
        Field(description='판매처 이름')
    ] = None
    carrier: Annotated[
        bool | None,
        Field(description='항공사 직판인지')
    ] = None
    rating: Annotated[
        SkyscannerSonarAgentRatingModel | None,
        Field(description='판매처 평점. 2026-12-12 실측 `{"value": 2.49, "count": 1231}`')
    ] = None


class SkyscannerSonarPricingItemModel(ResponseModel):
    """판매처 운임의 예약 단위. 여러 개면 판매처 여러 곳에서 따로 예약한다."""

    agent: Annotated[
        SkyscannerSonarAgentModel | None,
        Field(description='판매처')
    ] = None
    uri: Annotated[
        str | None,
        Field(description='예약 딥링크 (절대 주소 https://www.skyscanner.net/transport_deeplink/...)')
    ] = None
    price: Annotated[
        SkyscannerSonarPriceModel | None,
        Field(description='이 예약 단위의 가격 (모든 승객 합계)')
    ] = None
    segment_ids: Annotated[
        list[str] | None,
        Field(description='이 예약 단위로 사는 구간 ID (radar 구간 ID 와 같은 꼴)', alias='segmentIds')
    ] = None


class SkyscannerSonarPricingOptionModel(ResponseModel):
    """판매처 하나의 운임. 운임 조건(`fare`: 수하물·변경·취소)은 모두 비어 와서 읽지 않는다 (2026-11-27~29 78개 운임)."""

    id: Annotated[
        str | None,
        Field(description='운임 ID')
    ] = None
    price: Annotated[
        SkyscannerSonarPriceModel | None,
        Field(description='운임 가격 (모든 승객 합계)')
    ] = None
    unpriced_type: Annotated[
        str | None,
        Field(description='UNPRICED_TYPE_UNSPECIFIED 면 가격 있음, 다른 값이면 가격 없음 운임', alias='unpricedType')
    ] = None
    update_status: Annotated[
        str | None,
        Field(description='UPDATE_STATUS_CURRENT 또는 UPDATE_STATUS_PENDING (폴링이 끝나기 전 갱신 중인 가격)', alias='updateStatus')
    ] = None
    mashup: Annotated[
        bool | None,
        Field(description='판매처 여러 곳에서 따로 예약하는 조합인지')
    ] = None
    linked_itinerary: Annotated[
        bool | None,
        Field(description='공동운항편을 다른 편명으로 파는 연결 운임인지. 웹 상세 패널은 원래 판매처 운임 뒤에 둔다. 없음·null·false 는 원래 판매처 운임', alias='linkedItinerary')
    ] = None
    pricing_items: Annotated[
        list[SkyscannerSonarPricingItemModel] | None,
        Field(description='예약 단위', alias='pricingItems')
    ] = None


class SkyscannerSonarAmenityModel(ResponseModel):
    """기내 편의 한 가지. `assessment` 는 `ASSESSMENT_FEE`(유료)·`ASSESSMENT_INCLUDED`(포함)·`ASSESSMENT_UNAVAILABLE`·`ASSESSMENT_UNSPECIFIED` (웹 Bootstrap 청크의 열거값)."""

    assessment: Annotated[
        str | None,
        Field(description='평가값. 유료·포함일 때만 웹이 문구를 보여 준다')
    ] = None
    description: Annotated[
        str | None,
        Field(description='문구 (예: 가벼운 식사(유료))')
    ] = None


class SkyscannerSonarAmenityInfoModel(ResponseModel):
    """구간의 기종·기내 정보. 2026-12-12 ICN→NRT ZG44 상세 응답 실측: `transportType` TRANSPORT_TYPE_PLANE, `transportDescription` '787 (광동체)',
    `layout` '좌석 레이아웃 3-3-3', `seatPitch` '앞뒤 좌석간 거리 79cm', `meals` {ASSESSMENT_FEE, '가벼운 식사(유료)'}, `wifi`·`entertainment`·`power` {ASSESSMENT_INCLUDED, ...}."""

    transport_type: Annotated[
        str | None,
        Field(description='탈것 종류 (TRANSPORT_TYPE_PLANE 등)', alias='transportType')
    ] = None
    transport_description: Annotated[
        str | None,
        Field(description='기종 (비행기일 때)', alias='transportDescription')
    ] = None
    layout: Annotated[
        str | None,
        Field(description='좌석 배열 문구')
    ] = None
    seat_pitch: Annotated[
        str | None,
        Field(description='앞뒤 좌석 간격 문구', alias='seatPitch')
    ] = None
    meals: Annotated[
        SkyscannerSonarAmenityModel | None,
        Field(description='기내식')
    ] = None
    wifi: Annotated[
        SkyscannerSonarAmenityModel | None,
        Field(description='와이파이')
    ] = None
    entertainment: Annotated[
        SkyscannerSonarAmenityModel | None,
        Field(description='엔터테인먼트')
    ] = None
    power: Annotated[
        SkyscannerSonarAmenityModel | None,
        Field(description='좌석 전원')
    ] = None


class SkyscannerSonarResponseSegmentModel(ResponseModel):
    """상세 응답의 구간. `id` 는 검색 응답의 구간 `id` 와 같은 값이다."""

    id: Annotated[
        str | None,
        Field(description='구간 ID')
    ] = None
    amenity_info: Annotated[
        SkyscannerSonarAmenityInfoModel | None,
        Field(description='기종·기내 정보', alias='amenityInfo')
    ] = None


class SkyscannerSonarResponseLegModel(ResponseModel):
    """상세 응답의 여정 한 방향."""

    segments: Annotated[
        list[SkyscannerSonarResponseSegmentModel] | None,
        Field(description='구간')
    ] = None


class SkyscannerSonarItineraryModel(ResponseModel):
    """항공권 한 건의 판매처 운임. 광고 운임(`sponsoredPricingOptions`)·`token` 은 읽지 않는다."""

    id: Annotated[
        str | None,
        Field(description='항공권 ID')
    ] = None
    pricing_options: Annotated[
        list[SkyscannerSonarPricingOptionModel] | None,
        Field(description='판매처별 운임 (웹 상세 화면 순서, 실측에서는 가격 오름차순)', alias='pricingOptions')
    ] = None
    legs: Annotated[
        list[SkyscannerSonarResponseLegModel] | None,
        Field(description='구간별 기종·기내 정보를 읽는다. 여정·시각은 검색 응답에서 읽는다')
    ] = None


class SkyscannerSonarItineraryDetailsV3ResponseModel(ResponseModel):
    """상세 POST·폴링 POST 응답."""

    polling_completed: Annotated[
        bool | None,
        Field(description='판매처 가격 갱신이 끝났는지', alias='pollingCompleted')
    ] = None
    booking_session_id: Annotated[
        str | None,
        Field(description='폴링에 쓰는 세션 ID (세션 값이라 출력에 내지 않는다)', alias='bookingSessionId')
    ] = None
    itinerary: Annotated[
        SkyscannerSonarItineraryModel | None,
        Field(description='항공권. 없는 항공권이면 null (폴링해도 이어진다)')
    ] = None


class SkyscannerSonarItineraryDetailsPollV3ResponseModel(SkyscannerSonarItineraryDetailsV3ResponseModel):
    """폴링 응답 (상세와 같은 모양)."""
