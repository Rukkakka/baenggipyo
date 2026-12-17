"""국제선 상세 결과 모델 (`flight`)."""

from pydantic import Field

from baenggipyo.providers.naver.service.common.models import (
    NaverItinerary,
    NaverOffer,
)

from typing import (
    Annotated,
)


class NaverItineraryDetail(NaverItinerary):
    """`flight` 결과: 항공권 한 건과 판매처별 가격."""

    offers: Annotated[
        list[NaverOffer],
        Field(description='판매처별 가격. 네이버가 주는 순서로 광고 운임(ad)이 맨 위, 그다음 모든 결제수단 운임, 그다음 결제수단 조건이 있는 운임이다. '
            '가장 싼 운임은 --limit 에 잘려도 넣는다')
    ]
