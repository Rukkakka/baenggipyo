"""스카이스캐너 두 기능 이상이 쓰는 장소·구간 모델 (`search flights`·`flight`·`calendar`·`search destinations`·`deals`)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from typing import (
    Annotated,
    Literal,
)


class SkyscannerPlace(BaseModel):
    """검색에 넣을 공항·도시 하나 (자동완성으로 정한 값)."""

    model_config = ConfigDict(
        extra='forbid',
    )

    code: Annotated[
        str,
        Field(description='IATA 공항·도시 코드')
    ]
    type: Annotated[
        Literal['airport', 'city'],
        Field(description='airport 또는 city')
    ]
    sky_id: Annotated[
        str,
        Field(description='스카이 ID (공항 ICN, 도시 SELA). 달력·URL 에 쓴다')
    ]
    entity_id: Annotated[
        str,
        Field(description='엔티티 ID. 검색에 쓴다')
    ]
    name: Annotated[
        str | None,
        Field(description='이름')
    ] = None
    domestic: Annotated[
        bool | None,
        Field(description='한국 국내인지')
    ] = None


class SkyscannerLeg(BaseModel):
    """여정 한 구간."""

    model_config = ConfigDict(
        extra='forbid',
    )

    origin: Annotated[
        SkyscannerPlace,
        Field(description='출발지')
    ]
    destination: Annotated[
        SkyscannerPlace,
        Field(description='도착지')
    ]
    date: Annotated[
        str,
        Field(pattern=r'^\d{4}-\d{2}-\d{2}$', description='출발 날짜 (YYYY-MM-DD)')
    ]
