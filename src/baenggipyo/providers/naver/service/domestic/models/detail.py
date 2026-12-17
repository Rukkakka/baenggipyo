"""국내선 상세 예약 정보 모델 (`flight` 의 국내선)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.flight import (
    TripType,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverOffer,
)
from baenggipyo.providers.naver.service.domestic.models.common import (
    NaverDomesticItinerary,
)

from typing import (
    Annotated,
    Literal,
)


class NaverDomesticBooking(BaseModel):
    """국내선 `flight` 결과: 고른 편과 판매처별 가격."""

    model_config = ConfigDict(
        extra='forbid',
    )

    source: Annotated[
        Literal['naver'],
        Field(description='소스')
    ] = 'naver'
    trip_type: Annotated[
        TripType,
        Field(description='편도 또는 왕복')
    ]
    url: Annotated[
        str,
        Field(description='원 사이트 검색 결과 페이지')
    ]
    flights: Annotated[
        list[NaverDomesticItinerary],
        Field(description='고른 편 (방금 다시 조회한 값)')
    ]
    total_price_krw: Annotated[
        int | None,
        Field(description='고른 편 전부의 대표 가격 합계 (모든 승객)')
    ] = None
    seller_count: Annotated[
        int,
        Field(description='판매처 수. 판매처마다 운임이 하나이고, 따로 예약하는 조합(두 줄)은 하나로 센다')
    ]
    offers: Annotated[
        list[NaverOffer],
        Field(description='판매처별 가격 (싼 순, 광고 운임은 실시간 운임 뒤). 판매처가 다른 조합은 조합 합계로 함께 세운다')
    ]
