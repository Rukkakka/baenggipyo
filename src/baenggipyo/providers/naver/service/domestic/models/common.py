"""국내선 항공권 모델 (`search flights`·`flight` 의 국내선)."""

from pydantic import (
    Field,
)

from baenggipyo.providers.naver.service.common.models import (
    NaverItinerary,
)
from baenggipyo.providers.naver.service.domestic.constants import DirectionLabel

from typing import (
    Annotated,
)


class NaverDomesticItinerary(NaverItinerary):
    """국내선 편 하나. 좌석 등급과 남은 좌석을 더한다."""

    direction: Annotated[
        DirectionLabel,
        Field(description='가는 편 또는 오는 편')
    ]
    seat_class: Annotated[
        str | None,
        Field(description='좌석 등급 (특가석·특가석-환불불가·특가석-수하물유료·할인석·일반석·비즈니스석)')
    ] = None
    seats_left: Annotated[
        int | None,
        Field(description='남은 좌석')
    ] = None
    price_per_child_krw: Annotated[
        int | None,
        Field(description='대표 운임의 소아 1인 요금 (원). 소아를 넣어 찾았을 때만 키가 있고, 그 판매처가 소아 운임을 주지 않으면 null')
    ] = None
    with_children: Annotated[
        bool,
        Field(exclude=True, description='소아를 넣어 찾았는지 (출력하지 않음)')
    ] = False

    def not_applicable_fields(self) -> frozenset[str]:
        fields = super().not_applicable_fields()
        return fields if self.with_children else fields | {'price_per_child_krw'}

    def brief_omitted_fields(self) -> frozenset[str]:
        # 방향은 왕복이면 legs[].direction 에 있고, 편도는 늘 가는 편이다
        return super().brief_omitted_fields() | {'direction'}
