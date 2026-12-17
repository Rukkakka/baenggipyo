"""네이버 GraphQL 응답 풀기: 선택 필드 오류 판별, 데이터·판매처 목록 꺼내기."""

from collections.abc import Callable

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.providers.naver.api.models.response.common import (
    NaverGraphQLResponseModel,
)
from baenggipyo.providers.naver.service.common.constants import OTA_OPTIONAL_FIELDS

from typing import (
    TypeVar,
)


T = TypeVar('T')


DataT = TypeVar('DataT')


def only_optional_errors(response: NaverGraphQLResponseModel, optional_fields: frozenset[str]) -> bool:
    """GraphQL 에러가 있고 모두 `optional_fields` 칸(경로에 그 이름이 있는 칸)에서만 났는지. `path` 가 없는 에러는 어느 칸인지 몰라 아니라고 본다."""
    return bool(response.errors) and all(
        error.path and any(part in optional_fields for part in error.path) for error in response.errors
    )


def unwrap_graphql(
    response: NaverGraphQLResponseModel,
    value: T | None,
    what: str,
    optional_fields: frozenset[str] = frozenset(),
) -> T:
    """GraphQL 응답에서 결과(`value`, 응답의 `data` 에서 꺼낸 값)를 꺼낸다.

    잘못된 변수(`BAD_USER_INPUT`)는 입력을 CLI 에서 미리 검사하므로 사이트 API 가 바뀐 경우다.

    GraphQL 부분 에러는 그 칸만 null 이고 나머지 `data` 는 온다. 본 결과에 덧붙여 받는 칸(`optional_fields`: 달력의 항공사 코드·경유 횟수 등)에서만
    에러가 났으면 던지지 않는다. 그 칸은 null(모름)로 나가고 덧붙인 칸 하나 때문에 명령 전체를 잃지 않는다. 서버가 이 칸들에 에러를 낸 적은
    없고(2026-12-05), 응답에 에러를 넣어 태워 본 갈래다.

    Raises:
        BaenggipyoError: `optional_fields` 밖의 GraphQL 에러가 있거나 결과가 없을 때 (`UPSTREAM_ERROR`).
    """
    if value is not None and optional_fields and only_optional_errors(response, optional_fields):
        return value
    if response.errors or value is None:
        message = next((error.message for error in response.errors if error.message), None)
        codes = sorted({str((error.extensions or {}).get('code')) for error in response.errors if error.extensions})
        raise BaenggipyoError(
            code='UPSTREAM_ERROR',
            message=f'네이버 {what} 조회가 실패했습니다' + (f': {message}' if message else '') + (f' ({", ".join(codes)})' if codes else ''),
            hint='네이버 항공권 API 가 바뀌었을 수 있습니다. 스카이스캐너를 쓰거나 baenggipyo 를 업데이트하세요',
        )
    return value


def unwrap_graphql_list(
    response: NaverGraphQLResponseModel,
    data: DataT | None,
    pick: Callable[[DataT], T | None],
    what: str,
    optional_fields: frozenset[str],
) -> T | None:
    """덧붙인 칸을 받는 목록 응답(`data`)에서 목록을 `pick` 으로 꺼낸다 (달력·어디든지). 에러가 없으면 목록만 null 이어도 그대로 `None`(빈 결과)이다.

    에러가 있거나 `data` 가 없을 때만 `unwrap_graphql` 로 가린다: 덧붙인 칸의 에러는 목록이 왔을 때만 넘기고, 목록째 null 이면
    (null 이 될 수 없는 칸의 에러가 위로 올라온 것) 던진다.

    Raises:
        BaenggipyoError: `unwrap_graphql` 과 같다 (`UPSTREAM_ERROR`).
    """
    value = pick(data) if data is not None else None
    if not response.errors and data is not None:
        return value
    return unwrap_graphql(response, value, what, optional_fields)


def unwrap_ota_list(response: NaverGraphQLResponseModel, value: T | None, what: str) -> tuple[T, bool]:
    """판매처 목록 응답에서 결과를 꺼낸다. 덧붙여 받는 칸(`OTA_OPTIONAL_FIELDS`: 결제당일 무료취소 표시, 해외업체의 한국어 사이트·고객센터)의 에러만 있으면 던지지 않는다.

    GraphQL 부분 에러는 그 칸만 null 이고 나머지 `data` 는 온다. 덧붙인 칸 하나 때문에 판매처 목록 전체를 잃지 않게 한다.
    에러에 `path` 가 없으면 어느 칸인지 몰라 `unwrap_graphql` 처럼 던진다. 한국어 사이트·고객센터 칸이 비면 그 값은 null(모름)로 나가 따로 알리지 않는다.

    Returns:
        tuple[T, bool]: 결과와 결제당일 무료취소 표시(`refundPolicy`)를 못 받았는지.

    Raises:
        BaenggipyoError: 덧붙여 받는 칸 밖의 GraphQL 에러가 있거나 결과가 없을 때 (`UPSTREAM_ERROR`).
    """
    refund_missing = any(error.path and 'refundPolicy' in error.path for error in response.errors)
    return unwrap_graphql(response, value, what, OTA_OPTIONAL_FIELDS), refund_missing
