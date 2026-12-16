"""요청 주소·응답 본문에서 비밀 값을 가려 에러 문구를 만들고, 상태 코드 에러(`raise_for_status`)를 낸다."""

import json
import re
from urllib.parse import (
    urlsplit,
    urlunsplit,
)

from httpx import (
    HTTPStatusError,
    Request,
    Response,
)


BODY_PREVIEW_LIMIT: int = 2048
RETRY_BODY_PREVIEW_LIMIT: int = 200

# 경로에 세션 ID 같은 응답 값을 넣는 요청은 이 요청 확장(`extensions`) 키로 자리표시자를 남긴 엔드포인트(`/…/{session_id}`)를 넘긴다.
# 에러 메시지·재시도 로그·요청 로그는 실제 경로 대신 이것을 쓴다 (본문 가리기는 URL 에 닿지 않는다)
LOG_PATH_EXTENSION: str = 'baenggipyo_log_path'

# 에러 본문은 에러 JSON 의 message 로 나간다. 인증정보와 함께 세션·추적 ID(sessionId, traceId, requestId, X-Request-Id 등)도 가린다
# (AGENTS.md: 세션 토큰·쿠키·추적 ID 는 출력하지 않는다). 스카이스캐너 봇 차단 본문의 `redirect_to` 는 캡차 주소이고 쿼리에 추적 ID(uuid, vid)와
# 요청 경로(url, base64 라 폴링이면 세션 ID 가 든다)가 있어 통째로 가린다. vid 는 낱말 끝일 때만 본다 (provider 같은 키를 가리지 않게)
SENSITIVE_KEYWORDS: str = (
    r'token|secret|password|passwd|api[-_]?key|access[-_]?key|'
    r'private[-_]?key|service[-_]?key|authorization|cookie|credential|'
    r'session|trace|span[-_]?id|request[-_]?id|correlation[-_]?id|'
    r'uuid|vid\b|redirect[-_]?to'
)
SENSITIVE_KEY_PATTERN: re.Pattern[str] = re.compile(f'({SENSITIVE_KEYWORDS})', re.IGNORECASE)
# JSON 으로 읽히지 않는 본문(HTML 안의 JSON, 잘린 JSON)과 JSON 값 안에 든 JSON 문자열은 키·값이 따옴표에 싸여 온다. 따옴표를 건너뛰지 않으면
# `"sessionId": "…"` 를 가리지 못한다. HTML 스크립트의 JS 문자열 안 JSON 은 따옴표가 `\"` 로 와서 역슬래시도 건너뛴다. 값은 `\"` 에서 멈추되
# `https:\/\/` 처럼 따옴표가 아닌 글자 앞의 역슬래시는 값으로 읽는다. `Authorization: Bearer …` 는 인증 방식 낱말 뒤의 값까지 가린다
# (2026-11-24: 앞의 둘은 값이 그대로 나갔다. `raise_for_status` 로 재현)
_QUOTE: str = r'\\?["\']?'
_SECRET_VALUE: str = r'(?:[^"\'\\,\s&}\n]|\\(?!["\']))+'
SENSITIVE_TEXT_PATTERN: re.Pattern[str] = re.compile(
    rf'([\w-]*(?:{SENSITIVE_KEYWORDS})[\w-]*{_QUOTE}\s*[=:]\s*{_QUOTE}(?:(?:Bearer|Basic|Token|Digest)\s+)?)'
    rf'({_SECRET_VALUE})',
    re.IGNORECASE,
)
# 쿠키 줄(`Cookie: a=1; b=2`, `"set-cookie": "…"`)은 `;`·공백으로 이어진 쿠키를 모두 가리도록 줄 끝이나 따옴표까지 가린다. 위 패턴은 값을
# 공백에서 끊어 두 번째 쿠키부터 그대로 나갔다 (2026-11-24 재현)
COOKIE_TEXT_PATTERN: re.Pattern[str] = re.compile(
    rf'([\w-]*cookie{_QUOTE}\s*[=:]\s*{_QUOTE})((?:[^"\'\\\n<]|\\(?!["\']))+)',
    re.IGNORECASE,
)


def _redact_json(value: object) -> object:
    if isinstance(value, dict):
        return {
            key: '<redacted>'
            if SENSITIVE_KEY_PATTERN.search(str(key))
            else _redact_json(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_json(item) for item in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value


def _redact_text(value: str) -> str:
    return SENSITIVE_TEXT_PATTERN.sub(r'\1<redacted>', COOKIE_TEXT_PATTERN.sub(r'\1<redacted>', value))


def _safe_request_url(url: object, path: str | None = None) -> str:
    parts = urlsplit(str(url))
    netloc = parts.netloc.rsplit('@', 1)[-1]
    return urlunsplit((parts.scheme, netloc, parts.path if path is None else path, '', ''))


class ResponseStatusError(HTTPStatusError):
    """`HTTPStatusError` whose message carries a truncated response body."""


def _request_origin(exc: HTTPStatusError) -> str:
    """Name the request behind a status error without assuming one was attached.

    `HTTPStatusError.request` raises rather than returning None when the error
    was built without one, so the attribute is never read unguarded.
    """
    try:
        request = exc.request
    except RuntimeError:
        return '<unknown request>'
    return describe_request(request)


def describe_request(request: Request) -> str:
    """로그·에러 메시지에 쓰는 요청 이름: 메서드와 쿼리·계정 정보를 뗀 주소 (`LOG_PATH_EXTENSION` 이 있으면 그 경로)."""
    log_path = request.extensions.get(LOG_PATH_EXTENSION)
    return f'{request.method} {_safe_request_url(request.url, log_path if isinstance(log_path, str) else None)}'


def _body_preview(response: Response, limit: int = BODY_PREVIEW_LIMIT) -> str:
    """Render a response body short enough to sit inside an exception message.

    A body that was never read raises rather than returning text, so every
    failure here resolves to a marker instead of propagating.
    """
    try:
        body = response.text
    except Exception:
        return '<unread>'

    body = body.strip()
    if not body:
        return '<empty>'

    try:
        body = json.dumps(
            _redact_json(json.loads(body)),
            ensure_ascii=False,
        )
    except (json.JSONDecodeError, TypeError):
        body = _redact_text(body)

    if len(body) > limit:
        return f'{body[:limit]}... (truncated, {len(body)} chars)'
    return body


def raise_for_status(response: Response, limit: int = BODY_PREVIEW_LIMIT) -> None:
    """`Response.raise_for_status` that keeps the error body in the message.

    비공식 API 는 거절 사유를 본문에만 담아 보내므로 본문을 잘라 예외 메시지에
    붙인다. 헤더는 인증정보가 있으므로 넣지 않는다.

    Raises:
        ResponseStatusError: If the response carries a `4xx` or `5xx` status.
            It subclasses `HTTPStatusError`, so retry predicates that match on
            that type are unaffected.
    """
    try:
        response.raise_for_status()
    except HTTPStatusError as exc:
        raise ResponseStatusError(
            f'{_request_origin(exc)} -> '
            f'{response.status_code} {response.reason_phrase}\n'
            f'Response body: {_body_preview(response, limit)}',
            request=exc.request,
            response=exc.response,
        ) from None


def describe_failed_attempt(
    exc: BaseException | None,
    limit: int = RETRY_BODY_PREVIEW_LIMIT,
) -> str:
    """Render a failed attempt as one line for the retry log."""
    if exc is None:
        return '<no exception recorded>'
    if not isinstance(exc, HTTPStatusError):
        return f'{type(exc).__name__}: {exc}'

    body = ' '.join(_body_preview(exc.response, limit).split())
    return (
        f'{_request_origin(exc)} -> '
        f'{exc.response.status_code} {exc.response.reason_phrase} '
        f'| body: {body}'
    )
