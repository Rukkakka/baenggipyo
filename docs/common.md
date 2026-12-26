# 공통 CLI 사용 규칙

[설치](install.md) · [LLM 가이드](llm.md) · [네이버](naver.md) · [스카이스캐너](skyscanner.md)


## 출력 규칙

- 결과는 stdout 에 JSON. 터미널이면 들여쓰기, 파이프면 한 줄 (`--pretty` / `--compact` 로 강제)
- `--help` 도 터미널이면 상자로 꾸미고, 파이프면 꾸밈 없는 평문으로 쓴다 (같은 내용이 절반 아래로 짧다)
- 환경 변수 `BAENGGIPYO_PLAIN=1` 이면 터미널이어도 파이프처럼 쓴다 (한 줄 JSON, 평문 도움말·에러). 명령을 터미널 화면(PTY)으로 돌리는 에이전트용이다
- 필드에 값이 없을 때는 의미에 따라 다르게 나타낸다

  | 상태 | 표현 | 예 |
  |---|---|---|
  | 해당 없음 (그 항공권·조회에 원래 없는 항목) | **키를 뺀다** | 코드셰어가 아닌 편의 `operating_airline`, 편도 달력의 `return_date` |
  | 모름 (해당은 되지만 소스가 알려 주지 않음) | **`null`** | 기종을 알려 주지 않은 편의 `aircraft`, 수하물 정보가 없는 운임의 `baggage_included` |
  | 알려 줬는데 비어 있음 | `[]` | 직항의 `stopover_airports` |
- 검색이 끝나기 전에 시간 상한·요청 제한에 닿았거나, 조건에 맞는 항공권이 `--limit` 보다 많으면 맨 위 `notes` 로 안내한다 ([결과 틀](#결과-틀)). 공항이 모호하면 안내가 아니라 `AIRPORT_AMBIGUOUS` 에러다. 안내할 게 없으면 `[]` 이다.
  "가격은 조회 시점 값이고 예약은 원 사이트에서" 같은 늘 같은 안내는 결과마다 붙이지 않는다 (`baenggipyo --help`, [LLM 가이드](llm.md)에 있다)
- 에러는 **항상** stderr 에 `{"error": {"code", "message", "hint", ...}}` JSON 으로 쓴다. 사용법 오류(없는 옵션·잘못된 값·인자 누락)도 마찬가지
- **금액은 소스와 무관하게 전부 원 정수**(`*_krw`)다. 총액(`total_price_krw`)과 성인 1인 요금(`price_per_adult_krw`)은 이름으로 구분한다
- **시각은 각 공항의 현지 시각** `YYYY-MM-DDTHH:MM`, 소요 시간은 분(`duration_minutes`). 날짜 입력은 `YYYY-MM-DD`
- 공항·도시는 IATA 코드(`ICN`, 도시 `TYO`), 항공사는 IATA 2자리 코드(`KE`)와 이름. 대문자 4글자 코드(스카이스캐너 `sky_code` `CJUA`, ICAO `RKSI`)는
  IATA 가 아니라 찾지 않고 `AIRPORT_NOT_FOUND` 다 (비슷해 보이는 다른 곳을 권하지 않는다)
- `--cabin`·`--sort` 값은 한국어(`일반석`·`프리미엄일반석`·`비즈니스석`·`일등석`, `가격`·`출발시각`·`소요시간`)나 영어(`economy`·`premium_economy`·`business`·`first`,
  `price`·`departure`·`duration`)로 준다. 왕복이면 두 소스 모두 `오는편출발시각`(`return_departure`)도 받고(네이버는 국제선만), 그 밖에 스카이스캐너는 `추천`(`best`·`recommended`), 네이버는 `합계`(`total`)·`오는편소요시간`(`return_duration`)을 받는다 ([네이버](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md) · [스카이스캐너](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#2-search-flights--항공권-찾기)). 대소문자·띄어쓰기·끝의 `class` 는 가리지 않는다 (`프리미엄 일반석`, `Business Class`). 결과에는 한국어로 나온다

| exit code | 뜻 | 출력 |
|---|---|---|
| 0 | 성공 (`--help`, 인자 없이 실행 포함) | stdout 에 결과 JSON (도움말·`baenggipyo guide`·`baenggipyo --version` 은 텍스트) |
| 1 | 실행 중 에러 (`AIRPORT_NOT_FOUND`, `AIRPORT_AMBIGUOUS`, `ROUTE_NOT_SUPPORTED`, `FARE_UNAVAILABLE`, `NOT_FOUND`, `RATE_LIMITED`, `UPSTREAM_ERROR`, `NETWORK_ERROR`, `PARSE_ERROR`, `BROWSER_UNAVAILABLE`, `BROWSER_INSTALL_FAILED`, `INTERNAL_ERROR`, `CLI_ERROR`) | stderr 에 에러 JSON |
| 2 | 입력 오류 (`INVALID_ARGUMENT`) | stderr 에 에러 JSON |
| 130 | 인터럽트로 중단 (`INTERRUPTED`, Ctrl+C·SIGINT) | stderr 에 에러 JSON |

## 결과 틀

모든 명령의 stdout 은 JSON 하나 `{"notes": [...], "result": {...}}` 다 (`limits`·`install-browser` 도). 에러(stderr 의 `{"error": ...}`)·도움말·`guide`·`--version` 은 이 틀이 아니다.

- `notes`: 안내 문자열의 목록. 안내가 없어도 `[]` 로 늘 있다. 같은 안내는 한 번만 나오고, 안내마다 맨 앞에 [종류 태그](#안내-태그)가 붙는다.
- `result`: 명령의 결과. 한 건을 돌려주는 `flight` 는 그 항공권의 칸(`offers` 등)이 `result` 안에 그대로 있다. 목록을 돌려주는 명령은 `result` 안에 [페이지 칸](#페이지-칸) 여섯과 목록 `items` 가 있다.

목록을 돌려주는 명령은 `search airports`·`search flights`·`calendar`·`search destinations`·`price-trend`(네이버)·`deals`(스카이스캐너)다. 칸 순서는 페이지 칸 여섯 → 그 명령의 다른 칸(`search`·`origin`·`cheapest_days` 등) → `items`(맨 끝)이고, 목록 이름은 모두 `items` 다. 항공권에 딸린 보조 목록(`offers`·`cheapest_days`·`journeys`·`segments`·`search.legs` 등)은 이름을 그대로 쓴다. 네이버 국내선 왕복은 맨 위가 `search`·`legs[]` 이고 `legs[]` 의 방향마다 페이지 칸과 `items` 가 있다 ([국내선](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#국내선-김포제주-등)).

```json
{"notes": ["[일부] 조건에 맞는 항공권이 더 있을 수 있습니다. 정렬 순서 1~3번째를 보여 줍니다. 다음 묶음은 같은 조건에 --next 로 이 값을 붙여 부르세요: i1-3-0f30f9ad (처음 검색 뒤 약 15분 안, --limit 최대 200)"], "result": {"total": null, "total_approximate": false, "returned": 3, "limit": 3, "has_more": true, "next": "i1-3-0f30f9ad", "search": {…}, "items": [{…}, {…}, {…}]}}
```

### 페이지 칸

| 칸 | 뜻 |
| --- | --- |
| `total` | 같은 조건에 맞는 수. baenggipyo 가 뺀 항목(`[제외]` 안내가 알린 것)은 세지 않고, `--limit` 으로 자르기 전의 수다. 서버가 더 줄 수 있는데 다 받지 않았으면 `null`(모름)이다. 네이버 검색이 요청한 수를 꽉 채워 왔을 때, 검색이 시간 상한 등으로 덜 끝났을 때, 네이버 검색 응답에 끝났는지 알리는 표시가 없을 때, 스카이스캐너 `deals`(늘), 스카이스캐너 `search destinations`(테마·대륙 조건)와 `search flights`(스카이스캐너가 받지 않는 조건)에서 조건을 판정할 정보가 응답에 없어 받은 것을 모두 뺐을 때다. 네이버 `search flights` 를 `--next` 로 이어 받은 묶음도 늘 `null` 이다 (앞 묶음을 다시 세지 않는다). 두 소스 `search airports` 에서 사이트가 후보를 한 번에 주는 최대(10개)만큼 줬을 때, 스카이스캐너 `search destinations` 가 한 번에 받을 수 있는 최대(200개)만큼 받았을 때도 `null` 이다 |
| `total_approximate` | `total` 이 대략의 수인지. 지금 두 소스 모두 늘 `false` 다 |
| `returned` | 이 출력의 `items` 수 |
| `limit` | 그 명령의 `--limit` 값. `--limit` 이 없는 명령(스카이스캐너 `calendar`, 네이버 `price-trend`)과 그 조회에 `--limit` 을 쓰지 않는 경우(네이버 `calendar` 의 달·`--depart` 조회)는 `null` |
| `has_more` | `true`: 같은 조건으로 더 있을 수 있다 (`--limit` 에 잘렸거나 서버에 더 있을 수 있다). 이때 `notes` 에 `[일부]` 안내가 있다. `false`: 다 받았다. `null`: 서버가 더 주는지 모른다 (스카이스캐너 `deals`(늘), 스카이스캐너 `search destinations`(테마·대륙 조건)와 `search flights`(스카이스캐너가 받지 않는 조건)에서 조건을 판정할 정보가 응답에 없어 받은 것을 모두 뺐을 때, 네이버 검색 응답에 끝났는지 알리는 표시가 없을 때) |
| `next` | 이어 받기 값. 지금은 네이버 `search flights` 만 준다 (`--next` 로 다음 묶음을 받는다). 나머지는 늘 `null` 이다 |

- 명령마다 칸이 어떤 값이 되는지는 그 명령 절에 있다: 네이버 [`search airports`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#1-search-airports--공항도시-코드-찾기)·[`search flights`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#2-search-flights--항공권-찾기)·[`calendar`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#4-calendar--날짜별-최저가)·[`search destinations`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#5-search-destinations--어디든지)·[`price-trend`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#6-price-trend--가격-변동), 스카이스캐너 [`search airports`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#1-search-airports--공항도시-코드-찾기)·[`search flights`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#2-search-flights--항공권-찾기)·[`calendar`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#4-calendar--날짜별-최저가-편도)·[`search destinations`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#5-search-destinations--어디든지)·[`deals`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#6-deals--평소보다-싼-도시).

### 안내 태그

`notes` 의 안내는 맨 앞에 종류가 붙는다 (`[일부] 가는 편: …` 처럼 말머리가 있는 안내도 태그가 맨 앞이다). 태그 없이 만든 안내는 `[참고]` 로 나온다.

| 태그 | 뜻 |
| --- | --- |
| `[일부]` | 같은 조건으로 더 있을 수 있다 (`--limit` 에 잘림, 검색이 시간 상한·요청 제한에 닿아 덜 끝남, 판매처 운임이 `--limit` 보다 많음) |
| `[범위]` | 찾은 범위가 요청과 다르다 (주변 공항 포함, 갈 때 내린 공항과 다른 공항으로 돌아옴) |
| `[제외]` | 받은 것 중 뺀 항공권·도시·운임이 있다 (조건으로 거른 것 포함) |
| `[모호]` | 같은 이름이 여러 곳이라 하나를 골랐다 (지금은 나오는 안내가 없다) |
| `[실패]` | 덤으로 하는 조회가 실패했다 (네이버 `flight` 의 운임 조건, 네이버 국내선 같은 날 왕복의 가는 편 확인 조회, 스카이스캐너 `flight` 의 판매처 가격 갱신 요청) |
| `[참고]` | 그 밖에 읽을 때 알 것 (추정가·날짜 없음 같은 안내) |

`[일부]` 안내의 `(--limit 최대 N)` 은 `--limit` 을 더 올릴 수 있을 때만 붙는다. 이미 최대면 빠지고, 괄호에 다른 말이 있으면 그 말만 남는다 (예: `(처음 검색 뒤 약 15분 안)`).

## 반환값을 읽을 때

`id`는 해당 소스의 `flight`에 그대로 넘긴다. 검색 결과 ID 는 시간이 지나면 만료될 수 있다. 금액은 모두 원이고 조회 시점 값이라 예약 단계에서 바뀔 수 있다. 맨 위 `notes`는 조회 범위·제한·조건 해석을 설명하므로 결과와 함께 읽는다. `null`을 0이나 “없음”으로 해석하지 않는다.

목록은 항공권을 고르는 데 필요한 여정(편명·시각·경유)·좌석 등급·대표 가격을, 상세(`flight`)는 판매처별 가격과 예약 링크를 준다. 예약·결제는 `url`의 원 사이트에서 한다. baenggipyo 는 승객 정보를 받지 않는다.

### 공통 항공권 필드

| 필드 | 의미 |
| --- | --- |
| `source`, `id`, `url` | 소스·항공권 ID·원 사이트 링크 |
| `trip_type`, `cabin` | `편도`·`왕복`·`다구간`, 좌석 등급 |
| `journeys[]` | 한 방향 여정마다 출발·도착 공항과 시각, `duration_minutes`, `stops`, `stopover_airports`, `segments[]` |
| `segments[]` | 비행 한 번: `airline_code`, `airline`, `flight_number`, `operating_airline`(코드셰어만), 공항·시각, `duration_minutes`, `aircraft`, `amenities`(스카이스캐너 `flight` 에만 키가 있다. [스카이스캐너 `flight`](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#3-flight--판매처별-가격)) |
| `total_price_krw`, `price_per_adult_krw` | 대표 가격: 모든 승객 합계, 성인 1인 (소스가 주지 않으면 null) |
| `seller_count`, `cheapest_seller`, `baggage_included` | 판매처 수(판매처 여러 곳에서 따로 예약하는 조합은 하나), 대표 가격의 판매처, 위탁 수하물 포함 여부 |
| 상세 `offers[]` | 판매처마다 `seller`, `seller_type`, `total_price_krw`, `price_per_adult_krw`, `fare_name`, `baggage_included`, 예약 `url` |
| 공항 후보 (`search airports` 의 `items[]`) | `code`, `type`(`공항`·`도시`), `name`, `city`, `country`, `airports`(도시만), `domestic`, `near`·`distance_km`(스카이스캐너가 보여 주는 근처 공항만. 근처 공항이 아닌 후보는 키 없음, 근처 공항인데 기준 장소 이름·거리를 모르면 `null`) |
| 달력 (`calendar` 의 `items[]`, 날짜 순. 네이버 `--depart` 는 오는 날 순, `--anytime` 은 싼 순) | `date`, `return_date`(왕복만), `min_price_per_adult_krw`(성인 1명 추정가, 왕복이면 왕복 합계), `airline_codes`·`stops`(그날 최저가 항공편의 항공사 코드·경유 횟수. 네이버만, 스카이스캐너는 키 없음), `price_level`(스카이스캐너가 매긴 가격 등급 `낮음`·`보통`·`높음`. 스카이스캐너만, 네이버는 키 없음). 결과의 `cheapest_days` 에 같은 모양으로 싼 순 3일 (같은 값이면 이른 날 먼저) |
| 어디든지 (`search destinations` 의 `items[]`) | `code`(IATA, 스카이스캐너는 주지 않아 null), `city`, `country`, `country_code`, `min_price_per_adult_krw`(성인 1명 추정가, 왕복이면 왕복 합계. 가격을 모르면 `null`), `direct`, `departure_date`, `return_date`(왕복만), `stops`·`origin_airport`·`airline_codes`·`duration_minutes`(그 최저가 항공편의 경유 횟수·출발 공항·항공사 코드·소요 시간. 네이버만, 스카이스캐너는 키 없음) |

소스에만 있는 필드(네이버 `card_discount_*`·`regular_*` 등)는 소스 문서에 있다. `regular_*` 는 할인이 없으면 키가 없고, 할인가를 썼는데 정가를 모르면 `null` 이다.

필드 정의와 확정 상태는 개발 문서의 [출력 계약](development/output-contract.md#항공권-출력)을 따른다.

### 응답 줄이기

두 소스 모두 같은 옵션으로 응답을 줄인다. LLM 에이전트는 줄인 만큼 토큰을 덜 쓴다.

| 옵션 | 명령 | 하는 일 |
| --- | --- | --- |
| `--brief`(기본) / `--full` | `search flights` | 기본은 결과 모양을 그대로 두고 고르는 데 필요 없는 키를 뺀 요약이다 (아래). `--full` 이면 모두 낸다 |
| `--offer-urls N` | `flight` | 판매처 예약 링크를 앞의 운임 N개에만 붙인다 (기본 1). 뒤 운임은 `url` 키가 없고 `notes` 로 알린다. `0` 이면 링크 없이 가격만 |

요약(`--brief`, 기본)이 빼는 키:

- 항공권의 `source`·`trip_type`·`cabin`(결과의 `search` 에 있다)과 `url`(`search.url` 이나 `flight <id>` 로 연다)
- 비행 구간(`segments[]`)의 공항·시각·소요 시간·기종·기내 정보(`amenities`)·항공사 코드. `airline`·`flight_number`, 코드셰어면 `operating_airline` 만 남는다
  (직항이면 공항·시각이 여정과 똑같고, 경유편은 `stopover_airports` 로 경유지를 본다). 편명이 `null` 이면 `airline_code` 를, 운항 항공사 이름이
  `null` 이면 `operating_airline_code` 를 남긴다. 공항을 옮겨 갈아타면(베이징 다싱에 내려 수도공항에서 탑승) `stopover_airports` 에는 내리는
  공항만 있으므로, 그 앞 구간의 `arrival_airport` 와 뒤 구간의 `departure_airport` 를 남긴다. 네이버는 한 구간 안에서 갈아타지 않고 내렸다 뜨는 공항도
  `stops`·`stopover_airports` 에 넣고 그 구간의 `technical_stops` 로 알린다 (요약에서도 남는다. 스카이스캐너는 채우지 않아 키가 없다)
- 네이버 국내선 편의 `direction` (왕복은 `legs[].direction` 에 있고, 편도는 늘 가는 편이다)

뺀 값(구간별 시각으로 보는 경유 대기 시간, 기종·기내 정보 등)이 필요하면 `--full` 로 다시 찾는다. 2026-10-20 인천→간사이 편도 10건이 `--full` 9,676자, 기본
5,907자였다.

`--offer-urls` 는 `--limit` 처럼 운임으로 센다. 판매처 여러 곳에서 따로 예약하는 조합은 줄이 여럿이어도 운임 하나라 줄마다 링크가 갈리지 않는다.
뺀 링크는 모름(`null`)이 아니라 키가 없고, 그 판매처는 상세 맨 위 `url`(원 사이트의 그 항공권이나 검색 결과)에서 고르게 안내한다. 링크 하나가
수백~천 자라, 2026-10-20 네이버 상세(판매처 운임 10개)가 링크를 모두 붙이면 12,145자, 기본(링크 1개)은 3,813자였다.

## 브라우저 (첫 실행과 속도)

baenggipyo 는 모든 요청을 사이트 첫 화면을 연 Chromium 브라우저 안에서 보낸다. Chromium 은 설치할 때 함께 오지 않으니 `baenggipyo install-browser` 를 **처음 한 번, 업데이트한 뒤에도 한 번** 실행한다 ([설치 문서](install.md#3-브라우저chromium-설치)). 안 하면 조회 명령이 `BROWSER_UNAVAILABLE` 로 멈춘다. `install-browser` 는 Chromium 이 이미 있으면 받지 않고, [결과 틀](#결과-틀)의 `result` 에 `browser`·`version`·`executable` 을 담아 stdout 에 낸다.

브라우저를 띄우느라 조회 명령은 몇 초 더 걸린다. 스카이스캐너는 첫 화면의 봇 검사 쿠키를 기다리느라 첫 화면 준비에 명령마다 몇 초가 든다 (기록 폴더를 이어 쓸 때 실측 6~7초). 사이트가 느리면 문서 기다림 최대 40초(넘으면 `NETWORK_ERROR`), load 최대 10초, 쿠키 최대 15초, 마무리 3초가 더해져 1분 남짓 걸릴 수 있다. `limits`·`guide`·`--help` 는 브라우저를 쓰지 않는다.

### 프록시와 인증서

- 프록시 주소는 환경 변수 `HTTPS_PROXY`, 없으면 `ALL_PROXY` 에서 읽는다 (소문자도 된다). 사이트가 모두 https 라 `HTTP_PROXY` 는 쓰지 않는다.
- 받는 스킴은 http·https·socks4·socks5 다. `socks5h`·`socks4a` 는 socks5·socks4 로 바꿔 쓴다. SOCKS 프록시에 아이디·비밀번호를 넣으면 `NETWORK_ERROR` 다 (Chromium 이 지원하지 않는다).
- 프록시 환경 변수가 없으면 Chromium 이 OS 프록시 설정(VPN·회사 PAC 포함)을 쓴다.
- `NO_PROXY` 의 호스트 목록(쉼표, `example.com` 은 하위 도메인까지 덮는다)은 `HTTPS_PROXY`·`ALL_PROXY` 가 있을 때만 프록시를 건너뛸 호스트로 쓴다. 둘 다 없으면 호스트 목록은 무시되고 Chromium 이 OS 프록시 설정을 쓴다. 이때도 `NO_PROXY=*` 면 OS 프록시까지 건너뛰고 바로 연결한다.
- `SSL_CERT_FILE`·`SSL_CERT_DIR` 은 쓰지 않는다. 회사망·보안 프로그램이 HTTPS 를 검사하면 그 인증서를 OS 저장소에 설치해야 한다 (Windows 인증서 저장소, macOS 키체인, Linux 는 `~/.pki/nssdb`). 안 하면 `NETWORK_ERROR` 다.

## 에러 대응

에러의 `code`와 `source`, `hint`를 읽는다. 첫 화면 오류에는 `status` 와 `entry_page: true`(첫 화면 문서의 상태 코드로 낸 에러라는 표시, API 응답의 HTTP 에러와 구별), 사이트가 막았다고 본 경우(첫 화면이 401·403·451)에는 `blocked: true` 도 붙는다 (스카이스캐너는 `blocked: true` 대신 차단 쿨다운을 걸고 `RATE_LIMITED`·`reason: blocked` 로 낸다). 코드별 정의는 개발 문서의 [출력 계약](development/output-contract.md)에 있다.

| 코드 | 발생 조건 | 대응 |
| --- | --- | --- |
| `INVALID_ARGUMENT` | 필수 인자 누락, 범위·허용값 위반, 지원하지 않는 옵션 조합, 지난 날짜. 네이버 `search flights --next` 는 처음 검색 뒤 약 15분이 지나면 `reason: NEXT_EXPIRED`, 다른 조건의 값이면 `reason: NEXT_MISMATCH` | 해당 명령의 `--help`와 옵션 표 확인. `NEXT_EXPIRED` 는 `--next` 를 빼고 처음부터, `NEXT_MISMATCH` 는 처음과 같은 조건으로 ([이어 받기](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#이어-받기---next)) |
| `AIRPORT_NOT_FOUND` | 이름이나 코드에 해당하는 공항·도시를 찾지 못함, IATA 가 아닌 대문자 4글자 코드(대문자로만 쓴 이름 `JEJU` 포함) | `search airports` 로 IATA 코드 확인. 4글자 코드면 한글 도시 이름으로 |
| `AIRPORT_AMBIGUOUS` | 같은 이름의 공항·도시 후보가 여러 곳 | `candidates`에서 코드를 골라 다시 검색 |
| `ROUTE_NOT_SUPPORTED` | 소스가 그 노선을 다루지 않음 (네이버의 국내선 다구간, 국내·국제가 섞인 노선) | `hint`의 다른 소스 사용 |
| `NOT_FOUND` | 조회 대상 없음 | 이전 검색 결과의 ID와 코드 확인 |
| `FARE_UNAVAILABLE` | 매진·판매 중지, 검색 결과 만료 | 해당 항공권 제외 후 다시 검색 |
| `RATE_LIMITED` | 로컬 요청 예산 초과 또는 429 이후 쿨다운 | `retry_after_seconds`가 있으면 해당 시간만큼 대기. 없으면 `hint`와 `baenggipyo limits` 확인 |
| `NETWORK_ERROR` | 연결·타임아웃 등 전송 실패, 브라우저가 첫 화면을 시간 안에 열지 못함, 프록시·인증서 오류 | 네트워크 상태 확인 후 재시도. 프록시·인증서 오류는 다시 불러도 같으니 `hint` 의 프록시 설정·OS 인증서 안내를 따른다 |
| `UPSTREAM_ERROR`, `PARSE_ERROR` | API 거절·응답 구조 변경·봇 차단 페이지·파싱 실패, 사이트가 CORS 로 응답을 막음, 사이트 첫 화면이 막히거나(`blocked: true`) 5xx 를 줌 | 힌트 확인, 다른 소스 사용 또는 버전 갱신. 단 `blocked: true` 는 업데이트로 풀리지 않으니 다른 소스를 쓴다. 첫 화면 5xx 는 사이트 장애라 잠시 뒤 한 번만 다시 부르고 같으면 다른 소스를 쓴다 |
| `BROWSER_UNAVAILABLE` | Chromium 이 없거나 띄우지 못함 (시스템 라이브러리 부족·드라이버 실행 실패·제시간에 안 뜸·그 밖의 실행 실패). 모든 소스가 같이 실패한다 | `hint` 를 따른다. 보통 `baenggipyo install-browser` 를 실행하면 된다 (업데이트한 뒤에도 한 번). Linux 는 `hint` 의 `install-deps` 명령을 먼저 실행한다. 드라이버 오류면 baenggipyo 를 다시 설치하고, 제시간에 안 뜨면 잠시 뒤 한 번 다시 실행한다 |
| `BROWSER_INSTALL_FAILED` | `install-browser` 가 Chromium 을 내려받지 못함 | 에러의 `output`·`hint` 의 원인을 확인한다. 네트워크·프록시면 고치고 다시 실행하고, 권한 오류면 baenggipyo 를 다시 설치한다 |
| `INTERNAL_ERROR` | 처리하지 못한 실행 오류. 출력 인코딩이 UTF-8 이 아니라 결과를 쓰지 못한 경우(Windows), 요청 제한 상태 디렉터리에 쓰지 못한 경우도 | 에러 내용을 보존해 원인 확인. 출력 인코딩 오류면 hint 대로 `PYTHONUTF8=1` 을, 상태 디렉터리 오류면 쓸 수 있는 절대 경로를 `BAENGGIPYO_STATE_DIR` 로 설정하고 다시 실행 (상태 디렉터리 오류는 다른 소스도 같이 실패한다) |
| `CLI_ERROR` | 사용법 오류가 아닌 CLI 처리 오류 (지금 명령에서는 나오지 않음) | 에러 내용을 보존해 원인 확인 |
| `INTERRUPTED` | Ctrl+C 등 호출 중단 | 필요하면 같은 명령을 다시 실행 |

## 요청 제한과 `limits`

모든 baenggipyo 프로세스가 소스별 상태 파일(`~/.cache/baenggipyo/ratelimit/<source>.json`, `BAENGGIPYO_STATE_DIR` 로 변경. 절대 경로가 아니면 무시한다)을 공유한다. 그래서 LLM 이 명령을 연달아 실행해도 간격이 지켜진다.

| 소스 | 요청 간격 | 분당 상한 | 시간당 상한 | 429·봇 차단 후 쿨다운 |
|---|---|---|---|---|
| 네이버 | 1초 | 30 | 없음 | 15분 |
| 스카이스캐너 | 1초 | 30 | 없음 | 15분 |

두 소스 모두 한계를 재서 정한 값이 아니라 **막히지 않는다는 보장은 아니다.** 스카이스캐너가 막히면 같은 조회를 네이버로 한다.
`search flights` 한 번이 자동완성·검색·폴링으로 보통 4~7회(큰 검색은 10회까지), `flight` 는 다시 검색과 판매처 가격 조회로 보통 3~11회 든다.
네이버는 브라우저가 보내는 CORS 사전 요청(`OPTIONS`)과 첫 화면이 스스로 보내는 API 요청도 센다. 그래서 명령을 몰아 부르면 분당 상한에 더 빨리 닿는다. 스카이스캐너 첫 화면이 스스로 보내는 요청은 세지 않는다.

- 슬롯이 날 때까지 기다리되, 60초 넘게 기다려야 하면 기다리지 않고 `RATE_LIMITED` (`reason: budget`) 를 낸다.
  스카이스캐너 검색이 결과를 다시 묻는 도중에 걸리면 에러 대신 받은 데까지 돌려주고 `notes` 로 알린다 (`flight` 는 그 항공권이나 판매처 운임을 아직 못 받았을 때만 `RATE_LIMITED`)
- 429 를 받으면 쿨다운 동안 그 소스로 요청을 아예 보내지 않고 `RATE_LIMITED` (`reason: cooldown`, `retry_after_seconds`) 를 낸다. `Retry-After` 가 더 길면 그 값을 따른다 (4시간까지)
- 스카이스캐너의 봇 차단(403 캡차, 첫 화면 자체가 401·403·451 로 막힌 것 포함)도 같은 쿨다운을 걸고 `RATE_LIMITED` (`reason: blocked`) 를 낸다. 첫 화면이 막힌 쪽은 message 가 "첫 화면 응답(HTTP <상태>)이 접속을 막았습니다" 이고 `status`·`entry_page: true` 가 붙는다.
- `baenggipyo limits` 로 상태를 보고, `baenggipyo limits --reset naver` 로 초기화한다

```bash
baenggipyo limits
baenggipyo limits --compact
baenggipyo limits --reset skyscanner
```

`limits`는 네트워크 호출 없이 상태를 확인한다. 아래 반환 필드는 [결과 틀](#결과-틀)의 `result` 안에 있다. `--reset`은 `naver`, `skyscanner`를 반복 또는 쉼표로 받으며 선택한 소스의 로컬 상태를 초기화한다. 서버 차단을 해제하는 명령은 아니다.

| 반환 필드 | 의미 |
| --- | --- |
| `state_dir` | 상태 파일 디렉터리 |
| `sources[].source` | 소스 이름 |
| `sources[].requests_last_minute` | 최근 60초 요청 슬롯 수 |
| `sources[].cooldown_remaining_seconds` | 남은 쿨다운 시간 |
| `sources[].policy` | 간격·분당 상한·시간당 상한(`max_per_hour`)·쿨다운·쿨다운 상한(`max_cooldown`)·최대 대기·활성화 정책 |

상태 파일 권한·디스크 오류도 stderr 에러 JSON으로 반환한다. `--pretty` / `--compact`는 소스별 명령과 `limits`에서 동일하게 사용할 수 있다. 전역 `--verbose`는 진행 로그를 stderr에 추가하므로 에러 JSON만 파싱하는 호출에서는 사용하지 않는다.
