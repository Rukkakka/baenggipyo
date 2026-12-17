"""국내선 판매처별 가격 응답 모델 (`flight` 의 국내선)."""

from pydantic import Field

from baenggipyo.core.schema import ResponseModel
from baenggipyo.providers.naver.api.models.response.common import (
    NaverGraphQLResponseModel,
    NaverOtaModel,
)

from typing import Annotated


# ---------------------------------------------------------------------------
# POST /graphql — bookingOptions (searchType: DOMESTIC)
# ---------------------------------------------------------------------------

class NaverDomesticBookingOptionsModel(ResponseModel):
    combined: Annotated[
        list[NaverOtaModel],
        Field(description='가는 편·오는 편을 서로 다른 판매처에서 사는 조합')
    ] = []
    ota_list: Annotated[
        list[NaverOtaModel],
        Field(description='한 판매처에서 사는 운임', alias='otaList')
    ] = []


class NaverBookingOptionsDomesticDataModel(ResponseModel):
    booking_options: Annotated[
        NaverDomesticBookingOptionsModel | None,
        Field(description='판매처 목록', alias='bookingOptions')
    ] = None


class NaverBookingOptionsDomesticResponseModel(NaverGraphQLResponseModel):
    """GraphQL `bookingOptions`(국내선) 응답."""

    data: Annotated[
        NaverBookingOptionsDomesticDataModel | None,
        Field(description='결과. 에러면 null')
    ] = None
