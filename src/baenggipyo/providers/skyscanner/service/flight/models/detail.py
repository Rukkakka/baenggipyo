"""스카이스캐너 항공권 상세 결과 모델 (`flight`)."""

from pydantic import (
    Field,
)

from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerItinerary,
    SkyscannerOffer,
)

from typing import (
    Annotated,
)


class SkyscannerItineraryDetail(SkyscannerItinerary):
    """`flight` 결과: 항공권 한 건과 판매처별 가격."""

    offers: Annotated[
        list[SkyscannerOffer],
        Field(description='판매처별 가격 (스카이스캐너가 준 순서, 보통 싼 순. 연결 운임은 원래 판매처 운임 뒤)')
    ]
