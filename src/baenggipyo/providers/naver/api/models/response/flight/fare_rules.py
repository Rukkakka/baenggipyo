"""국제선 판매처별 운임 조건 응답 모델: 수하물·변경·환불 (`flight`)."""

from pydantic import Field

from baenggipyo.core.schema import ResponseModel
from baenggipyo.providers.naver.api.models.response.common import (
    NaverGraphQLResponseModel,
)

from typing import Annotated


# ---------------------------------------------------------------------------
# POST /graphql — getPriceTransparency (priceTransparency)
# ---------------------------------------------------------------------------


class NaverTransparencyBaggageModel(ResponseModel):
    """운임 조건의 수하물 한 칸 (`tag.checked`·`tag.cabin`)."""

    available: Annotated[
        bool | None,
        Field(description='무료 수하물이 있는지')
    ] = None
    identified: Annotated[
        bool | None,
        Field(description='판매처가 확인한 값인지. 참이 아니면 웹은 "확인필요" 로 보여 준다')
    ] = None
    weight: Annotated[
        int | float | None,
        Field(description='무료 수하물 무게 (kg)')
    ] = None
    quantity: Annotated[
        int | None,
        Field(description='무료 수하물 개수')
    ] = None


class NaverTransparencyPolicyModel(ResponseModel):
    """운임 조건의 취소·변경 한 칸 (`tag.cancel`·`tag.change`). 무료 기한(`cancelFeePeriod`·`changeFeePeriod`)은 쓰지 않는다."""

    available: Annotated[
        bool | None,
        Field(description='취소·변경이 되는지')
    ] = None
    identified: Annotated[
        bool | None,
        Field(description='판매처가 확인한 값인지. 참이 아니면 웹은 "확인필요" 로 보여 준다')
    ] = None
    is_fee_needed: Annotated[
        bool | None,
        Field(description='수수료가 드는지', alias='isFeeNeeded')
    ] = None


class NaverPriceTransparencyTagModel(ResponseModel):
    """운임 조건 요약 (웹 판매사 선택 목록의 태그)."""

    cancel: Annotated[
        NaverTransparencyPolicyModel | None,
        Field(description='환불')
    ] = None
    change: Annotated[
        NaverTransparencyPolicyModel | None,
        Field(description='변경')
    ] = None
    checked: Annotated[
        NaverTransparencyBaggageModel | None,
        Field(description='위탁 수하물')
    ] = None
    cabin: Annotated[
        NaverTransparencyBaggageModel | None,
        Field(description='기내 수하물')
    ] = None
    is_mileage_available: Annotated[
        bool | None,
        Field(description='마일리지 적립 여부', alias='isMileageAvailable')
    ] = None
    is_seat_selection_available: Annotated[
        bool | None,
        Field(description='무료 좌석 선택 여부', alias='isSeatSelectionAvailable')
    ] = None


class NaverPriceTransparencyDetailModel(ResponseModel):
    """상세규정 한 건. 웹은 이것이 하나도 없으면 태그를 그리지 않아 내용은 받지 않는다."""

    id: Annotated[
        str | int | None,
        Field(description='상세규정 ID')
    ] = None


class NaverPriceTransparencyModel(ResponseModel):
    tag: Annotated[
        NaverPriceTransparencyTagModel | None,
        Field(description='운임 조건 요약')
    ] = None
    detail: Annotated[
        list[NaverPriceTransparencyDetailModel | None] | None,
        Field(description='상세규정. 비었거나 null 이면 웹은 태그를 보여 주지 않는다 (tag 에는 값이 와 있어도)')
    ] = None


class NaverPriceTransparencyDataModel(ResponseModel):
    price_transparency: Annotated[
        NaverPriceTransparencyModel | None,
        Field(description='운임 조건', alias='priceTransparency')
    ] = None


class NaverPriceTransparencyResponseModel(NaverGraphQLResponseModel):
    """GraphQL `getPriceTransparency` 응답."""

    data: Annotated[
        NaverPriceTransparencyDataModel | None,
        Field(description='결과. 에러면 null')
    ] = None
