"""요청 제한과 브라우저 쿠키가 쓰는 상태 폴더(`state_dir`)와 그 안의 JSON 안전 쓰기."""

import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from baenggipyo.core.errors import BaenggipyoError

from typing import TypeVar


T = TypeVar('T')

# Windows 는 다른 프로세스가 열고 있는 파일을 replace 로 바꾸거나 바뀌는 중인 파일을 열면 잠깐 PermissionError 가 난다. 몇 번 다시 해 본다
SHARING_RETRIES: int = 5
SHARING_RETRY_SECONDS: float = 0.02


class StateDirError(BaenggipyoError):
    """요청 제한 상태 디렉터리를 만들거나 쓰지 못했을 때 (`INTERNAL_ERROR`).

    두 소스가 같은 상태 디렉터리를 써서 다른 소스로 바꿔도 같이 실패한다. 그래서 일반 내부 오류 hint(다른 소스를 써라) 대신 경로를 바꾸라고
    안내한다 (2026-11-01 읽기 전용 디렉터리로 확인: 두 소스 모두 요청 전에 실패).

    Args:
        error: 상태 파일·디렉터리를 다루다 난 `OSError`.
    """

    def __init__(self, error: OSError) -> None:
        super().__init__(
            code='INTERNAL_ERROR',
            message=f'요청 제한 상태 디렉터리를 쓸 수 없습니다 ({type(error).__name__}: {error})',
            hint=f'모든 소스가 같은 상태 디렉터리({state_dir()})를 써서 다른 소스도 같이 실패합니다. 쓸 수 있는 디렉터리의 절대 경로를 '
                 '환경 변수 BAENGGIPYO_STATE_DIR 로 주고 다시 실행하세요',
        )


def _absolute_env_path(name: str) -> Path | None:
    """환경 변수의 경로. `~` 는 펼치고, 비었거나 상대 경로면 None.

    상대 경로는 프로세스마다 작업 디렉터리 기준으로 풀려 프로세스끼리 상태 파일을 공유하지 못한다 (XDG 명세도 상대 경로는 무시한다).
    """
    value = os.environ.get(name)
    if not value:
        return None
    path = Path(value).expanduser()
    return path if path.is_absolute() else None


def state_dir() -> Path:
    """상태 파일 디렉터리. `BAENGGIPYO_STATE_DIR` > `$XDG_CACHE_HOME/baenggipyo` > `~/.cache/baenggipyo`. 절대 경로가 아닌 값은 무시한다."""
    override = _absolute_env_path('BAENGGIPYO_STATE_DIR')
    if override:
        return override
    return (_absolute_env_path('XDG_CACHE_HOME') or Path.home() / '.cache') / 'baenggipyo'


def retry_sharing(action: Callable[[], T]) -> T:
    """Windows 의 일시적인 공유 위반(`PermissionError`)이면 잠깐 쉬고 다시 한다. 계속 나면(권한이 정말 없음) 마지막 에러를 올린다."""
    for _ in range(SHARING_RETRIES - 1):
        try:
            return action()
        except PermissionError:
            time.sleep(SHARING_RETRY_SECONDS)
    return action()


def write_json_atomic(path: Path, data: object) -> None:
    """상태 디렉터리의 JSON 파일을 임시 파일에 쓴 뒤 `replace` 로 바꿔 넣는다. 읽는 쪽은 잠그지 않아도 늘 온전한 한 벌을 읽는다.

    임시 파일 이름에 프로세스 ID 와 스레드 ID 를 넣어, 잠금 없이 쓰는 곳(판매처 이름표, 브라우저 쿠키)에서 두 프로세스나 한 프로세스의 두 스레드가
    같은 임시 파일을 덮어쓰지 않게 한다. 쓰다 실패하면 임시 파일을 지우고 `OSError` 를 그대로 올린다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        retry_sharing(lambda: temp.replace(path))
    finally:
        temp.unlink(missing_ok=True)
