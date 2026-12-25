"""CLI 출력: 결과 JSON(stdout)·에러 JSON(stderr), 예외를 에러 JSON 으로 바꾸는 handle_errors, 터미널 판정."""

import json
import os
import sys
from collections.abc import (
    Iterator,
    Mapping,
)
from contextlib import contextmanager

import typer
from httpx import (
    HTTPError,
    HTTPStatusError,
    ProxyError,
)
from pydantic import (
    BaseModel,
    ValidationError,
)
from typer._click.exceptions import (
    ClickException,  # Typer 가 내장한 Click 의 예외. 비공개 경로라 Typer 업그레이드 시 확인 필요.
)
from typer._click.globals import get_current_context

from baenggipyo.core.browser import (
    CERT_HINT,
    PROXY_HINT,
    CertificateError,
    CorsBlockedError,
    EntryStatusError,
)
from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import (
    BRIEF_CONTEXT_KEY,
)
from baenggipyo.core.notes import tagged_notes
from baenggipyo.core.result import (
    PAGE_FIELDS,
    Result,
)
from baenggipyo.core.schema import is_request_validation_error

from typing import (
    Any,
    Literal,
)


# 이 환경 변수가 1 이면 터미널이어도 파이프처럼 쓴다 (한 줄 JSON, Click 평문 도움말). 명령을 가짜 터미널(PTY)에서 돌리는 LLM 에이전트용이다
# (VS Code Copilot·Gemini CLI 대화형 셸 등). PTY 에서는 도움말이 3배, JSON 이 1.6배 길었고 NO_COLOR·TERM=dumb 로는 거의 줄지 않았다 (2026-10-21 실측)
PLAIN_ENV: str = 'BAENGGIPYO_PLAIN'


def is_terminal(stream: Any) -> bool:
    """사람이 보는 터미널인지. `BAENGGIPYO_PLAIN=1` 이면 터미널이어도 아니라고 본다."""
    return stream.isatty() and os.environ.get(PLAIN_ENV) != '1'


# 도움말 모양 (최상위 Typer 의 rich_markup_mode, 하위 명령도 따른다). 터미널이면 Rich 상자로, 파이프(LLM 에이전트)면 Click 평문으로 쓴다.
# 파이프의 Rich 상자는 80칸 안에 테두리·여백을 넣느라 같은 도움말이 두 배 넘게 길고, 좁은 칸에서 설명을 … 로 자른다 (2026-10-15 실측)
HELP_MARKUP_MODE: Literal['rich'] | None = 'rich' if is_terminal(sys.stdout) else None


def _dumps(data: Any, pretty: bool | None) -> str:
    if pretty is None:
        pretty = is_terminal(sys.stdout)
    return json.dumps(
        data,
        ensure_ascii=False,
        indent=2 if pretty else None,
        separators=None if pretty else (',', ':'),
    )


def _order_pages(value: Any) -> Any:
    """결과 안을 끝까지 돌며 목록 결과(`items` 와 페이지 칸 여섯이 모두 있는 dict)의 키를 페이지 칸 → 나머지 → `items` 순으로 세운다.

    칸이 일부만 있는 dict 와 그 밖의 dict·list 는 모양 그대로 두고 안쪽만 돈다.
    """
    if isinstance(value, list):
        return [_order_pages(item) for item in value]
    if not isinstance(value, dict):
        return value
    ordered = {key: _order_pages(item) for key, item in value.items()}
    if 'items' not in ordered or not all(key in ordered for key in PAGE_FIELDS):
        return ordered
    rest = {key: item for key, item in ordered.items() if key not in PAGE_FIELDS and key != 'items'}
    return {**{key: ordered[key] for key in PAGE_FIELDS}, **rest, 'items': ordered['items']}


def emit(
    data: BaseModel | dict[str, Any],
    pretty: bool | None = None,
    notes: list[str] | None = None,
    brief: bool = False,
) -> None:
    """결과를 `{"notes": [...], "result": {...}}` 한 덩어리 JSON 으로 stdout 에 쓴다.

    값을 모르는 필드는 `null` 로 남기고, 그 항공권에 해당 없는 필드는 출력 모델이 키째 뺀다.

    `notes` 는 안내가 없어도 `[]` 로 늘 나온다. 안내마다 종류 태그(`[일부]`·`[참고]` 등)가 붙고(없으면 `[참고]`) 같은 안내는 하나만 남는다.
    `data` 가 `Result` 면 넘겨받은 `notes` 뒤에 그 결과의 안내가 붙는다. 목록 결과는 `result` 안에서 페이지 칸 여섯 → 그 명령의 다른 칸 →
    `items` 순이다. `brief` 면 출력 모델이 요약에서 빼는 필드도 뺀다 (`--brief`). "가격은 조회 시점 값이고 예약은 원 사이트에서" 같은
    늘 같은 안내는 결과마다 붙이지 않고 `baenggipyo guide` 와 `--help` 에 둔다 (에이전트 대화에 같은 문장이 결과마다 쌓인다).
    """
    context = {BRIEF_CONTEXT_KEY: True} if brief else None
    all_notes = list(notes or [])
    if isinstance(data, BaseModel):
        if isinstance(data, Result):
            all_notes.extend(data.notes)
        payload: dict[str, Any] = data.model_dump(mode='json', context=context)
    else:
        payload = dict(data)
    typer.echo(_dumps({'notes': tagged_notes(all_notes), 'result': _order_pages(payload)}, pretty))


def emit_error(
    code: str, message: str, hint: str | None = None, *, details: Mapping[str, Any] | None = None, **extra: Any
) -> None:
    """`{"error": {...}}` 를 stderr 에 쓴다. 터미널이면 들여쓰기, 아니면 한 줄.

    `extra` 의 None 은 해당 없음이라 키를 뺀다 (`entry_page=... else None`). 에러의 `details`(`BaenggipyoError.details`)는 따로 받아
    None 도 그대로 `null` 로 싣는다. details 의 None 은 모름이고, 해당 없는 값은 details 에 넣지 않는다 (출력 규약 "에러").
    """
    error: dict[str, Any] = {'code': code, 'message': message}
    if hint:
        error['hint'] = hint
    error.update({key: value for key, value in extra.items() if value is not None})
    error.update(details or {})
    # 들여쓰기는 stdout 이 아니라 에러를 쓰는 stderr 가 터미널인지로 정한다 (`baenggipyo ... | jq` 도 에러는 터미널에 보인다)
    typer.echo(_dumps({'error': error}, is_terminal(sys.stderr)), err=True)


def _validation_message(error: Any) -> str:
    """요청 모델 검증 오류 문구. 검증 함수가 던진 ValueError 는 pydantic 이 붙이는 'Value error, ' 를 뗀다."""
    if error.get('type') == 'value_error' and 'error' in error.get('ctx', {}):
        return str(error['ctx']['error'])
    return error['msg']


def _usage_hint() -> str:
    """사용법 오류(baenggipyo.cli.app.run)와 같은 '<명령> --help' 힌트. 명령 밖이면 일반 문구."""
    context = get_current_context(silent=True)
    if context is None:
        return '옵션 값을 확인하세요'
    return f"'{context.command_path} --help' 로 사용법을 확인하세요"


@contextmanager
def handle_errors(source: str) -> Iterator[None]:
    """예외를 `{"error": {...}}` JSON 으로 stderr 에 쓰고 exit code 1 (입력 검증 실패는 2) 로 끝낸다.

    LLM 이 실패 원인을 읽고 다음 행동(재시도, 조건 수정)을 고를 수 있도록
    코드와 힌트를 함께 남긴다. 예상하지 못한 예외도 traceback 대신 INTERNAL_ERROR 로 쓴다.
    """
    try:
        yield
    except BaenggipyoError as exc:
        # 다른 소스 때문에 난 에러는 details 의 source 가 이긴다
        emit_error(exc.code, exc.message, exc.hint, details={'source': source, **exc.details})
        # 조회 중에야 알 수 있는 입력 오류도 사용법 오류와 같은 exit code 2 로 맞춘다
        raise typer.Exit(code=2 if exc.code == 'INVALID_ARGUMENT' else 1)
    except ValidationError as exc:
        if not is_request_validation_error(exc):
            # 응답 모델 검증 실패는 소스 응답이 바뀐 것이다. 입력을 고쳐도 소용없다.
            emit_error(
                'PARSE_ERROR',
                f'{exc.title} 검증 실패: ' + '; '.join(error['msg'] for error in exc.errors()),
                '비공식 API 응답 형식이 바뀌었을 수 있습니다. 다른 소스를 쓰세요',
                source=source,
            )
            raise typer.Exit(code=1)
        emit_error(
            'INVALID_ARGUMENT',
            '; '.join(_validation_message(error) for error in exc.errors()),
            _usage_hint(),
            source=source,
        )
        # 사용법 오류와 같은 종류라 exit code 도 2 로 맞춘다.
        raise typer.Exit(code=2)
    except HTTPStatusError as exc:
        status = exc.response.status_code
        code = {
            404: 'NOT_FOUND',
            429: 'RATE_LIMITED',
        }.get(status, 'UPSTREAM_ERROR')
        # 요청 제한이 켜져 있으면 429 는 응답 훅이 쿨다운을 걸고 RateLimitedError 로 바꾼다. 여기 오는 429 는 제한을 끈
        # 정책(RateLimitPolicy(enabled=False))이라 쿨다운이 없으므로, 막아 두었다고 안내하지 않는다
        hint = {
            404: 'ID·공항 코드가 맞는지, 검색 결과가 만료되지 않았는지 확인하세요',
            429: '요청이 너무 잦습니다. 잠시 기다린 뒤 다시 시도하거나 그사이 다른 소스를 쓰세요',
        }.get(status, '비공식 API 라 스펙이 바뀌었을 수 있습니다')
        if isinstance(exc, EntryStatusError) and status >= 500:
            # 사이트 첫 화면 문서의 5xx 는 API 스펙 변경이 아니라 사이트 장애다 (재시도한 뒤에도 같았다). 스펙 변경으로 안내하면
            # 에이전트가 업데이트를 권한다
            hint = '사이트 첫 화면이 서버 오류를 줬습니다. 사이트 장애일 수 있으니 잠시 뒤 한 번만 다시 부르고, 같으면 다른 소스를 쓰세요'
        # 첫 화면 문서의 상태 코드로 낸 에러는 API 응답 에러와 갈라 볼 수 있게 표시한다 (매일 감시가 쓴다)
        emit_error(code, str(exc), hint, source=source, status=status, entry_page=True if isinstance(exc, EntryStatusError) else None)
        raise typer.Exit(code=1)
    except CorsBlockedError as exc:
        # 사이트 CORS 설정이 바뀌어 응답을 읽지 못했다. 다시 불러도 같아 다른 소스로 돌린다
        emit_error(
            'UPSTREAM_ERROR',
            f'{type(exc).__name__}: {exc}',
            '사이트가 이 요청의 응답을 막았습니다. 비공식 API 가 바뀌었을 수 있으니 다른 소스를 쓰세요',
            source=source,
        )
        raise typer.Exit(code=1)
    except ProxyError as exc:
        # 프록시 설정 문제는 다시 불러도 같아 설정을 가리킨다 (주소 해석 실패·지원하지 않는 프록시·프록시 연결 실패)
        emit_error('NETWORK_ERROR', f'{type(exc).__name__}: {exc}', PROXY_HINT, source=source)
        raise typer.Exit(code=1)
    except CertificateError as exc:
        # 브라우저가 인증서를 믿지 못했다. 다시 불러도 같아 OS 에 인증서를 넣으라고 가리킨다 (첫 화면은 `_entry_error` 가 같은 hint)
        emit_error('NETWORK_ERROR', f'{type(exc).__name__}: {exc}', CERT_HINT, source=source)
        raise typer.Exit(code=1)
    except HTTPError as exc:
        emit_error(
            'NETWORK_ERROR',
            f'{type(exc).__name__}: {exc}',
            '네트워크 상태를 확인하고 다시 시도하세요',
            source=source,
        )
        raise typer.Exit(code=1)
    except UnicodeEncodeError as exc:
        # 결과를 쓰다 난 것이다 (Windows 파이프의 cp949 처럼 출력 인코딩이 UTF-8 이 아님). ValueError 라 아래로 가면 응답 형식이 바뀐
        # PARSE_ERROR 로 보여 에이전트가 소스를 바꾼다. 메시지의 문자는 — 처럼 ASCII 로 나와 같은 인코딩의 stderr 에도 쓸 수 있다
        emit_error(
            'INTERNAL_ERROR',
            f'출력 인코딩({exc.encoding})으로 쓸 수 없는 문자가 있어 결과를 쓰지 못했습니다: {exc}',
            '환경 변수 PYTHONUTF8=1 을 설정하고 다시 실행하세요 (README 의 Windows 에서 쓸 때)',
            source=source,
        )
        raise typer.Exit(code=1)
    except (ValueError, LookupError) as exc:
        # JSON 이 아닌 응답(차단 페이지 등)의 JSONDecodeError 포함. KeyError·IndexError 는 응답이 예상과 다를 때(빈 목록 등)와 baenggipyo
        # 내부 버그일 때 모두 나서 코드만으로 가를 수 없다. 출력 규약대로 PARSE_ERROR 로 두되, 내부 버그일 수 있으니 --verbose 로 다시 실행하라고
        # 덧붙인다 (2026-10-17 리뷰. INTERNAL_ERROR 로 바꾸면 실제 응답 변화도 내부 오류로 보인다)
        hint = '응답이 예상한 형식이 아닙니다. 차단 페이지이거나 구조가 바뀌었을 수 있으니 다른 소스를 쓰세요'
        if isinstance(exc, LookupError):
            hint += '. 계속되면 baenggipyo 내부 오류일 수 있으니 baenggipyo --verbose <명령> 처럼 baenggipyo 바로 뒤에 --verbose 를 붙여 다시 실행해 보세요'
        emit_error('PARSE_ERROR', f'{type(exc).__name__}: {exc}', hint, source=source)
        raise typer.Exit(code=1)
    except (ClickException, typer.Exit):
        # 사용법 오류와 정상 종료는 baenggipyo.cli.app.run 이 처리한다
        raise
    except BrokenPipeError:
        # 읽는 쪽이 먼저 끝난 것이다 (`| head`). 내부 오류가 아니라 Typer 가 출력을 조용히 닫고 exit 1 로 끝낸다
        raise
    except Exception as exc:
        emit_error(
            'INTERNAL_ERROR',
            f'{type(exc).__name__}: {exc}',
            'baenggipyo 내부 오류입니다. 다른 소스를 쓰거나 baenggipyo --verbose <명령> 처럼 baenggipyo 바로 뒤에 --verbose 를 붙여 다시 실행해 보세요',
            source=source,
        )
        raise typer.Exit(code=1)
