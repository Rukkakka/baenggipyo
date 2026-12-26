# AGENTS.md

네이버 항공권·스카이스캐너에서 **지금 살 수 있는 항공권**을 조회하는 CLI (`baenggipyo`).
LLM 에이전트가 셸로 호출하는 도구라, 출력 형식과 에러 형식이 곧 API 다.
패키지 코드는 모두 `src/baenggipyo/` 아래에 있다.
사용자 문서(CLI 사용법)는 `docs/` 바로 아래, 개발 문서(구현 규약·소스별 개발 가이드)는 `docs/development/`에 있다.
처음 기여하는 사람용 안내는 `CONTRIBUTING.md` 다.
README 데모 GIF 는 `docs/demo/`, 그 녹화 도구(VHS 대본·후처리 스크립트)는 `scripts/demo/` 에 있다.
README 로고 `docs/logo.svg` 는 `scripts/logo/build_logo.py` 로 만든다. 글자를 외곽선으로 바꾼 파일이라 직접 고치지 않고 스크립트를 고쳐 다시 만든다.
처음 설치하는 사람용 한 줄 설치 스크립트는 `scripts/install/` 이다 ([한 줄 설치](docs/install.md#한-줄-설치)).
매일 새벽 두 소스의 모든 CLI 명령을 실제로 불러 보는 감시는 `scripts/monitor/` 와 `.github/workflows/api-monitor.yml` 이다 ([매일 API 감시](docs/development/README.md#매일-api-감시)).

**지금 상태: 두 소스 모두 구현.** 네이버·스카이스캐너 모두 `search airports`·`search flights`·`flight`·`calendar`·`search destinations` 가 실제 API 로
동작한다. 네이버는 국제선 가격 변동 `price-trend` 도, 스카이스캐너는 평소보다 싼 도시 `deals` 도 된다.

## 구조

| 경로 | 내용 |
| --- | --- |
| `cli/` | `app.py` — 최상위 명령(`limits`·`guide`·`install-browser`)과 실행 입구. `common/` — JSON·에러 출력(`output.py`), 공용 옵션 별칭과 옵션 값 검사·영어 별칭(`options.py`). `naver/`·`skyscanner/` — 명령 하나 = 파일 하나 (`naver/search/flights.py` 는 `naver search flights`), 하위 그룹은 폴더, 여러 명령이 쓰는 것은 `common.py` ([CLI 모듈 구성](docs/development/architecture.md#cli-모듈-구성)) |
| `core/http/` | `client.py` — `BaseHTTPClient`(httpx 클라이언트 수명주기, 소스별 브라우저 설정(`browser_*` 클래스 변수)과 transport 만들기(`browser_transport()`)), `create_base_url`, 요청 로그. `errors.py` — `raise_for_status`, 에러 본문의 민감 정보 가리기, `ResponseStatusError`. `retry.py` — 재시도 술어(`RETRYABLE_TRANSPORT_ERRORS`, `should_retry_idempotent`), `Retry-After` 읽기·기다리기. `__init__.py` 는 순환 import 를 막으려고 아무것도 다시 내보내지 않으니 하위 모듈에서 가져온다 |
| `core/browser/` | `BrowserTransport` — httpx 요청을 사이트 첫 화면을 연 Chromium(scrapling) 안의 fetch 로 보낸다. `transport.py`(`BrowserTransport`·`AsyncBrowserTransport`, 첫 화면 열기), `session.py`(`BrowserOptions`, 한 명령의 브라우저 상태 `BrowserState`: 첫 화면 요청 세기·실패 기억), `cookies.py`(쿠키 남기기·준비 쿠키), `profile.py`(스카이스캐너 브라우저 기록 폴더 이어 쓰기, `acquire_profile`), `fetch.py`(브라우저 안 fetch 스크립트 `FETCH_SCRIPT`·응답 만들기), `proxy.py`(`proxy_settings`), `errors.py`(브라우저 전송 오류 `CorsBlockedError`·`CertificateError`·`BrowserUnavailableError`, 첫 화면 에러 `EntryOpenError` 계열), `install.py`(`install-browser`, `install_chromium`). `__init__.py` 는 개요와 바깥에서 쓰는 이름 다시 내보내기 |
| `core/ratelimit.py` | 프로세스 간 공유 요청 제한 (`RateLimiter`, `RateLimitPolicy`, `RateLimitedError`) |
| `core/state.py` | 상태 디렉터리(`state_dir`, `StateDirError`)와 그 안의 JSON 쓰기(`write_json_atomic`, `retry_sharing`) |
| `core/result.py` | 명령 결과 모델의 베이스: `Result`(안내 `notes`), `PageFields`(목록 결과의 페이지 칸 여섯과 `items`), 페이지 칸 이름·순서(`PAGE_FIELDS`) |
| `core/notes.py` | 안내 종류 태그: `note(종류, 글)`·`prefixed`(말머리)·`tagged_notes`(출력 때 태그 없는 안내에 `[참고]`)·`NoteKind` |
| `core/flight.py` | 항공권 검색 조건 베이스(`FlightConditions`), 공통 출력 모델(`Airport`, `AirportSearchResult`, `SearchLeg`, `TechnicalStop`, `Segment`, `Journey`, `Itinerary`, `Offer`, `CalendarDay`, `Destination`)과 해당 없는 키·요약(`--brief`)에서 뺄 키 빼기(`FlightModel`), 판매처 운임 묶음 펴기(`shown_offers`), 달력 싼 날 고르기(`cheapest_days`), 공항 찾기 결과 만들기(`airport_result`)와 그 `--limit` 최대(`AIRPORT_MAX_LIMIT`) |
| `core/dates.py` | 날짜·시각 변환 (`KST`, `compact_date`, `compact_datetime`, `seconds_to_minutes`, `in_hours`) |
| `core/place.py` | 입력 공항 해석 묶기(`resolve_inputs`·`resolve_route`, `check_place_inputs`)·후보 고르기(`pick_place`, `candidate_label`) |
| `core/errors.py` | `BaenggipyoError` 계열 — CLI 가 `{"error": {...}}` 로 내보내는 에러. 다시 찾은 검색에 없는 항공권의 에러 고르기(`fare_missing_error`: 매진 또는 검색 미완료) |
| `core/schema.py` | `RequestModel` (`extra='forbid'`) / `ResponseModel` (`extra='allow'`), 응답 값으로 만드는 요청 모델 구간(`built_from_response`) |
| `core/korean.py` | 한글 이름 뒤 조사 고르기 (`particle`, `quoted`). [코드 형식 §1](docs/development/code-style.md#1-언어) 규칙용이라 호출부가 없어져도 지우지 않는다 |
| `providers/<source>/` | `api/` 아래층 (`client.py` · `models/request/` · `models/response/`, 네이버는 SSE 를 읽는 `stream.py` 도) → `service/` 윗층 (`common/`·`airport.py`·기능 폴더). request·response·service 는 같은 기능 이름 ([모듈 구성](docs/development/provider-conventions.md#모듈-구성)) |

소스별 비공식 API 의 엔드포인트·필드 의미는 각 provider 의 `api/client.py` docstring 과
`api/models/response/` 모델 설명에 적는다. 엔드포인트를 추가·수정하기 전에 먼저 읽고, 응답 형태는
CLI 직접 조회나 원본 응답으로 확인한다.

## 자주 쓰는 명령

```bash
.venv/bin/ruff check && .venv/bin/mypy       # 코드를 고쳤으면 둘 다 0건
.venv/bin/pytest tests/test_x.py::test_name  # 바꾼 부분 테스트만 이름으로 (전체 pytest 는 먼저 묻는다)
.venv/bin/baenggipyo <소스> <명령> ...        # 바뀐 동작은 실제 API 로 한 번 불러 확인
```

설치와 Windows 명령은 [개발 환경](docs/development/README.md)에 있다.

## 꼭 지킬 것

- **로그인 없는 기능만.** 계정·쿠키·API 키를 받지 않고, 로그인이 필요한 API(회원가·찜·가격 알림 등)나 사용자 대신 보내는 기능(예약·결제·문의)은 넣지 않는다. 승객 정보도 받지 않는다. 새 엔드포인트는 로그인 없이 호출되는지 먼저 확인한다. ([README 원칙](README.md#원칙-로그인-없는-기능만))
- **금액은 전부 원 정수.** 필드 이름에 단위를 붙인다 (`total_price_krw`). 총액과 1인 요금을 이름으로 구분하고, 한쪽만 오면 다른 쪽을 계산해 만들지 않는다. 다른 통화로 오면 환율을 추측하지 않는다.
- **시각은 각 공항 현지 시각** `YYYY-MM-DDTHH:MM`, 소요 시간은 분(`duration_minutes`). 시간대를 환산하지 않는다.
- **조회 결과는 stdout JSON `{"notes", "result"}`, 에러는 stderr JSON.** 도움말·자동완성·`guide`·`--version` 은 CLI 텍스트이며 `--verbose` 진행 로그는 stderr 로 나간다. 새 에러는 `BaenggipyoError` 로 코드·힌트를 붙여 던진다. 예외는 브라우저 안의 전송 오류(`CorsBlockedError`·`ProxyError`·`CertificateError`)와 첫 화면 단계 에러(`EntryConnectError`·`EntryStatusError`)로, 재시도 술어와 `handle_errors` 가 원래 httpx 종류대로 다루도록 httpx 예외(`EntryStatusError` 는 `HTTPStatusError`)로 두고 `handle_errors` 가 코드·힌트를 붙인다 ([출력 규약](docs/development/output-contract.md#에러)).
- **값이 없을 때:** 해당 없음 → 키 삭제, 모름 → `null`, 비어 있음 → `[]`.
- **매진·만료 운임은 내보내지 않는다.** 목록에서는 거르고, 상세에서는 `FareUnavailableError`. 가격을 캐시하지 않는다.
- **사이트가 보여 주는 사실과 어긋나지 않게 한다.** baenggipyo 는 사이트를 대체하는 도구가 아니라 사이트가 로그인 없이 보여 주는 것을 JSON 으로 그대로 받게 하는 창이라, 결과의 항공권·가격·순서·수는 그 사이트 웹에서도 같은 조건으로 볼 수 있는 것이어야 한다. 기능을 고치거나 새로 짤 때 그 화면이 쓰는 API·변수·기본값·정렬·계산을 먼저 확인하고, 웹에 없는 결과를 만들지 않는다 (다른 API 로 대신 찾기, 사용자가 고르지 않은 기준으로 받은 결과를 거르거나 합치기, 사용자가 고르지 않았는데 웹에서 고를 수 없는 기준으로 다시 줄 세우기, 후보 중 임의로 고르기, 웹에서 고를 수 없는 기본값·계산식). 웹도 받은 결과를 브라우저에서 정렬·거르므로, 웹 화면에서 고를 수 있는 정렬·필터와 같은 기준이면 받은 결과를 정렬·걸러도 된다. 기본 순서는 웹과 같게 하고, 사용자가 옵션으로 고른 정렬은 출력에 나오는 값 기준이면 웹에 없어도 된다. 가격은 계속 바뀌므로 웹과는 같은 때 본 결과끼리 비교한다. 웹에 있는데 baenggipyo 에 없는 기능은 괜찮다. 같은 API 로 더 편하게 다듬는 것(한 번에 더 받기, 사용자가 옵션으로 고른 조건으로 좁히기(웹에 없는 조건이어도 된다), 웹 UI 에 없지만 서버가 받는 조합)은 되지만, 웹과 다른 점은 그 소스 개발 가이드의 "웹과 다른 점" 절(없으면 만든다)에 무엇이 다르고 왜 사실이 어긋나지 않는지 적는다. 아래 "서버가 거른 결과를 다시 거르지 않는다" 는 이 원칙의 하위 규칙이다. ([README 원칙](README.md#원칙-사이트가-보여-주는-대로) · [웹 화면과의 대응](docs/development/provider-conventions.md#웹-화면과의-대응))
- **서버가 거른 결과를 같은 조건으로 다시 거르지 않는다.** 소스의 분류(코드셰어 항공사 등)를 다른 기준으로 다시 판정하지 않는다. 직접 거르는 건 서버가 받지 않는 조건과 서버 필터 없는 대체 조회뿐이고, 확인할 수 없어 뺀 항공권은 사유를 `notes`로 알린다. ([서버 필터와 클라이언트 후처리](docs/development/provider-conventions.md#서버-필터와-클라이언트-후처리))
- **원본 응답 통째·세션 토큰·쿠키·추적 ID 는 출력하지 않는다.** 예약은 `url` 의 원 사이트에서. 판매처 예약 링크는 원 사이트가 준 그대로 내며, 그 안의 검색 ID 는 예외다 ([내보내지 않는 정보](docs/development/output-contract.md#내보내지-않는-정보)).
- **모든 HTTP 요청은 브라우저로 보내고 요청 제한 훅을 거친다.** 새 클라이언트도 `transport=self.browser_transport()` 와 `rate_limit_hooks()` 를 `event_hooks` 로 넘기고(async 는 `async_browser_transport()`·`async_rate_limit_hooks()`), `base_header` 에 UA·Origin·Referer·Accept-Language 를 넣지 않는다. 브라우저가 붙이기 때문이다. 헤더는 사이트 웹이 그 API 에 실제로 붙이는 것만 실측해 넣는다. 폴링으로 다시 묻는 요청도 마찬가지다. 첫 화면이 스스로 부르는 요청은 훅을 거치지 않아 transport 가 `RateLimiter.record` 로 센다 (소스마다 끌 수 있다). ([브라우저 요청](docs/development/architecture.md#브라우저-요청))
- **명령을 추가·삭제하면 매일 API 감시 목록도 고친다.** `scripts/monitor/api_check.py` 의 `GROUPS` 에 넣고, 국제선·국내선이 다르게 동작하면 둘 다 넣는다. 빠뜨리면 `test_every_source_command_is_in_api_monitor` 가 실패한다. ([매일 API 감시](docs/development/README.md#매일-api-감시))
- **검증은 실제 API 로, 테스트는 최소로.** 코드를 바꾸면 CLI 직접 조회 같은 실제 API 호출로 확인한다 (요청은 최소로). 테스트는 아주 드문 엣지케이스나 틀어지면 안 되는 핵심 동작일 때만 추가한다. 전체 `pytest` 는 먼저 묻고, 평소에는 바꾼 부분 테스트 몇 개만 이름으로 골라 한 번 돌린다. ([검증과 테스트](docs/development/README.md#검증과-테스트))

## 문서 지도

공통 개발 규약 (`docs/development/`)

- [README.md](docs/development/README.md) — 개발 환경 설치, 검증과 테스트 원칙, 매일 API 감시
- [architecture.md](docs/development/architecture.md) — 계층 구조, 요청 흐름, 브라우저 요청, 요청 제한
- [provider-conventions.md](docs/development/provider-conventions.md) — provider 모듈 작성 규칙 (action id 명명, 재시도, 폴링, 모델 배치, 웹 화면과의 대응, 서버 필터와 클라이언트 후처리)
- [output-contract.md](docs/development/output-contract.md) — CLI 출력·에러·exit code 규약, 공통 항공권 필드 규칙
- [code-style.md](docs/development/code-style.md) — 문자열, import 순서, pydantic 선언, 타입 힌트, docstring, 테스트 코드 형식
- [workflow.md](docs/development/workflow.md) — 이슈 → 브랜치 → 커밋 → PR 절차
- [release.md](docs/development/release.md) — 버전 번호 규칙, CHANGELOG 쓰는 법, 릴리스·태그·GitHub Release 절차
- [agents.md](docs/development/agents.md) — 서브에이전트에 일을 나눠 맡기는 방식 (나눌지 정하기, 역할, 지시서, 띄우기 전 지시서 검사, 검증 분담, 동시 실행, 코드 리뷰 절차)
- [review-checklist.md](docs/development/review-checklist.md) — 코드 리뷰 관점별로 지난 리뷰에서 나온 버그 패턴과 지적하지 말 것 (고친 사람도 끝내기 전에 대 본다)

소스별 개발 가이드 (`docs/development/providers/`) — 그 소스에만 있는 구현·예외

- [네이버](docs/development/providers/naver.md) · [스카이스캐너](docs/development/providers/skyscanner.md)

## 문서 갱신

README는 로고·배지·기능 요약·빠른 시작(실제 출력 예시 하나)·설치 요약·LLM 연결 방법·설정(환경 변수)·제작 목적과 원칙·문서 링크·기여 안내를 담는다.
자세한 설치(준비물·PATH·운영체제별 명령·업데이트·삭제)는 `docs/install.md` 에 두고 README 에서 링크한다. README 는 PyPI 프로젝트
페이지로도 쓰여 상대 링크와 heading 앵커가 깨지므로, README 안의 링크는 같은 문서를 가리키는 것까지 GitHub 전체 주소로 적는다.
사용자 문서는 `docs/` 바로 아래, 개발 문서는 `docs/development/`에 둔다. CLI 문서는 LLM 에이전트에게 주는 사용 규칙이기도 하다.

`docs/llm.md` 는 에이전트가 가장 먼저 읽는 요약이다. `baenggipyo guide` 가 소스 절(`## 네이버`·`## 스카이스캐너`)을 뺀 공통 부분을, `baenggipyo guide <소스>` 가 그 절을 출력한다 (설치본에는 패키지 안으로 복사된다). 소스에만 해당하는 주의점은 소스 절에 두고, 소스 절은 문서 끝에 네이버·스카이스캐너 순서로 둔다 (CI 가 세 출력을 이어 문서와 비교한다). 짧게 유지하고 (200줄 이하), 링크는 설치본에서도 열리게 GitHub 전체 주소로 쓴다. 옵션 표·실측 근거는 넣지 않고 명령 고르기·출력 읽기·틀리기 쉬운 점·에러 대응만 적은 뒤 자세한 절로 링크한다.

| 바뀐 것 | 고칠 문서 |
| --- | --- |
| 한 소스의 명령·옵션·반환 필드·조회 한도 | `docs/<source>.md` |
| 명령 추가·삭제, 에이전트가 틀리기 쉬운 해석 규칙(단위·누락값·ID·현지 시각 등)·에러 대응 | `docs/llm.md` |
| 공통 사용법(출력·에러 대응)·요청 제한 정책 | `docs/common.md` |
| 설치·업데이트·삭제 방법, 준비물·PATH | `docs/install.md` (README 설치 절의 요약 표도 맞춘다) |
| 설치 스크립트(`scripts/install/`)가 하는 일 | `docs/install.md` 의 한 줄 설치 절. 사용자가 main 의 파일을 바로 받아 실행하므로 머지하는 즉시 적용된다. 머지 전에 CI 의 `브라우저 확인`이 세 운영체제에서 실제로 돌려 본다 |
| 한 소스의 구현·예외·API 조사 결과 | `docs/development/providers/<source>.md` |
| 여러 소스에 공통인 개발 규약 | `docs/development/` 바로 아래 문서 |
| 사용자(에이전트 포함)에게 보이는 변경 | `CHANGELOG.md` 의 `Unreleased` ([쓰는 법](docs/development/release.md#changelog-쓰는-법)) |

한 소스에만 해당하는 규칙·예외는 공통 문서에 적지 않고 그 소스 문서에 적는다. 명령의 인자·기본값·조회 한도·반환값·오류·주의사항은 해당 명령 절에서 설명한다. 요약 표는 해당 절과 일치시키고 다른 명령 절에 설명을 복사하지 않는다. 공통 규칙은 복사하지 않고 링크로 연결한다. 규칙 문장을 바꾸면 그 주제의 낱말로 `AGENTS.md`·`CLAUDE.md`·`docs/`·`.claude/` 를 검색해, 같은 규칙을 적은 다른 문장도 함께 고친다 (서브에이전트는 맡은 파일 밖에서 찾은 곳을 고치지 않고 보고한다).

명령을 실제로 추가하면 해당 문서의 `예정` 표시를 지운다.

## 작업 절차

**파일을 고치기 전에 계획을 설명하고 허락을 받는다.** 코드·문서·설정을 고치기 전에 아래를 쉬운 말로 자세히 설명하고,
사용자가 허락한 뒤 시작한다. 코드 읽기·실제 조회·테스트처럼 파일을 바꾸지 않는 조사는 먼저 해도 된다.

- 무엇을 왜 바꾸는지, 고칠 파일과 바뀌는 내용
- 내가 가정한 것, 요청을 달리 읽을 수 있으면 그 해석들 (몰래 하나를 고르지 않는다), 더 간단한 방법이 있으면 그것,
  요청대로 하는 것이 맞지 않아 보이면 반대 의견과 이유
- 직접 할지 서브에이전트에 나눌지 (나누면 역할과 모델, [나눌지 정하기](docs/development/agents.md#나눌지-정하기))
- 어떻게 확인할지 (고치기 전에 문제를 재현할 조회와 끝났다고 볼 기준), 하지 않을 것

허락은 그때 설명한 범위에만 해당한다. 하다가 범위 밖 수정이 필요해지거나, 고치기 직전에 다시 확인한 내용이 계획과 다르면
멈추고 다시 묻는다. 허락은 파일 수정까지이고 커밋·PR 은 아래 규칙대로 따로 시킬 때만 한다.

**에이전트는 사용자가 시킬 때만 이슈·브랜치·커밋·PR 을 만든다.** 시키지 않았으면 지금 브랜치에서 파일만 고치고 멈춘다.
[workflow.md](docs/development/workflow.md) 의 "파일을 고치기 전에 브랜치부터 딴다" 보다 이 규칙이 먼저다. 시켰을 때는 아래 절차를 따른다.
일을 서브에이전트에 나눌지 정하거나 나눠 맡길 때(역할·검증 분담·코드 리뷰 절차)는 [agents.md](docs/development/agents.md) 를 따른다. 서브에이전트에는 git 쓰기를 맡기지 않는다.

커밋 전에 **[docs/development/workflow.md](docs/development/workflow.md)** 를 읽는다. 요약:
**커밋 전에 `.github/ISSUE_TEMPLATE/` 템플릿으로 이슈를 연다.** `main` 에 직접 커밋하지 않고
`<type>/<slug>` 브랜치를 따서 **커밋하기 전에 빈 채로 push 한 뒤** (브랜치를 처음 push 할 때 함께 올라간 커밋은 이슈에
보이지 않는다) `Refs #12` 로 이슈를 달아 커밋한다. 모든 변경은 PR 템플릿을 채운 PR 로
들어가고, 이슈는 PR 본문(`Closes #12`)에서 닫는다. 커밋 하나에 관심사 하나, `git add -A` 금지.
사용자에게 보이는 변경은 그 PR 에서 `CHANGELOG.md` 에 적는다. 버전 올리기·태그·GitHub Release 는
[docs/development/release.md](docs/development/release.md) 를 따른다.
