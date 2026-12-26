# Changelog

baenggipyo 의 버전별 변경 기록. 사용자(에이전트 포함)에게 보이는 변경만 적고, 아직 릴리스하지 않은 변경은
`Unreleased` 에 쌓는다. 번호 규칙과 쓰는 법은 [docs/development/release.md](docs/development/release.md) 에 있다.

## Unreleased

### ⚠️ 호환 깨짐

- 두 소스의 `explore` 명령이 `search destinations` 가 된다 (인자와 0.9.0 에 있던 옵션은 그대로, 출력 틀은 아래 항목대로 바뀐다). 쓰는 쪽은 명령을 고친다. 옛 이름으로 부르면 `INVALID_ARGUMENT` 이고 `hint` 가 새 이름을 알린다 (#254)
- 모든 명령의 stdout 이 `{"notes": [...], "result": {...}}` 한 틀로 바뀐다 (`limits`·`install-browser` 도. 에러·도움말·`guide`·`--version` 은 그대로). 읽는 쪽을 고친다: 결과 칸은 `.result` 아래로 들어가고(`.itineraries` → `.result.items`), `.notes` 는 맨 위 그대로지만 안내가 없어도 `[]` 로 늘 있고(전에는 안내가 없으면 키가 없었다) 안내마다 맨 앞에 종류 태그(`[일부]`·`[범위]`·`[제외]`·`[모호]`·`[실패]`·`[참고]`)가 붙는다. 목록 이름은 모두 `items` 로 바뀐다 (`search airports` 의 `airports`, `search flights` 의 `itineraries`(네이버 국내선 왕복은 `legs[].itineraries` → `legs[].items`), `calendar`·네이버 `price-trend` 의 `days`, `search destinations`·`deals` 의 `destinations`). 목록 결과에는 페이지 칸 여섯 `total`·`total_approximate`·`returned`·`limit`·`has_more`·`next` 가 `items` 앞에 생긴다 (`has_more` 가 `true` 면 `[일부]` 안내가 있고, 서버가 더 줄 수 있는데 다 받지 않았으면 `total` 이 `null` 이다. 스카이스캐너 `deals` 는 다 받았는지 알 수 없어 `total`·`has_more` 가 늘 `null` 이다). `search airports --limit` 에 후보가 잘리면 `[일부] 받은 후보 N곳 중 앞 M곳만 보여 줍니다 (--limit 최대 10)` 안내가 붙는다. `search airports --limit` 최대가 20에서 10으로 내려간다 (사이트가 후보를 10개까지만 줘 11~20 은 결과가 같았다. 11 이상을 주면 `INVALID_ARGUMENT`). `search airports` 는 사이트가 후보를 한 번에 주는 최대 수(10개)만큼 줬으면 맞는 곳이 더 있을 수 있어 `total` 이 `null`·`has_more` 가 `true` 이고 `[일부]` 안내가 붙는다 (스카이스캐너는 비슷한 이름으로 10개를 채우는 일이 많아 대개 그렇다) (#247)
- 파이썬에서 baenggipyo 를 라이브러리로 쓸 때의 import 경로가 바뀐다 (이 줄은 파이썬 import 경로만이다). 큰 모듈을 주제별 파일로 나눠 이름을 그 이름이 정의된 모듈에서 가져와야 한다 (모듈 지도는 [AGENTS.md](AGENTS.md) 구조 표). `core.http` → `core.http.client`(`BaseHTTPClient`)·`core.http.errors`·`core.http.retry` (`core.http` 는 이름을 다시 내보내지 않는다), `core.flight` 의 날짜 변환 → `core.dates`·공항 입력 해석 → `core.place`, `core.ratelimit` 의 상태 디렉터리 → `core.state`, 소스의 `api.request`·`api.response` → `api.models.request`·`api.models.response`, `service.<기능>` → 기능 폴더 안의 파일 (예: `baenggipyo.providers.naver.service.flight.search` 의 `search_flights`, `baenggipyo.providers.naver.service.flight.detail` 의 `get_flight`), `cli.output` 의 출력·에러 함수(`emit`·`emit_error`·`handle_errors`·`is_terminal`·`HELP_MARKUP_MODE`) → `cli.common.output`, `cli.output` 의 옵션 값 검사·변환(`split_csv`·`parse_date`·`parse_legs`·`validate_passengers` 등)과 그 상수(`MAX_PASSENGERS` 등)·`cli.options` 의 옵션 별칭 → `cli.common.options`, `cli.naver`·`cli.skyscanner` 의 명령 함수 → 명령 경로의 파일 (예: `baenggipyo.cli.naver.search.flights`. `explore_command` 는 이름도 바뀌어 두 소스 모두 `search.destinations` 의 `destinations_command` 다). 스카이스캐너의 `parse_child_ages`·`parse_layovers` 는 `search flights` 명령 파일 안의 내부 함수가 되어 바깥에서 가져다 쓰지 못한다. `core.browser` 는 패키지가 됐지만 바깥에서 쓰던 이름을 그대로 다시 내보내 고칠 것이 없다

### 추가

- 네이버 `price-trend` 명령 (국제선 편도·왕복): 같은 일정의 지난 60일 날짜별 최저가와 평균 (웹 "항공권 가격 변동 그래프"). 날짜는 여행 날짜가 아니라 그 일정을 검색한 날이고 지금 살 수 있는 가격이 아니다 (#211)
- 네이버 국제선 `search flights` 의 `--stop`(경유 횟수 0·1·2)·`--duration-max`(구간마다 소요시간 상한)·`--price-min`·`--price-max`(성인 1인 가격대)·`--same-airline`(모든 구간 같은 항공사)·`--desc`(내림차순) 옵션과 `--sort` 의 `오는편출발시각`(`return_departure`)·`오는편소요시간`(`return_duration`, 왕복만) 값. 모두 네이버 서버가 건다. 국내선에 주면 `INVALID_ARGUMENT` 다. 결과가 없을 때의 안내도 이 조건을 말한다. `--price-max` 를 걸면 네이버가 상한을 넘는 판매처 운임을 빼 `seller_count` 가 상한 안의 판매처 수이고 `notes` 로 알린다 (#212)
- 네이버 국제선 `search flights` 의 `tags`: 네이버 웹이 항공권에 붙이는 배지(`예약 많은`·`많이 찾는`·`최저가`·`직항 최저가`·`최단 비행시간`). 배지가 있을 때만 키가 있다 (#213)
- 네이버 국제선 `segments[].technical_stops`(`airport`, `duration_minutes`): 한 구간 안에서 갈아타지 않고 내렸다 뜨는 경유. 있을 때만 키가 있고 `--brief` 에서도 남는다 (#214)
- 네이버 국제선 `flight` 판매처 운임의 `overseas_seller`(웹이 "해외업체" 로 표시하는 판매처)와 해외업체일 때만 있는 `korean_website`·`korean_cs`(한국어 사이트·고객센터 운영) (#213)
- 네이버 `calendar` 의 `--depart YYYY-MM-DD`(가는 날을 정하고 오는 날별 왕복 최저가)·`--anytime`(달을 정하지 않고 약 1년 중 싼 순)·`--limit`(`--anytime` 의 날 수, 기본 20·최대 100)과 날마다 붙는 `airline_codes`·`stops` (#215)
- 네이버 `search destinations` 목적지마다 `stops`·`origin_airport`·`airline_codes`·`duration_minutes` (#215)
- 스카이스캐너 `deals` 명령: 스카이스캐너가 고른 도시의 그 달 지표 가격·평소 가격·평소보다 얼마 싼지 (웹 첫 화면의 "더 저렴한 항공권" 카드가 쓰는 요청). 가장 싼 도시 목록이 아니라 스카이스캐너가 고른 도시만 싼 순으로 세운 것이고, 추정가라 날짜를 주지 않는다 (#219)
- 스카이스캐너 `search flights` 의 `--nearby-origin`·`--nearby-destination`: 출발지·도착지 주변 공항도 함께 찾는다 (웹 "주변 공항 추가", 편도·왕복만). 켠 쪽만 `search.nearby_origin`·`search.nearby_destination` 이 있고, 항공권 ID 에 `n` 칸이 생긴다 (옛 ID 는 그대로 열린다) (#220)
- 스카이스캐너 `search flights` 의 `--child-age`: 아이마다의 나이(0~17). 12~17세를 성인이나 8세가 아닌 그 나이로 찾는다. `--child-age` 를 준 검색에만 `search.child_ages` 가 있고, 항공권 ID 에 `a` 칸이 생긴다 (옛 ID 는 그대로 열린다) (#220)
- 스카이스캐너 `flight` 판매처의 `seller_rating`(평점 0~5)·`seller_review_count`(후기 수). 평점이나 후기 수가 없으면(0 포함) 평점은 `null` 이다 (웹이 별점을 숨기는 조건과 같다) (#221, #228)
- 스카이스캐너 `calendar` 의 날짜별 `price_level`(`낮음`·`보통`·`높음`): 스카이스캐너가 매긴 가격 등급 (#222)
- 스카이스캐너 `search flights` 의 `--sort 추천`(스카이스캐너 웹 결과 화면의 기본 순서)·`--sort 오는편출발시각`(왕복만)과 필터 `--stop`(경유 횟수)·`--duration-max`(구간마다 소요시간 상한)·`--alliance`(항공 동맹)·`--exclude-layover`(이 공항에서 갈아타는 항공권 빼기), `search.sort`·`search.min_prices_by_stops`(경유 횟수별 최저가, 조건을 걸기 전 기준)·건 조건을 알리는 `search.stop_counts`·`max_duration_minutes`·`alliances`·`excluded_layovers`. 결과 `url` 에 `sortby`(와 직항만이면 `preferdirects=true`)가 붙어 링크를 열면 같은 순서로 보인다. `search.sort`·`search.min_prices_by_stops` 키는 옵션 없는 검색에도 늘 있다 (#229, #230)
- 스카이스캐너 `search destinations` 의 `--theme`(테마, 여러 개면 모두에 드는 도시)·`--continent`(대륙, 여러 개면 하나에 드는 도시)·`--price-max`(성인 1인 지표 가격 상한)와 도시별 `continent`·`themes`, 건 조건을 알리는 결과 맨 위의 `themes`·`continents`·`max_price_krw`(조건을 준 검색에만 있다) (#231)
- 스카이스캐너 `flight` 구간의 `aircraft`(기종, 전에는 늘 `null`)와 `amenities`(좌석 배열·간격·기내식·와이파이·엔터테인먼트·전원) (#232)
- 네이버 `search flights --next` 로 다음 묶음을 이어 받는다. 처음 검색이 `--limit` 만큼 꽉 차면 `result.next`(국내선 왕복은 `legs[].next`)에 값이 오고, 같은 조건에 `--next <값>` 을 붙여 부르면 이어서 준다 (처음 검색 뒤 약 15분 안, `--sort 합계` 와는 못 쓴다. 이어 받은 묶음의 `total` 은 늘 `null`). 만료면 `INVALID_ARGUMENT`(`reason: NEXT_EXPIRED`), 처음과 다른 조건이면 `reason: NEXT_MISMATCH`, 이어 받기 응답에 검색 번호가 없으면 `PARSE_ERROR`(`reason: NEXT_VERSION_MISSING`)다. 국내선 왕복 이어 받기에서 앞 묶음에 다 받아 묻지 않은 방향은 빈 `items` 와 함께 `[참고]` 안내가 붙는다 (#248)

### 변경

- 두 소스 `flight` 의 인자 이름이 도움말과 에러 문구에서 `ID` 대신 `flight_id` 로 나온다 (주는 값은 그대로) (#255)
- `--help` 의 명령 목록이 이름순으로 나온다 (#254)
- 네이버 `search flights` 의 `--limit` 최대가 50 에서 200 으로 늘었다 (국제선·국내선, 국내선 왕복은 방향마다. 기본 10 은 그대로). 스카이스캐너 `search destinations` 의 `--limit` 최대도 100 에서 200 으로 늘었다 (#248, #251)
- `--verbose` 진행 로그 줄의 로거 이름이 모듈 경로를 따라 `baenggipyo.core.browser.<파일>`·`baenggipyo.core.http.client`·`baenggipyo.core.http.retry` 로, 네이버의 판매처 이름표 경고는 `baenggipyo.providers.naver.service.common.sellers`·운임 조건 조회 경고는 `baenggipyo.providers.naver.service.flight.fare_rules` 로 바뀐다. 줄 앞 이름으로 거르던 스크립트는 맞춰 고친다
- 스카이스캐너 `search flights` 의 `search.url`·항공권 `url` 끝에 옵션 없이도 `sortby=cheapest` 가 붙는다 (링크를 열면 baenggipyo 와 같은 가격순으로 보인다. 전에는 웹 기본인 추천순으로 열렸다). 기본 정렬과 옵션 없는 검색의 항공권·순서·가격은 그대로다 (#230)

### 수정

- 네이버 국내선 같은 날 왕복에서 `--sort 가격`·`소요시간` 이면 오는 편의 기준이 받은 가는 편에서만 정해져, 더 일찍 도착하는 가는 편과 맞는 오는 편이 빠지던 것. 이제 가는 편 전체 중 가장 이른 도착 뒤에 떠나는 오는 편을 받는다 (처음 검색에 요청이 1회 더 들 수 있다). 가는 편 전체를 확인했으면 기준이 `--limit`·`--sort` 와 상관없고, 확인하지 못했으면 받은 가는 편에서 정해 달라질 수 있어 안내로 알린다 (확인 조회가 만료됐거나 일부만 확인했으면 `[참고]`, 확인 조회가 실패했으면 `[실패]`) (`--next` 로 이어 받은 묶음에도 그 단서가 붙는다). 오는 편 목록에는 받은 가는 편 중 일부와 시간이 맞지 않는 편이 섞일 수 있어 고른 가는 편의 도착 뒤에 떠나는 오는 편을 고른다 (#249)
- `[일부]` 안내가 `--limit` 이 이미 최대인데도 `(--limit 최대 N)` 을 붙여, 더 올리면 더 받을 수 있는 것처럼 읽히던 것 (두 소스 모두). 이제 `--limit` 을 더 올릴 수 있을 때만 붙고, 네이버 `--sort 합계` 가 한 번에 받을 수 있는 최대(200)에 닿았으면 더 넓힐 수 없다고 알린다 (#250)
- 스카이스캐너 공항 해석(`search airports` 와 공항을 받는 모든 명령)이 자동완성에 공항 없는 마을의 근처 공항 항목이 섞이면(예: `CIA`) `PARSE_ERROR` 로 끝나던 것. 이제 그 항목은 근처 공항(`near`·`distance_km`)으로 나온다 (#227)
- 네이버 국제선 `stops`·`stopover_airports` 가 한 구간 안에서 갈아타지 않고 내렸다 뜨는 경유도 세어 웹 "경유 N" 과 같아졌다. 전에는 구간 수 - 1 로 세어 웹보다 적었으므로 `stops` 가 전보다 커질 수 있고 `stopover_airports` 에 공항이 더 들어간다 (#214)
- 스카이스캐너 `search destinations` 가 도시 수를 청하지 않아 스카이스캐너 기본값인 100곳만 받던 것. 이제 한 번에 줄 수 있는 최대(결과 200개, 인천 출발이면 도시 198곳)를 청한다. 200개가 꽉 차면 `total` 이 `null`·`has_more` 가 `true` 이고, 목록에 없는 도시는 `search flights` 로 직접 찾으라는 `[일부]` 안내가 붙는다. 테마·대륙 조건이 0곳이어도 그 지역 항공권이 없다는 뜻이 아니다 (#251)
- 스카이스캐너 `search destinations --direct` 의 `notes` 가 직항으로 거를 수 없는 `calendar` 대신 `search flights --direct` 로 날짜를 확인하라고 알린다. 달을 정한 편도 결과는 `calendar` 에 그 달(`--month`)을 주라고 함께 알린다 (#223)

## 0.9.0 — 2026-12-07

### ⚠️ 호환 깨짐

- 모든 조회 명령이 Chromium 이 있어야 돈다. 업데이트한 뒤 `baenggipyo install-browser` 를 한 번 실행한다. 안 하면 `BROWSER_UNAVAILABLE` 에러가 난다
- `SSL_CERT_FILE`·`SSL_CERT_DIR` 을 더는 따르지 않는다. 회사망·보안 프로그램의 인증서는 OS 인증서 저장소에 설치한다. 안 하면 `NETWORK_ERROR` 가 난다
- 프록시 환경 변수(`HTTPS_PROXY`·`ALL_PROXY`)가 없으면 바로 연결하지 않고 OS 프록시 설정(VPN·회사 PAC 포함)을 쓴다. 바로 연결하려면 `NO_PROXY=*` 로 실행한다
- 파이썬에서 `NaverClient`·`SkyscannerClient` 의 메서드가 `CorsBlockedError`·`CertificateError`·`BrowserUnavailableError`·`EntryPageError` 를 낼 수 있고, 첫 요청 때 첫 화면 차단으로 `RateLimitedError(reason='blocked')` 도 낸다. `should_retry_idempotent` 는 시간 초과·네트워크 오류·응답 중 끊김만 재시도해 `ProxyError`·`UnsupportedProtocol`·`LocalProtocolError` 는 더는 재시도하지 않고, 네이버 `url_schema='http'` 는 브라우저가 막는다. 쓰는 쪽에서 이 예외를 잡는다
- 파이썬에서 `NaverClient`·`SkyscannerClient` 에 넘기던 `user_agent` 인자와 `DEFAULT_USER_AGENT` 상수를 지웠다. User-Agent 는 브라우저가 붙이며, `user_agent=` 를 넘기면 검증 에러가 난다
- 네이버 국제선은 기본이 카드혜택 끔이라 카드 할인 운임이 오지 않는다. `card_discount_*` 와 결제수단 조건 판매처 운임(`flight` 의 `payment_condition`)은 `--card` 를 줄 때만 나온다
- 네이버 `flight` 의 `offers` 가 싼 순이 아니라 네이버 순서(공식 판매처가 맨 위)다. 대표 가격 운임과 가장 싼 운임은 `--limit` 에 잘려도 들어가고, 예약 링크(`--offer-urls`)는 가장 싼 운임(결제수단 조건 없는 운임 먼저)부터 붙는다
- 네이버 국제선 가격(`price_per_adult_krw`·`total_price_krw`, `flight` 의 `offers`)의 뜻이 바뀌었다. 웹처럼 이벤트 할인(`promotionTotalFare`)을 반영한 값이라 전에 받던 값(할인 전 정가)보다 낮을 수 있다. 정가는 `regular_*` 로 본다
- 네이버 `search flights --sort 가격`(기본)이 웹의 '카드혜택 끔' 가격순과 같아졌다. 소아·유아가 있어도 합계 순으로 바뀌지 않으니, 가족 합계가 싼 순은 `--sort 합계`(`total`)로 고른다
- 스카이스캐너 `search flights` 에서 성인 9명 이상은 `INVALID_ARGUMENT` 다 (성인은 8명까지, 성인 9명뿐이면 `message` 가 네이버를 안내한다). 전에는 성공하고 0건이었다
- 스카이스캐너 `search airports` 가 웹 자동완성과 같은 후보를 준다. '부산' 은 도시 `PUSA` 후보가 아니라 김해 공항 `PUS` 로 해석되고, 웹이 근처 공항으로 보여 주는 후보(울산 `USN` 등)는 `near` 가 붙은 공항으로 나온다. 이름 해석에는 쓰지 않는다
- 스카이스캐너 `flight` 가 판매처 가격 조회에서 가격 있는 운임을 못 받으면 전에는 성공하던 호출도 에러로 끝날 수 있다. 검색에서 찾았어도 판매처 가격 조회가 끝났다는 표시 없이 항공권 정보를 거듭 주지 않거나 시간 상한(40초)에 끝나지 않으면 `SEARCH_INCOMPLETE`(잠시 뒤 다시), 판매처 가격 조회가 요청 제한에 걸리면 `RATE_LIMITED`, 판매처 가격 조회가 끝났는데 가격 있는 운임이 없으면(항공권 정보가 없어도) `FARE_UNAVAILABLE`, 금액을 원 단위로 읽을 수 없는 운임이 섞였으면 `PARSE_ERROR`(`reason: PRICE_UNREADABLE`), 판매처 가격 응답에 세션 ID 가 없어 더 묻지 못하면 `PARSE_ERROR`(`SESSION_ID_MISSING`)다
- 스카이스캐너 결과의 남은 요청 안내(`notes`)와 `limits` 의 스카이스캐너 `requests_last_hour`·`requests_remaining_hour`·`hour_slot_wait_seconds` 가 없어졌다 (시간당 상한이 없어져서)
- 스카이스캐너 `explore` 가 지표 가격이 없는 도시를 빼지 않고 웹처럼 맨 뒤에 `min_price_per_adult_krw: null`(모름)·`direct: null` 로 낸다 (직항만 보는 `--direct` 는 그대로 뺀다). 쓰는 쪽은 `min_price_per_adult_krw` 가 null 이면 가격 모름으로 읽고 정렬·비교에서 빼야 한다 (#198)

### 추가

- 한 줄 설치 스크립트: Windows 는 PowerShell 에서 `irm https://raw.githubusercontent.com/Rukkakka/baenggipyo/main/scripts/install/install.ps1 | iex`, macOS·Linux 는 `curl -LsSf https://raw.githubusercontent.com/Rukkakka/baenggipyo/main/scripts/install/install.sh | sh` 한 줄로 uv·baenggipyo 설치, PATH 등록, Windows 한글 출력 설정(`PYTHONUTF8=1`), Chromium 받기, Codex·Claude Code 지침 한 줄까지 한다. 다시 실행하면 최신 버전으로 올리고, Windows 스크립트는 지금 창에도 PATH 를 넣어 그 창에서 바로 쓸 수 있다
- `baenggipyo install-browser` 명령: 요청에 쓰는 Chromium 을 받고 뜨는지 확인한다
- 에러 code `BROWSER_UNAVAILABLE`(Chromium 이 없거나 띄우지 못함)·`BROWSER_INSTALL_FAILED`(`install-browser` 가 받지 못함)
- 사이트 첫 화면이 막혔을 때 `UPSTREAM_ERROR` 에 `blocked: true`(스카이스캐너는 봇 차단처럼 쿨다운을 걸고 `RATE_LIMITED`), 프록시·인증서 오류에는 `NETWORK_ERROR` 와 설정 안내 `hint`
- 첫 화면 문서의 HTTP 상태 코드 때문에 낸 에러에 `entry_page: true` 와 `status` (API 응답의 HTTP 에러와 구별한다), Chromium 이 제시간에 뜨지 않은 `BROWSER_UNAVAILABLE` 에 `reason: "LAUNCH_TIMEOUT"`
- 네이버 `search flights --sort` 의 `합계`(`total`): 소아·유아까지 모든 승객 합계 순 (웹에 없는 정렬). 가격순 앞 `--limit` 의 3배(국내선은 받은 `--limit` 편) 안에서 세우고, 받은 수가 그만큼이면 `notes` 로 알린다. 국제선은 성인만이고 카드혜택 끔이면 가격순과 같아 3배를 받지 않고, 국내선은 소아·유아가 있을 때만 합계 안내(한 줄)를 낸다
- 네이버 `search flights`·`flight` 의 `--card`: 카드·간편결제 할인 운임도 받는다 (국제선, 웹 카드혜택 켬과 같다). `search flights --card` 로 찾은 항공권을 `--card` 없이 `flight` 에 넣어 못 찾으면 `FARE_UNAVAILABLE` 의 hint 가 `--card` 를 권한다
- 네이버 국제선 `--full` 의 `regular_price_per_adult_krw`·`regular_total_price_krw`: 이벤트 할인 전 정가 (할인이 없으면 키 없음). `flight` 의 `offers[]` 에는 `--full` 없이도 나온다. 할인가를 썼는데 정가를 모르면 `null`
- 스카이스캐너 `search airports` 후보의 `near`(검색한 장소 이름)·`distance_km`: 근처 공항일 때만. 기준 장소 이름을 모르면 `near: null`
- 네이버 `flight` 의 `offers[].ad`: 웹이 판매사 목록 광고 칸에 보여 주는 실시간이 아닌 운임(항공사 공식 등)도 `ad: true` 로 낸다. 전에는 뺐다. 대표 가격·가장 싼 운임에는 쓰지 않고, `seller_count` 가 `search flights` 와 같아진다 (국내선 `flight` 의 `seller_count` 도 광고 판매처를 센다)
- 네이버 `flight` 판매처 운임에 `same_day_free_cancel`: 네이버가 "결제당일 무료취소" 로 표시하는 운임이면 `true` (국제선·국내선, 아니면 키 없음. 안 된다는 뜻이 아니라 표시가 없다는 뜻). 네이버가 이 표시만 오류로 주면 명령은 실패하지 않고 `notes` 로 알린다 (#199)
- 네이버 국제선 `flight` 판매처 운임에 `fare_rules`: 판매처가 알린 무료 위탁·기내 수하물 개수·무게, 환불·변경 가능 여부와 수수료 필요 여부, 마일리지 적립·사전 좌석 지정 무료(알렸을 때만 `true`) (판매처가 상세 규정을 줄 때만). 있는 운임의 `baggage_included` 는 위탁 개수를 따른다. 출력한 판매처 운임의 판매처·조회 주소마다 조회해 국제선 `flight` 요청이 많아야 출력 운임 수(`--limit`, 기본 10)만큼 늘고, 조회가 실패하면 그 운임은 `fare_rules` 없이 나오며 `notes` 로 못 받은 운임 수를 알린다 (요청 제한이면 몇 초 뒤 다시 부를지도). 대표 가격 운임에 `fare_rules` 가 있으면 맨 위 `baggage_included` 도 그 값을 따른다 (#200)
- 네이버 도시 왕복 `search flights` 에 갈 때 내린 공항과 다른 공항에서 돌아오거나 처음 떠난 공항과 다른 공항으로 돌아오는 항공권이 섞이면 `notes` 로 개수를 알린다 (웹은 "출도착 동일 공항 요금만 보기" 를 기본으로 켜 빼지만 baenggipyo 는 섞어 낸다) (#202)

### 변경

- 스카이스캐너 `flight` 의 판매처 가격을 웹 상세 화면과 같은 곳에서 받는다. `search flights` 가격·`seller_count` 와 다를 수 있고, 요청을 더 쓴다 (한 번에 대략 3~11회). 예약 링크(`offers[].url`)가 `https://www.skyscanner.net/...` 주소가 됐다. 판매처 가격 갱신이 40초 안에 끝나지 않으면 받은 데까지 내고 `notes` 로 알린다. 가격 확인 중(갱신 전)인 판매처 운임 수도 `notes` 로 알린다. 검색이 끝나기 전에 멈춰도 항공권을 찾았으면 '판매처가 더 있을 수 있습니다' 안내는 내지 않는다 (판매처가 판매처 가격 조회에서 오므로)
- 스카이스캐너 `flight` 는 공동운항편을 다른 편명으로 파는 연결 운임을 웹 상세 화면처럼 원래 판매처 운임 뒤에 두고, 대표 가격(`total_price_krw`·`cheapest_seller`)은 웹 맨 윗줄과 같은 원래 판매처 첫 운임이다 (보통 가장 싼 운임, 모두 연결 운임이면 첫 연결 운임). 연결 운임이 더 싸면 `offers` 의 최저가보다 비쌀 수 있다. `seller_count` 는 판매처 수라 같은 판매처가 운임을 여럿 주면 한 번만 세고, 운임 수가 다르면 `notes` 로 둘을 함께 알린다
- 스카이스캐너 요청 제한을 네이버와 같게 1초 간격·분당 30회·시간당 상한 없음·봇 차단 쿨다운 15분(거듭돼도 늘지 않음)으로 바꿨다 (전에는 3초·분당 12회·시간당 30회·30분, 거듭되면 최대 4시간)
- 네이버·스카이스캐너 요청을 사이트 첫 화면을 연 브라우저로 보낸다. 스카이스캐너 봇 차단을 덜 받으려는 것이고, 명령마다 몇 초 더 걸린다
- 네이버는 브라우저가 보내는 CORS 사전 요청과 첫 화면이 스스로 보내는 요청도 요청 제한에 센다. 명령을 몰아 부르면 분당 상한에 더 빨리 닿는다
- 스카이스캐너 봇 차단(`RATE_LIMITED`, `reason: blocked`)의 `hint` 를 "그동안 다른 소스를 쓰세요" 로 줄였다
- 보장하는 Python 을 3.11~3.14 로 명시함. CI 가 Windows·macOS·Linux 에서 네 버전을 모두 확인한다. 3.15 는 확인한 뒤 보장한다. 패키지의 `requires-python` 에는 상한을 두지 않는다 (두면 새 Python 의 pip 가 옛 버전을 에러 없이 받는다). 설치 스크립트는 보장 범위의 Python 으로 설치한다
- 네이버 `explore` 가 인기 100곳이 아니라 조건에 맞는 모든 목적지에서 싼 순으로 고른다 (웹과 같다. `--limit` 최대 100 은 그대로). 웹처럼 소요시간 24시간 이하·지도에 놓을 수 있는 목적지만 낸다
- 네이버 국내선 `search flights` 의 기본 정렬·좌석이 웹 기본과 같다: 출발시각순(가는 편 빠른 순, 오는 편 늦은 순)·좌석 전체(`search.cabin` 이 `전체`). 전에는 가격순·일반석이었다. 싼 편은 `--sort price`, 일반석만은 `--cabin economy`
- 스카이스캐너 `search flights` 정렬이 같은 값일 때 웹과 같은 2·3차 기준을 따른다 (가격순은 가격 → 소요시간 → 출발, 소요시간순은 소요시간 → 가격 → 출발, 출발시각순은 출발 → 가격 → 소요시간). 가격은 올림하기 전 값으로 세운다

### 수정

- 네이버 수하물 `PARTIAL`(일부 유료)이 `baggage_included` 에서 모름(null)으로 나오던 문제. 웹처럼 `false`(불포함)로 낸다 (`search flights`·`flight`) (#201)
- 요청 제한 상태 파일(`<state_dir>/ratelimit/<소스>.json`)에 아주 큰 정수가 있으면 그 소스의 모든 명령과 `limits`·`limits --reset` 이 `INTERNAL_ERROR` 로 실패하던 문제. 이제 깨진 값으로 보고 버린다
- `FARE_UNAVAILABLE` 에러에서 소스가 알려 주지 않은 `fare_status`·`reason` 이 키째 빠지던 문제. 이제 모름이라 `null` 로 낸다
- 서버 오류 본문을 에러 `message` 에 실을 때 HTML 스크립트의 JS 문자열 안 JSON(`"{\"token\":\"…\"}"`), `Authorization: Bearer …`, 이어진 쿠키(`Cookie: a=…; b=…`)의 두 번째 값부터가 가려지지 않던 문제
- 네이버 국제선 항공권 `url` 이 상세 화면을 열지 못하던 문제. 이제 그 항공권을 고른 웹 상세 화면(판매사 선택)이 바로 열린다
- 네이버 국내선 같은 날 왕복에서 탈 수 없는 오는 편(가는 편 도착 전에 떠나는 편)이 나오던 문제. 오는 편은 가장 이른 가는 편 도착 뒤 출발만 받고 `notes` 로 알리며, 맞지 않는 짝을 `flight` 에 넣으면 `INVALID_ARGUMENT` 다
- 스카이스캐너 금액(`search flights`·`flight` 의 가격·`offers`, `calendar`)이 웹처럼 올림이다. 전에는 반올림이라 웹 화면보다 1원 작을 수 있었다

## 0.8.0 — 2026-11-08

### 추가

- 네이버 `explore --country JP`: 목적지 나라 ISO 2자리 코드로 거른다 (네이버 서버 조건). 반복하거나 쉼표로 여러 나라 (#142)

### 변경

- 네이버 국제선 `search flights --sort 가격` 이 소아·유아가 있으면 합계(`total_price_krw`) 순이다. 전에는 성인 1인 요금 순이라 맨 앞이 가족 합계
  최저가가 아니었다 (인천↔다낭 성인 2·소아 1·유아 1 에서 합계 최저가가 10위였다) (#143)

### 수정

- 네이버 국제선 `search flights` 가 조건에 맞는 항공권이 없을 때 빈 목록만 내던 문제. 이제 `notes` 로 알리고 다시 찾는 법을 적는다 (#144)
- 네이버 `explore` 가 목적지가 없을 때 빈 목록만 내던 문제. 이제 `notes` 로 알리고, `--country` 를 줬으면 ISO 코드인지(영국 `GB`) 확인하게 한다 (#142)
- 네이버 `explore` 의 날짜가 목적지마다 그 달(`--month` 가 없으면 여러 달) 최저가 하루라는 것을 알리지 않아, 기간이 그 달 일부인 부탁에서 날짜가
  기간 밖인 목적지를 빼던 문제. `notes` 와 LLM 가이드로 `calendar` 확인을 안내한다 (#145)
- 문서: LLM 가이드에 결과 일부만 보고 "직항이 없다"처럼 말하지 말고 그 조건으로 찾아 확인하라는 안내와, 스카이스캐너 `self_transfer` 키가 없으면
  셀프 환승이 아니라는 안내 (#146)

## 0.7.0 — 2026-11-06

### ⚠️ 호환 깨짐

- `calendar` 의 `days[]`·`cheapest_days[]` 와 `explore` 의 `destinations[]` 에서 `min_price_krw` 를 `min_price_per_adult_krw` 로 바꿈 (두 소스 모두).
  성인 1명 가격(왕복이면 왕복 합계)인데 이름으로 드러나지 않아, 에이전트가 1인 가격인지 총액인지 알 수 없었다. 읽는 쪽도 새 이름으로 고친다 (#137)
- 네이버 `search flights`·`flight` 의 `card_discount_price_krw` 를 `card_discount_price_per_adult_krw` 로 바꿈. 성인 1명 가격인데 이름으로 드러나지
  않아 총액(`total_price_krw`)과 섞여 읽혔다. 읽는 쪽도 새 이름으로 고친다 (#137)

### 수정

- 문서: LLM 가이드(`baenggipyo guide naver`)·`docs/naver.md` 에 `H1`(한 에어 시스템) 같은 발권 전용 항공사 편을 고를 수 있는 항공사로 세지 않게
  안내한다. 네이버가 운항 항공사도 H1 로 줘서 `operating_airline` 이 없어, 실제로 어느 항공사 비행기인지 결과에 드러나지 않는다 (#138)
- 문서: LLM 가이드에 `calendar`·`explore` 가격이 성인 1명 기준(왕복이면 왕복 합계)이라 여러 명이면 성인 수를 곱한 값보다 비쌀 수 있다는 안내 (#137)

## 0.6.0 — 2026-11-01

### 추가

- 네이버 국내선 `price_per_child_krw`: 대표 운임의 소아 1인 요금 (소아를 넣어 찾았을 때만). 유아가 있어 `total_price_krw` 가 `null` 일 때 유아를 뺀
  금액을 알 수 있다 (#130)

### 수정

- 기본 요약 출력(`--brief`)에서 공항을 옮겨 갈아타는 여정(베이징 다싱에 내려 수도공항에서 탑승 등)의 공항 이동이 보이지 않던 문제. 이제 바뀌는 곳의
  앞 구간 `arrival_airport` 와 뒤 구간 `departure_airport` 를 남긴다 (#125)
- 네이버 국내선 왕복 `flight` 에서 따로 예약하는 조합 줄(`가는 편만 …`·`오는 편만 …`)의 `price_per_adult_krw` 가 늘 `null` 이던 문제. 유아가 있으면
  가장 싼 선택지의 가격이 아예 보이지 않았다 (#126)
- 네이버 국내선 `flight` 의 대표 가격·`cheapest_seller`·카드 할인이 실시간 가격을 주지 않아 뺀 판매처의 운임까지 보고 정해지던 문제. 국제선처럼
  `offers` 에 낸 판매처로 정한다 (#126)
- 네이버 국내선 `flight` 가 판매처를 하나도 받지 못해도 빈 `offers` 로 끝나던 문제. 국제선처럼 `UPSTREAM_ERROR` 를 낸다 (#126)
- 요청 제한 상태 디렉터리에 쓸 수 없을 때 "다른 소스를 쓰라" 는 hint 의 `INTERNAL_ERROR` 가 나던 문제. 모든 소스가 같이 실패하므로 쓸 수 있는
  경로를 `BAENGGIPYO_STATE_DIR` 로 주라고 안내한다 (#127)
- 분당 요청 상한 hint 가 없는 옵션(날짜 범위)을 줄이라고 하던 문제 (#127)
- 네이버 `calendar` 가 약 1년 뒤보다 먼 달을 "검색한 사람이 적으면 비어 있을 수 있다" 고 잘못 알리던 문제. 이제 네이버가 주는 범위의 끝 날짜를 알린다 (#128)
- 네이버에서 `김해` 처럼 후보가 모두 같은 공항(도시 부산과 김해국제공항, 둘 다 `PUS`)을 가리키는데 `AIRPORT_AMBIGUOUS` 가 나던 문제. 이제 그 공항으로 찾는다 (#129)
- 문서: 네이버 `--depart-time` 의 자정 넘는 시각대(받지 않는다), `flight` 의 15분 만료 안내·요청 수, 국내선 가격순·카드 할인 표기, 스카이스캐너
  `explore` 의 `return_date`(왕복만)·`flight` 의 `baggage_included` (#131)

## 0.5.2 — 2026-10-31

### 수정

- PyPI 페이지 README 의 개발 문서 링크(개발 환경·버전·릴리스·소스별 개발 가이드)가 열리지 않던 문제. 개발 문서를 옮긴 새 경로(`docs/development/`)를 가리키고,
  기여 안내는 새 `CONTRIBUTING.md` 에 둔다 (#120)

## 0.5.1 — 2026-10-30

### 수정

- 네이버 국제선 `flight` 가 판매처 0곳·가격 `null` 로 나오던 문제. 네이버가 판매처 조회에 예약 링크 서명을 요구하게 바뀌었다 (2026-10-29 부터).
  이제 서명을 함께 보내고, 판매처가 하나도 오지 않으면 빈 `offers` 대신 `UPSTREAM_ERROR` 를 낸다 (#115)

## 0.5.0 — 2026-10-24

### 추가

- `baenggipyo guide naver`·`baenggipyo guide skyscanner`: 그 소스만의 주의점을 출력한다 (#101)

### 변경

- `baenggipyo guide` 가 공통 부분만 출력한다. 소스별 주의점은 `guide <소스>` 로 옮겼다. 처음 읽는 가이드가 짧아졌다 (#101)

### 수정

- 네이버에서 출발·도착을 `인천`·`김포` 처럼 공항이 하나뿐인 도시 이름으로 주면 도시로 찾아 다른 공항 출발편(인천이면 김포, 김포면 인천)까지 섞이던 문제. 이제 그 공항으로 찾는다 (#102)
- 요청 제한을 끄고 라이브러리로 쓸 때 서버 오류 메시지에 스카이스캐너 봇 차단 페이지의 추적 ID(`uuid`, `vid`)와 캡차 주소가 그대로 실리던 문제 (#103)

## 0.4.0 — 2026-10-21

### ⚠️ 호환 깨짐

- `search flights` 가 기본으로 요약(지금까지의 `--brief`)을 낸다. 구간별 공항·시각·소요 시간·기종, 항공권 `url`·`source`·`trip_type`·`cabin` 이
  필요하면 `--full` 을 붙인다 (`--brief` 도 그대로 받는다) (#84)
- `flight` 가 기본으로 맨 앞(최저가) 판매처 운임에만 예약 링크(`offers[].url`)를 붙이고, 링크를 뺀 운임이 있으면 `notes` 로 알린다. 링크가
  모두 필요하면 `--offer-urls` 에 `--limit` 과 같은 수를 준다 (#84)
- 결과 맨 앞의 `notice`(늘 같은 안내)를 뺐다. 같은 내용은 `baenggipyo --help` 와 `baenggipyo guide` 에 있다. `notice` 를 읽던 쪽은 지운다 (#79)
- 판매처 수 `offer_count` 를 `seller_count` 로 바꿨다 (`search flights`·`flight`, 네이버 국내선 `flight` 포함). 읽는 쪽도 새 이름으로 고친다 (#80)
- 네이버 국내선 편도 `search flights` 가 국제선과 같은 `returned`·`itineraries` 로 낸다. 전에는 `legs[0].itineraries` 였다. `legs` 는 국내선
  왕복에만 온다 (#81)
- `calendar` 의 `days[].direct` 를 뺐다. 두 소스 모두 날마다 직항인지 주지 않아, 입력한 `--direct` 를 되풀이하거나 늘 `null` 이었다. 네이버는
  `--direct` 로 찾았는지를 결과 맨 위 `direct` 로 낸다 (#82)
- 스카이스캐너 `explore` 의 `destinations[].code` 가 `null` 이고, 스카이스캐너 도시 코드(`CJUA`)는 `sky_code` 로 옮겼다. IATA 가 아니라 검색에
  쓸 수 없으니 `city` 이름으로 찾는다. 스카이스캐너 `search airports` 도 IATA 코드를 주지 않은 도시는 `code` 가 `null` 이다 (도시 코드를 내지 않는다) (#77)
- 대문자 4글자 코드(`CJUA`, ICAO `RKSI`)를 출발·도착지로 주면 비슷한 후보를 고르거나 권하지 않고 `AIRPORT_NOT_FOUND` 다. 스카이스캐너 `CJUA`(제주)를
  넣으면 `AIRPORT_AMBIGUOUS` 로 청주(`CJJ`)를 권하던 문제다. 요청 전에 걸러 요청이 들지 않는다. 대문자로만 쓴 이름(`JEJU`)도 여기에 걸리니
  한글 도시 이름(`제주`)이나 IATA 코드로 다시 넣는다 (#76)
- 스카이스캐너 `flight` 의 `offers[].fare_name` 이 판매처 여러 곳에서 따로 예약하는 조합의 줄에만 있다. 전에는 다른 줄마다 `null` 이었다 (#89)

### 추가

- `search flights` 의 `--depart-time`·`--return-time` — 가는 편(다구간은 첫 구간)·오는 편 출발 시각대 `시작시-끝시` (`06-12`, `18-24`). 경계는
  0·6·9·12·15·18·21·24시다. 네이버는 서버가 거르고(국제선·국내선), 스카이스캐너는 받은 결과에서 baenggipyo 가 거른다 (#91)
- 환경 변수 `BAENGGIPYO_PLAIN=1` — 터미널에서 불러도 JSON 을 한 줄로, `--help` 와 에러를 꾸밈 없이 쓴다. 명령을 터미널 화면(PTY)으로 돌리는
  에이전트(VS Code Copilot, Gemini CLI 대화형 셸 등)에서 도움말이 3분의 1, JSON 이 60% 남짓으로 준다 (#90)
- `--cabin`·`--sort` 가 영어 값도 받는다 (`economy`·`premium_economy`·`business`·`first`, `price`·`departure`·`duration`). 대소문자·띄어쓰기·
  끝의 `class` 는 가리지 않는다 (`프리미엄 일반석`, `Business Class`). 결과 값은 한국어 그대로다 (#83)
- `calendar` 결과 맨 위 `cheapest_days` — 싼 순 3일 (같은 값이면 이른 날 먼저). `days` 는 날짜 순 그대로다 (#82)
- `limits` 의 `requests_remaining_hour`(이번 1시간에 남은 요청)와 `hour_slot_wait_seconds`(다 썼을 때 한 칸이 비기까지 남은 초). 시간당 상한이
  있는 스카이스캐너만 (#85)
- 스카이스캐너 명령이 이번 1시간에 남은 요청이 10회 밑이면 결과 `notes` 로 알린다 (#85)

### 변경

- `explore` 가 결과마다 붙이던 같은 안내를 가격이 추정가라는 하나로 줄였다. 스카이스캐너는 그 하나에 가격이 그 기간 어느 날의 최저가라 다른 날은
  몇 배 비쌀 수 있다는 것과 `calendar` 로 그 날을 먼저 찾으라는 것을 담는다 (`--round-trip` 은 `calendar` 가 편도만 되어 그 달 날짜로
  `search flights` 하라고). `sky_code` 안내(네이버는 나라 이름 안내)는 뺐다 (#79)
- 네이버 `flight` 가 운임이 `--limit` 보다 많을 때 `notes` 에 판매처 수와 운임 수를 함께 적는다 (`판매처 21곳의 운임 114개 중 앞의 10개`) (#80)
- 결과마다 같은 안내를 뺐다: 스카이스캐너 `search flights` 의 정렬 안내(`가격 순으로 baenggipyo 가 세웠습니다`)와 `flight` 의 `가격은 방금 다시
  검색한 값입니다`. 같은 내용은 사용 문서와 `--help` 에 있다 (#79)
- 네이버 국내선 왕복 `search flights` 의 `가는 편이 더 있을 수 있습니다`·`오는 편이 …` 두 줄을 한 줄(`가는 편·오는 편이 …`)로 합쳤다 (#88)
- 네이버 국내선 `flight` 의 `FARE_UNAVAILABLE` hint 가 같은 편의 다른 좌석 등급이 남아 있을 수 있다고 알린다. 좌석 등급 하나만 팔려도 편을
  통째로 후보에서 빼던 안내였다 (#88)
- LLM 가이드(`baenggipyo guide`): 공항은 코드나 이름으로 바로 검색하고 `search airports` 를 먼저 부르지 않게(입력마다 요청 1회가 더 든다),
  네이버 국제선은 상세 맨 위 `url` 이 그 항공권을 고른 화면이라 링크만 필요하면 `--offer-urls 0` 으로 충분하다고 안내한다 (#92)

### 수정

- 네이버 국제선 `search flights --sort 가격`(기본)에서 카드 할인이 없는 싼 항공권이 빠지던 문제. 네이버 가격순은 카드 할인을 포함한
  가격 기준이라 대표 가격 2~4위가 11번째 밖으로 밀리기도 했다. 이제 `--limit` 의 3배를 받아 대표 가격(`price_per_adult_krw`) 순으로 세운 뒤
  자른다. 순서가 다르다는 `notes` 는 없어졌다 (#87)
- 스카이스캐너 `explore` 의 `country`·`country_code` 가 늘 `null` 이던 문제. 나라가 응답의 다른 자리로 옮겨 갔다 (#78)
- `baenggipyo naver --help`·`naver search --help` 명령 목록에서 `flight`·`flights` 설명이 괄호 중간에 잘리던 문제 (#75)

## 0.3.1 — 2026-10-20

### 수정

- 서버 오류 본문이 JSON 으로 읽히지 않을 때(HTML·잘린 JSON) 따옴표 친 세션·추적 ID(`"sessionId": "…"`)를 가리지 않고 에러 `message` 와
  `--verbose` 로그에 싣던 문제 (#65)
- 스카이스캐너 검색 응답에 진행 상태(`context.status`)가 없거나 모르는 값이면 시간 상한에 멈췄다고 안내하던 문제. `notes` 에 그 까닭을 적고,
  `flight` 는 `SEARCH_INCOMPLETE`(잠시 뒤 다시) 대신 `PARSE_ERROR`(`reason: SEARCH_STATUS_UNKNOWN`)다. 세션 ID 가 없어 멈춘 `PARSE_ERROR` 에도
  `reason: SESSION_ID_MISSING` 을 붙인다 (#65)
- 스카이스캐너가 운항 항공사 코드 없이 이름만 준 공동운항 구간에서 운항 항공사가 빠져 자사편처럼 보이던 문제. 판매 항공사와 이름이 다르면
  `operating_airline` 과 `operating_airline_code: null` 을 낸다 (#65)
- 스카이스캐너 `flight` 의 판매처 여러 곳 조합 `fare_name` 이 공항 코드를 모르면 `None→None` 으로 나오던 문제 (#65)
- `explore` 가 최저가(스카이스캐너 `--direct` 는 직항 지표 가격)를 주지 않은 목적지를 말없이 빼던 문제. 뺀 수를 `notes` 로 알린다 (#65)

## 0.3.0 — 2026-10-17

### 변경

- 두 소스가 보내는 브라우저 `User-Agent` 의 크롬 판을 131 에서 152 로 올린다 (#61)

### 수정

- 스카이스캐너 `operating_airline_code` 가 운항 항공사 코드를 모를 때 빈 문자열(`""`) 대신 `null` 이다. 자사편이 공동운항처럼 운항 항공사를
  달고 나오던 문제 (#56)
- 서버가 아주 긴 `Retry-After`(먼 날짜 포함)를 주면 `limits --reset` 전까지 그 소스를 못 쓰던 문제. 쿨다운은 그 값을 4시간까지만 따른다 (#56)
- 스카이스캐너 검색 응답에 세션 ID 가 없어 멈췄을 때 시간 상한에 멈췄다고 안내하던 문제. `notes` 에 그 까닭을 적고, `flight` 는
  `SEARCH_INCOMPLETE`(잠시 뒤 다시) 대신 `PARSE_ERROR` 다 (#56)
- 네이버 국내선 왕복 검색이 시간 상한에 끊겼다는 `notes` 에 가는 편·오는 편 중 어느 쪽인지 붙인다 (#56)
- 네이버 국내선 `flight` 가 실시간 가격을 주지 않아 뺀 판매처 수를 국제선처럼 `notes` 로 알린다. 모두 빠져 `offers` 가 비면 그렇다고 적는다 (#56)

## 0.2.1 — 2026-10-17

### 수정

- 네이버 국내선 왕복 `flight` 에서 대표 가격과 같은 판매처 조합(가는 편·오는 편 따로 예약)이 `--limit`·`--offer-urls` 에 잘리던 문제. 이제
  `offers` 를 싼 순으로 두고 조합도 합계로 함께 세운다. 합계를 모르면(유아 등) 성인 1인 요금 순이다 (#40)
- 스카이스캐너 검색 폴링이 실패한 에러 메시지와 `--verbose` 요청 로그에 검색 세션 ID 를 싣지 않는다 (#41)
- 스카이스캐너 검색 폴링이 요청 제한 슬롯을 기다리는 시간도 60초 시간 상한에 넣는다. 상한 근처에서 2분 가까이 걸리던 검색이 받은 데까지 멈추고 `notes` 로 알린다 (#42)
- 편 번호·항공사 코드·공항 코드를 모를 때 없는 편명(`KE0`)이나 빈 문자열(`""`) 대신 `null` 이다 (`flight_number`, `airline_code`, 구간·여정 공항,
  스카이스캐너 `explore` 의 `code`) (#43)
- `search flights --brief` 가 편명을 모르는 구간의 `airline_code`, 운항 항공사 이름을 모르는 코드셰어 구간의 `operating_airline_code` 를 남긴다 (#44)
- 네이버 검색이 검색 결과가 아닌 응답(에러 본문 등)으로 끝나면 결과 0건 대신 `PARSE_ERROR` 다 (#45)
- `KeyError`·`IndexError` 로 난 `PARSE_ERROR` 의 `hint` 가 내부 오류일 수 있다며 `--verbose` 로 다시 실행하라고 안내한다 (#46)

## 0.2.0 — 2026-10-15

### 추가

- `search flights --brief` — 결과 모양은 그대로 두고 구간별 공항·시각·기종, 항공권 `url` 처럼 고르는 데 필요 없는 키를 뺀 요약 (두 소스) (#35)
- `flight --offer-urls N` — 판매처 예약 링크를 앞의 운임 N개에만 붙인다. 뒤 운임은 `url` 키가 없고, `0` 이면 링크 없이 가격만 (두 소스) (#36)

### 변경

- 파이프로 받는 `--help` 를 상자 그림 없는 평문으로 쓴다. 같은 도움말이 절반 아래로 짧고, 좁은 칸에서 설명이 `…` 로 잘리지 않는다 (터미널은 그대로) (#34)

### 수정

- 네이버 국제선 `aircraft` 가 기종을 모를 때 빈 문자열(`""`) 대신 `null` 이다 (#33)

## 0.1.0 — 2026-10-14

### 추가

- 첫 릴리스: 네이버 항공권·스카이스캐너에서 지금 살 수 있는 항공권·날짜별 최저가·목적지를 조회하는 CLI 와 `baenggipyo guide`
- `baenggipyo --version` — 설치한 버전과 커밋을 출력
- PyPI 에서 설치할 수 있다: `uv tool install baenggipyo`, `pipx install baenggipyo`, `pip install baenggipyo`, 설치 없이 `uvx baenggipyo`. `baenggipyo==0.1.0` 처럼 버전도 고를 수 있다 (#3)
