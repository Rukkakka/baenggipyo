"""여러 기능이 같이 쓰는 검색 도우미: 여정 종류, 시간대 칸, 가격 정렬 키, 잘림 판정과 안내, 편명, 이어 받기 값과 이어 받기 안내 문장."""

import hashlib
import json
import re

from pydantic import (
    BaseModel,
    ConfigDict,
)

from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.flight import (
    DEPART_HOUR_BOUNDARIES,
    TripType,
)
from baenggipyo.core.flight import trip_type_of as route_trip_type
from baenggipyo.core.korean import particle
from baenggipyo.core.notes import (
    in_parens,
    limit_max_hint,
    note,
)
from baenggipyo.providers.naver.service.common.constants import (
    MAX_LIMIT,
    NEXT_TTL_MINUTES,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
    NaverLeg,
)
from baenggipyo.providers.naver.service.domestic.constants import (
    DOMESTIC_SORT_BY_LABEL,
    DOMESTIC_WEB_DEFAULT_SORT,
    DomesticDirection,
)

from typing import (
    Literal,
)


# 이어 받기 값 `<종류><version>-<skip>-<조건표>` (국내선 같은 날 왕복은 끝에 `-<HHMM>`, 처음 검색이 가는 편 전체의 가장 이른 도착을 확인하지 못했으면 그 바로 뒤에 `u`,
# 국내선 왕복에서 한 방향만 꽉 찼으면 그 뒤에 `-g`(가는 편)·`-o`(오는 편)). `u` 는 기준 시각 없이 붙지 않는다.
# 예: i3-200-9f2c1a7b, d0-50-1a2b3c4d-0745, d0-50-1a2b3c4d-0745u, d0-50-1a2b3c4d-g, d0-50-1a2b3c4d-0745-o, d0-50-1a2b3c4d-0745u-o
NEXT_PATTERN: re.Pattern[str] = re.compile(r'^([id])(\d+)-(\d+)-([0-9a-f]{8})(?:-(\d{4})(u)?)?(?:-([go]))?$')
NextKind = Literal['i', 'd']
NextOnly = Literal['g', 'o']


def trip_type_of(legs: list[NaverLeg]) -> TripType:
    return route_trip_type([(leg.origin.code, leg.destination.code) for leg in legs])


def hour_slots(hours: tuple[int, int] | None) -> list[str]:
    """출발 시각대를 사이트 출발 시각 칸 이름(`06:00-09:00`) 목록으로. 조건이 없으면 빈 목록이다 (그 구간은 거르지 않는다).

    국제선 `filter.departureTime`(구간마다 목록)과 국내선 `filter.segment__departure__time`(방향마다 목록)이 같은 칸 이름을 받는다
    (사이트 번들의 출발시각 필터, 2026-10-21 실측: 국제선 ICN→NRT 06~12시 50건 모두 06:10~11:20, 국내선 김포→제주 18~24시 50편 모두 18:20~21:00).
    """
    if hours is None:
        return []
    bounds = [hour for hour in DEPART_HOUR_BOUNDARIES if hours[0] <= hour <= hours[1]]
    return [f'{start:02d}:00-{end:02d}:00' for start, end in zip(bounds, bounds[1:])]


def price_sort_key(price: int | None) -> tuple[bool, int]:
    """가격 정렬 키. 가격을 모르면(null) 뒤로."""
    return price is None, price or 0


def cut_short(completed: bool | None) -> bool:
    """시간 상한에 닿아 끝나기 전에 끊은 검색인지. 국제선(`isCompleted`)·국내선(`isComplete`)이 같이 쓴다.

    끊은 스트림의 마지막 이벤트만 완료 표시가 false 다. 완료 표시가 없으면(None) 끝났는지 알 수 없어 끊긴 것으로 보지 않는다.
    """
    return completed is False


def incomplete_note(completed: bool | None, done: int | None, total: int | None, *, missing: str = '더 싼 항공권') -> list[str]:
    """검색이 끝나기 전에 스트림을 끊었으면(`cut_short`) 알린다.

    Args:
        completed: 마지막 이벤트의 완료 표시.
        done: 응답한 판매처 수.
        total: 검색한 판매처 수.
        missing: 빠졌을 수 있는 것 (받침으로 끝나는 말, 뒤에 '이' 를 붙인다). `flight` 는 항공권이 아니라 판매처 운임이 빠진다.
    """
    if not cut_short(completed):
        return []
    progress = f'판매처 {done}/{total}곳이 응답한 뒤 ' if done is not None and total is not None else ''
    return [note('일부', f'{progress}시간 상한에 닿아, 받은 데까지만 보여 줍니다. {missing}이 빠졌을 수 있습니다')]


def flight_number_of(airline_code: str, number: str | None) -> str | None:
    # 네이버는 편명 숫자 앞에 0 을 붙인다 (0605 → ZE605). 편 번호가 없으면 없는 편명(KE0)을 만들지 않고 모름(None)으로 둔다
    if not number:
        return None
    digits = number.lstrip('0') or '0'
    return f'{airline_code}{digits}'


class NextPage(BaseModel):
    """`--next` 값에서 읽은 이어 받기 위치."""

    model_config = ConfigDict(
        extra='forbid',
    )

    version: int
    skip: int
    arrival_after: str | None = None
    arrival_unconfirmed: bool = False
    only: NextOnly | None = None


def _conditions_hash(
    kind: NextKind,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    sort: str | None,
    descending: bool,
    only: NextOnly | None,
) -> str:
    """이어 받기 값에 넣는 조건표. 처음 검색과 같은 조건인지만 가린다 (`limit` 은 넣지 않아 이어 받을 때 바꿔도 된다).

    순서만 다른 항공사, 국내선이 무시하는 --card·--direct 는 같은 조건으로 본다. 국내선 정렬은 이름이 아니라 이어 받을 방향마다 서버에 보내는
    정렬로 견줘, 편도·가는 편만(`-g`)에서 --sort 없음과 --sort 출발시각 은 같은 조건이다 (두 방향을 다 받는 왕복은 오는 편 기본이 늦은 순이라 다르다).
    """
    condition_table = conditions.model_dump(mode='json')
    condition_table['airlines'] = sorted(condition_table['airlines'])
    sort_table: object = sort
    if kind == 'd':
        # 국내선 요청(domestic/common.py search_payload)은 card_benefit·direct 를 읽지 않는다 (리뷰 수정 2026-12-25)
        condition_table.pop('card_benefit', None)
        condition_table.pop('direct', None)
        directions: list[DomesticDirection] = (
            ['departure'] if len(legs) == 1 or only == 'g' else ['arrival'] if only == 'o' else ['departure', 'arrival']
        )
        # 합계는 가격과 같은 서버 정렬이지만 이어 받기 전에 막힌다 (check_next_sort)
        sort_table = [
            DOMESTIC_SORT_BY_LABEL[sort] if sort in DOMESTIC_SORT_BY_LABEL else DOMESTIC_WEB_DEFAULT_SORT[direction]
            for direction in directions
        ]
    table = {
        'kind': kind,
        'legs': [[leg.origin.code, leg.origin.type, leg.destination.code, leg.destination.type, leg.date] for leg in legs],
        'conditions': condition_table,
        'sort': sort_table,
        'descending': descending,
    }
    return hashlib.sha256(json.dumps(table, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:8]


def next_token(
    kind: NextKind,
    version: int,
    skip: int,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    sort: str | None,
    descending: bool,
    arrival_after: str | None = None,
    only: NextOnly | None = None,
    arrival_unconfirmed: bool = False,
) -> str:
    """이어 받기 값을 만든다. 서버가 같은 version 의 캐시 목록을 `skip` 번째부터 준다 (국내선 같은 날 왕복은 오는 편 조건 `arrival_after` 도 담는다).

    `only` 는 국내선 왕복에서 한 방향만 꽉 찼을 때 이어 받을 방향이다 (`g` 가는 편, `o` 오는 편). 없으면 모든 방향을 이어 받는다.
    `arrival_unconfirmed` 는 처음 검색이 가는 편 전체의 가장 이른 도착을 확인하지 못했다는 표시로, 기준 시각 바로 뒤에 `u` 를 붙인다 (기준 시각이 없으면 붙이지 않는다).
    """
    token = f'{kind}{version}-{skip}-{_conditions_hash(kind, legs, conditions, sort, descending, only)}'
    if arrival_after:
        token += f"-{arrival_after.replace(':', '')}{'u' if arrival_unconfirmed else ''}"
    if only:
        token += f'-{only}'
    return token


def _next_malformed_error(token: str) -> BaenggipyoError:
    """`--next` 값의 모양이 맞지 않을 때의 에러 (모양 검사와 `read_next` 가 같이 쓴다)."""
    return BaenggipyoError(
        code='INVALID_ARGUMENT',
        message=f'--next 값의 모양이 맞지 않습니다: {token}',
        hint='앞 검색 결과의 next 값(국내선 왕복은 legs[].next)을 그대로 주세요',
    )


def check_next_shape(token: str) -> None:
    """`--next` 값의 모양만 본다. 노선·조건과 맞는지는 `read_next` 가 보므로, 공항을 해석하는 요청 전에 헛된 값을 막는 용도다.

    Raises:
        BaenggipyoError: 모양이 틀릴 때 (`INVALID_ARGUMENT`).
    """
    if NEXT_PATTERN.fullmatch(token) is None:
        raise _next_malformed_error(token)


def read_next(
    token: str,
    kind: NextKind,
    legs: list[NaverLeg],
    conditions: NaverFlightConditions,
    sort: str | None,
    descending: bool,
) -> NextPage:
    """`--next` 값을 읽고 지금 조건이 처음 검색과 같은지 본다. 기준 시각 뒤의 `u` 는 `NextPage.arrival_unconfirmed` 로 읽는다.

    Raises:
        BaenggipyoError: 모양이 틀리거나 다른 조건·종류의 값일 때 (`INVALID_ARGUMENT`).
    """
    matched = NEXT_PATTERN.fullmatch(token)
    if matched is None:
        raise _next_malformed_error(token)
    token_kind, version, skip, table, arrival, unconfirmed, only = matched.groups()
    # 방향 표시와 확인 못 함 표시는 국내선 왕복의 값에만 붙는다. 편도·국제선에 손으로 붙인 값은 요청 없이 빈 결과가 나오지 않게 막는다 (리뷰 수정 2026-12-19)
    if (only or unconfirmed) and (token_kind != 'd' or len(legs) != 2):
        raise _next_malformed_error(token)
    if token_kind != kind or table != _conditions_hash(kind, legs, conditions, sort, descending, 'g' if only == 'g' else 'o' if only == 'o' else None):
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='--next 값은 다른 조건으로 찾은 검색의 것입니다',
            hint='처음 검색과 같은 노선·날짜·승객·좌석·필터·카드 혜택(국제선)·정렬로 부르거나 --next 를 빼고 처음부터 다시 찾으세요 (--limit 은 바꿔도 됩니다)',
            details={'reason': 'NEXT_MISMATCH'},
        )
    return NextPage(
        version=int(version),
        skip=int(skip),
        arrival_after=f'{arrival[:2]}:{arrival[2:]}' if arrival else None,
        arrival_unconfirmed=unconfirmed == 'u',
        only='g' if only == 'g' else 'o' if only == 'o' else None,
    )


def next_version_missing_error() -> BaenggipyoError:
    """이어 받기 응답에 검색 번호(`__v`)가 없을 때의 에러. 만료가 아니라 응답 형식이 바뀐 것이다."""
    return BaenggipyoError(
        code='PARSE_ERROR',
        message='네이버 이어 받기 응답에 검색 번호(__v)가 없어 앞 묶음에 이어진 목록인지 확인하지 못했습니다',
        hint='비공식 API 응답 형식이 바뀌었을 수 있습니다. --next 를 빼고 처음부터 다시 찾으세요',
        details={'reason': 'NEXT_VERSION_MISSING'},
    )


def next_expired_error() -> BaenggipyoError:
    """이어 받을 서버 캐시가 사라졌을 때의 에러. 이어 받기 값의 version 은 처음 검색 뒤 약 15분(2026-12-19 실측)만 쓸 수 있다.

    `FareUnavailableError` 의 `SEARCH_EXPIRED` 는 상세의 항공권 ID 가 가리키는 검색이 만료된 것이라 이름을 따로 둔다.
    """
    return BaenggipyoError(
        code='INVALID_ARGUMENT',
        message=f'이어 받을 검색 결과가 만료됐습니다 (네이버가 처음 검색 뒤 약 {NEXT_TTL_MINUTES}분 동안만 둡니다)',
        hint='--next 를 빼고 처음부터 다시 찾으세요',
        details={'reason': 'NEXT_EXPIRED'},
    )


def check_next_sort(sort: str | None, next_page: str | None) -> None:
    """합계 순은 이어 받을 수 없다. 요청 전에 막는다.

    Raises:
        BaenggipyoError: `next_page` 가 있는데 `sort` 가 합계일 때 (`INVALID_ARGUMENT`).
    """
    if next_page is not None and sort == '합계':
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='--next 는 --sort 합계 와 함께 쓸 수 없습니다',
            hint='합계 순은 받은 묶음 안에서 다시 세워 이어 받으면 빠지거나 겹칩니다. --limit 을 늘리거나 --sort 가격 으로 찾으세요',
        )


def total_sort_widen_hint(limit: int, unit: str) -> str:
    """합계 순 안내(`합계 순은 네이버 가격순 앞의 N개 안에서 세웠습니다 …`) 끝에 붙일 괄호. 더 넓힐 수 있으면 `--limit 최대 N`, 이미 최대면 넓힐 수 없다는 말이다.

    Args:
        limit: 합계 순으로 세운 받은 수 (국제선은 3배로 받은 `fetch_limit`, 국내선은 `--limit`).
        unit: 세는 단위 (`개`·`편`). 조사(`이`·`가`)를 단위에 맞춘다.
    """
    if limit < MAX_LIMIT:
        return in_parens(limit_max_hint(limit, MAX_LIMIT))
    return f' ({MAX_LIMIT}{unit}{particle(unit, "이/가")} 한 번에 받을 수 있는 최대라 더 넓힐 수 없습니다. 합계 순은 --next 와 함께 쓸 수 없습니다)'


def next_batch_hint(next_value: str, limit: int) -> str:
    """다음 묶음을 받는 방법 문장 (`다음 묶음은 같은 조건에 --next 로 이 값을 붙여 부르세요: … (처음 검색 뒤 약 15분 안, --limit 최대 200)`)."""
    return (
        f'다음 묶음은 같은 조건에 --next 로 이 값을 붙여 부르세요: {next_value}'
        f'{in_parens(f"처음 검색 뒤 약 {NEXT_TTL_MINUTES}분 안", limit_max_hint(limit, MAX_LIMIT))}'
    )


def next_retry_hint() -> str:
    """이어 받을 값을 만들지 못했을 때 다시 부르는 방법 문장. 원인은 일시적인 것으로 보고 같은 `--next` 값으로 다시 부르게 한다."""
    return f'잠시 뒤 같은 --next 값으로 다시 부르세요 (처음 검색 뒤 약 {NEXT_TTL_MINUTES}분 안)'


def next_last_note(skip: int, *, has_items: bool, noun: str, ordinal: str) -> str:
    """이어 받은 묶음이 마지막일 때의 안내.

    Args:
        skip: 이어 받은 시작 위치(앞 묶음에서 받은 수).
        has_items: 이 묶음에 받은 항목이 있는지. 없으면 앞 검색에서 받은 것이 전부라는 안내다.
        noun: 항목 이름 (`항공권`·`편`). 받침에 맞춰 `이` 를 붙인다.
        ordinal: 순서 뒤 말 (`번째`·`번째 편`).
    """
    if has_items:
        return f'앞 검색에 이어 정렬 순서 {skip + 1}{ordinal}부터 보여 줍니다. 이 묶음이 마지막입니다'
    return f'앞 검색에서 받은 {noun}{particle(noun, "이/가")} 전부입니다. 이어 받을 {noun}{particle(noun, "이/가")} 없습니다'
