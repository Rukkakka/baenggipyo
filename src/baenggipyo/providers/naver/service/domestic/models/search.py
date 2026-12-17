"""국내선 검색 결과 모델: 방향별 결과, 왕복·편도 결과 (`search flights` 의 국내선)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.flight import (
    SearchSummary,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightSearchResult,
)
from baenggipyo.providers.naver.service.domestic.constants import DirectionLabel
from baenggipyo.providers.naver.service.domestic.models.common import (
    NaverDomesticItinerary,
)

from typing import (
    Annotated,
)


class NaverDomesticLegResult(BaseModel):
    """방향 하나(가는 편 또는 오는 편)의 편 목록."""

    model_config = ConfigDict(
        extra='forbid',
    )

    direction: Annotated[
        DirectionLabel,
        Field(description='가는 편 또는 오는 편')
    ]
    origin: Annotated[
        str,
        Field(description='출발 공항')
    ]
    destination: Annotated[
        str,
        Field(description='도착 공항')
    ]
    date: Annotated[
        str,
        Field(description='출발 날짜')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 편 수')
    ]
    itineraries: Annotated[
        list[NaverDomesticItinerary],
        Field(description='편 (정렬 순서대로)')
    ]


class NaverDomesticRoundTripResult(BaseModel):
    """국내선 왕복 `search flights` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

    search: Annotated[
        SearchSummary,
        Field(description='검색 조건')
    ]
    legs: Annotated[
        list[NaverDomesticLegResult],
        Field(description='방향마다 편 목록 (가는 편·오는 편에서 하나씩 고른다)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []


class NaverDomesticOneWayResult(NaverFlightSearchResult[NaverDomesticItinerary]):
    """국내선 편도 `search flights` 결과. 국제선 결과와 같은 모양이고 항공권이 국내선 편이다."""
