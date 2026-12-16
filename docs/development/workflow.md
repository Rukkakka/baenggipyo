# Workflow

작업이 아이디어에서 `main` 에 들어가기까지의 절차. 형식 규칙은
[code-style.md](code-style.md), 버전 번호·태그·GitHub Release 는 [release.md](release.md) 를 본다.

## 모든 커밋은 이슈에서 시작한다

이슈는 커밋을 쓰기 **전에** 연다. "왜"는 이슈에 남기고, 커밋은 무엇을 바꿨는지와 이슈 번호만
말하면 된다. 이슈를 댈 수 없는 커밋은 아직 작업 범위가 정해지지 않았다는 신호다.

1. `.github/ISSUE_TEMPLATE/` 의 템플릿으로 **이슈를 연다.** 빈 이슈는 쓰지 않는다.
2. 브랜치에 있지 않다면 `main` 에서 **브랜치를 따고, 커밋하기 전에 빈 채로 push 한다**
   (`git push -u origin <브랜치>`). 브랜치를 처음 push 할 때 함께 올라간 커밋은 이슈 타임라인에 붙지
   않는다. 브랜치를 먼저 올려 둬야 이슈에서 그 이슈를 단 커밋이 보인다.
3. 그 브랜치에 이슈 번호를 달아 **커밋한다** (`Refs #12`).
4. **PR 을 연다.** `.github/PULL_REQUEST_TEMPLATE.md` 가 자동으로 채워진다. 해결한 이슈는 커밋이
   아니라 PR 본문에서 닫는다 (`Closes #12`).

## `main` 에 직접 커밋하지 않는다

커밋은 항상 브랜치에 한다. 한 줄 수정, 문서, 의존성 업데이트도 예외가 아니다. 모든 변경은 PR 을
거쳐 `main` 에 들어간다. "PR 하기엔 너무 작은" 변경은 없고, 작은 변경은 빨리 끝나는 PR 일 뿐이다.

그러니 파일을 고치기 전에 브랜치부터 딴다.

```
git switch main && git pull
git switch -c feature/naver-flight-search
git push -u origin feature/naver-flight-search   # 커밋 전에 빈 채로 올린다 (이슈에 커밋이 보이게)
```

이름은 `<type>/<짧은-slug>` 로 짓는다. `<type>` 은 `fix`, `feature`, `docs`, `chore`, `task` 중 작업의
대부분을 설명하는 것으로 고른다.

브랜치는 이슈 하나에 묶이지 않는다. 함께 리뷰할 만큼 관련 있다면 커밋 여러 개로 이슈 여러 개를
한 PR 에서 닫아도 된다. 한쪽이 리뷰 중일 때 다른 쪽이 먼저 들어갈 수 있을 만큼 독립적이면 브랜치를
나눈다.

실수로 `main` 에 커밋했다면 push 하지 말고, 브랜치로 옮긴 뒤 `main` 을 되돌린다.

```
git switch -c feature/naver-flight-search   # 커밋을 그대로 가져간다
git branch -f main origin/main
```

## 템플릿을 꼭 쓴다

이슈 폼과 PR 템플릿은 반년 뒤에 보는 사람이 diff 만으로 맥락을 복원하지 않아도 되게 하려고 있다.
시간을 아끼려고 섹션을 지우지 말고 채운다. 정말 해당 없는 섹션은 제목을 지우는 대신 이유를 한 줄로 적는다.

작업 종류에 따라 이슈 템플릿을 고른다.

| 템플릿 | 라벨 | 쓰는 경우 |
| --- | --- | --- |
| 🐛 버그 제보 | `bug` | 명령이 문서와 다르게 동작함, 비공식 API 변경으로 깨짐 |
| ✨ 기능 | `feature` | 새 소스, 명령, 옵션, 엔드포인트 |
| 📝 문서 | `docs` | 문서가 빠졌거나, 틀렸거나, 불명확함 |
| 🧹 잡무 | `chore` | 의존성, 도구, 설정, 정리 |
| ✅ 작업 | `task` | 위 어디에도 맞지 않는 계획된 작업 |

PR 템플릿의 `변경 종류` 도 같은 다섯 이름을 쓴다. PR 이 닫는 이슈와 맞춘다.

## 커밋 하나에 관심사 하나

작업 트리에 마침 있었다는 이유로 상관없는 수정을 기능 커밋에 섞지 않는다. `git add -A` 대신
`git add <path>` 로 골라서 스테이징한다. 관심사가 둘이면 이슈도 둘, 커밋도 둘이다.

## PR 을 열기 전에

- [검증과 테스트](README.md#검증과-테스트) 원칙대로 확인했다. 가짜 응답으로만 확인했다면 그 이유를,
  테스트를 추가했다면 드문 엣지케이스인지 핵심 동작인지 PR 에 적었다.
- 명령·옵션·출력 필드·에러 코드·요청 제한 정책이 바뀌었다면 해당 `docs/<source>.md`·`docs/common.md`와
  [output-contract.md](output-contract.md) 를 고쳤다. 명령을 추가·삭제했거나 에이전트가 틀리기 쉬운 해석 규칙이 바뀌었다면
  `docs/llm.md` 도 고쳤다.
- 사용자(에이전트 포함)에게 보이는 변경이면 `CHANGELOG.md` 의 `Unreleased` 에 적었다
  ([CHANGELOG 쓰는 법](release.md#changelog-쓰는-법)).
- 모듈을 추가·이름 변경·삭제했다면 해당 `docs/development/providers/<source>.md`와 `AGENTS.md`의 관련 구조 설명을 고쳤다.
- 명령을 추가·삭제했다면 매일 API 감시 목록(`scripts/monitor/api_check.py` 의 `GROUPS`)도 고쳤다. 국제선·국내선이 다르게 동작하면 둘 다
  넣었다 ([매일 API 감시](README.md#매일-api-감시)).
- diff 와 새 픽스처에 토큰, 쿠키, 세션·추적 ID 같은 값이 없고, 픽스처의 항공권·가격은 가상 데이터다.
- 의존성을 바꿨다면 `pyproject.toml` 에 반영했고, 범위는 기존 항목처럼 상한을 둔다
  (`'httpx>=0.28,<0.29'`). 예외는 scrapling 이 하한만 두어 그대로 옮긴 항목(`curl_cffi` 등)이다. 상한을 두면 scrapling 이 하한을 올릴 때 함께 설치할 수 없게 되므로
  scrapling 자체의 상한(`<0.6`)으로 묶고, 올릴 때 그 목록을 다시 확인한다 (`pyproject.toml` 주석).
- 브라우저 계층(`core/browser/`·`core/http/`·`core/ratelimit.py`·`core/state.py`)이나 `cli/app.py` 를 바꿨다면 `scripts/ci/browser_check.py` 를 로컬에서 돌렸다
  ([브라우저 확인](README.md#브라우저-확인-ci)).

PR 을 열면 [CI](../../.github/workflows/ci.yml) 가 `ruff check`·`mypy`·전체 `pytest`(Ubuntu·macOS·Windows ×
Python 3.11·3.12·3.13·3.14)·설치본 확인(`baenggipyo --version`, `baenggipyo guide`·`guide naver`·`guide skyscanner` 를 이은 것과 `docs/llm.md` 비교)·`docs/llm.md` 200줄 검사를 돌린다.
문서만 바꾼 PR(`docs/` 아래, 맨 위 `.md`, `LICENSE`, `.claude/`, 이슈·PR 템플릿)은 `pytest` 를 건너뛴다. 린트·설치본 확인은 늘 돈다 (테스트는 문서를 읽지 않는다).
다만 `.claude/workflows/` 두 파일의 args 풀기 블록이 같은지 보는 테스트는 린트에서 늘 돈다.
머지 조건(main 보호 규칙의 필수 검사)은 마지막 `CI 결과` 검사 하나다. 앞 검사(바뀐 파일 분류·린트·pytest·설치본 확인·브라우저 확인) 중 실패·취소가 있으면 실패하고, 통과·건너뜀뿐이면 통과한다.
PR 을 연 뒤 `main` 이 바뀌면 "Update branch" 로 최신 `main` 을 합쳐 CI 를 다시 통과해야 머지할 수 있다. 머지 뒤 `main` 에서는 CI 를 다시 돌리지 않는다.
브라우저·설치에 관련된 파일(`core/`, `cli/app.py`, `scripts/install/`, `scripts/ci/`, `pyproject.toml`, `ci.yml`)을 바꾼 PR 에서는
`브라우저 확인 (ubuntu-latest·macos-latest·windows-latest)` 잡도 돈다. 세 운영체제에서 한 줄 설치 스크립트로 PR 의 코드를 설치하고 가짜 사이트로 브라우저 요청을 확인하며,
돌면 통과해야 머지한다 (`CI 결과` 가 본다). 한국 시간 매주 월요일 03:23 과 릴리스 직전에도, Actions 탭에서 수동으로 돌려도 모든 검사가 돈다
(코드가 그대로여도 Chromium·의존성·러너 이미지가 바뀌어 깨질 수 있어서, 실패하면 GitHub 이 메일로 알린다). 감시 파일(`scripts/monitor/`, [api-monitor.yml](../../.github/workflows/api-monitor.yml))을 고친 PR 에서는 실제 API 를
부르는 [API 감시](README.md#매일-api-감시)도 한 번 돈다. 이 감시는 필수 검사가 아니다.
