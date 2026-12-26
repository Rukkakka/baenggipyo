import json
import logging
import re
import sys
from collections.abc import Sequence
from importlib.metadata import distribution
from importlib.resources import files
from pathlib import Path

import typer
from typer._click.exceptions import (  # Typer 0.27 은 Click 을 내부에 포함한다. 비공개 경로라 Typer 업그레이드 시 확인 필요.
    ClickException,
    NoArgsIsHelpError,
    UsageError,
)

from baenggipyo.cli import (
    naver,
    skyscanner,
)
from baenggipyo.cli.common.options import (
    PrettyOption,
    split_csv,
)
from baenggipyo.cli.common.output import (
    HELP_MARKUP_MODE,
    emit,
    emit_error,
    handle_errors,
)
from baenggipyo.core.browser import install_chromium
from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.state import state_dir
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient

from typing import Annotated


# SIGINT 로 끝난 프로세스의 관례적인 exit code (128 + 2). Typer 도 KeyboardInterrupt 를 이 값으로 바꾼다.
INTERRUPTED_EXIT_CODE: int = 130
INTERRUPTED_HINT: str = '호출한 쪽이 실행을 끊었습니다. 결과가 필요하면 같은 명령을 다시 실행하세요'
CLI_ERROR_HINT: str = 'baenggipyo 가 명령을 처리하지 못했습니다. 에러 JSON 을 baenggipyo --version 출력과 함께 그대로 사용자에게 보여 주세요'
# 설치본에는 pyproject.toml 의 force-include 로 패키지 안에, 편집 가능 설치에는 저장소 docs/ 에만 있다
GUIDE_FILE: str = 'llm.md'
GUIDE_URL: str = 'https://github.com/Rukkakka/baenggipyo/blob/main/docs/llm.md'
# 가이드에서 `guide <소스>` 로만 내는 소스 절의 제목. `guide` 는 이 절들을 뺀 공통 부분을 낸다. 처음 읽는 양을 줄이려고 나눴다
# (2026-10-23 실사용 검증: 에이전트 6개 모두 가이드 3,214토큰을 통째로 읽었고 도움말까지 작업마다 CLI 토큰의 43~53% 였다)
GUIDE_SOURCE_HEADINGS: dict[str, str] = {'naver': '## 네이버', 'skyscanner': '## 스카이스캐너'}
# `git log --oneline` 과 같은 짧은 커밋 해시 길이
SHORT_COMMIT_LENGTH: int = 7
# 이름이 바뀐 소스 명령 (0.9.0 까지의 이름 → 지금 이름). 예전 문서대로 부른 에이전트가 --help 를 뒤지지 않고 바로 새 이름으로 부르게 한다
RENAMED_COMMANDS: dict[str, str] = {'explore': 'search destinations'}
SOURCE_COMMAND_PATHS: tuple[str, ...] = ('baenggipyo naver', 'baenggipyo skyscanner')
# Click 이 없는 명령에 내는 문구. 예외에 명령 이름 칸이 없어 문구에서 읽는다
NO_SUCH_COMMAND_PATTERN: re.Pattern[str] = re.compile(r"No such command '([^']+)'")

app = typer.Typer(
    name='baenggipyo',
    help=(
        '항공권 조회 CLI (네이버 항공권·스카이스캐너). 결과는 JSON 으로 stdout 에, 에러는 '
        '{"error": {...}} JSON 으로 stderr 에 쓴다. 금액은 모두 원 단위. '
        '가격은 조회 시점 기준이며 예약 단계에서 바뀔 수 있고, 예약·결제는 결과 url 의 원 사이트에서 한다. '
        'LLM 에이전트는 처음 쓰기 전에 `baenggipyo guide` 를 읽는다.'
    ),
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    rich_markup_mode=HELP_MARKUP_MODE,
)
app.add_typer(naver.app, name='naver')
app.add_typer(skyscanner.app, name='skyscanner')


def show_version(value: bool) -> None:
    """`--version` 이 주어지면 버전 한 줄을 stdout 에 쓰고 명령을 실행하지 않고 끝낸다."""
    if not value:
        return
    # 메타데이터가 없는 깨진 설치도 에러 JSON 으로 낸다
    with handle_errors('version'):
        typer.echo(version_text())
    raise typer.Exit()


@app.callback()
def configure_logging(
    verbose: Annotated[bool, typer.Option('--verbose', '-v', help='재시도 등 진행 로그를 stderr 에 출력')] = False,
    version: Annotated[
        bool,
        typer.Option('--version', callback=show_version, is_eager=True, help='설치된 baenggipyo 버전을 출력하고 끝낸다'),
    ] = False,
) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.ERROR,
        format='%(levelname)s %(name)s: %(message)s',
    )
    # httpx 의 요청 로그는 쿼리와 경로의 세션 ID 를 그대로 찍는다. 요청 제한 훅이 가린 주소로 같은 줄을 남긴다 (`baenggipyo.core.http.client`)
    logging.getLogger('httpx').setLevel(logging.WARNING)


@app.command('guide')
def guide_command(
    source: Annotated[
        str | None,
        typer.Argument(help='naver 또는 skyscanner: 그 소스만의 주의점을 출력한다. 주지 않으면 공통 부분')
    ] = None,
) -> None:
    """LLM 에이전트용 사용 가이드를 출력한다 (명령 고르기, 출력 읽기, 에러 대응). 쓸 소스의 `guide <소스>` 도 읽는다.

    `--help` 처럼 JSON 이 아닌 마크다운 텍스트를 stdout 에 쓴다. 네트워크 요청은 보내지 않는다.
    """
    if source is not None and source not in GUIDE_SOURCE_HEADINGS:
        raise typer.BadParameter(f'naver 또는 skyscanner 중 하나입니다: {source}', param_hint='SOURCE')
    # 파일이 없는 깨진 설치도 에러 JSON 으로 낸다
    with handle_errors('guide'):
        typer.echo(guide_part(read_guide(), source), nl=False)


@app.command('install-browser')
def install_browser_command(
    pretty: PrettyOption = None,
) -> None:
    """baenggipyo 가 사이트에 요청할 때 쓰는 Chromium 을 내려받고 실제로 한 번 띄워 본다.

    처음 한 번, 그리고 baenggipyo 를 업데이트한 뒤 실행한다 (이미 있으면 내려받지 않는다). 결과(Chromium 버전·실행 파일 경로)는
    JSON 으로 stdout 에 쓴다. 내려받기 진행은 터미널에서 실행했거나 `baenggipyo --verbose install-browser` 로 실행했을
    때만 stderr 에 보인다 (--verbose 는 install-browser 앞에 붙는 전역 옵션이다).
    """
    with handle_errors('install-browser'):
        emit(install_chromium(), pretty)


@app.command('limits')
def limits_command(
    reset: Annotated[
        list[str] | None,
        typer.Option('--reset', help='쿨다운·요청 기록을 지울 소스 (naver, skyscanner). 반복하거나 쉼표로 구분')
    ] = None,
    pretty: PrettyOption = None,
) -> None:
    """소스별 요청 제한 상태 (쿨다운 남은 시간, 최근 1분 요청 수, 정책).

    상태는 모든 baenggipyo 프로세스가 공유한다 (BAENGGIPYO_STATE_DIR, 기본 ~/.cache/baenggipyo).
    """
    clients = {
        'naver': NaverClient,
        'skyscanner': SkyscannerClient,
    }
    sources = split_csv(reset, tuple(clients), '--reset')
    # 상태 파일을 읽고 쓰므로 권한·디스크 오류도 에러 JSON 으로 낸다
    with handle_errors('limits'):
        for source in sources:
            clients[source]().rate_limiter.reset()
        emit(
            {
                'state_dir': str(state_dir()),
                'sources': [client().rate_limiter.status() for client in clients.values()],
            },
            pretty,
        )


def guide_part(text: str, source: str | None) -> str:
    """가이드에서 공통 부분(`source` 가 None) 또는 한 소스의 절을 꺼낸다. 소스 절은 `GUIDE_SOURCE_HEADINGS` 제목부터 다음 `## ` 제목 앞까지다."""
    sections = re.split(r'(?m)^(?=## )', text)
    headings = tuple(GUIDE_SOURCE_HEADINGS.values())
    if source is None:
        return ''.join(section for section in sections if not section.startswith(headings))
    return ''.join(section for section in sections if section.startswith(GUIDE_SOURCE_HEADINGS[source]))


def read_guide() -> str:
    """패키지에 들어 있는 가이드를, 없으면(편집 가능 설치) 저장소의 `docs/llm.md` 를 읽는다.

    Raises:
        BaenggipyoError: 둘 다 없을 때 (`INTERNAL_ERROR`, 설치가 깨짐).
    """
    packaged = files('baenggipyo').joinpath(GUIDE_FILE)
    if packaged.is_file():
        return packaged.read_text(encoding='utf-8')
    # src/baenggipyo/cli/app.py → 저장소 루트
    in_repo = Path(__file__).resolve().parents[3] / 'docs' / GUIDE_FILE
    if in_repo.is_file():
        return in_repo.read_text(encoding='utf-8')
    # 일반 내부 오류 힌트(다른 소스를 쓰라는 안내)는 여기에 맞지 않는다
    raise BaenggipyoError(
        code='INTERNAL_ERROR',
        message=f'설치된 baenggipyo 에 LLM 가이드 파일({GUIDE_FILE})이 없습니다',
        hint=f'README 의 설치 방법대로 baenggipyo 를 다시 설치하세요. 같은 내용은 {GUIDE_URL} 에서도 볼 수 있습니다',
    )


def version_text() -> str:
    """`baenggipyo --version` 이 쓰는 한 줄 (`baenggipyo 0.2.0 (커밋 a1b2c3d)`).

    버전은 pyproject.toml 에만 적고 설치 메타데이터에서 읽는다. `main` 을 git 주소로 설치하면 릴리스 사이의 커밋도
    버전이 같으므로, pip·uv 가 남긴 `direct_url.json`(PEP 610)의 커밋을 붙인다. PyPI 설치는 버전만 쓴다. 편집 가능
    설치는 저장소 코드를 그대로 따라가 버전만으로는 어느 코드인지 알 수 없어 `(개발 설치)` 를 붙인다.
    """
    dist = distribution('baenggipyo')
    text = f'baenggipyo {dist.version}'
    origin = json.loads(dist.read_text('direct_url.json') or '{}')
    commit = origin.get('vcs_info', {}).get('commit_id')
    if commit:
        return f'{text} (커밋 {commit[:SHORT_COMMIT_LENGTH]})'
    if origin.get('dir_info', {}).get('editable'):
        return f'{text} (개발 설치)'
    return text


def usage_hint(exc: UsageError, command: str) -> str:
    """사용법 오류의 hint. 이름이 바뀐 명령이면 새 이름을, 아니면 그 명령의 `--help` 를 알린다."""
    match = NO_SUCH_COMMAND_PATTERN.match(exc.message)
    renamed = RENAMED_COMMANDS.get(match.group(1)) if match and command in SOURCE_COMMAND_PATHS else None
    if renamed is not None:
        return f"명령 이름이 '{renamed}' 로 바뀌었습니다. '{command} {renamed} --help' 로 사용법을 확인하세요"
    return f"'{command} --help' 로 사용법을 확인하세요"


def run(argv: Sequence[str] | None = None) -> int:
    """CLI 를 실행하고 exit code 를 돌려준다.

    Typer 를 standalone 모드 없이 돌려 사용법 오류도 `{"error": {...}}` JSON 으로
    stderr 에 쓴다 (exit 2). 그래서 stdout 은 결과 JSON, stderr 는 에러 JSON 이라는
    규칙에 예외가 없다. 인자 없이 실행하면 `--help` 처럼 도움말을 stdout 에 쓴다.
    Ctrl+C 로 끊기면 INTERRUPTED 에러 JSON 을 쓰고 130 으로 끝난다.
    """
    try:
        result = app(args=argv, prog_name='baenggipyo', standalone_mode=False)
    except NoArgsIsHelpError as exc:
        typer.echo(exc.format_message())
        return 0
    except UsageError as exc:
        command = exc.ctx.command_path if exc.ctx is not None else 'baenggipyo'
        emit_error(
            'INVALID_ARGUMENT',
            exc.format_message(),
            usage_hint(exc, command),
            command=command,
        )
        return exc.exit_code
    except ClickException as exc:
        # 사용법 오류가 아닌 Click 오류 (파일 인자 오류 등). 지금 명령에서는 나오지 않지만 Typer·Click 이 낼 수 있다
        emit_error('CLI_ERROR', exc.format_message(), CLI_ERROR_HINT)
        return exc.exit_code
    except typer.Abort:
        # 프롬프트 입력 중 EOF. baenggipyo 에는 프롬프트가 없지만 중단은 모두 같은 코드로 알린다
        emit_error('INTERRUPTED', '중단되었습니다', INTERRUPTED_HINT)
        return 1
    if result == INTERRUPTED_EXIT_CODE:
        # Typer 는 KeyboardInterrupt 를 아무것도 쓰지 않고 Exit(130) 으로 바꿔 돌려준다.
        # handle_errors 도 BaseException 인 KeyboardInterrupt 는 잡지 않으므로 여기서 에러 JSON 을 쓴다
        emit_error('INTERRUPTED', '인터럽트(Ctrl+C, SIGINT)로 중단되었습니다', INTERRUPTED_HINT)
        return result
    return result if isinstance(result, int) else 0


def main() -> None:
    sys.exit(run())
