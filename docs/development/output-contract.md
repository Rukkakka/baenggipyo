# Output Contract

baenggipyo 는 LLM 에이전트가 셸로 호출하는 도구라, CLI 의 출력 형식이 곧 공개 API 다.
여기 적힌 규칙을 바꾸는 변경은 `docs/common.md`와 해당 소스 CLI 문서의 출력 규칙·사용 지침도 함께 고친다.
구현은 `cli/common/output.py`, `cli/app.py` 의 `run()`, `core/flight.py`, `core/result.py`, `core/notes.py`.

## stdout / stderr

아래 JSON 계약은 조회 결과와 에러에 적용한다. `--help`·자동완성·`guide`(LLM 가이드 `docs/llm.md`)·`--version`은 CLI 텍스트를 출력하고, `--verbose`는 stderr에 진행 로그를 추가한다.

- **결과는 stdout 에 JSON 하나 `{"notes": [...], "result": {...}}`.** `emit()` 으로만 쓴다. `print` 나 로그를 stdout 에 쓰지 않는다 ([결과 틀](#결과-틀)).
- **에러는 stderr 에 `{"error": {...}}` JSON 하나.** `emit_error()` 로만 쓴다. 사용법 오류
  (없는 옵션, 잘못된 값, 인자 누락)도 마찬가지다. 이를 위해 `run()` 이 Typer 를
  `standalone_mode=False` 로 돌려 Click 예외를 직접 잡는다.
- 로그(`--verbose`)는 `logging` 으로 stderr 에 나간다. 기본 레벨은 ERROR. 요청 한 줄 로그는 요청 제한 훅(`rate_limit_hooks`)이 쿼리를 떼고
  경로의 세션 ID 를 자리표시자로 바꾼 주소로 남긴다 (`baenggipyo.core.http.client`). httpx 자체 요청 로그는 주소를 그대로 찍어 끈다 (WARNING).
- JSON 은 터미널이면 들여쓰기, 파이프면 한 줄. `--pretty/--compact` 로 강제한다. 터미널인지는 `cli/common/output.py` 의 `is_terminal` 로 보고,
  `BAENGGIPYO_PLAIN=1` 이면 터미널도 파이프로 본다 (도움말·에러 JSON 도 같다). 명령을 PTY 로 돌리는 에이전트에서 도움말이 3배, JSON 이 1.6배였고
  `NO_COLOR`·`TERM=dumb` 로는 거의 줄지 않았다 (2026-10-21).
  `ensure_ascii=False` 로 한글을 그대로 쓴다.
- `--help` 도 같은 기준이다. 터미널이면 Rich 상자로, 파이프면 Click 평문으로 쓴다 (`cli/common/output.py` 의 `HELP_MARKUP_MODE` 를 최상위 Typer 의
  `rich_markup_mode` 로 넘긴다). 파이프의 Rich 상자는 80칸 안에 테두리·여백을 넣느라 같은 도움말이 두 배 넘게 길고 설명을 `…` 로 잘랐다 (2026-10-15).

## 결과 틀

모든 명령의 stdout 은 `{"notes": [...], "result": {...}}` 하나다 (`limits`·`install-browser` 도). 사용자 문서는 [공통 사용 규칙의 결과 틀](../common.md#결과-틀)이고, 이 절은 그것을 만드는 규약이다. 구현은 `cli/common/output.py` 의 `emit()`, `core/result.py`, `core/notes.py`.

- `notes` 는 안내가 없어도 `[]` 로 늘 있다. `emit()` 이 `notes=` 인자와 결과 모델(`Result`)의 `notes` 필드를 합쳐 맨 위에 내고, 같은 안내는 처음 것 하나만 남긴다 (`tagged_notes`). 결과 모델의 `notes` 는 `exclude=True` 라 `result` 안에는 나오지 않는다.
- 한 건을 돌려주는 결과(`flight`)는 `result` 안이 그 항공권의 칸이다 (네이버 국제선·스카이스캐너 상세 모델은 `Itinerary` 를 잇고, 네이버 국내선은 `flights[]`·`offers` 를 가진 따로인 모양이다. 안내는 `emit(..., notes=...)` 로 넘긴다). 목록을 돌려주는 결과는 `core.result.PageFields`(`Result` 를 잇는다)를 잇고 목록은 늘 `items` 라는 이름이다. 새 결과 모델은 목록이면 `PageFields`, 안내를 가지는 그 밖의 결과이면 `Result` 를 잇는다. `Result` 가 `extra='forbid'` 라 둘 다 없는 칸(오타)을 받지 않는다. 항공권에 딸린 보조 목록(`offers`·`cheapest_days`·`journeys`·`segments`·`search.legs`)은 이름을 그대로 둔다.
- 칸 순서는 페이지 칸 여섯(`PAGE_FIELDS`: `total`·`total_approximate`·`returned`·`limit`·`has_more`·`next`) → 그 명령의 다른 칸 → `items`(맨 끝)이다. `emit()` 이 `items` 와 페이지 칸 여섯이 모두 있는 dict 는 중첩된 것까지 이 순서로 세우므로 모델의 필드 선언 순서에 기대지 않는다 (네이버 국내선 왕복의 `legs[]` 가 그 예다).
- `PageFields` 는 `returned` 를 `items` 길이로 채운다. `total` 이 `null`(모름)인데 `total_approximate` 가 `true` 이면 모델 검증이 막는다. `next` 는 이어 받기 값이다. 네이버 `search flights` 만 채우고(국내선 왕복은 `legs[].next`) 나머지는 늘 `null` 이다 (구현은 [네이버 가이드](providers/naver.md#페이지네이션과-조건-처리)).
- **`total` 은 같은 조건에 맞는 수다.** baenggipyo 가 뺀 항목(`[제외]` 안내가 알리는 것)은 세지 않고 `--limit` 으로 자르기 전의 수로 센다. 서버가 더 줄 수 있는데 다 받지 않았으면(요청한 수만큼 꽉 채워 왔거나 검색이 덜 끝났을 때) 세지 않고 `null`(모름)이다. 이어 받은 묶음(`--next`)은 앞 묶음을 다시 세지 않아 늘 `null` 이다 (이때 `has_more` 는 `false` 여도 된다). `search airports` 는 서버가 한 번에 주는 최대 수(두 소스 모두 10개)만큼 후보가 왔으면 `null`, 덜 왔으면 받은 후보 수다.
- **`has_more` 가 `true` 면 `notes` 에 `[일부]` 안내가 있어야 한다.** 칸만 보고 읽는 쪽도, 안내만 읽는 쪽도 같은 사실을 얻어야 한다. `false` 는 다 받았다는 뜻이고, 서버가 더 주는지 모르면 `null` 이다 (네이버 검색의 마지막 이벤트에 완료 표시가 없을 때 등). 안내 태그도 그 사실이 있을 때만 붙인다: `[제외]` 는 실제로 뺀 것이 있을 때만이고, 조건을 걸었지만 빠진 것이 없으면 걸렀다는 안내는 `[참고]` 다. `deals` 는 서버가 청한 수보다 적게 줘도 더 청하면 더 줄 수 있어 `has_more` 가 늘 `null` 이고, 스카이스캐너가 고른 도시만 준다는 사실은 `[참고]` 안내로 알린다. `[일부]` 는 `flight` 처럼 목록이 아닌 결과에도 쓴다 (판매처 운임이 `--limit` 보다 많을 때).
- `limit` 은 그 명령의 `--limit` 값이고, `--limit` 이 없는 명령(스카이스캐너 `calendar`, 네이버 `price-trend`)과 그 조회에 쓰지 않는 경우(네이버 `calendar` 의 달·`--depart` 조회)는 `null` 이다. `total_approximate` 는 지금 두 소스 모두 늘 `false` 다.

### 안내 태그

안내는 종류를 맨 앞에 붙여 읽는 쪽이 문장을 다 읽지 않고도 무엇을 알리는지 가르게 한다. 안내를 만드는 자리(service)에서 `core.notes.note(종류, 글)` 로 붙인다 (`note('일부', '조건에 맞는 항공권이 …')` → `[일부] 조건에 맞는 …`).

| 종류 | 쓰는 때 |
| --- | --- |
| `일부` | 같은 조건으로 더 있을 수 있다 (`--limit` 에 잘림, 시간 상한·요청 제한에 검색이 덜 끝남, 판매처 운임이 `--limit` 보다 많음) |
| `범위` | 찾은 범위가 요청과 다르다 (주변 공항, 갈 때 내린 공항과 다른 공항으로 돌아옴) |
| `제외` | 받은 것 중 뺀 항공권·도시·운임이 있다 (조건으로 거른 것 포함) |
| `모호` | 같은 이름이 여러 곳이라 하나를 골랐다 (지금은 쓰는 안내가 없다) |
| `실패` | 덤으로 하는 조회가 실패했다 (네이버 `flight` 의 운임 조건, 네이버 국내선 같은 날 왕복의 가는 편 확인 조회, 스카이스캐너 `flight` 의 판매처 가격 갱신 요청) |
| `참고` | 그 밖에 읽을 때 알 것 |

- 태그 없이 만든 안내는 출력할 때 `[참고]` 가 붙는다. 그래서 `참고` 는 직접 붙이지 않아도 된다.
- 말머리가 있는 안내(`가는 편: …`)는 `core.notes.prefixed(말머리, 글)` 로 붙여 태그가 맨 앞에 있게 한다 (`[일부] 가는 편: …`).
- 종류는 `NoteKind` 에 정의되어 있다. 새 종류를 더하면 이 표와 `docs/common.md`·`docs/llm.md` 의 태그 설명도 함께 고친다.

## 에러

```json
{"error": {"code": "FARE_UNAVAILABLE", "message": "...", "hint": "...", "source": "naver", "itinerary_id": "...", "fare_status": null, "reason": null}}
```

- `code` 는 기계가 읽는 값, `message` 는 사람이 읽는 설명, `hint` 는 **다음에 할 행동**이다.
  LLM 이 hint 를 보고 재시도·옵션 수정·소스 변경을 고르므로, 새 에러에는 구체적인 hint 를 단다.
- 애플리케이션 에러는 `core.errors.BaenggipyoError` (또는 서브클래스)로 던진다. 추가 필드는 `details` 에
  넣으면 에러 JSON 에 평탄하게 실린다. 값 없음 규칙은 조회 결과와 같다: `details` 의 None 은 모름이라 `null` 로 실리고(위 예처럼 소스가
  매진 사유를 알려 주지 않은 `FARE_UNAVAILABLE`), 해당 없는 값은 `details` 에 넣지 않는다. 예외는 브라우저 안에서 나는 두 갈래다. 하나는 transport 의 전송 오류(`CorsBlockedError`·`ProxyError`·`CertificateError`)로 httpx `TransportError` 다. 다른 하나는 첫 화면 단계 에러 `EntryConnectError`(httpx `ConnectError`, 재시도한다)와 `EntryStatusError`(httpx `HTTPStatusError`, `TransportError` 가 아니다)다. 재시도 술어가 원래 httpx 종류대로 다루고(재시도할 오류는 `RETRYABLE_TRANSPORT_ERRORS`) `handle_errors` 가 code·hint 를 붙이므로, 모두 `BaenggipyoError` 가 아니라 httpx 예외로 둔다 (`core/browser/errors.py` `EntryOpenError` docstring).
- 응답 형식이 어긋난 것(이벤트 없는 SSE 등)은 client 가 `ValueError` 로 던져 위 표대로 `PARSE_ERROR` 가 된다. client 는 응답 검증만
  하고 `BaenggipyoError` 변환은 service 가 하므로([계층](architecture.md#계층)) 규칙 위반이 아니다. 앞 응답의 값으로 만드는 요청 모델은
  `built_from_response()` 안에서 만들어, 검증이 실패해도 `INVALID_ARGUMENT` 가 아닌 `PARSE_ERROR` 로 낸다.
- CLI 명령은 본문을 `with handle_errors(SOURCE):` 로 감싼다. 예외 → 코드 매핑:

| 예외 | code | exit |
| --- | --- | --- |
| `BaenggipyoError` | 예외의 `code` | 1 (`INVALID_ARGUMENT` 는 2) |
| pydantic `ValidationError` — 요청 모델(`RequestModel`) | `INVALID_ARGUMENT` | 2 |
| pydantic `ValidationError` — 응답 모델·공통 출력 모델 (응답 형식 변경) | `PARSE_ERROR` | 1 |
| `HTTPStatusError` 404 / 429 / 그 밖 (사이트 첫 화면의 5xx `EntryStatusError` 는 hint 가 사이트 장애를 가리킨다) | `NOT_FOUND` / `RATE_LIMITED` / `UPSTREAM_ERROR` | 1 |
| `CorsBlockedError` (브라우저가 CORS 로 응답을 막음) | `UPSTREAM_ERROR` | 1 |
| `ProxyError`·`CertificateError` (브라우저의 프록시·인증서 오류) | `NETWORK_ERROR` (hint: 프록시·인증서 설정) | 1 |
| 그 밖의 `HTTPError` | `NETWORK_ERROR` | 1 |
| `UnicodeEncodeError` (결과를 쓰는 출력 인코딩이 UTF-8 이 아님. PYTHONUTF8 없는 Windows 파이프의 cp949) | `INTERNAL_ERROR` (hint: `PYTHONUTF8=1`) | 1 |
| 요청 제한 상태 디렉터리를 만들거나 쓰지 못함 (`StateDirError`, 읽기 전용 홈·샌드박스. 모든 소스가 같이 실패한다) | `INTERNAL_ERROR` (hint: `BAENGGIPYO_STATE_DIR`) | 1 |
| 그 밖의 `ValueError` (JSON 아닌 응답의 `JSONDecodeError`, 이벤트 없는 SSE 등), `LookupError` (응답이 예상과 달라도, 내부 버그여도 나서 가를 수 없다. hint 에 `--verbose` 로 다시 실행하라고 덧붙인다) | `PARSE_ERROR` | 1 |
| 그 밖의 모든 예외 | `INTERNAL_ERROR` | 1 |
| Click `UsageError` (`run()` 에서) | `INVALID_ARGUMENT` | 2 |
| 그 밖의 Click `ClickException` (`run()` 에서, 파일 인자 오류 등. 지금은 나오지 않음) | `CLI_ERROR` | 예외의 `exit_code` |
| `KeyboardInterrupt` (Typer 가 `Exit(130)` 으로 바꾼 것), Click `Abort` (`run()` 에서) | `INTERRUPTED` | 130 (`Abort` 는 1) |

- 쓰이는 코드: `INVALID_ARGUMENT`, `AIRPORT_NOT_FOUND`, `AIRPORT_AMBIGUOUS`, `ROUTE_NOT_SUPPORTED`, `FARE_UNAVAILABLE`, `NOT_FOUND`,
  `RATE_LIMITED`, `UPSTREAM_ERROR`, `NETWORK_ERROR`, `PARSE_ERROR`, `INTERNAL_ERROR`, `INTERRUPTED`, `CLI_ERROR`, `BROWSER_UNAVAILABLE`,
  `BROWSER_INSTALL_FAILED`. 새 코드를 만들면 공통 사용 문서의 exit code 표와 오류 대응에 추가한다.
- `INVALID_ARGUMENT` 의 `reason` 은 네이버 `search flights --next` 가 `NEXT_EXPIRED`(이어 받을 검색 결과가 만료됨)·`NEXT_MISMATCH`(처음과 다른 조건의 값)를 쓴다. 값의 모양이 틀린 것과 `--sort 합계` 와의 조합은 `reason` 이 없다.
- 봇 차단(스카이스캐너 403 캡차)은 새 코드를 만들지 않고 `RATE_LIMITED` (`reason: blocked`)로 낸다. 할 일이 429 와 같기
  때문이다 (기다리거나 다른 소스). 소스 client 의 응답 훅이 차단을 알아보고 쿨다운을 걸어, 쿨다운 동안은 요청을 보내지 않는다.
- `ROUTE_NOT_SUPPORTED` 는 소스가 그 노선을 다루지 않을 때다 (네이버의 국내선 다구간, 국내·국제가 섞인 노선). hint 로 다룰 수 있는 다른 소스를 알린다.
- 입력 검증 실패는 항상 exit 2.
- 요청 모델 검증 실패의 message 는 검증 함수가 던진 문구 그대로다 (pydantic 이 붙이는 `Value error, ` 를 뗀다).
  hint 는 사용법 오류와 같은 `'<명령> --help' 로 사용법을 확인하세요` 다.
- 에러 JSON 의 `source` 는 기본으로 명령의 소스지만, `BaenggipyoError.details['source']` 가 있으면 그 값이 이긴다.

### 브라우저 에러

모든 요청을 브라우저로 보내므로([브라우저 요청](architecture.md#브라우저-요청)) Chromium 을 띄우거나 사이트 첫 화면을 여는 단계에서 나는 에러가 있다. 구현은
`core/browser/errors.py`(`launch_error`)·`core/browser/transport.py`(`_entry_error`)·`core/browser/session.py`(`BrowserState.finish_entry`)와 `cli/common/output.py`(`handle_errors`)다. message·hint 문구는 코드가 원문이다.

| code | 언제 | `details` 와 hint 의 요지 |
| --- | --- | --- |
| `BROWSER_UNAVAILABLE` | Chromium 이 없거나 띄우지 못함. 모든 소스가 같이 실패한다 | 갈래가 다섯이다. 설치되어 있지 않으면 hint 가 `'baenggipyo install-browser' 로 Chromium 을 설치하세요 (baenggipyo 를 업데이트한 뒤에도 한 번 실행합니다)` 다. 드라이버(patchright)를 실행하지 못했으면 설치가 깨졌거나 보안 프로그램이 막았을 수 있다는 안내, 제시간에 안 떴으면 `reason: "LAUNCH_TIMEOUT"`(이 갈래만)과 잠시 뒤 한 번 다시 실행하라는 안내, 시스템 라이브러리가 없으면(Linux) `patchright install-deps chromium` 뒤 `install-browser` 로 확인하라는 안내, 그 밖의 실행 실패면 message 가 `Chromium 을 띄우지 못했습니다: <원인 첫 줄>` 이고 hint 는 Linux 면 시스템 라이브러리 안내, 아니면 설치·실행을 확인하고 같으면 원인을 사용자에게 알리라는 안내다 |
| `BROWSER_INSTALL_FAILED` | `install-browser` 가 Chromium 을 내려받지 못함 | `details.output`(내려받기 진행 출력의 마지막 몇 줄, 터미널이거나 `--verbose` 가 아닐 때만)에 원인이 있다는 안내 |
| `NETWORK_ERROR` | 첫 화면을 시간 안에 열지 못함, 프록시가 사이트 연결을 거절하거나 닿지 못함, 인증서를 믿지 못함 | 프록시·인증서는 설정을 가리키는 hint(`PROXY_HINT`·`CERT_HINT`), 시간 초과는 잠시 뒤 한 번만 다시 부르고 같으면 다른 소스를 쓰라는 안내 |
| `UPSTREAM_ERROR` | 첫 화면 문서가 401·403·451 (스카이스캐너는 이때 차단 쿨다운을 걸고 `RATE_LIMITED`, `reason: blocked`) | `blocked: true`, `status`, `entry_page: true`. 스카이스캐너의 `RATE_LIMITED` 는 message 가 `skyscanner 첫 화면 응답(HTTP <상태>)이 접속을 막았습니다. N초 동안 이 소스로 요청을 보내지 않습니다` 이고 `status`·`entry_page: true`·`retry_after_seconds`·`reason` 이 붙는다 (API 403 캡차의 `RATE_LIMITED` 에는 `status`·`entry_page` 가 없다). hint: `사이트가 이 접속을 막았을 수 있습니다. 업데이트로는 풀리지 않으니 다른 소스를 쓰세요`. 이때 에이전트는 업데이트를 권하지 않는다 |
| `UPSTREAM_ERROR` | 첫 화면 문서가 그 밖의 4xx | `status`, `entry_page: true`. hint: `사이트 첫 화면 주소가 바뀌었을 수 있습니다. 다른 소스를 쓰세요` |
| `UPSTREAM_ERROR` | 첫 화면이 다른 출처(로그인·보안 확인 화면)로 넘어감 | message: `<소스> 첫 화면이 다른 출처(<scheme>://<host>)로 넘어갔습니다` (포트가 있으면 `:<port>` 까지, 쿼리·경로·사용자 정보는 싣지 않음). hint: `사이트가 보안 확인·로그인 화면으로 넘겼거나 첫 화면 주소가 바뀌었을 수 있습니다. 다른 소스를 쓰세요` |
| `UPSTREAM_ERROR` | 첫 화면 문서가 5xx (재시도한 뒤에도 같거나 재시도하지 않는 5xx) | `status`, `entry_page: true`. hint 가 사이트 장애를 가리킨다 (`handle_errors`). `Retry-After` 가 60초(재시도 대기 상한)를 넘으면 재시도 없이 바로 이 에러이고 `retry_after_seconds` 도 붙는다 (요청 제한을 끈 429 면 code 가 `RATE_LIMITED` 이고 `status`·`entry_page: true` 가 붙는다) |
| `RATE_LIMITED` | 첫 화면 문서나 그 페이지의 사이트 API 요청이 429 (요청 제한이 켜져 있을 때) | 요청 제한 쿨다운이다 (`reason: cooldown`, `retry_after_seconds`). 정책 값과 429 의 `Retry-After` 중 긴 쪽이다. 첫 화면 문서가 429 일 때만 `status`·`entry_page: true` 가 붙고, 첫 화면의 다른 요청만 429 를 받아 건 쿨다운에는 붙지 않는다 |
| `UPSTREAM_ERROR` | 브라우저가 CORS 로 응답을 막음 (`CorsBlockedError`) | 사이트가 이 요청의 응답을 막았으니 다른 소스를 쓰라는 안내 |

- `entry_page: true` 는 첫 화면 **문서**의 HTTP 상태 코드 때문에 낸 에러라는 표시이고 `status` 와 함께 붙는다. API 응답의 HTTP 에러, 다른 출처로 넘어감, 시간 초과·프록시·인증서에는 붙지 않는다. 매일 API 감시가 첫 화면 5xx(사이트 장애)를 API 응답 500 과 가르는 데 쓴다.
- `blocked: true` 는 사이트가 접속(IP·봇)을 막았다는 표시다. 매일 API 감시는 hint 문구가 아니라 이 표시를 보고 고장이 아니라 확인 못 함으로 센다
  ([매일 API 감시](README.md#매일-api-감시)).
- 첫 화면 시간 초과·프록시·인증서·막힘·다른 출처·Chromium 문제는 다시 해도 같아 재시도하지 않는다. 첫 화면 5xx 와 연결 오류는 소스의 재시도 술어대로 재시도한다 (스카이스캐너가 재시도하지 않는 500 은 API 응답 500 뿐이고 첫 화면 문서 5xx 는 다른 5xx 처럼 재시도한다. 요청 제한을 끈 429 도 그 술어를 따른다)
  ([재시도](provider-conventions.md#요청-메서드)).
- `baenggipyo install-browser` 는 결과를 [결과 틀](#결과-틀)로 stdout 에 쓴다: `result` 에 `browser`(`chromium`)·`version`·`executable`(실행 파일 경로). 내려받기 진행은 stderr 가
  터미널이거나 `--verbose` 일 때만 stderr 에 나가고, 에이전트처럼 stderr 를 읽을 때는 에러 JSON 만 간다.

## 항공권 출력

- 검색이 끝나기 전에 멈춘 안내, 조건에 맞는 항공권이 `limit` 보다 많아 일부만 돌려준다는 안내는 결과 모델의 `notes` 나
  `emit(..., notes=...)` 로 맨 위 `notes` 에 붙인다. 없으면 `[]` 다 ([결과 틀](#결과-틀)).
- "가격은 조회 시점 기준, 예약은 원 사이트에서" 처럼 늘 같은 안내는 결과에 붙이지 않고 최상위 `--help` 와 `docs/llm.md` 에 둔다. 0.3 까지는
  모든 항공권·가격 결과 맨 앞에 `notice` 키로 붙였는데, 결과마다 같은 82자가 에이전트 대화에 쌓여 0.4.0 에서 뺐다.
- 예외는 가격의 뜻을 알리는 안내 하나다. `calendar`·`search destinations`(스카이스캐너 `deals` 도) 가격은 실시간이 아닌 추정가라 결과마다 짧게 하나만 붙인다 (각 소스
  `ESTIMATE_NOTE`, 스카이스캐너 `search destinations` 는 날짜가 없다는 것까지 한 문장). 가이드를 읽지 않은 에이전트가 추정가를 실제 가격처럼 말하면
  사용자가 잘못 안다. 출력 모양으로 드러나는 것(`null` 인 필드)이나 잘못 쓰면 에러·hint 로 바로 알리는 것(`sky_code` 를 검색에 넣기)은
  안내로 되풀이하지 않는다.
- 또 하나의 예외는 가격을 읽는 법이 다른 모양의 안내다. 네이버 국내선 왕복은 `items` 대신 `legs[]` 에서 편을 하나씩 고르고 가격도 편마다
  따로라, 검색 결과만 보고 한 편 가격을 왕복 가격처럼 말하기 쉬워 결과마다 안내한다. `flight` 에 한 편 `id` 만 넣는 실수는 `INVALID_ARGUMENT`
  가 잡아 주지만 그 전에 사용자에게 말한 가격은 잡지 못한다.
- 같은 명령의 결과 모양은 하나로 둔다. 모양이 둘이면 읽는 쪽이 어느 모양인지 먼저 따져야 하고, 따지지 않으면 읽다 깨진다. 뜻이 달라 모양을
  나눌 수밖에 없을 때만 예외로 두고 그 까닭은 소스 개발 가이드에 적는다 (지금은 [네이버 국내선 왕복](providers/naver.md#국내선-flightdomesticsearchflights) 하나).

### 값이 없을 때

| 상태 | 표현 | 예 |
| --- | --- | --- |
| 해당 없음 (그 항공권·조회에 원래 없는 항목) | **키를 뺀다** | 코드셰어가 아닌 편의 `operating_airline`, 편도 달력의 `return_date` |
| 모름 (해당은 되지만 소스가 알려 주지 않음) | `null` | 기종을 알려 주지 않은 편의 `aircraft`, 수하물 정보가 없는 운임의 `baggage_included` |
| 알려 줬는데 비어 있음 | `[]` | 직항의 `stopover_airports` |

- service 에서 "모름"과 "없음"을 섞지 않는다. 수하물 정보가 없으면 `baggage_included=None` 이지 `False` 가 아니다.
- 키를 빼는 필드는 출력 모델의 `not_applicable_fields()` + `@model_serializer` 로 뺀다.
- 예외: `flight --offer-urls N` 으로 링크를 뺀 판매처 운임의 `url` 도 키를 뺀다 (`Offer.url_omitted`). 모르는 것이 아니라 빼 달라고 한 것이라 `null` 로
  두지 않는다. 기본(`--offer-urls 1`)으로도 링크를 빼므로 뺀 운임이 있으면 `notes` 로 알린다 (`core.flight.url_omitted_notes`). 키가 없으면
  해당 없음으로 읽혀 그 판매처엔 링크가 없다고 여기기 쉽다. `--offer-urls 0` 은 모두 빼 달라고 한 것이라 알리지 않는다.

### 요약 (`--brief`)

`search flights` 는 기본이 요약(`--brief`)이고 `--full` 이면 모두 낸다 (0.4.0. 주 사용자가 에이전트라 짧은 쪽을 기본으로 했다). 요약은 모양을 바꾸지
않고 키만 뺀다. 그래서 요약을 읽는 쪽도 전체 출력과 같은 경로(`journeys[].segments[].flight_number`)로 읽는다.
`emit(..., brief=True)` 가 직렬화 context 에 `BRIEF_CONTEXT_KEY` 를 넣으면, 각 출력 모델이 `brief_omitted_fields()` 의 필드를 뺀다. 빼는 것은 같은
결과의 다른 곳에 있는 값과 항공권을 고르는 데 필요 없는 값뿐이다. 값이 없을 때의 규칙(`null`·`[]`)은 요약에서도 그대로다.

| 모델 | 요약에서 빼는 필드 | 대신 볼 곳 |
| --- | --- | --- |
| `Itinerary` | `source`, `url`, `trip_type`, `cabin` | 결과의 `search`(`search.url`), 항공권 링크는 `flight <id>` |
| `Segment` | `airline_code`(편명을 알 때만), `operating_airline_code`(운항 항공사 이름을 알 때만), 공항·시각, `duration_minutes`, `aircraft`, `amenities`(있을 때) | 편명 앞 코드, 운항 항공사 이름, 여정 공항·시각과 `stopover_airports` (직항이면 여정과 똑같다) |
| `NaverDomesticItinerary` | 위에 더해 `direction` | 왕복은 `legs[].direction`, 편도는 늘 가는 편 |

`Segment.technical_stops`(갈아타지 않고 내렸다 뜨는 경유, 있을 때만 키)는 요약에서도 뺀 필드가 아니라 그대로 남는다.
`Segment.amenities`(소스가 줄 때만 키, 구간에 값이 없으면 `null`)는 `aircraft` 와 함께 요약에서 빠진다.

### 금액·시각·코드

- 금액 필드는 전부 **원(KRW) 정수**이고 이름이 `_krw` 로 끝난다. 다른 통화로 오는 소스는 요청에서 KRW 를 지정하고,
  지정할 수 없으면 환산하지 않고 `notes` 로 알린다 (환율을 추측하지 않는다).
- 총액(`total_price_krw`, 모든 승객·세금·유류할증료 포함)과 1인 요금(`price_per_adult_krw`)을 이름으로 구분한다.
  소스가 둘 중 하나만 주면 다른 하나를 나눗셈·곱셈으로 만들지 않고 `null` 로 둔다 (아동·유아 요금이 다르다).
- 시각은 **각 공항의 현지 시각** `YYYY-MM-DDTHH:MM` 이다. 시간대 환산을 하지 않는다. 날짜만 있는 값은 `YYYY-MM-DD`.
- 소요 시간은 분 정수(`duration_minutes`). 출발·도착 시각의 차로 계산하지 않는다 (시간대가 다르다). 여정의
  소요 시간은 경유 대기를 포함한다.
- 공항·도시는 IATA 코드(`ICN`, 도시 `TYO`), 항공사는 IATA 2자리 코드(`KE`)와 이름을 함께 준다. 소스가 IATA 를 주지 않으면 `code` 는 `null` 이고,
  소스 자체 코드는 이름을 달리한 키로 낸다. IATA 와 꼴이 비슷한 소스 코드를 `code` 에 두면 IATA 로 읽혀 검색에 그대로 들어간다. 규칙으로 IATA 를
  만들지도 않는다 (실측 예는 [스카이스캐너 어디든지](providers/skyscanner.md#어디든지)).
- 입력에서도 대문자 4글자 코드는 IATA 가 아니라 찾지 않고 `AIRPORT_NOT_FOUND` 로 낸다. hint 에 비슷한 후보를 싣지 않는다. 입력만 보고 알 수 있어
  자동완성 요청 전에 거른다 (`core.place.check_place_inputs`).

### 공통 출력 모델

모델은 `core/flight.py` 에 있고 필드 의미는 각 필드의 `description` 이 기준이다. 모두 `FlightModel` 을 상속해
`not_applicable_fields()` 로 해당 없는 키를 뺀다. 소스에만 있는 필드는 소스 서브클래스에 둔다 (네이버 `NaverItinerary` 의
`card_discount_*`·`regular_*`(할인이 없으면 키 없음, 할인가를 썼는데 정가를 모르면 `null`)·`tags`(웹 배지, 있을 때만 키), `NaverOffer` 의 `payment_condition`·`ad`·`overseas_seller`(국제선 `flight` 만 키가 있고 판매처 유형을 모르면 `null`)·`korean_website`·`korean_cs`(해외업체일 때만 키, 해외업체인데 네이버가 값을 주지 않으면 `null`), 스카이스캐너 `SkyscannerItinerary` 의 `self_transfer`, `SkyscannerOffer` 의 `seller_rating`·`seller_review_count`(`flight` 에 늘 있다. 평점이나 후기 수가 없으면(0 포함) 평점은 `null` 이고 후기 수는 받은 값 그대로다. 스카이스캐너가 평점 칸을 아예 주지 않으면 둘 다 `null`), `SkyscannerDestination` 의 `sky_code`·`continent`(늘 있고 대륙을 모르면 `null`)·`themes`(늘 있고 `[]` 는 테마 없음, 응답에 테마 정보가 없거나 도시의 위치 ID 가 없어 모르면 `null`)).

| 모델 | 쓰는 명령 | 필드 | 키를 빼는 경우 |
| --- | --- | --- | --- |
| `Airport` | `search airports` 의 `items[]` | `code`, `type`(`공항`·`도시`), `name`, `city`, `country`, `airports`, `domestic`, `near`, `distance_km` | 공항의 `airports`, 근처 공항이 아닌 후보의 `near`·`distance_km` (근처 공항인데 기준 장소 이름·거리를 모르면 `null`) |
| `SearchLeg` | `search flights` 의 `search.legs[]` | `origin`, `destination`, `date` | — |
| `Segment` | (여정 안) | `airline_code`, `airline`, `flight_number`, `operating_airline_code`, `operating_airline`, `departure_airport`, `arrival_airport`, `departure_at`, `arrival_at`, `duration_minutes`, `aircraft`, `amenities`, `technical_stops` | 공동운항이 아니면 `operating_*`, 갈아타지 않고 내렸다 뜨는 경유가 없으면 `technical_stops` (네이버만 채운다), 소스가 기내 정보를 주지 않으면 `amenities` (스카이스캐너 `flight` 만 채운다. 그 구간에 값이 없으면 `null`) |
| `SegmentAmenities` | `Segment.amenities` (스카이스캐너 `flight`) | `seat_layout`, `seat_pitch`, `meals`, `wifi`, `entertainment`, `power` | — (소스가 준 문구 그대로. `meals`·`wifi`·`entertainment`·`power` 는 소스가 유료·포함으로 알릴 때만 문구가 있고 그 밖에는 `null`) |
| `TechnicalStop` | `Segment.technical_stops[]` | `airport`, `duration_minutes` | — (모르면 `null`) |
| `Journey` | (항공권 안) | `departure_airport`, `arrival_airport`, `departure_at`, `arrival_at`, `duration_minutes`(경유 대기 포함), `stops`, `stopover_airports`, `segments` | — (네이버는 `stops`·`stopover_airports` 에 갈아타지 않고 내렸다 뜨는 경유도 넣는다. 구간의 `technical_stops` 와 같은 값이다. 스카이스캐너는 서버가 준 경유 횟수와 구간 도착 공항 그대로다) |
| `Itinerary` | `search flights` 의 `items[]` | `source`, `id`, `url`, `trip_type`, `cabin`, `journeys`, `total_price_krw`, `price_per_adult_krw`, `seller_count`, `cheapest_seller`, `baggage_included` | — |
| `Offer` | `flight` 의 `offers[]` | `seller`, `seller_type`, `total_price_krw`, `price_per_adult_krw`, `fare_name`, `baggage_included`, `url` | `--offer-urls` 로 링크를 뺀 운임의 `url` |
| `CalendarDay` | `calendar` 의 `items[]`·`cheapest_days[]` | `date`, `return_date`, `min_price_per_adult_krw`, `airline_codes`, `stops`, `price_level` | 편도의 `return_date`. 소스가 채울 때만 `airline_codes`·`stops`(네이버)·`price_level`(`낮음`·`보통`·`높음`, 스카이스캐너) 키가 있다 (다른 소스는 채우지 않아 키가 없다. 소스가 값을 비워 주면 `null`) |
| `Destination` | `search destinations` 의 `items[]` | `code`, `city`, `country`, `country_code`, `min_price_per_adult_krw`, `direct`, `departure_date`, `return_date`, `stops`, `origin_airport`, `airline_codes`, `duration_minutes` | 편도의 `return_date`. 소스가 채울 때만 `stops`·`origin_airport`·`airline_codes`·`duration_minutes` 키가 있다 (네이버. 스카이스캐너는 채우지 않아 키가 없다) |

- **대표 가격**(`total_price_krw`, `price_per_adult_krw`)은 결제수단 조건이 없는 운임의 최저가다. 특정 카드·결제수단으로만 받는 가격은 대표 가격으로
  쓰지 않고 소스 필드로 따로 준다 (2026-10-11 결정, 네이버). 예외: 스카이스캐너 `flight` 는 웹 상세 화면 맨 윗줄(원래 판매처 첫 운임)이라, 공동운항편을
  다른 편명으로 파는 연결 운임이 더 싸면 `offers` 의 최저가보다 비쌀 수 있다 ([스카이스캐너 판매처 가격](providers/skyscanner.md#판매처-가격-sonar-상세)).
- 총액과 1인 요금 중 소스가 하나만 주면 다른 하나를 나눗셈으로 만들지 않고 `null` 로 둔다. 승객 유형별 1인 운임을 모두 주면 인원을 곱해 더한 합은 쓴다.
- 1인 가격 필드는 모두 이름에 `per_adult` 를 붙인다 (`price_per_adult_krw`, `min_price_per_adult_krw`, 네이버 `card_discount_price_per_adult_krw`).
  0.6 까지 뒤의 둘은 `min_price_krw`·`card_discount_price_krw` 라 에이전트가 1인 가격인지 총액인지 알 수 없었다.
- `CalendarDay`·`Destination` 의 가격은 추정가라 `notes` 로 알린다. `calendar`·`search destinations` 명령은 승객 수를 받지 않고 성인 1명 가격(왕복이면 왕복 합계)을
  낸다. 네이버 달력·어디든지와 스카이스캐너 달력·`deals` 는 요청에 승객 항목이 없고, 스카이스캐너 어디든지는 요청에 성인 1명(`adults` 기본값)을 보낸다. 승객 수
  옵션을 더하면 이 이름도 다시 정한다.
  - `docs/llm.md` 가 에이전트에게 성인 수를 곱한 값을 말하게 하는 것은 출력에 총액을 만들어 넣는 것이 아니라 대화용 어림값이다. 위의 "나눗셈으로
    만들지 않는다" 는 출력 필드 규칙이고, 가이드는 같은 가격 좌석이 모자라 더 비쌀 수 있다는 단서를 함께 말하고 실제 총액은 `search flights --adults N`
    으로 확인하게 한다 (2026-11-06, 이 안내가 없으면 에이전트가 "1인인지 총액인지 모른다" 며 금액을 말하지 못했다).
- `seller_count` 는 판매처 수다. 판매처 여러 곳에서 따로 예약하는 조합은 하나로 센다. 0.3 까지 이름이 `offer_count` 라 `offers` 줄 수·운임 수와
  섞어 읽혔다 (네이버 국제선 상세는 판매처 21곳에 운임 114개). 운임 수가 다르면 `notes` 에 둘을 함께 쓴다.
- 달력 결과는 `items`(네이버 `--depart` 는 오는 날 순, `--anytime` 은 싼 순, 그 밖에는 날짜 순) 위에 `cheapest_days`(싼 순 3일, 같은 값이면 이른 날 먼저. `core.flight.cheapest_days`)를 준다. 에이전트가 수십 개 값에서
  최저가를 직접 고르다 틀리기 쉽다. `CalendarDay` 에 날마다의 `direct` 는 두지 않고, 네이버는 `--direct` 로 찾았는지를
  결과(`result`)의 `direct` 로 한 번 낸다. 네이버는 날마다 `stops`·`airline_codes` 를 주고 스카이스캐너는 주지 않는다 (스카이스캐너는 날마다 `price_level` 을 주고 네이버는 주지 않는다).
- 명령 결과를 감싸는 모델(`SkyscannerFlightSearchResult` 등)은 각 service 기능 폴더의 `models` 에 있고(여러 기능이 같이 쓰면 `service/common/models.py`), 목록 결과는 `PageFields`, 그 밖은 `Result` 를 이어 `notes` 를 `Result` 에서 받는다 ([결과 틀](#결과-틀)).
  두 소스가 똑같은 모양으로 내는 `search airports` 결과(`AirportSearchResult`)와 `search flights` 의 `search`(`SearchSummary`)는 `core/flight.py` 에 하나만
  두고, 소스에만 있는 필드는 서브클래스로 붙인다 (스카이스캐너 `search.total_count`·`search.sort`·`search.min_prices_by_stops`(응답에 없거나 검색이 덜 끝났으면 `null`)는 늘, `--child-age` 를 준 검색에만 `search.child_ages`, 주변 공항을 켠 쪽에만 `search.nearby_origin`·`search.nearby_destination`,
  그 조건을 준 검색에만 `search.stop_counts`·`search.max_duration_minutes`·`search.alliances`·`search.excluded_layovers`).

### 내보내지 않는 정보

baenggipyo 는 **찾기까지만** 한다. 예약을 대신하게 되는 정보와 기능은 넣지 않는다.

- 원본 응답 통째, 세션 토큰·쿠키·추적 ID, 판매처 내부 운임 코드는 내보내지 않는다. `url` 은 원 사이트가 주는 링크를 쓰되,
  링크에 세션 토큰이 들어 있으면 토큰 없이도 열리는지 조사한 뒤 정한다.
- 예외: 판매처 예약 링크(`offers[].url`)에 든 검색·견적 ID 는 원 사이트가 그 예약을 판매처로 이어 주는 데 쓰는 값이라 링크째 낸다. 네이버
  `tivan.naver.com` 링크는 경로 전체가 불투명한 값이라 뗄 토큰이 없고, 스카이스캐너 딥링크의 `fps_session_id`·`request_id`·`q_ids` 는 그 검색을
  가리킬 뿐 로그인·쿠키 값이 아니다 (2026-10-11 확인, 소스 개발 가이드). 로그인·쿠키처럼 사용자를 가리키는 값이 링크에 들어 있으면 내보내지 않는다.
- 사이트가 준 주소(첫 화면이 넘어간 주소, 리다이렉트 주소)는 에러 message·hint·details·`--verbose` 로그에 출처(scheme·host·port)만 싣고 경로·쿼리·사용자 정보는 싣지 않는다 (로그인·보안 확인 화면은 거기에 토큰을 싣는다).
- 승객 이름·여권·결제 정보는 받지도 내보내지도 않는다.
- 응답 모델(`api/models/response/`)에는 이런 필드가 있어도 되지만 공통 출력 모델로 옮기지 않는다.

### 매진·만료 운임

결과는 항상 실시간 조회다. 캐시를 두지 않는다. 소스별 판매 가능 조건은 API 조사 뒤 이 표에 적는다.

| 소스 | 판매 가능 조건 | 목록 | 상세 |
| --- | --- | --- | --- |
| 네이버 | 검색 결과의 운임 묶음(`fareMappings`)에 있음. 운임 상태값은 없다 | 응답에 있는 것만 낸다 | 다시 검색해도 없으면 `FareUnavailableError` (`reason`: `SEARCH_EXPIRED`·`NOT_IN_RESULTS`·`NO_ITINERARY`). 다시 묻는 검색이 시간 상한에 끊겨 못 찾았으면 매진으로 단정하지 않고 `SearchIncompleteError` (`UPSTREAM_ERROR`, `reason`: `SEARCH_INCOMPLETE`) |
| 스카이스캐너 | 검색 결과(`itineraries.results`)에 있음. 판매처 운임은 가격 없음 표시(`unpricedType`)가 없는 것만 (`flight` 는 판매처 가격 조회(sonar) 응답의 운임) | 응답에 있는 것 중 가격을 준 판매처 운임이 하나라도 있는 것만 낸다 | `flight` 가 다시 검색해 끝났는데 없거나, sonar 가 완료 표시까지 끝났는데 가격을 준 판매처 운임이 없고 읽을 수 없는 운임도 없으면 `FareUnavailableError` (`reason`: `NOT_IN_RESULTS`). 검색이 시간 상한 안에 끝나지 않아 못 찾았거나, sonar 가 항공권 정보를 비운 응답만 이어 주거나 시간 상한에 멈춰 모르면 매진으로 단정하지 않고 `SearchIncompleteError` (`UPSTREAM_ERROR`, `reason`: `SEARCH_INCOMPLETE`), 폴링이 요청 제한에 걸려 멈춰 못 찾았으면 `RateLimitedError`, 응답에 세션 ID 나 진행 상태가 없어 멈춰 못 찾았거나 가격 있는 운임 없이 sonar 금액을 원 단위로 읽을 수 없는 운임이 섞였으면 (`reason: PRICE_UNREADABLE`) 다시 불러도 같아 `PARSE_ERROR` |

검색 세션이 만료돼 ID 로 상세를 볼 수 없으면 `FareUnavailableError(reason='SEARCH_EXPIRED')` 로 내고, hint 로 다시
검색하게 한다.

## 개수 상한

`--limit`의 최대값은 CLI 정책이며 서버의 요청당 최대 개수와 구분한다.

- 소스가 결과를 페이지로 주면 `--limit` 은 조회 할당량이다. 실제로 받은 원본 수로 세고, 받은 뒤 중복·판매 불가·조건
  불일치로 뺀 만큼 다시 채우지 않는다. 서버 정렬 기준이 출력 기준(대표 가격)과 달라 잘린 페이지에서 앞쪽 항공권이 빠지면, 더 받아
  다시 세운 뒤 `--limit` 개로 자른다 (배수와 실측 근거는 소스 가이드).
- 소스가 폴링이 끝난 결과를 한 번에 주면 정렬한 뒤 앞에서 `--limit` 개를 자른다. 정렬은 소스가 준 순서를 쓰고,
  다시 정렬할 때는 그 기준을 소스 사용자 문서(`docs/<source>.md`)에 적는다. 늘 다시 세우는 소스(스카이스캐너)는 결과마다 같은 안내가 되므로
  `notes` 로 알리지 않는다 ([항공권 출력](#항공권-출력)의 늘 같은 안내).
- `returned`는 실제 반환 수이며 요청한 `limit`과 같다는 보장이 없다. 전체 결과 수는 `total`·`has_more`, 폴링 미완료·제외 사유는 `notes`로 설명한다.

조회 방식별 예산과 한 소스에만 있는 예외는 그 소스의 provider 가이드(`docs/development/providers/`)에, 명령별 기본값·최대값은
사용자 문서의 해당 명령 절에 적는다. 상한을 올리면 요청 수가 늘 수 있으므로 요청 제한 정책과 함께 검토한다.
