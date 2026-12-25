"""명령 결과 모델의 공통 베이스: 안내(notes)와 목록 결과의 페이지 칸. CLI 의 emit 이 {"notes": [...], "result": {...}} 로 낸다."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from typing import (
    Annotated,
    Self,
)


class Result(BaseModel):
    """명령 결과 하나. `notes` 는 결과 칸이 아니라 emit 이 맨 위 notes 로 낸다. 없는 칸(오타)은 받지 않는다 (`extra='forbid'`, 서브클래스도 이어받는다)."""

    model_config = ConfigDict(
        extra='forbid',
    )

    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내 (emit 이 맨 위 notes 로 낸다)')
    ] = []


# 목록 결과의 페이지 칸. emit 이 result 안에서 이 순서로 맨 앞에 두고 items 를 맨 끝에 둔다
PAGE_FIELDS: tuple[str, ...] = ('total', 'total_approximate', 'returned', 'limit', 'has_more', 'next')


class PageFields(Result):
    """목록 결과의 페이지 칸. 서브클래스가 `items: list[...]` 를 선언한다."""

    total: Annotated[
        int | None,
        Field(description='같은 조건에 맞는 수 (baenggipyo 가 뺀 항목은 세지 않고 --limit 으로 자르기 전). 서버가 더 줄 수 있는데 다 받지 않았으면 null (모름). 이어 받은 묶음(--next)은 앞 묶음을 다시 세지 않아 null')
    ]
    total_approximate: Annotated[
        bool,
        Field(description='total 이 대략의 수인지. 지금 두 소스는 늘 false')
    ] = False
    returned: Annotated[
        int,
        Field(description='이 출력의 items 수')
    ] = 0
    limit: Annotated[
        int | None,
        Field(description='그 명령의 --limit 값. --limit 이 없거나 이 조회에 쓰지 않으면 null')
    ]
    has_more: Annotated[
        bool | None,
        Field(description='true: 같은 조건으로 더 있을 수 있다(notes 에 [일부]). false: 다 받았다. null: 서버가 더 주는지 모른다')
    ]
    next: Annotated[
        str | None,
        Field(description='이어 받기 값. 같은 조건에 --next 로 주면 다음 묶음이 온다 (지금은 네이버 search flights 만). 더 없거나 이어 받을 수 없으면 null')
    ] = None

    @model_validator(mode='after')
    def _set_returned(self) -> Self:
        self.returned = len(getattr(self, 'items'))
        return self

    @model_validator(mode='after')
    def _check_total_approximate(self) -> Self:
        if self.total is None and self.total_approximate:
            raise ValueError('total 이 null(모름)이면 total_approximate 는 true 일 수 없습니다')
        return self
