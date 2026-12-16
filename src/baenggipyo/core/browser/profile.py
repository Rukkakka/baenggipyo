"""브라우저 기록 폴더(프로필)를 소스별로 이어 쓰고, 다른 프로세스가 쓰는 중이면 임시 폴더를 쓰는 코드."""

import atexit
import errno
import logging
import shutil
import sys
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from baenggipyo.core.state import state_dir

from typing import IO


if sys.platform == 'win32':
    import msvcrt
else:
    import fcntl


logger = logging.getLogger(__name__)

# 임시 기록 폴더를 쓰는 중임을 알리는 잠금 파일 이름. `_sweep_temp_profiles` 가 본다
TEMP_PROFILE_LOCK_NAME = '.baenggipyo-lock'
# 이 시간(초)보다 덜 지난 임시 기록 폴더는 치우지 않는다. 주인 프로세스가 끝난 뒤에도 Chromium 이 몇 초 동안 폴더에 쓴다
# (2026-11-24 실측: `atexit` 정리 뒤 Chromium 이 닫히며 폴더를 다시 만들었다). 막 만든 폴더(잠금 파일을 만들기 전)도 이 시간 동안은 건드리지 않는다
STALE_TEMP_PROFILE_SECONDS = 60


class ProfileDir:
    """`BrowserOptions.persistent_profile` 가 쓰는 브라우저 기록 폴더 하나와 그 잠금.

    Attributes:
        path: Chromium 의 `user_data_dir`.
        lock: 잠금을 쥔 파일. 기록 폴더면 `<source>-profile.lock`, 임시 폴더(`temporary`)면 폴더 안의 `TEMP_PROFILE_LOCK_NAME`,
            잠그지 못했으면 None.
        temporary: 다른 명령이 기록 폴더를 쓰는 중이라 새로 만든 임시 폴더인지. 임시 폴더는 닫을 때 지우고, 끊겨 닫지 못하고 끝나면
            프로세스가 끝날 때 지운다. 그래도 Chromium 이 닫히며 다시 쓴 파일은 다음 명령이 치운다 (`_sweep_temp_profiles`).
    """

    def __init__(self, path: Path, lock: IO[str] | None, temporary: bool) -> None:
        self.path = path
        self.lock = lock
        self.temporary = temporary
        if temporary:
            # Ctrl+C 로 끊겨 닫기(`release`)가 불리지 않고 끝나도 임시 폴더가 남지 않게 한다
            atexit.register(self._remove_at_exit)

    def _remove_at_exit(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)

    def release(self, remove: bool) -> None:
        """폴더를 지우고(`remove` 이거나 임시 폴더) 잠금을 푼다. 지우다 실패하면 경고만 남긴다.

        Chromium 이 닫힌 뒤에 불러야 한다. 기록 폴더는 잠금을 쥔 채 지워, 지우는 사이 다른 명령이 그 폴더를 쓰지 않게 한다.
        임시 폴더는 잠금 파일이 폴더 안이라 (Windows 는 열린 파일을 지우지 못한다) 잠금을 먼저 풀고 지운다.
        """
        if self.temporary:
            self._unlock()
        try:
            if remove or self.temporary:
                try:
                    shutil.rmtree(self.path)
                except FileNotFoundError:
                    pass
                except OSError as error:
                    logger.warning('브라우저 기록 폴더를 지우지 못했습니다 (%s): %s', self.path, error)
        finally:
            if self.temporary:
                atexit.unregister(self._remove_at_exit)
            self._unlock()

    def _unlock(self) -> None:
        lock, self.lock = self.lock, None
        if lock is not None:
            with suppress(OSError):
                _unlock_nonblocking(lock)
            with suppress(OSError):
                lock.close()


def _try_lock_nonblocking(file: IO[str]) -> bool:
    """기다리지 않고 배타 잠금을 건다. 다른 쪽이 쥐고 있으면 False. 그 밖의 `OSError` 는 그대로 올린다."""
    if sys.platform == 'win32':
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            if error.errno in (errno.EACCES, errno.EDEADLK):
                return False
            raise
    else:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def _unlock_nonblocking(file: IO[str]) -> None:
    if sys.platform == 'win32':
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(file, fcntl.LOCK_UN)


def _sweep_temp_profiles(source: str, now: float) -> None:
    """끊겨 남은 같은 소스의 임시 기록 폴더(`baenggipyo-<source>-profile-*`)를 치운다. 실패해도 예외를 내지 않는다.

    `STALE_TEMP_PROFILE_SECONDS` 보다 덜 지난 폴더, 다른 명령이 잠금 파일을 쥔 폴더는 건드리지 않는다.
    """
    try:
        folders = list(Path(tempfile.gettempdir()).glob(f'baenggipyo-{source}-profile-*'))
    except OSError as error:
        logger.debug('임시 기록 폴더를 찾지 못했습니다: %s', error)
        return
    for folder in folders:
        try:
            if not folder.is_dir() or now - folder.stat().st_mtime < STALE_TEMP_PROFILE_SECONDS:
                continue
            lock_path = folder / TEMP_PROFILE_LOCK_NAME
            if lock_path.exists():
                with open(lock_path, 'a+', encoding='utf-8') as lock:
                    if not _try_lock_nonblocking(lock):
                        continue
                    _unlock_nonblocking(lock)
            shutil.rmtree(folder, ignore_errors=True)
        except OSError as error:
            logger.debug('임시 기록 폴더를 치우지 못했습니다 (%s): %s', folder, error)


def acquire_profile(source: str) -> ProfileDir:
    """이 소스의 브라우저 기록 폴더(`<state_dir>/browser/<source>-profile`)를 쓸 권리를 얻는다.

    잠금 파일(`<source>-profile.lock`)에 기다리지 않는 배타 잠금을 건다. 얻으면 그 기록 폴더를 이어 쓰고, 다른 명령이 쥐고
    있거나 잠금 파일을 열지 못했으면(경고 로그) 새 임시 폴더를 쓴다. 같은 폴더를 Chromium 둘이 함께 쓰면 안 되기 때문이다.
    잠금은 닫을 때 푼다 (`ProfileDir.release`). 임시 폴더는 시스템 임시 폴더에 만들고 그 안의 잠금 파일을 잠근다.
    시작할 때 끊겨 남은 같은 소스의 임시 폴더(`_sweep_temp_profiles`)를 치운다.
    """
    _sweep_temp_profiles(source, time.time())
    base = state_dir() / 'browser'
    lock: IO[str] | None = None
    try:
        base.mkdir(parents=True, exist_ok=True)
        lock = open(base / f'{source}-profile.lock', 'a+', encoding='utf-8')
        if _try_lock_nonblocking(lock):
            return ProfileDir(base / f'{source}-profile', lock, temporary=False)
    except OSError as error:
        logger.warning('브라우저 기록 폴더를 잠그지 못해 임시 폴더를 씁니다: %s', error)
    if lock is not None:
        with suppress(OSError):
            lock.close()
    path = Path(tempfile.mkdtemp(prefix=f'baenggipyo-{source}-profile-'))
    temp_lock: IO[str] | None = None
    try:
        temp_lock = open(path / TEMP_PROFILE_LOCK_NAME, 'a+', encoding='utf-8')
        if not _try_lock_nonblocking(temp_lock):
            temp_lock.close()
            temp_lock = None
    except OSError as error:
        logger.warning('임시 기록 폴더의 잠금 파일을 잠그지 못했습니다: %s', error)
        if temp_lock is not None:
            with suppress(OSError):
                temp_lock.close()
        temp_lock = None
    return ProfileDir(path, temp_lock, temporary=True)
