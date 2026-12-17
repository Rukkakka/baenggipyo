"""국제선 판매처별 가격 응답 모델 (`flight`)."""

from pydantic import Field

from baenggipyo.core.schema import ResponseModel
from baenggipyo.providers.naver.api.models.response.common import (
    NaverGraphQLResponseModel,
    NaverOtaModel,
)

from typing import Annotated


# ---------------------------------------------------------------------------
# POST /graphql — getOtaList (bookingOptions), bookingPartners
# ---------------------------------------------------------------------------


class NaverBookingOptionsModel(ResponseModel):
    ota_list: Annotated[
        list[NaverOtaModel],
        Field(description='판매처별 운임', alias='otaList')
    ] = []


class NaverBookingOptionsDataModel(ResponseModel):
    booking_options: Annotated[
        NaverBookingOptionsModel | None,
        Field(description='판매처 목록', alias='bookingOptions')
    ] = None


class NaverBookingOptionsResponseModel(NaverGraphQLResponseModel):
    """GraphQL `getOtaList` 응답."""

    data: Annotated[
        NaverBookingOptionsDataModel | None,
        Field(description='결과. 에러면 null')
    ] = None
