# 스카이스캐너 개발 가이드

[CLI 사용법](../../skyscanner.md) · [개발 환경·검증](../README.md) · [공통 아키텍처](../architecture.md) · [provider 작성 규약](../provider-conventions.md) · [출력 계약](../output-contract.md) · [코드 형식](../code-style.md)

공통 규약에 없는, 스카이스캐너(skyscanner.co.kr)에만 있는 구현과 예외를 적는다.

> **상태: 구현 완료 (2026-10-11).** 홈 화면(`banana` 마이크로사이트) JS 번들을 읽고 실제로 호출해 확인했다. 모두 로그인·API 키 없이
> 된다. 결과 페이지 URL 은 번들의 생성 규칙과 한국어 번역(`ktxtURLTransport` = transport)으로 만들었고, 다구간·왕복 URL 모두 브라우저에서
> 검색 결과가 열리는 것을 확인했다. 사이트 HTML 을 직접 받으면 봇 차단 위험이 커서 URL 확인은 브라우저로 한다.

## 명령과 요청 흐름

| CLI 명령 | 주요 경로 | service 파일 (`service/` 아래) |
| --- | --- | --- |
| `search airports` | `GET /g/autosuggest-search/api/v1/search-flight/KR/ko-KR/{검색어}` 1회 | `airport.py` |
| `search flights` (편도·왕복·다구간) | 공항 해석(입력마다 자동완성 1회) → `POST /g/radar/api/v2/web-unified-search/` → 완료까지 `GET …/{sessionId}` 폴링 | `airport.py` → `flight/search.py` |
| `flight` | 같은 조건으로 다시 검색(POST + 폴링)해 항공권·여정·셀프 환승을 정한 뒤, 그 검색 세션으로 `POST /g/sonar/v3/itinerary/details` 1회 → 완료까지 `POST …/details/poll` 폴링으로 판매처 운임과 대표 가격을 받는다 ([판매처 가격](#판매처-가격-sonar-상세)). 한 번에 radar 2~5 + sonar 1~6회 | `flight/detail.py` → `flight/sonar.py` |
| `calendar` | 공항 해석 2회 → `POST /g/search-intent/v1/pricecalendar` 1회 (편도 날짜별) | `airport.py` → `calendar/calendar.py` |
| `search destinations` | 공항 해석 1회 → 검색 API 에 목적지 `everywhere`, `targetGeoLevel: city` 로 1회 (결과가 바로 완료) | `airport.py` → `explore/explore.py` |
| `deals` | 공항 해석 1회 → `POST /g/explore-pricing-service/v1alpha/suggested-destinations` 1회 ([평소보다 싼 도시](#평소보다-싼-도시-suggested-destinations)) | `airport.py` → `deals/deals.py` |

## 소스 고유 구현

### 공식 API 를 쓰지 않는 이유

스카이스캐너는 파트너용 공식 API 를 제공하지만 API 키가 필요하다. baenggipyo 는 계정·API 키를 받지 않으므로
([README 원칙](../../../README.md#원칙-로그인-없는-기능만)) 웹 페이지가 로그인 없이 부르는 엔드포인트를 쓴다.

### 봇 차단

- 홈 페이지가 PerimeterX 스크립트(`/rf8vapwA/init.js`)와 `_pxhd` 쿠키를 주고, 그 스크립트가 도는 동안 봇 검사 쿠키 `_px3` 를 심는다. 검색 응답(`radar`)은 세션 쿠키
  `__Secure-session_id` 를 준다 (ICN→BKK 12/4 검색, 2026-11-01. 자동완성 응답에는 쿠키가 없었다). 요청은 이 쿠키를 가진 브라우저가 보낸다.
- 차단 응답은 `403 {"reason": "blocked", "redirect_to": "/sttc/px/captcha-v2/index.html?url=…&uuid=…"}` 다. 몇 시간씩 이어지기도 하고, 거듭 막힐수록
  길어지는 것으로 보인다.
- `SkyscannerClient` 의 응답 훅(`_check_blocked`)이 403 본문의 `"blocked"`·`captcha` 로 알아보고 요청 제한 쿨다운(15분, 거듭 막혀도 늘지 않는다)을
  건 뒤 `RateLimitedError(reason='blocked')` 를 낸다. 쿨다운 동안은 다른 프로세스도 요청을 보내지 않는다. 에러 코드는 `RATE_LIMITED` 다
  ([에러 코드](../output-contract.md#에러)). hint 는 `그동안 다른 소스를 쓰세요` 다. 차단 중에 확인할 때는 쿨다운이 끝난 뒤 가벼운 요청 1회만 보낸다.
- IP 만이 아니라 클라이언트(검사 스크립트 실행·`_px*` 쿠키·TLS 지문)를 보고 막는다 (같은 컴퓨터의 브라우저로는 열리는데 요청 프로그램만 막히기도 한다). 그래서
  모든 요청을 일반 Chrome 과 같은 지문의 브라우저가 홈을 연 채 보낸다 ([브라우저 요청](../architecture.md#브라우저-요청)). 그래도 막히면 쿨다운이 끝날 때까지 기다린다.
- **홈을 띄워 둔 채 그 페이지에서 요청한다** (`browser_stay_on_entry_page`). 빈 페이지로 바꾸지 않는다. 홈의 `_px3` 가 새로 심길 때까지 최대 15초 기다리고
  (`browser_ready_timeout`, 로컬 실측 2026-11-24: 홈 문서를 연 뒤 약 2초 안에 생긴다), 기록 폴더를 이어 쓸 때는 폴더에 이미 쿠키가 있어도 사이트가 쿠키를 새로 심을 때까지
  (0.5초 바뀌지 않을 때까지) 기다린 뒤 3초 더 기다린다 (`browser_entry_settle_seconds`). 첫 화면 준비의 단계별 상한은 문서 40초(넘으면 `NETWORK_ERROR`), load 10초(`browser_block_entry_resources = False` 라 길어질 수 있고 넘어도 계속한다), `_px3` 15초, settle 3초다. 이어 쓸 때 실측은 6~7초다 (2026-11-24).
- **쿠키 파일 대신 브라우저 기록 폴더를 이어 쓴다** (`browser_keep_cookies = False`, `browser_persistent_profile`). `<state_dir>/browser/skyscanner-profile` 을 명령 사이에
  통째로 이어 쓴다. 쿠키만 떼어 옮기면 막히고 같은 기록 폴더를 이어 쓰면 통과한다는 것은 로컬 실측이다 (2026-11-11·24). 잠금 파일 `skyscanner-profile.lock` 으로,
  다른 명령이 그 폴더를 쓰는 중이면 이번 명령은 임시 폴더로 띄우고 닫을 때 지운다. 우리 요청이 403 을 받았거나 첫 화면이 4xx(429 제외)이거나 다른 출처로 넘어갔으면 닫은 뒤 기록 폴더를
  지워 다음 명령이 새로 시작한다. 5xx·429 로는 지우지 않는다.
- **홈 문서 자체가 401·403·451 로 막혀도 차단 쿨다운을 건다** (`browser_entry_block_cooldown`). 우리 요청의 403 차단과 같은 `RateLimiter.block()` 쿨다운·`RATE_LIMITED`(`reason: blocked`)라,
  막힌 동안 명령마다 홈을 다시 열지 않는다 (2026-11-24 사용자 결정).
- **홈이 스스로 보내는 요청은 요청 제한에 세지 않는다** (`browser_count_entry_requests = False`). 홈이 `/g/...` 로 보내는 요청과 봇 검사 요청이다. 첫 화면 문서의 상태만 첫 화면
  실패·429 판정에 쓴다. 첫 화면의 정적 파일(이미지·글꼴·스타일시트)도 막지 않는다 (`browser_block_entry_resources = False`).
- 매일 API 감시도 CLI 와 같은 브라우저 길로 부른다. ubuntu·windows 러너에서는 검색·달력이 봇 차단(캡차)에 자주 막혀 macOS 러너에서 돌린다. GitHub 러너(데이터센터 IP)에서 막히면 확인 못 함으로 센다 ([매일 API 감시](../README.md#매일-api-감시)).

### 헤더와 시장·통화

- `User-Agent`·`Accept-Language`·`Origin`·`Referer`·쿠키는 브라우저가 붙이고 `base_header` 에는 `Accept` 만 둔다. 검색 API 는 `X-Skyscanner-ChannelId: website`, `X-Skyscanner-Market: KR`,
  `X-Skyscanner-Locale: ko-KR`, `X-Skyscanner-Currency: KRW`, `X-Skyscanner-ViewId: <uuid>` 로 불렀다. 이 값으로 금액이 KRW 로 온다.
- **웹 헤더 (2026-11-24 웹 실측).** 자동완성은 `PageType: HOME_PAGE`·`Platform: Desktop`·`Skyscanner-Client-Name: banana`·`Skyscanner-UTID:`(빈 값)를 붙이고 쿼리에 빈
  `autosuggestExp=` 가 붙는다. 항공권 검색 POST 와 폴링 GET 은 위 다섯에 웹 결과 화면이 더 붙이는 다섯(`X-Skyscanner-TrustedFunnelId`(=ViewId 와 같은 값),
  `X-Skyscanner-Ads-Sponsored-View-Type: ADS_SPONSORED_VIEW_DAY_VIEW`, `X-Skyscanner-Combined-Results-Rail: true`, `X-Skyscanner-Consent-Adverts: false`,
  `X-Skyscanner-Skip-Accommodation-Carhire: true`)을 더한다 (`flight_search_header`). 어디든지 검색은 웹 화면의 헤더를 확인하지 못해 위 다섯만 보낸다 (어디든지는 첫
  응답이 `complete` 라 폴링하지 않는다). 폴링도 첫 POST 와 같은 갈래를 쓴다 (`_search_headers`: 어디든지는 위 다섯, 항공권 검색은 열. 서버가 `incomplete` 를 주면 어디든지도 다섯으로 폴링한다). 가격 달력은 위 다섯 그대로다.
- 달력 API 는 같은 값을 본문의 `headers` 객체(`xSkyscannerClient`, `xSkyscannerCurrency`, `xSkyscannerLocale`, `xSkyscannerMarket`)로 받는다.

### 장소 ID

ID 가 세 종류다. 명령 사이에서 섞이지 않게 한다.

| 이름 | 예 | 쓰는 곳 |
| --- | --- | --- |
| IATA 코드 | `ICN`, `NRT` | 사람이 보는 코드, 날짜별 달력(`…RelevantFlightSkyId`) |
| 스카이 ID (`PlaceId`·`flightPlaceId`) | 공항 `ICN`, 도시 `SELA`·`TYOA` (도시 IATA 뒤에 `A`) | 어디든지 결과(`skyCode`) |
| 엔티티 ID (`GeoId`·`entityId`) | 인천 `95673659`, 나리타 `128668889`, 서울 `27538638`, 도쿄 `27542089` | 검색·월별 달력 |

자동완성 결과 하나에 세 가지가 다 있으므로, `search airports` 결과의 IATA 코드를 받아 검색할 때 자동완성으로 엔티티 ID 를 다시 찾는다.

### 공항 검색 (자동완성)

`GET /g/autosuggest-search/api/v1/search-flight/KR/ko-KR/{검색어}?isDestination=…&enable_general_search_v2=true&autosuggestExp=`(빈 값), `Accept: application/json`,
웹 자동완성 헤더 넷(`PageType`·`Platform`·`Skyscanner-Client-Name`·`Skyscanner-UTID`, [헤더와 시장·통화](#헤더와-시장통화)). 결과 배열의 항목마다 `PlaceId`, `PlaceName`, `IataCode`(도시만), `CityId`, `CityName`, `CountryId`·`CountryName`, `GeoId`,
`Tags`(`NEARBY_CITY` 등). '도쿄' → `TYOA`(도쿄), `NRT`, `HND` …
요청에 개수 칸이 없고 서버가 한 번에 10개까지만 준다 (나라 후보 포함). 맞는 곳이 적어도 비슷한 이름으로 10개를 채우는 일이 많다 (2026-12-19 실측: '울란바토르' → 칭기스칸·울산·우루과이 등 10개,
'제주' 10개, 'ICN' 5개, 'xqz' 0개). `search airports` 는 받은 수가 10개(`AUTOSUGGEST_MAX_RESULTS`)면 `total` 을 `null`·`has_more` 를 `true` 로 낸다.

### 항공권 검색 (`web-unified-search`)

- `POST /g/radar/api/v2/web-unified-search/` 본문:
  `{"cabinClass": "ECONOMY", "childAges": [], "adults": 1, "legs": [{"legOrigin": {"@type": "entity", "entityId": "…"}, "legDestination": {…},
  "dates": {"@type": "date", "year": "2026", "month": "11", "day": "15"}}]}`. 왕복·다구간은 `legs` 를 늘린다.
- **주변 공항 포함** (`--nearby-origin`·`--nearby-destination`)은 웹 검색 폼의 "주변 공항 추가" 체크박스(출발·도착 따로)다. 본문 `options.includeOriginNearbyAirports`·`includeDestinationNearbyAirports` 로 보내고, 웹처럼 켠 쪽만 `true` 로 보내고 끈 쪽은 키를 뺀다 (5512 조각의 검색 요청 만들기, 2026-12-12). 둘 다 끄면 `options` 를 보내지 않는다.
  결과 화면 주소의 `outboundaltsenabled`(출발)·`inboundaltsenabled`(도착)도 같이 붙인다 (FlightsSearchControls·FlightsDayView 조각). 다구간 주소에는 이 매개변수가 없어 다구간은 받지 않는다 (구간 셋 이상은 CLI 사용법 오류, 둘인 다구간은 `INVALID_ARGUMENT`).
  실측 (인천→나리타 2027-01-12 편도): 켜지 않으면 172~187건, 둘 다 켜면 482~487건, 출발 쪽만 켜면 281건. 가격순 앞 50건은 ICN→NRT 36, GMP→HND 7, ICN→HND 4, GMP→NRT 2, ICN→IBR 1건이었다.
  직항·경유 횟수·소요시간·항공사·동맹·경유 공항 제외·출발 시각대 조건과 정렬은 주변 공항 항공권에도 똑같이 건다. 도시로 검색해도 된다 (`서울 도쿄` + 둘 다 켬 357건). 검색한 공항과 공항이 다른 항공권이 보여 주는 결과에 있으면 `notes` 로 그 수를 알린다 (`_differs_from_search`. 검색한 쪽이 공항일 때만 견준다).
  도시로 검색한 쪽은 그 도시의 공항 목록을 몰라 견줄 기준이 없어, 주변 공항을 켠 쪽을 도시로 검색했으면 "그 도시 밖의 공항이 올 수 있다" 는 안내를 따로 붙인다 (2026-12-12 리뷰: 서울→도쿄 + 주변 공항에 인천→이바라키가 왔고, 주변 공항을 끈 같은 검색 앞 50건에는 IBR 이 없었다). 검색한 공항과 다른 항공권 수를 알리는 안내가 이미 붙었으면 도시 쪽 안내 끝에 "journeys 의 공항 코드를 확인하세요" 가 다시 붙지 않는다.
  다구간 + 주변 공항은 검색과 상세가 같은 검사(`reject_nearby_multi_city`)로 막는다 (손으로 고친 ID 의 `n` 칸도 `INVALID_ARGUMENT`). `--child-age` 로 준 검색의 승객 수 오류는 `--child-age` 를 가리킨다 (2세 미만은 유아로 센다고 알린다).
- 응답 `context.status` 가 `incomplete` 면 `context.sessionId` 로 `GET /g/radar/api/v2/web-unified-search/{sessionId}` 를 다시 부른다.
  사이트의 간격: 처음 4번 1초, 8번까지 2초, 12번까지 3초, 그 뒤 4초. 첫 요청 60초가 지나면 멈춘다. 실측: 성인 1명 편도는 첫 폴링(약 1초)에,
  성인 2명은 4번째(약 4초)에 `complete` (결과 184개, 마지막 응답 2.1MB).
  폴링 응답마다 `context` 에 `status`·`sessionId` 가 다시 온다 (김포↔광주 왕복 POST 1 + 폴링 3, 2026-10-11). 그래도 `sessionId` 가 빠지면 처음 받은 값으로
  계속 묻고, 완료는 `status: complete` 로만 판정한다 (`service/common/polling.py` `run_search`).
  세션 ID 를 한 번도 받지 못했거나(빈 문자열 포함), 진행 중(`incomplete`)도 완료도 아닌 응답(`context`·`status` 가 빠졌거나 모르는 값)이 오면 더 묻지 못해
  미완료로 끝낸다. 시간 상한에 멈춘 것과 달리 다시 불러도 같으므로 `notes` 에 그 까닭을 적고, `flight` 는 `SEARCH_INCOMPLETE`(잠시 뒤 다시) 대신
  `PARSE_ERROR`(`reason`: `SESSION_ID_MISSING`·`SEARCH_STATUS_UNKNOWN`)로 낸다. 시간 상한으로 알리면 매일 API 감시도 고장이 아닌 확인 못 함으로 보아
  응답 형식이 바뀐 것을 놓친다. 폴링 요청 모델은 응답 값으로 만드는 것이라 `built_from_response` 안에서
  만들어, 값이 어긋나도 입력 오류(`INVALID_ARGUMENT`)가 아닌 `PARSE_ERROR` 로 낸다 (ICN→BCN POST 1 + 폴링 3 모두 세션 ID 가 있었다, 2026-10-11).
- 결과 `itineraries.results[]`:
  - `id`(예 `12409-2611150810--31158-0-14788-2611151025`), `price.raw`(KRW), `tags`(`cheapest`·`shortest` …), `isSelfTransfer`,
    `farePolicy`(변경·환불 가능 여부).
  - `legs[]`: `origin`·`destination`(IATA·엔티티 ID·이름·도시), `departure`·`arrival`(현지 시각 `YYYY-MM-DDTHH:MM:SS`), `durationInMinutes`,
    `stopCount`, `timeDeltaInDays`, `carriers.marketing[]`, `segments[]` — `flightNumber`, `marketingCarrier`·`operatingCarrier`(`displayCode`
    가 IATA 항공사 코드, 예 에어서울 `RS`; `alternateId` 는 스카이스캐너 내부 코드). 운항 항공사 코드가 둘 다 비면 판매·운항 항공사 이름이 둘 다 있고
    다를 때만 공동운항으로 보고 `operating_airline_code` 를 `null` 로 낸다 (`core.flight.Segment`). ICN→FUK 편도 96건의 구간 175개는 모두 운항 항공사
    코드가 있었다 (2026-10-19). ICN→BKK 12/4 편도 253건의 구간 510개도 판매·운항 항공사 `displayCode` 가 모두 있었다 (2026-11-01). 그래서
    `displayCode` 가 빌 때 `alternateId` 로 채우는 경로(`_segment`)는 실측에서 쓰인 적이 없다.
  - `pricingOptions[]`: 판매처마다 `agentIds`, `price.amount`, `price.updateStatus`(`current`), `items[].url`(예약 딥링크,
    `/transport_deeplink/4.0/KR/ko-KR/KRW/…`), `items[].bookingProposition`(`PBOOK`). 실측 항공권 184개 중 89개가 판매처 5곳 이상.
    `updateStatus` 는 판매 가능 판정에 쓰지 않는다. ICN→BKK 12/4 편도 운임 1,728개가 모두 `current` 였다 (2026-11-01).
  - 정렬·필터용으로 읽는 값 (2026-12-12): 항목의 `score`(스카이스캐너가 매긴 점수, 출력하지 않고 추천순에만 쓴다. 없으면 맨 뒤), 구간 `marketingCarrier.allianceId`(0 이 동맹 없음, 없으면 판정 못 함), 구간 공항 `entityId`·`parent.entityId`(경유 공항과 같은 도시 판정), 응답 `itineraries.alliances[]`(`OneWorld`·`Star Alliance`·`SkyTeam` 이름과 ID, 이름으로 ID 를 찾아 `allianceId` 와 맞춘다),
    `itineraries.filterStats.stopPrices.{direct,one,twoOrMore}.rawPrice`(경유 횟수별 최저가. 실측 응답 5개에서 그 칸 항공권의 대표 가격 최솟값과 같았고(성인 2명·아이 동반 검색에서도 같아 모든 승객 합계), 서버 표시 문자열이 올림이라(`753710.25` → `₩753,711`) 올림한다. 줄은 `isPresent` 가 참인 칸만 둔다. 웹이 `disabled: !stopPrices.direct.isPresent` 라 `isPresent` 가 없어도 고를 수 없는 칸(없음)으로 보고, 세 칸이 늘 있다고 보고 읽어 칸이 빠지면 그 식에서 오류가 나므로 칸이 하나라도 빠지면 없다고 단정하지 않고 `min_prices_by_stops` 전체를 `null` 로 낸다 (Bootstrap 청크의 `filterStats` → `filter_hints` 변환, 2026-12-12 번들. 리뷰 수정 2026-12-15). 있다고 했는데 `rawPrice` 가 없거나 0 이하면 금액을 `null` 로 낸다 (웹도 `rawPrice > 0` 일 때만 가격을 그리고 아니면 줄을 둔 채 "없음" 이라 쓴다, FlightsDayView 모듈 19418 `K`, 2026-12-12 번들). 검색이 덜 끝났으면 `min_prices_by_stops` 전체를 `null` 로 낸다: 덜 끝난 첫 응답(ICN→JFK 편도 2027-01-12, 결과 10개, 2026-12-12)에서 `twoOrMore` 가 `isPresent: false` 로 와 받은 결과로 센 값이었다 (리뷰 수정 2026-12-12)).
- **정렬·필터 식** (2026-12-12, 2316 조각 모듈 36545·2546): 정렬 표는 추천 `[−score, 가격, 소요시간, 가는 편 출발]`, 오는 편 출발 `[마지막 구간 출발, 가격, 소요시간]` 이다. 웹 정렬 메뉴는 편도 4개·왕복 5개(오는 편 출발 추가)·다구간 3개(추천·최저가·최단)다. 결과 화면 주소의 `sortby` 읽기는 Bootstrap 조각 `Ae` 이고(주소에 없으면 추천), `prefer_directs` 처리는 2316 조각이다.
  필터는 웹도 받은 결과를 브라우저에서 거르고 식이 같다 (모듈 2546): 경유 횟수는 구간 가운데 가장 많은 구간으로 0·1·2회 이상, 소요시간은 왕복이면 구간마다·다구간이면 합계, 동맹은 모든 구간의 판매 항공사 `allianceId`, 경유 공항은 웹 `stop_ids` 식 그대로다 (이어진 두 구간의 앞 구간 도착 공항, 공항이 다르고 같은 도시면 뒤 구간 출발 공항도).
  결과 `search.url`·항공권 `url` 끝에 `sortby`(가격 `cheapest`·추천 `best`·소요시간 `fastest`·출발시각 `departure_outbound_asc`·오는편출발시각 `departure_inbound_asc`)를 붙인다 (`SORT_BY_PARAM`). 다구간은 웹 정렬 메뉴에 출발시각순이 없어 붙이지 않는다. `--direct`·`--stop 0` 이면 편도·왕복 주소에 `preferdirects=true` 를 붙인다 (웹이 경유 필터를 직항만 켠 채로 연다. 다구간은 붙이지 않는다).
  `flight` 의 `url` 은 ID 에 정렬이 없어 `sortby` 가 없다. 서버 요청은 정렬·필터와 상관없이 같다.
- 판매처 이름은 `itineraries.agents[]`(`id`, `name`, `isCarrier` = 항공사 직판 여부, `rating`)에 있다 (실측 49곳). 후기가 없는 판매처는 `rating` 이 `0.0`·`feedbackCount` 가 `0` 으로 온다 (47곳 중 에어마카오·MIAT몽골항공·샤먼 항공, 2026-12-12). `flight` 의 `seller_rating` 은 이 값이 아니라 sonar 의 `agent.rating` 이다 ([판매처 가격](#판매처-가격-sonar-상세)).
- 검색 결과의 `pricingOptions[]` 는 `search flights` 의 대표 가격·`seller_count` 에 쓴다. `flight` 의 판매처 운임은 이것이 아니라 [sonar 상세](#판매처-가격-sonar-상세)에서 받는다 (같은 때 봐도 값이 다르다).
- 딥링크(`/transport_deeplink/4.0/KR/ko-KR/KRW/{판매처}/{승객}/{여정}/`)의 쿼리에 `fps_session_id`·`request_id`·`q_ids`·`pqid`·`client_id`·
  `q_datetime_utc`·`ticket_price` 등이 들어 있다 (2026-10-11). 모두 그 검색·견적을 가리키는 값이고 로그인·쿠키 값은 없다. 판매처로 넘어가는 원 사이트
  링크라 그대로 낸다 ([내보내지 않는 정보](../output-contract.md#내보내지-않는-정보)의 `url` 예외. `flight` 의 `offers[].url` 은 sonar 가 준 링크다). 이 값을 빼도 열리는지, 세션이 지난
  뒤에도 열리는지는 아직 확인하지 않았다. 사이트 HTML 을 직접 받으면 봇 차단 위험이 커서 브라우저로만 확인한다.

### 판매처 가격 (sonar 상세)

`flight` 의 판매처 운임(`offers`)과 대표 가격(`total_price_krw`·`price_per_adult_krw`·`cheapest_seller`·`seller_count`)은 웹 상세(예약) 패널이 쓰는 sonar 에서 받는다. radar 검색 결과의 판매처 운임은 같은 때 봐도 웹 상세 화면과 가격·판매처가 달랐다 (2026-11-29 실측: 인천↔나리타 왕복 ZG44/ZG45 트립닷컴 radar 325,600원 / sonar 316,700원, TW245/ZE610 판매처 radar 10곳 / sonar 9곳, 조합 운임의 이스타 구간 radar 337,500원 / sonar 302,500원).

- **흐름**: radar 검색을 다시 돌려(검색 1 + 폴링) 항공권이 있는지와 여정(`journeys`)·`self_transfer`·`url` 을 정하고, 그 검색 세션(radar 다시 검색에서 받은 마지막 세션 ID. 마지막 폴링 응답이 새 값을 주면 그 값, 빠뜨리면 앞에서 받은 값. `searchSessionId`)으로 `POST /g/sonar/v3/itinerary/details` 1회 + 완료(`pollingCompleted`)까지 `POST /g/sonar/v3/itinerary/details/poll` 폴링을 부른다 (`run_sonar`). 웹도 검색 결과에서 항공권을 누르면 이렇게 한다. radar 를 빼지 않은 까닭은 셀프 환승 경고(`self_transfer`)를 radar `isSelfTransfer` 로 정확히 내려는 것이다 (사용자 결정 2026-11-29. sonar 에서는 셀프 환승 표시가 어디 오는지 확인하지 못했다).
- **radar 를 끝까지 묻는 까닭**: 2026-11-29 실측 1건에서 그 항공권은 첫 radar 응답에 이미 있었고 여정·셀프 환승 값이 완료 응답과 같았다 (멈췄으면 2회를 아꼈다). 하지만 끝나지 않은 검색 세션으로 sonar 를 물어도 되는지는 시험하지 않아 radar 는 지금처럼 완료까지 묻는다 (미확인).
- **요청 수**: 한 번에 radar 다시 검색 2~5회(POST 1 + 폴링, 자동완성 없음) + sonar 1~6회(상세 1 + 폴링 많아야 5, 첫 응답이 바로 완료면 1회)로 보통 3~11회다 (큰 검색을 다시 돌면 radar 가 더 든다. 실측: 2026-11-29 ICN→NRT 편도 8회(radar 3 + sonar 5), 앞서 왕복 1건 7회, 28초). `search flights` 보다 요청이 더 든다. sonar 폴링 하나가 요청 시간 상한(20초)을 넘으면 공용 재시도(시간 초과 포함 모두 3번)로 요청이 더 들고 40초를 넘길 수 있다. 출력은 맞다: 40초 상한은 요청을 보내기 전에만 본다(radar 폴링과 같다)이고, 재시도가 다 실패하면 받은 운임을 그대로 내며 '판매처 가격 갱신 요청이 실패해 멈춰…' 를 알린다 (리뷰 오탐 2026-11-29, 코드 자리 `service/flight/sonar.py` 에 주석이 있다).
- **폴링**: radar 검색 폴링과 같은 늘어나는 간격(`POLL_WAITS` 2·3·5·8·12초, `poll_wait_seconds`)이다. 고정 2초면 서버가 바로 답할 때 40초에 11회를 썼다. 첫 응답 뒤 40초(`SONAR_POLL_SECONDS`)가 상한이다. 서버가 폴링 응답을 붙잡고 있다 주는 일이 있어 폴링 한 번이 8~17초 걸렸고, 조합 운임 왕복은 폴링 2번·25초에 끝났다 (2026-11-29). 상한에 멈추면 받은 데까지 내고 `notes` 로 알린다.
- **헤더**: 웹 실측대로 `Grpc-Metadata-x-Skyscanner-ChannelId: banana`, `Grpc-Metadata-x-Skyscanner-ViewId`, `Grpc-Metadata-x-Skyscanner-DeviceDetection-IsMobile: false`, `…IsTablet: false` 를 붙인다 (`sonar_header`). radar 의 `X-Skyscanner-*` 헤더는 붙이지 않고 시장·통화·로캘은 본문 `userPreferences` 로 보낸다. 로그인 없이 호출된다. 검색 세션 ID 없이 보내도 200 에 판매처가 왔지만 웹처럼 보낸다. 세션 ID·`bookingSessionId`·`token` 은 출력하지 않는다.
- **금액**: `UNIT_CENTI` 문자열이라 100 으로 나눠 올림한 원 정수다 (2026-11-29 웹 번들 대조: sonar 금액을 store 에 넣는 Bootstrap 청크 모듈 23924 `up(price, false)` 는 `Number(amount)/100` 로 나누기만 하고, 상세 패널(DetailsPanel·DetailsPanel-Acorn)이 판매처 행 가격을 224 청크 모듈 71926 `$a` → `vv`(4695 청크 formatCurrency, `Math.ceil`)로 그린다. 결과 카드와 같은 함수다). 여러 승객이면 모든 승객 합계다 (성인 2명 실측 828,600원, `price_per_adult_krw` 는 성인 1명일 때만).
- **가격 없음으로 빼는 운임**: (`notes` 는 "가격을 읽을 수 없거나 가격 없음으로 온 판매처 운임 N개는 뺐습니다" 로 아래를 함께 센다) 둘로 나눈다. **가격 없음**: `unpricedType` 이 가격 없음 값(금액이 어떻든 이것이 먼저다), 예약 단위(`pricingItems`)가 없는 운임, 가격·금액이 없는 운임, 0 이하 금액(웹 상세 패널도 금액이 0·없음이면 항공사 운임은 거르고(DetailsPanel-Acorn `On`) 여행사 운임은 가격 칸을 비운다(224 청크 `$a`), 2026-11-29). **읽을 수 없음**: 가격(`price`·`amount`)이 있는데 통화가 KRW 가 아니거나, 단위가 `UNIT_CENTI` 가 아니거나, 금액이 정수 글자로 읽히지 않는 것이다. 보는 가격은 운임 합계와, 판매처 여러 곳 조합일 때 각 예약 단위 가격이다. 조합은 한 단위라도 읽을 수 없으면 읽을 수 없음이고, 아니고 한 단위라도 가격 없음이면 가격 없음이다. 수를 `notes` 로 알린다. 가격 확인 중(갱신 전)인 운임은 내되 그 수를 `notes` 로 알린다. 가격 있는 운임이 하나도 없을 때 읽을 수 없는 운임이 하나라도 있으면 `PARSE_ERROR`(`reason: PRICE_UNREADABLE`)다 (시간 상한에 멈췄어도 같다. 금액 형식 문제는 더 물어도 같다). 까닭: 매일 감시(`scripts/monitor/api_check.py` `UNKNOWN_CODES`)는 `FARE_UNAVAILABLE` 을 확인 못 함으로, `PARSE_ERROR` 를 고장(`api-broken`)으로 센다. 금액 형식이 바뀐 고장을 매진으로 내면 감시가 못 잡는다. 가격 있는 운임이 하나라도 있으면 그 운임을 내고 `notes` 로만 알린다. sonar 가격 없음 운임 실측 (2026-12-01 왕복 ICN↔NRT 12/17–21, TW245 + TW 11:55): 트리니티 항공 운임이 `unpricedType: UNPRICED_TYPE_ITINERARY_NOT_RETURNED`·`price: null`·예약 단위 1개(가격 null)로 왔고, 웹(DetailsPanel-Acorn `On`: 항공사 운임이고 가격이 없으며 운임이 2개 이상이면 거름)도 기본 화면에서 빼 2줄만 보였다. baenggipyo 도 빼고 `notes`("가격을 읽을 수 없거나 가격 없음으로 온 판매처 운임 1개는 뺐습니다")로 알리며 `seller_count` 2 로 웹과 같다. 아직 보지 못한 것: 가격 없는 항공사 운임이 유일한 운임일 때(웹은 보여 주고 baenggipyo 는 `FARE_UNAVAILABLE`), 가격 없는 여행사 운임, 예약 단위가 빈 운임.
- **연결 운임 순서**: `linkedItinerary: true` 운임은 공동운항편을 다른 편명으로 파는 운임이고, 웹 상세 패널은 원래 판매처 운임 뒤(구분선 아래)에 둔다 (DetailsPanel 청크 `[...Ee, ...Te]`, DetailsPanel-Acorn 청크 `q = e => !e.linked_itinerary`, 2026-11-30 번들 대조. Bootstrap `mapSonarV3PricingOptions` 는 값이 없거나 false·null 이면 원래 판매처 운임으로 읽는다). baenggipyo 도 원래 판매처 운임 → 연결 운임 순이고, 각 묶음 안은 웹처럼 다시 세우지 않고 sonar `pricingOptions` 순서 그대로다 (웹 Bootstrap `mapSonarV3PricingOptions`·284 청크 모듈 95903 은 거르고 바꾸기만 하고 정렬하지 않는다. 가격순 정렬 `ue` 는 운임 조건 필터를 고를 때만 쓴다, 2026-11-29 번들, 2026-11-30 대조. 실측 응답 6개 운임 75개는 모두 금액 오름차순이었다. 웹은 응답의 `pricingOptionIdsByAttribute` 가 비지 않으면 `attributes` 가 빈 항목의 `pricingOptionIds` 순서로 다시 꺼내고 거기 없는 운임은 빼지만(Bootstrap `mapSonarV3Itineraries`), 실측 6개 모두 `[]` 라 baenggipyo 는 이 칸을 읽지 않는다. 비어 오지 않는 응답은 아직 보지 못했다 (미확인)). 대표 가격·`cheapest_seller` 는 웹 맨 윗줄과 같은 원래 판매처 첫 운임(실측에서는 가장 싼 운임, 모두 연결 운임이면 첫 연결 운임)이라, 연결 운임이 더 싸면 `offers` 의 최저가보다 비쌀 수 있다 (출력 계약의 "대표 가격은 최저가" 의 예외. 웹 맨 윗줄과 같게 한 것이다). `seller_count` 는 서로 다른 판매처 수라 같은 판매처의 원래 운임과 연결 운임을 한 번만 센다. 실측 운임 310개(2026-11-29~30, ICN↔NRT·ICN→LAX, 공동운항 DL7835 포함)는 모두 false 라 true 응답은 아직 본 적이 없다. 웹이 연결 운임 줄에 붙이는 공동운항 안내(224 청크 `codeshareMessageProps`)는 내지 않는다 (웹에만 있음). 응답 `itinerary.id` 를 요청 ID 와 맞춰 보지 않는 까닭: 응답은 항공권을 `itinerary` 하나로 담고 연결 항공권은 그 안의 운임 표시로 오며, 웹도 맞춰 보지 않는다 (리뷰 오탐 2026-11-30).
- **따로 예약하는 조합**: 전처럼 예약 단위마다 한 줄(`fare_name` `…만 (나머지는 …에서 따로 예약)`), sonar 가 준 자리(실측에서는 금액 순서 자리)에 선다.
- **예약 링크**: `offers[].url` 은 sonar 가 준 `https://www.skyscanner.net/transport_deeplink/...` 절대 주소 그대로다 (radar 는 `.co.kr` 에 이은 상대 경로였다). 열면 판매처 예약 화면으로 간다 (2026-11-29 와이페이모어 예약 게이트웨이로 열림 확인).
- **끝나지 않았을 때**: 판매처 가격 갱신이 상한에 멈춰도 가격 있는 운임을 받았으면 내고 '판매처가 더 있거나 가격이 바뀔 수 있습니다' 를 `notes` 로 알린다 (요청 제한이면 풀리는 때를 넣는다). 첫 상세 응답 뒤 폴링 요청이 실패하면(서버 오류 재시도 끝·전송 오류) '스카이스캐너 판매처 가격 갱신 요청이 실패해 멈춰, ...', 판매처 가격 응답에 `bookingSessionId` 가 한 번도 오지 않아 더 묻지 못하면 '스카이스캐너 판매처 가격 응답에 세션 ID 가 없어 갱신을 이어서 묻지 못하고 멈춰, ...' 를 알린다. 가격 있는 운임을 못 받았으면 notes 가 아니라 그 에러다 (세션 ID 없음은 `PARSE_ERROR`, `reason: SESSION_ID_MISSING`). 첫 상세 요청이 실패하면 에러다. radar 검색이 끝나기 전에 멈췄어도 항공권을 찾았으면 '판매처가 더 있을 수 있습니다' 안내는 내지 않는다. 판매처가 radar 가 아니라 sonar 에서 오기 때문이다.
- **에러**: radar 가 요청 제한으로 멈췄는데 항공권을 아직 못 찾았거나 sonar 첫 요청이 요청 제한에 걸리면 `RATE_LIMITED` (radar 가 멈춰도 항공권을 찾았으면 sonar 를 묻고, 첫 요청은 요청 제한 훅이 최대 60초 기다려 슬롯을 잡는다). 가격 있는 운임을 못 받았을 때 `get_flight` 는 ① 멈춘 까닭이 있으면 그 에러(요청 제한 `RATE_LIMITED`, 세션 ID 없음 `PARSE_ERROR`(`SESSION_ID_MISSING`), 폴링 요청 실패(httpx 오류, `handle_errors` 가 코드를 붙임), null 이어짐 `SEARCH_INCOMPLETE`) ② 읽을 수 없는 운임이 하나라도 있으면 `PARSE_ERROR`(`PRICE_UNREADABLE`) ③ 완료 표시까지 끝났으면 `FARE_UNAVAILABLE`(`reason: NOT_IN_RESULTS`), 40초 상한이면 `SEARCH_INCOMPLETE` 순으로 고른다. `itinerary` 를 한 번도 받지 못한 채 `itinerary: null` 이 `SONAR_MISSING_RESPONSES`(3)번 이어지면(`pollingCompleted` 없이) 폴링을 멈추고 `UPSTREAM_ERROR`(`reason: SEARCH_INCOMPLETE`)다 (없는 ID 로 상세 1회 + 폴링 2회가 모두 `pollingCompleted: false`·`itinerary: null` 이었다, 2026-11-29. 운임이 빈 `itinerary` 라도 한 번 오면 그 뒤 null 은 세지 않는다). 이 갈래는 운임이 없어 늘 에러다 (`notes` 로 내는 갈래가 없다). 리뷰 수정 2026-11-29: null 이 이어진 경우는 radar 가 있다고 확인한 뒤라 매진으로 단정하지 않고 `SEARCH_INCOMPLETE` 로 낸다 (매진으로 내면 hint "이 항공권은 빼고 다시 찾으세요" 를 따라 아직 파는 항공권을 버릴 수 있다. 있는 항공권에서 null 이 먼저 오는 실례는 아직 없다). 리뷰 오탐 2026-11-29: 판매처 가격 조회가 완료 표시까지 끝났는데 가격 있는 운임이 없고 읽을 수 없는 운임도 없으면 `FARE_UNAVAILABLE` 이 맞다. 웹 상세 화면에도 보여 줄 판매처가 없다 (코드 자리에도 주석이 있다). 첫 응답이 이미 완료 표시이고 `itinerary` 가 null 이어도 서버가 끝났다고 한 것이라 같다.
- **판매처 평점**: 판매처마다 `pricingItems[].agent.rating {value, count}`(평점 0~5, 후기 수)를 준다. `offers[].seller_rating`·`seller_review_count` 로 낸다 (두 키는 늘 있다). 웹은 평점과 후기 수가 모두 있을 때만(`!!rating && !!feedback_count`) 별점과 숫자를 그리고 아니면 "평점이 충분하지 않음" 을 쓴다 (4552 조각 `gt`·1403 조각 `b`·2316 조각 모듈 10618, 2026-12-12 번들). 그래서 평점이 0·없음이거나 후기 수가 0·없음이면 `seller_rating` 은 `null` 이고, `seller_review_count` 는 받은 값 그대로다 (없으면 `null`).
  실측 (2026-12-12): Agoda 3.26 (2,630건), TeaFlight 4.0 (4,577건), Kiwi.com 2.49 (1,231건), Trip.com 4.88 (13,546건), 집에어 4.08 (53건), Booking.com 3.31, Gotogate 2.86. radar 의 `agents[]` 에서는 후기가 없는 판매처가 평점 0.0·후기 0 으로 왔다 (위 [항공권 검색](#항공권-검색-web-unified-search)). 상세(sonar) 응답에서 평점을 숨길 판매처는 아직 만나지 못했다 (값을 바꿔 넣어 태운 갈래다).
  조합 운임은 줄마다 그 줄 판매처의 평점이다.
- **구간별 기종·기내 정보** (2026-12-12): 상세 응답 `itinerary.legs[].segments[].amenityInfo`(`transportType`·`transportDescription`·`layout`·`seatPitch`·`meals`·`wifi`·`entertainment`·`power`, 뒤 넷은 `{assessment, description}`)를 구간 ID(검색 응답 `segments[].id` 와 같은 값)로 이어 읽어 `Segment.aircraft`·`Segment.amenities` 에 넣는다.
  웹 Bootstrap 조각 `me`·`ve` 와 같은 식이다: `assessment` 가 `ASSESSMENT_FEE`·`ASSESSMENT_INCLUDED` 일 때만 문구를 쓰고 다른 값(`ASSESSMENT_UNAVAILABLE`·`ASSESSMENT_UNSPECIFIED`)이면 `null` 이다. 기종은 `transportType` 이 없거나 `TRANSPORT_TYPE_PLANE` 일 때만 낸다. 첫 응답과 폴링 응답 모두 `legs` 가 온다 (응답 5개). 운임을 고른 응답과 따로, `legs` 가 비지 않은 마지막 응답에서 읽는다 (뒤 응답이 `legs` 를 비워 와도 앞에서 받은 기종·기내 정보를 버리지 않는다, 리뷰 수정 2026-12-12).
  구간에 기내 정보가 하나도 없으면 `amenities: null` 이다. radar 검색 응답에는 기종이 없어 `search flights` 의 `aircraft` 는 여전히 `null` 이고 `amenities` 키도 없다.
  실측: ICN→NRT ZG44 `787 (광동체)` 여섯 값 모두, 경유 항공권 KE745 `737 (협동체)` `wifi: null`, JL3084 `meals: null`·`wifi: null`·`power: "전원 콘센트 (일부 좌석열)"`.
- **주변 공항 항공권의 구간**: 주변 공항으로 찾은 항공권(예: 검색 ICN→NRT 의 GMP→HND)의 판매처 가격은 웹처럼 **검색한 구간의 엔티티에 구간마다 검색의 주변 공항 켬 여부(`addAlternativeOrigins`·`addAlternativeDestinations`)를 붙여** 묻는다 (`_sonar_payload`). 웹 상세 패널이 그렇게 보낸다 (5980 조각의 구간 변환 `c` 와 셀렉터 `es`, 2026-12-12 번들). 두 표시 없이 검색 공항(ICN·NRT)만 보내면 첫 응답은 200 이지만 폴링이 404 `Itinerary not found in state` 였다 (2026-12-12. `itineraryToken` 을 더해도 404).
  실측 (2026-12-12, 웹 모양): 편도 양쪽 켬 17곳, 왕복(김포→하네다 / 하네다→김포) 16곳, 도시 검색(서울→도쿄) 17곳, 출발 쪽만 켬(`true`/`false`) 12곳. 왕복에 한쪽만 켠 검색도 구간마다 같은 표시를 붙여 열린다 (리뷰 오탐 2026-12-12: 오는 편은 출발·도착이 뒤바뀌어 반대 표시가 가야 한다는 지적. ICN↔HND 2027-01-12~15 `--nearby-origin` 만 GMP→HND / HND→GMP 판매처 운임 16개, `--nearby-destination` 만 ICN→NRT / NRT→ICN 2개, 둘 다 404 없음). 처음에는 그 항공권의 실제 공항 엔티티를 보내는 방식으로 짰고(2026-12-12) 그 방식도 같은 판매처·가격을 줬지만, 웹과 같은 요청으로 바꿨다 (사용자 결정 2026-12-12). 주변 공항을 끈 검색은 두 표시를 보내지 않아 지금까지의 요청과 같다.
  `childAges` 도 `--child-age` 로 준 나이 그대로 보낸다 (같은 항공권: 15세 482,400원부터, 8세 449,900원부터, 성인 2명 482,400원부터).
- **운임 조건은 내지 않는다**: sonar `pricingOptions[].fare` 의 `cabinBaggage`·`checkedBaggage`·`legBaggage`·`advanceChange`·`cancellation`·`seatPreReservation`·`upgradeEligibility` 가 5편 78개 운임 모두 비어 있었고 `brandNames` 는 늘 '일반석' 이었다 (트리니티·제주항공·아시아나·대한항공 인천→나리타, 루프트한자 인천→프랑크푸르트, 2026-11-27~29). radar 응답에는 이 칸이 없다. 그래서 `baggage_included` 는 늘 null 이다.

### 날짜별 최저가 달력

- `POST /g/search-intent/v1/pricecalendar` 본문 `{"headers": {…}, "originRelevantFlightSkyId": "ICN", "destinationRelevantFlightSkyId": "NRT"}`.
  응답 `flights.days[]` 에 오늘부터 366일의 `day`, `price`(원), `group`(`low`·`medium`·`high`). `priceForReturnFlight` 는 편도 조회에서 `null`.
  `group` 은 출력 `items[].price_level`(`낮음`·`보통`·`높음`)로 낸다 (`PRICE_LEVEL_BY_GROUP`. 비었거나 모르는 값이면 `null`). 웹 날짜 선택 창(DatePicker 조각의 `CalendarDynamicLegend`)의 범례 글자는 같은 응답의 `flights.groups[].label` 이고 실측은 `₩`·`₩₩`·`₩₩₩` 였다 (2026-12-12 `[{"id": "low", "label": "₩"}, {"id": "medium", "label": "₩₩"}, {"id": "high", "label": "₩₩₩"}]`. `PriceLow`·`PriceMid`·`PriceHigh` 는 번역 키가 아니라 CSS 클래스 이름이다). baenggipyo 는 `groups` 를 읽지 않고 등급을 한국어 낱말로 낸다.
  인천→나리타 2027-01 은 31일 중 `높음` 18, `보통` 13이었고 `낮음` 은 없었다. 무엇을 기준으로 매기는지는 모른다.
  왕복 달력을 받는 방법은 구현할 때 확인한다.
- `POST /g/search-intent/v1/pricecalendar/month` 본문 `{"headers": {…}, "originId": <엔티티 ID>, "destinationId": <엔티티 ID>, "isDirect": false,
  "tripType": "TRIP_TYPE_ONEWAY" 또는 "TRIP_TYPE_RETURN"}` 은 달마다 최저가 하나(`flightPricesPerMonth[]`, `priceCategory`)를 준다.
- **실시간 가격이 아니다.** 11/15 달력 값 167,334원과 같은 날 검색 최저가 167,504원이 조금 달랐다. 출력에 추정가라고 `notes` 로 알린다.
- 성인 1명 기준이다 (요청에 승객 항목이 없다). 2026-11-06 ICN→NRT 12/22 달력 103,238원, 같은 날 성인 1명 검색 최저 106,943원.

### 어디든지

- 검색 API 에 `"legDestination": {"@type": "everywhere"}`, `"dates": {"@type": "month", "year": "2026", "month": "11"}`(또는 `{"@type": "anytime"}`)를
  보내면 `everywhereDestination` 이 바로 `complete` 로 온다 (폴링 없음). 응답 위쪽 `context.status` 와 `everywhereDestination.context.status` 가
  둘 다 `complete` 였다 (서울 출발 11월 도시 단위, 결과 102건, 2026-10-12 실측).
- 기본은 나라 단위다. 본문 최상위에 `"targetGeoLevel": "city"` 를 주면 도시 단위가 온다 (서울 출발 11월: 도시 100곳 안팎).
- 결과 `results[]` 중 `type: LOCATION` 만 쓴다. `ADVERT` 와 `inlineCreative`(관광청 광고)가 섞여 온다. 항목마다 `content.location`(`name`, `skyCode`
  예 `CJUA`, `type` `City`·`Nation`), `content.parentLocation`(나라: `name`, `skyCode` 는 ISO 2글자 `KR`)과 `flightQuotes.cheapest`·`direct`(`rawPrice`,
  `direct`, `price` 표시 문자열). 날짜와 출발 공항은 주지 않는다. 나라는 2026-10-20 실측에서 도시 100곳 모두 `location` 밖 `content.parentLocation` 에
  왔고 `location.parentLocation` 은 null 이었다 (예전에는 `location` 안에 와서 0.3.1 까지 `country` 가 늘 null 이었다). 두 곳을 다 읽는다.
  `skyCode` 는 IATA 가 아니고 규칙으로 바꿀 수도 없다 (`CJUA` 제주, `CYNT` 옌타이 YNT, `JHSG` 사가 HSG). 자동완성에 넣어도 그 도시가 나오지 않아
  (`CJUA` → 청주·청두) 출력에서는 `code` 를 null, 이 값을 `sky_code` 로 낸다.
- 지표 가격은 그 기간 어느 날의 최저가다. 인천 출발 11월 제주 26,928원은 달력의 11/9·11/23(26,913원) 같은 날의 값이었고, 11/15 는 달력 315,865원,
  검색 315,470원(직항 없이 경유)이었다 (2026-10-20 실측). 버그가 아니라 날짜를 주지 않는 값이라 `notes` 로 `calendar` 를 먼저 쓰게 안내한다.
  `--round-trip` 은 `calendar` 가 편도만 되어 그 달 날짜로 `search flights` 하게 안내한다.
  지표 가격이 없는 도시: 직항 아님이면 빼지 않고 맨 뒤에 `min_price_per_adult_krw: null`·`direct: null`(모름)로 낸다 (가격 있는 도시는 싼 순, 없는 도시는 받은 순서). 웹 어디든지 목록도 `CHEAPEST_FLIGHTS` 버킷 순서로 그 도시를 가격 없이 맨 끝에 보여 준다 (CombinedExplorePlaces 청크, 2026-12-01 서울 2027-06 마쓰야마). 수는 `notes` 로 알리고 `--limit` 에 잘릴 수 있다. `--direct` 는 직항 지표 가격이 없는 도시를 지금처럼 빼고 `notes` 로 알린다 (웹 `DIRECT` 버킷에도 직항 가격 없는 도시가 없다, 2026-12-01).
- **테마·대륙·가격 상한** (2026-12-12): 도시의 테마는 응답 `everywhereDestination.buckets` 가운데 `category: "VIBES"` 인 묶음 여섯(`BEACH`·`OUTDOOR_ADVENTURES`·`GREAT_FOOD`·`ART_AND_CULTURE`·`UNDERRATED_DESTINATIONS`·`NIGHTLIFE_AND_ENTERTAINMENT`)의 `resultIds`(`location-<위치 ID>`)로 안다 (Single-Store-Banana-Reducers 조각).
  대륙은 항목 `content.location.continent`(`code`·`name`)다. 웹 CombinedExplorePlaces 조각 `mi` 가 거르는 식과 같게 baenggipyo 가 받은 도시를 거른다: 테마는 고른 테마 모두에 드는 도시(`every`), 대륙은 `continent.code` 가 고른 코드 안, 예산은 `rawPrice <= 상한` 이고 가격이 없으면 통과다. 서버 요청은 같다.
  왕복·달 없는 조회에도 `buckets` 가 온다 (2026-12-12 서울 실측). `--price-max` 는 반올림하기 전 `rawPrice` 로 견주고 `--direct` 면 직항 지표 가격으로 건다. 위치 ID 가 없는 도시는 테마를 알 수 없어 `--theme` 을 주면 빼고 수를 `notes` 로 알린다.
  실측 (서울): 2027-01 편도 `--theme 해변,음식 --continent 아시아` 3곳, 2027-01 왕복 `--theme beach --price-max 300000` 해변 14곳 중 6곳, 달 없이 `--theme "맛있는 음식" --continent 유럽,오세아니아 --direct` 14곳.
- 가격은 달력처럼 지표 가격(indicative)이다. 성인 1명(요청 `adults` 기본값 1) 기준이고 `--round-trip` 이면 왕복 합계다. 2026-11-06 서울 출발 12월
  도시 100곳에서 왕복이 편도의 1.48~3.1배(중간값 1.94배)였다.

### 평소보다 싼 도시 (`suggested-destinations`)

`deals` 의 요청이다. 웹 첫 화면의 "더 저렴한 항공권" 카드(HomepageDealsRail 조각)가 쓰는 API 이고 로그인 없이 호출된다.

- `POST /g/explore-pricing-service/v1alpha/suggested-destinations` (Action id `explore_pricing_service_suggested_destinations_v1alpha`, 메서드 `run_request_explore_pricing_service_suggested_destinations_v1alpha`).
  본문 `{origin: {travelEntityId}, departureDate: {year, month, day: 0}, returnDate: {같은 연·월, day: 0}(왕복만), options: {direct}, limit, localisation: {locale, market, currency}}`. 헤더는 따로 붙이지 않는다 (웹이 `headers: {}`).
  웹이 로그인·최근 검색에서 채우는 `preferenceLocations` 는 보내지 않는다.
- 응답 `destinations[] {destination {entityId, name, iataCode}, countryName, indicativePrice {currencyCode, amount(글자 "319509"), unit: UNIT_WHOLE}, usualPrice {…}, vibes[] {tagId: "tag_food"}}`.
  `indicativePrice` 가 그 달의 지표 가격(추정가), `usualPrice` 가 스카이스캐너가 주는 평소 가격이다. `vibes` 는 `tag_` 를 뗀 태그 이름(`food`·`beach`·`nightlife`·`hiking_walking`·`city_break`·`ski`·`family` 등)으로 낸다. 응답에 태그 칸이 없으면(모름) `null`, 태그가 없으면 `[]` 이고, `tag_` 를 뗀 뒤 빈 글자가 되는 태그는 뺀다.
- **스카이스캐너가 고른 도시만 온다.** 웹은 `limit: 6` 고정이다. 서울 2027-01 왕복에 6곳을 청하면 도쿄·후쿠오카·다낭·나트랑·제주가 왔는데, 50곳을 청해 받은 34곳 가운데 싼 다섯은 제주·부산·칭다오·상하이·다카마쓰였다 (2026-12-12). 그래서 "가장 싼 도시" 라고 쓰지 않고 `notes` 로 알린다.
  `--limit` 은 청하는 수이고 받는 수는 그보다 적을 수 있다 (6 → 4~5곳, 인천 편도 `--direct` 30 → 21곳, 50 → 34곳). 최대 50 은 이 실측이다 (`DEALS_MAX_LIMIT`).
- 웹은 지표 가격이 있는 도시만 금액 오름차순으로 세우고, `usualPrice − indicativePrice > 0` 일 때만 "평소보다 ₩N 더 저렴" 문구를 붙인다. baenggipyo 도 같게 세우고 차이를 `cheaper_than_usual_per_adult_krw` 로 낸다 (`SkyscannerDeal`, 평소보다 쌀 때만 키). 왕복이면 `returnDate` 를 가는 달과 같게, 편도면 뺀다.
- 금액은 `UNIT_WHOLE` 원 글자를 올리지 않고 읽어(`_read_price`) 싼 순과 평소 가격과의 차이를 가르고, 출력할 때만 올린다. 웹이 그렇게 한다: HomepageDealsRail 조각의 `K` 가 `up(금액, false)` 로 읽고 Bootstrap 조각의 `up` 은 둘째 인자가 false 면 `Number(amount)` 를 그대로 돌려주며, 정렬(`e.amount - t.amount`)과 `usual − indicative > 0` 이 모두 그 값이다 (2026-12-12 리뷰. 실측 금액은 모두 정수 글자라 소수 금액은 응답에 값을 바꿔 넣어 태운 갈래다).
  가격 없음(0 이하·빈 값)과 읽을 수 없음(KRW 가 아니거나 단위가 다름)을 가르고, 지표 가격이 없는 도시와 읽을 수 없는 도시는 빼고 각각 `notes` 로 알린다. 낼 도시가 없는데 읽을 수 없는 도시가 있으면 `PARSE_ERROR`(`reason: PRICE_UNREADABLE`)다.
  빈 결과 안내는 도시를 주지 않은 것과 도시는 줬지만 모두 지표 가격이 없는 것을 가르고, `--direct` 면 직항 때문일 수 있다고 알린다. 도시·나라 이름과 코드의 빈 글자는 `null` 로 낸다 (이 세 갈래도 실제 응답에서는 보지 못했고 값을 바꿔 넣어 태웠다).
- **지표 가격은 그 달 최저가가 아니다.** 2026-12-12 서울 2027-01 왕복을 같은 때 `search destinations --round-trip` 과 견주니 같은 도시 31곳 중 26곳은 같고 5곳이 달랐다 (가오슝 254,372 / 250,463, 홍콩 272,700 / 271,197, 푸꿕 298,904 / 300,292, 다낭 308,383 / 305,003, 호치민시티 325,035 / 310,903. 앞이 `deals`). 그래서 출력 필드는 `min_price_per_adult_krw` 가 아니라 `indicative_price_per_adult_krw` 다 (사용자 결정 2026-12-12).
  `deals` 는 기본이 왕복이고 `search destinations` 는 기본이 편도라 안내·hint 는 왕복이면 `search destinations` 에 `--round-trip` 을, 직항이면 `--direct` 도 주라고 알린다. `search destinations` 는 `--month` 를 주지 않으면 언제든(약 1년)이라 같은 달 `--month` 도 늘 알린다 (2026-12-12 리뷰: 달 없이 안내대로 부르니 서울 왕복 제주가 1월 54,196원이 아니라 44,402원으로 나왔다). 스카이스캐너 `calendar` 는 편도만 되고 `--direct` 가 없어 고른 도시의 날짜 확인도 왕복·직항이면 `calendar` 대신 그 달 날짜로 `search flights`(직항이면 `--direct` 를 줘서)를 권하고, 편도일 때만 `calendar`(같은 달 `--month`)로 날짜를 찾게 한다. 이 날짜 확인 문구는 `search destinations` 와 같은 함수(`service/common/text.py` `find_dates_phrase`)로 만든다. `search destinations --direct` 도 같은 까닭으로 `calendar` 를 권하지 않는다 (2026-12-12 리뷰: 인천 편도 2027-01 에서 직항보다 경유가 싼 도시가 45곳, 타이베이 직항 149,602원·경유 130,701원). 이 안내는 출력 규약의 추정가 안내 하나로 도시가 있으면 한 줄이다 (추정가·날짜 확인·고른 도시만·`--limit`·`search destinations` 문구를 이어 쓴다. 도시가 없으면 이유 줄 하나만 나온다). `--limit` 이 이미 상한(50)이면 "늘리면 더 온다" 는 말을 붙이지 않는다.
- 실측 (2026-12-12 서울 2027-01 왕복 기본): 제주 54,597원 / 평소 63,466원, 다낭 291,100 / 368,792, 도쿄 319,522 / 327,624, 나트랑 319,895 / 420,251. 인천 편도 `--direct --limit 30` 은 21곳이었다. 국내 도시(제주)도 오고 공항 출발(ICN)과 도시 출발(SEL·청주 CJJ) 모두 된다.
- 매일 API 감시의 `skyscanner-international` 묶음이 `평소보다 싼 도시 인천 출발` 로 부른다 (`scripts/monitor/api_check.py`).

### 구현 메모 (2026-10-11 실측)

- **장소**: 자동완성 후보에서 `PlaceId == CityId` 면 도시, `PlaceId == CountryId` 면 나라(쓰지 않음), 나머지는 공항이다. 도시 코드는 `IataCode`(SEL),
  스카이 ID 는 `PlaceId`(SELA)다. 해석 규칙은 네이버와 같은 `core.place.pick_place` 다 (코드는 공항 먼저, 이름은 도시 먼저).
  `IataCode` 가 빈 도시는 `search airports` 의 `code` 를 null 로 낸다 (`_iata_code`). 스카이 ID 를 내면 4글자라 그대로 검색에 넣었을 때
  `check_place_inputs` 에 걸린다. 그런 도시를 실측으로 본 적은 아직 없고 응답 모델상 빈 값이 올 수 있어 막아 둔 것이다.
  - **`Tags: GENERAL_SEARCH_V2` 후보는 근처 공항 항목이다** (2026-10-12 실측, 2026-11-27 웹 대조로 바로잡음). '부산' 자동완성의 `PlaceId: PUSA`·`IataCode: PUS`·`CityId: ""` 후보는
    도시가 아니라, 안쪽 `AirportInformation`(울산 `USN`, `Distance`)이 실제 후보이고 바깥은 검색한 장소(부산)를 가리키는 껍데기다. 웹은 이 항목을 '울산 (USN) — 부산에서 N km' 로 보여
    준다. `search airports` 는 안쪽 후보를 공항으로 내고 `near`(검색한 장소 이름)·`distance_km`(`Distance`)를 붙이며(`_nearby`), 이름 해석(`_resolve_place`)에는 쓰지 않는다. 바깥 이름이 비면 `near` 는 `null`(근처 공항인데 기준 장소를 모름)이고, 근처 공항이 아닌 후보는 `near`·`distance_km` 키가 없다 (`_to_airport`). 그래서 '부산' 은
    `CityId: PUSA` 인 김해 공항 `PUS` 후보로 해석된다. 도시 후보는 `GeoId == GeoContainerId` 다 (`PUSA`·`OSAA`·`BUCH`). 공항은 둘이 다르다 (`PUS` 128667080 / 27546072).
    공항 없는 마을이 검색한 장소면 바깥에 `PlaceId` 가 아예 없다 (2026-12-15 'CIA' 의 Ciater·Ciaracio·Cía, 안쪽은 자카르타 `CGK` 등). 그래서 모델의 `PlaceId` 는 선택 칸이고, 스카이 ID 가 없는 후보는 항공권 ID·링크를 만들 수 없어 엔티티 ID 가 없는 후보와 같이 뺀다 (`_autosuggest`).
    그래서 `CityId` 가 비면 이것으로 도시를 가린다 (`_is_city`, 갈래는 그대로이고 근처 공항 항목은 그 앞에서 안쪽 후보로 바뀐다).
  - **같은 엔티티가 거듭 오면 처음 것만 두되, 일반 후보와 근처 공항 후보(`GENERAL_SEARCH_V2`)는 따로 센다** (`_autosuggest`, 키는 `(GeoId, near 여부)`). 근처 공항 후보가 같은 공항의
    일반 후보를 지우면 그 이름으로 해석하지 못하기 때문이다 (`_resolve_place` 는 근처 공항을 뺀다). 그래서 서버가 둘 다 주면 `search airports` 에 같은 공항이 일반 후보와 근처 공항
    후보로 두 번 나올 수 있고, 웹도 받은 항목을 그대로 보여 준다. 실제 응답 8곳(서울·부산·대전·청주·수원·인천·전주·경주, 2026-11-28)에서는 겹친 적이 없다. '서울' 의
    `GENERAL_SEARCH_V2` 항목 둘은 바깥 `PlaceId: SELA` 에 안쪽이 청주·원주인 근처 공항이라 도시 후보와 다른 항목이다 (2026-11-28 실측).
- **도시로 검색**하면 그 도시 공항이 모두 나온다. 인천↔도쿄(`TYO`, 엔티티 27542089) 왕복 2,813건에 나리타·하네다가 섞여 왔다 (가는 편 도착·오는 편 출발이
  NRT·NRT 2,175, HND·NRT 342, NRT·HND 260, HND·HND 36, 2026-10-12). 가격순 앞 50건은 모두 나리타였다.
- **날짜별 달력**은 스카이 ID 를 받는다. 도시를 IATA(`SEL`)로 주면 500 `Application error processing RPC`, `SELA` 는 200 이다.
- **소아·유아**: 나이로 받으므로 `--child-age` 를 주면 그 나이(0~17) 그대로 `childAges` 로 보내고, 주지 않으면 소아 8세, 유아 1세로 보낸다 (`CHILD_AGE`, `INFANT_AGE`, `passenger_ages`). 2세 미만은 유아로 세고, 나이로 센 소아·유아 수가 `children`·`infants` 와 다르면 `SkyscannerFlightConditions` 검증이 거절한다. 웹 폼은 아이마다 0~17세 나이를 고르게 하고 본문 `childAges` 와 주소 `childrenv2`(나이를 `|` 로 이음)에 그대로 넣는다 (FlightsSearchControls 조각, 2026-12-12). 왜 필요한가는 [웹과 다른 점](#웹과-다른-점).
- **항공권 ID**: 스카이스캐너 항공권 ID 는 장소·시각·항공사로 만든 값이라 다시 검색해도 같다. 왕복·다구간은 여정 ID 를 `|` 로 잇는다 (김포↔광주 왕복 244건
  모두). 따옴표 없이 셸에 넣으면 파이프가 되므로 baenggipyo ID 에는 `_` 로 바꿔 담고 `parse_flight_id` 가 되돌린다 (예전 `|` ID 도 받는다). 여정 하나의
  판매 항공사가 여럿이면 항공사 코드를 `,` 로 잇는다 (`…--31347,-32514-1-…`, ICN→LHR 편도 202건 중 79건, 부산↔후쿠오카 왕복 999건 중 229건). 쉼표는
  셸에서 그대로라 바꾸지 않고 `FLIGHT_ID_PATTERN` 이 받는다 (2026-10-11). `flight_id()` 는
  검색 조건(엔티티 ID·스카이 ID·날짜·승객·좌석, 아이 나이, 주변 공항)을 함께 담고, `flight` 는 매번 같은 조건으로 다시 검색해 그 ID 를 찾는다. 형식은
  `<좌석>-<성인><소아><유아>-[a<나이를 . 로 이은 값>-][n<출발 0|1><도착 0|1>-]<구간>[_<구간>…]~<항공권 ID>` 이다 (`a` 칸은 `--child-age` 를 준 검색에만, `n` 칸은 주변 공항을 켠 검색에만 있다.
  예: `Y-110-a15-95673659.ICN.128668889.NRT.20270112~…`, `Y-111-a15.1-…`, `Y-100-n11-…`(둘 다), `Y-100-n10-…`(출발만)). 두 칸이 없는 ID 는 전과 같아 전에 받은 ID 도 열린다. ID 를 고쳐 나이가 17 을 넘거나 소아·유아 수와 맞지 않으면 `INVALID_ARGUMENT` 다. 1시간 지난 `sessionId` 도
  결과를 줬지만 세션 ID 가 200자쯤이라 ID 에 넣지 않았다.
- **어디든지 왕복**은 두 번째 구간(`everywhere` → 출발지, 같은 달)을 넣으면 된다. 도시 결과에 `parentLocation`(나라)이 빠지면 `country` 는 null.
  `type: City` 만 쓰고 광고(`ADVERT`)와 나라 항목(관광청 광고 등)은 뺀다.
- **다구간**: `legs` 를 늘리면 된다. ICN→NRT 11/15 + KIX→ICN 11/20 은 1,860건, 25초였고 최저가 조합(TW241+TW318)이 네이버 다구간 1위와
  같았다 (2026-10-11). 결과 페이지는 `/transport/d/{출발 스카이 ID}/{YYYY-MM-DD}/{도착 스카이 ID}/…/` 이고 `rtn` 등은 붙이지 않는다.
- **편명**: `flightNumber` 는 숫자만이라 `marketingCarrier.displayCode`(IATA)를 앞에 붙인다. `alternateId`(`S~`)는 내부 코드다.
- **구간 없는 항공권**: `legs` 나 `segments` 가 빈 항공권은 보여 줄 수 없어 `search flights` 가 빼고 그 수를 `notes` 로 알린다. `flight` 도 결과에 없는
  것(`NOT_IN_RESULTS`)으로 낸다. 실측 244·202·999건에는 없었다 (2026-10-11).
- **판매처 링크**: radar `pricingOptions[].items[].url` 은 상대 경로라 사이트 주소를 붙인다 (4,693개 모두. 절대 주소로 오면 그대로 쓴다, `_deeplink`). `flight` 의 링크는 sonar 가 준 `skyscanner.net` 절대 주소다 ([판매처 가격](#판매처-가격-sonar-상세)). 하나에
  1~2KB 라 `flight --limit`(기본 10)으로 자른다.
- **가격 없는 판매처 운임** (radar 검색 결과): `pricingOptions[]` 중 `unpricedType`(`itinerary_not_returned`·`partner_not_selected`)이 있는 운임은 `price.amount` 가 0 이다
  (ICN→LHR 1,312개 중 31개, 부산↔후쿠오카 3,375개 중 175개 모두. 대표 가격으로 쓰인 것은 없었다, 2026-10-11). 살 수 있는 가격이 아니라 `search flights` 의
  `seller_count` 에서 빼고 (`priced_options`), 판매처 운임이 **모두** 가격 없음인 항공권은 `search flights` 가 빼고 그 수를 `notes` 로 알린다.
  `flight` 는 sonar 에서 같은 규칙으로 거른다 ([판매처 가격](#판매처-가격-sonar-상세)). ICN→BCN 203건에는 없었고(일부 운임만 가격 없음 36건) 대표 가격이 가격 없음 운임인 것도 없었다 (2026-10-11).
  ICN→BKK 12/4 편도 253건도 가격 없음 운임 49개(`itinerary_not_returned` 36, `partner_not_selected` 13)는 있었지만 대표 가격(`price.raw`)이 0 인
  항공권은 없었다 (2026-11-01). 그래서 대표 가격은 0 을 따로 거르지 않는다.
- **판매처 수**: `search flights` 의 `seller_count` 는 radar 에서 가격을 준 운임 수다. radar 의 한 판매처 운임은 판매처마다 하나라 판매처 수와 같다 (ICN→BCN 203건 모두, 2026-10-11).
  `flight` 는 sonar 운임의 판매처 ID(없으면 이름)로 서로 다른 판매처를 센다. sonar 는 같은 판매처가 원래 운임과 연결 운임을 둘 다 줄 수 있어 운임 수와 다를 수 있고, 그때는 `notes` 에 둘을 함께 쓴다 ([출력 계약](../output-contract.md)). 판매처를 알 수 없는 운임은 따로 하나로 센다 (리뷰 수정 2026-11-30).
  판매처 여러 곳에서 따로 예약하는 조합(아래)은 판매처 묶음 하나로 센다.
- **대표 가격의 판매처**: `cheapest_seller` 는 `price.pricingOptionId` 와 운임 ID 가 같은 판매처 운임의 판매처다. 대표 가격에 운임 ID 가 없으면 어느
  운임인지 모르므로 `null` 이다 (ID 가 없는 운임과 짝지으면 다른 판매처를 낸다, `cheapest_option`).
- **셀프 환승**: `isSelfTransfer: true` 는 표를 따로 사서 갈아타는 여정이라 연결편을 놓쳐도 보호받지 못하고 짐을 다시 부쳐야 할 수 있다. 출력에
  `self_transfer: true`(스카이스캐너 전용 필드, 아니면 키 없음)와 `notes` 경고로 낸다. ICN→BCN 203건은 모두 `false` 라 `true` 인 실제 응답은 아직
  보지 못했다 (2026-10-11). 보이면 노선과 수를 여기에 적는다.
- **따로 예약하는 조합**: `items` 가 여럿인 운임은 판매처 여러 곳에서 따로 예약한다. 부산↔후쿠오카 왕복 운임 3,375개 중 6개였고, `agentIds` 에 판매처가
  둘(`easr`, `tway`), `items[]` 마다 `agentId`·`price`·`segmentIds`·`url` 이 따로 있으며 단위 가격의 합이 운임 가격이었다 (2026-10-11). 한 줄로 내면 다른
  구간의 예약 링크가 빠지므로 `flight` 는 (sonar 의 예약 단위 `pricingItems` 도 같다) 단위마다 한 줄(`fare_name`: `PUS→FUK만 (나머지는 … 에서 따로 예약)`)을 내고, 조합도 sonar 가
  준 자리에 둔다 ([연결 운임 순서](#판매처-가격-sonar-상세)). radar 때는 조합을 한 판매처 운임 뒤에 따로 두어, 조합이 대표 가격일 때 `--limit` 에 잘려 `offers` 에
  대표 가격의 운임이 없었다 (2026-10-13 리뷰). 대표 가격이 조합이면 `cheapest_seller` 는 판매처 이름을 ` + ` 로 잇는다. 인천↔도쿄 왕복 2,813건 중 35건에 조합이 있었고, 그
  응답으로 `--limit` 이 조합 줄을 가르지 않는 것을 확인했다 (2026-10-12).
- **검색 미완료**: `flight` 가 60초 안에 `complete` 를 받지 못했는데 그 항공권이 아직 없으면 매진으로 단정하지 않고 `UPSTREAM_ERROR`
  (`reason: SEARCH_INCOMPLETE`)로 낸다. `FARE_UNAVAILABLE` 의 hint(후보에서 빼라)를 따르면 아직 파는 항공권을 버리기 때문이다. 찾았으면 판매처는
  sonar 에서 오므로 검색이 끝나지 않았다는 안내는 내지 않는다. 판매처 가격 갱신이 상한에 멈춘 것은 따로 알린다 ([판매처 가격](#판매처-가격-sonar-상세)).

## 웹과 다른 점

[웹 화면과의 대응](../provider-conventions.md#웹-화면과의-대응) 원칙에 따라, 웹과 다른 점과 그래도 사실이 어긋나지 않는 까닭을 적는다 (항목에 날짜가 없으면 2026-11-27 웹 대조).

- **`flight` 판매처 가격 갱신 시간 상한**: 웹은 판매처 가격 폴링이 끝날 때까지 기다리지만 baenggipyo 는 첫 응답 뒤 40초(`SONAR_POLL_SECONDS`)에서 멈추고 받은 데까지 낸다. 40초 상한에 멈췄으면 같은 sonar 응답의 값이라 사실은 어긋나지 않고, `notes` 로 판매처가 더 있거나 가격이 바뀔 수 있다고 알린다 (2026-11-29, 상세 1 + 폴링 4회에 끝났다). 또 `itinerary` 를 한 번도 받지 못한 채 `itinerary: null` 이 세 번 이어지면 멈추고 매진이 아니라 확인 못 함(`SEARCH_INCOMPLETE`)으로 낸다 (없는 ID 로 부르면 서버가 완료 표시 없이 null 만 이어 줬고 웹도 그 항공권의 판매처를 보여 줄 수 없다. 웹에 없는 매진 판정을 만들지 않고 모른다고 알려 사실이 어긋나지 않는다, 2026-11-29). 이 갈래는 운임이 없어 `notes` 없이 에러로만 낸다. 폴링에서 뒤 응답이 `itinerary: null` 이거나 판매처 운임 목록이 비어 와도 앞에서 받은 판매처 운임을 버리지 않고 낸다 (웹이 뒤 응답이 비었을 때 어떻게 보이는지는 확인하지 않았다. 낸 운임은 같은 sonar 세션에서 이미 받은 값이라 사실은 어긋나지 않는다). 뒤 응답이 그렇게 이어지면 완료 표시가 오거나 상한까지 묻고, 상한이면 받은 운임을 내며 판매처가 더 있거나 가격이 바뀔 수 있다고 `notes` 로 알린다. 한계: 뒤 응답의 운임 목록이 비지 않았으면 그 운임이 모두 가격 없음이어도 뒤 응답을 쓴다 (같은 판매처 목록에 대한 서버의 새 판단으로 본다). "가격 확인 중" 안내는 낸 운임이 들어 있던 응답의 갱신 상태로 센다. 실측: 2026-11-29 있는 항공권 1건은 첫 sonar 응답부터 `itinerary` 와 운임 11개가 왔고 null 은 없었다 (한 건뿐이라 있는 항공권도 처음에 null 이 올 수 있는지는 아직 모른다).
- **`flight` 의 radar 재검색**: 웹 상세 화면은 검색 결과에서 항공권을 눌러 열지만 baenggipyo 는 항공권 ID 로 같은 조건의 radar 검색을 다시 돌려 여정·셀프 환승을 정한다. 웹도 검색 결과에서 같은 radar 응답으로 여정을 보여 주고 그 검색 세션으로 sonar 를 부르므로 같은 값이다. 판매처 운임·대표 가격은 sonar 값이라 `search flights`(radar)와 다를 수 있고 `flight` 가 웹 상세와 같다 (2026-11-29).

- **같음을 확인한 것 (2026-12-01 웹 대조)**: `flight` 판매처 가격·순서·대표 가격·`seller_count`·예약 링크가 sonar 웹과 같다 (편도 TW245 15곳, 왕복 조합 운임 7곳). 도착지 자동완성 `isDestination` false/true 가 이름 24개에서 고르는 후보와 같고, 성인 5 + 소아 4 를 서버가 받아 결과가 웹 radar 와 같고, '부산' 검색이 웹 '부산 김해' 와 같다.
- **어디든지 가격 없는 도시**: 웹은 `CHEAPEST_FLIGHTS` 버킷 순서대로 가격 없는 도시를 맨 끝에 보여 주고 baenggipyo 도 직항 아님이면 같이 맨 뒤에 `min_price_per_adult_krw: null` 로 낸다 (가격을 지어내지 않는다). `--direct` 는 웹 `DIRECT` 버킷에도 직항 가격 없는 도시가 없어 그대로 뺀다 (2026-12-01 서울 2027-06 마쓰야마).
- **다구간 `--sort 출발시각`**: 웹 다구간에는 출발시각 정렬이 없다 (번들 모듈 75247). 사용자가 고른 정렬이고 첫 구간 출발(출력 값) 기준이라 된다.
- **검색할 수 없는 자동완성 후보**: 웹은 `GENERAL_SEARCH_V2` 항목의 안쪽 `AirportInformation` 이 없거나 `GeoId` 가 비어도 화면에서 지우지 않지만(4076 청크 모듈 88788 `_E`, 그 뒤 거르는 곳 없음) 그 후보는 고르면 검색할 수 없다. baenggipyo 는 엔티티 ID 가 없는 일반 후보와 같은 기준으로 뺀다. 바깥 장소 이름만 비면 웹처럼 안쪽 공항을 남기고 `near: null` 이다 (2026-11-28).
- **근처 공항 `near`·`distance_km`**: 응답의 `AirportInformation.Distance` 를 소수 한 자리로 반올림한 값이다 (출력 보강). 웹은 같은 값을 정수로 반올림해 '청주 (CJJ) — 서울에서 105 km' 로 보여 주므로 같은 자동완성 응답의 값이라 사실이 어긋나지 않는다. 나라 후보 빼기는 그대로이고, 근처 공항은 이름 해석에서 제외한다.
- **소아·유아 나이 고정**: `--children`·`--infants` 는 소아 8세·유아 1세로 보낸다 (웹 폼은 아이마다 나이를 고른다). 웹에서도 고를 수 있는 나이라 낸 가격은 그 나이로 웹에서 보는 값이다. 정확한 나이는 `--child-age` 로 준다. 실측 (2026-12-12 인천→나리타 2027-01-12): 성인 1 + 15세 아이와 성인 2명은 같은 항공권 168건 중 94건만 가격이 같고 나머지는 아이 쪽이 몇 천 원 쌌고, 8세로 넣은 값과는 168건이 모두 달랐다 (8세 쪽이 더 쌈).
  즉 12~17세 아이를 `--adults` 에 넣으면 조금 비싸게, `--children` 에 넣으면 8세 요금으로 싸게 나온다. `--child-age 15` 가 웹과 같은 값이다.
- **`deals` 의 `--limit`·숫자 차이·태그** (2026-12-12·13): 웹은 6곳만 청하고 차이를 문구("평소보다 ₩N 더 저렴")로 보인다. baenggipyo 는 `--limit` 으로 더 청할 수 있고(같은 API 로 한 번에 더 받기) 차이를 숫자(`cheaper_than_usual_per_adult_krw`)로 낸다. 세우는 순서(지표 가격 오름차순)와 문구를 붙이는 조건(평소보다 쌀 때만)은 웹과 같다. 분위기 태그는 웹의 번역문 대신 태그 이름을 내고, 웹이 번역 표(HomepageDealsRail `V`, 17개)에 없어 보여 주지 않는 태그(`city_break`·`festivals`·`family`·`caves`·`ski`·`camping`)도 받은 대로 낸다 (출력 보강. 서울 2027-01 왕복 34곳 중 `city_break` 8곳·`family` 2곳).
- **같음을 확인한 것 (2026-12-12 웹 번들과 실측)**: 주변 공항으로 찾은 항공권의 sonar 구간(검색 구간 + `addAlternative*`, [판매처 가격](#판매처-가격-sonar-상세)), 판매처 평점을 숨기는 조건, `--direct`(구간들의 `stopCount` 최댓값이 0, 2316 조각 모듈 2546 `N`)·`--airline`(구간의 판매 항공사, 같은 모듈 `B`) 거르기, 가격·소요시간·출발시각 정렬의 키와 동점 기준(모듈 36545), 어디든지 기본 순서(`CHEAPEST_FLIGHTS` 버킷의 `resultIds` 순서가 가격순과 같았다. 서울 2027-01 편도 100곳, 광고 2건 제외), 아이 나이 세기(2세 미만 유아, 0~17, 유아는 성인 수 이하).
- **기본 정렬** (2026-12-12): 웹 검색 결과의 기본은 추천순(BEST: −`score`, 가격, 소요시간, 출발. Bootstrap `Ae()`·2316 조각 모듈 36545)이고 baenggipyo 기본은 가격순이다. 사용자 결정 (2026-12-12)이다. 이유: 기본 10건에 최저가가 빠지면 에이전트가 틀린 최저가를 답한다 (ICN→NRT 2027-01-12 실측: 추천순 앞 5건의 가격은 258,000·258,000·241,100·263,300·265,700원이고 같은 때 가격순 1위는 233,227원이었다), 네이버 기본과 같다, 추천 점수는 내용을 알 수 없는 값이다, 기존 사용법을 깨지 않는다.
  웹에서 고를 수 있는 정렬(CHEAPEST)이라 낸 항공권·가격은 같고 순서만 그 탭과 같다. 웹과 같은 순서는 `--sort 추천` 으로 고르고, 결과 링크 끝에 `sortby` 를 담아 링크를 열어도 같은 순서로 보인다.
- **링크에 담기지 않는 필터** (2026-12-12): `--stop 1,2`·`--duration-max`·`--airline`·`--alliance`·`--exclude-layover`·출발 시각대는 웹 결과 주소에 담을 수 없어 `search.url` 을 열면 그 조건이 빠진 전체 결과가 보인다. 웹도 같은 필터를 같은 식으로 브라우저에서 걸고(모듈 2546), 사용자가 옵션으로 고른 조건으로 좁히는 것이라 거른 결과는 웹에서 그 필터를 켜면 볼 수 있는 항공권이다.
  정렬과 `--direct`(`preferdirects=true`)만 링크에 담는다.
- **웹에만 있는 필터** (2026-12-12): 웹 필터 가운데 경유 대기 시간, 공항 고르기, 출발·도착 공항이 같은 항공권만 보기, 여러 항공사 조합 끄기는 넣지 않았다 (웹에만 있는 기능). `--stop`·`--duration-max` 의 값 검사는 네이버와 같은 문구·상한이다.
- **어디든지 도시 수** (2026-12-19): 웹 어디든지 화면은 `options.maxDestinations` 를 110 으로 청하지만 baenggipyo 는 서버가 한 번에 주는 최대인 200 을 청한다. 같은 요청에서 개수만 키운 "한 번에 더 받기" 라, 받은 도시는 웹에서도 같은 출발지·조건으로 볼 수 있는 도시이고 순서(싼 순)도 같다. 웹보다 많이 받아 웹 화면에 없는 도시가 뒤쪽에 더 나온다. 테마·대륙·가격 상한도 이 받은 도시 전체에서 거른다.
- **어디든지 테마·대륙 필터** (2026-12-12): 웹은 테마 칩을 도시가 둘 이상이고 테마가 둘 이상일 때만, 대륙 필터를 도시가 100곳 이상이고 대륙이 둘 이상일 때만 보여 주지만 baenggipyo 는 늘 받는다. 같은 식으로 거르므로(`mi`) 결과는 웹에서 볼 수 있는 도시다. 옵션 값은 짧은 낱말(`음식`)이고 출력 `themes` 는 웹 이름(`맛있는 음식`)이다. `deals` 의 `vibes`(영어 태그)와는 다른 값이다.
- **출발 시각 칸·판매처 수·가격 등급 낱말** (2026-12-12): 출발 시각 조건은 웹이 30분 간격 슬라이더(양 끝 포함)이고 baenggipyo 는 시 단위 칸 `[시작, 끝)`(0·6·9·12·15·18·21·24)이라 웹으로 만들 수 없는 범위가 있다 (06-09 는 06:00~08:59. 사용자가 고른 조건으로 좁히는 것). `seller_count` 는 가격 있는 운임만 세고 웹 카드의 "N개 항목" 은 가격 없는 운임도 센다 (`pricing_options.length`. ICN→NRT 187건 중 52건이 1 적다. 살 수 없는 운임을 빼는 규칙). 가격 등급은 웹 범례가 `₩`·`₩₩`·`₩₩₩` 이고 baenggipyo 는 `낮음`·`보통`·`높음` 으로 낸다 (등급 자체는 응답 값 그대로).
- **경유 횟수별 최저가 `min_prices_by_stops`** (2026-12-12 번들): 웹 경유 필터 옆 가격은 1인 가격 `ceil(rawPrice ÷ 승객 수)`(성인 + 아이 전원, 유아 포함. FlightsDayView 모듈 19418 `K`, Bootstrap 모듈 10562·96284)이고
  baenggipyo 는 나누지 않은 합계 `min_total_price_krw`(`ceil(rawPrice)`)다. 1인 요금을 합계에서 나눠 만들지 않는 규칙([출력 규약](../output-contract.md))이고 이름이 합계라 사실은 같다. 승객 1명이면 숫자도 같다.
  또 웹은 `isPresent` 가 거짓이거나 없는 칸을 꺼진 체크박스로 두고(2316 조각 모듈 25936 `g` 가 늘 세 줄) baenggipyo 는 그 줄을 뺀다. 둘 다 그 경유 횟수의 항공권이 없다는 같은 사실이다.
- **웹이 더 보내는 값** (2026-12-12 번들): 웹 radar 본문은 늘 `options.includePricingOptions: true` 를 보낸다 (5512 조각). baenggipyo 는 보내지 않지만 받은 응답에 `pricingOptions` 가 모두 왔다 (빼서 달라진 값은 보지 못했다). 웹 검색 상태 기본값의 `options.include_unpriced_itineraries`·`include_mixed_booking_options`(Bootstrap 모듈 37603)는 radar 본문(5512 조각 모듈 30713, 주소는 모듈 34416)에 옮기지 않아 웹도 보내지 않는다. 그 두 값을 보내는 것은 다른 API `/g/conductor/v1/fps3/search`(7814 조각)다 (2026-12-12 번들. 같은 날 그 두 값을 camelCase 로 넣은 검색도 받은 항공권 수와 가격 없는 항공권 수가 같았다). 웹 sonar 의 `itineraryToken` 은 토큰 주소로 열었을 때만 보내고 그 밖에는 `itineraryId` 를 보내 baenggipyo 와 같은 갈래다 (5980 조각). `cugFlags` 는 회원 할인용이라 보내지 않는다. 확인하지 못한 것: 웹은 보호되는 셀프 환승(`isProtectedSelfTransfer`)도 경고하는데 baenggipyo `self_transfer` 는 `isSelfTransfer` 만 본다 (실측 응답은 둘 다 모두 false 였다).

## Action id 목록

경로 규칙대로 만든다 ([명명 규칙](../provider-conventions.md#action-id-명명)). 공통 접두어 `/g/` 는 버린다.

| 요청 | Action id |
| --- | --- |
| `GET /g/autosuggest-search/api/v1/search-flight/{시장}/{로캘}/{검색어}` | `autosuggest_search_search_flight_v1` |
| `POST /g/radar/api/v2/web-unified-search/` | `radar_web_unified_search_v2` |
| `GET /g/radar/api/v2/web-unified-search/{sessionId}` | `radar_web_unified_search_poll_v2` (경로 파라미터만 다른 같은 경로라 뜻으로 구분) |
| `POST /g/sonar/v3/itinerary/details` | `sonar_itinerary_details_v3` (`flight` 의 판매처 운임) |
| `POST /g/sonar/v3/itinerary/details/poll` | `sonar_itinerary_details_poll_v3` (같은 경로에 `/poll` 이 붙은 폴링) |
| `POST /g/search-intent/v1/pricecalendar` | `search_intent_pricecalendar_v1` |
| `POST /g/search-intent/v1/pricecalendar/month` | `search_intent_pricecalendar_month_v1` (월별 최저가. 명령에서 쓰지 않아 구현하지 않았다) |
| `POST /g/explore-pricing-service/v1alpha/suggested-destinations` | `explore_pricing_service_suggested_destinations_v1alpha` (`deals`) |

## 원본 금액 단위

KRW 를 요청하면 원으로 온다 (`price.raw` 는 `175500.0` 처럼 실수, 달력 `amount` 는 문자열 `"91768"`). 웹처럼 올림해 정수로 바꾼다 (`math.ceil`. 웹 `Math.ceil`: 4076 청크 `vv`·4695 청크 formatCurrency·결과 카드 9455 청크). 2026-11-28 ICN→BKK 242건 중 41건이 소수 가격이었다 (예 raw `323149.05` → 웹 `₩323,150`). 달력도 `Math.ceil`(DatePicker `tH`·`vv`)이고 그날 응답은 정수였다. 어디든지는 서버가 만든 가격 글자를 그대로 쓰고 `rawPrice` 는 정수였다 (baenggipyo 는 `round` 그대로).
**검색 가격은 모든 승객 합계다** (같은 항공편이 성인 1명 175,500원 → 2명 354,800원, 딥링크에 `passengers=2`). 1인 요금은 주지 않으므로
`price_per_adult_krw` 는 성인 1명만 찾을 때(합계와 같음)만 채우고 그 밖에는 `null` 이다 (나눗셈으로 만들지 않는다).

## 페이지네이션과 조건 처리

- 검색은 폴링이 끝난 결과를 한 번에 준다 (`filterStats.total` = 결과 수). 페이지가 없으므로 정렬 뒤 앞에서 `--limit` 개를 자른다
  ([개수 상한](../output-contract.md#개수-상한)).
- **페이지 칸** ([출력 규약](../output-contract.md#결과-틀)): 결과 모델은 `PageFields` 를 잇는다. `search flights`·`search destinations` 는 서버가 결과를 한 번에 주므로 검색이 끝났으면 `total` 이 조건을 건 뒤 낼 수 있는 수이고(`search.total_count` 는 조건을 걸기 전 서버가 준 수라 다르다), `search destinations` 는 `options.maxDestinations` 에 최대(`EXPLORE_MAX_DESTINATIONS`, 200)를 청해 결과(광고 포함)를 그만큼 받았으면 `total` 이 `null`·`has_more` 가 `true`(`[일부]` 안내)다 (2026-12-19 실측: `maxDestinations` 를 주지 않으면 도시 100곳 + 광고 2 로 인천·부산·제주가 모두 같았고 달·왕복을 바꿔도 같은 명단이었다. 200·500 을 주면 인천은 둘 다 결과 200개(도시 198곳)로 같은 목록이고 남미 도시 4곳이 들어온다. 부산은 500 에 190개(도시 188곳)로 그보다 적게 와 전부이고, 군산은 5곳. offset·page 같은 다음 목록 값은 없다), 시간 상한·요청 제한에 덜 끝났으면 `total` 이 `null`·`has_more` 가 `true`(`[일부]` 안내)다. `calendar` 는 서버가 날짜를 모두 주므로 `total` 이 날 수·`has_more` 가 `false` 다. `deals` 는 서버가 청한 수보다 적게 줘도 더 청하면 더 줘서(2026-12-19 서울 2027-01 왕복: `--limit 6` 에 4곳, `--limit 12` 에 10곳) 받은 수와 상관없이 `total`·`has_more` 를 늘 `null` 로 낸다. `search destinations --theme` 을 줬는데 응답에 테마 정보가 없어 받은 도시(0곳이 아닐 때)를 모두 뺐으면 판정 못 함이라 `total`·`has_more` 를 `null` 로 내고 `[제외]` 안내를 붙인다 (`[일부]` 해당이면 `has_more` 는 `true`). 도시가 0곳이면 전처럼 `total` 0·`has_more` `false` 다 (실제 응답에는 테마 정보가 왔고 응답 값을 바꿔 넣어 확인했다, 2026-12-19). 테마 표는 있어도 받은 도시가 모두 테마나 대륙을 알 수 없어(`explore.py` 의 `all_unknown`: 위치 ID 없음·`--continent` 를 줬는데 대륙 정보 없음) 모두 뺐을 때도 같고, 안내는 `[제외] 받은 도시 N곳 모두 … 정보가 없어 … 조건을 판정하지 못해 모두 뺐습니다` 하나이며 "조건은 … 걸렀습니다 (0곳 남음)" 안내는 붙지 않는다. 일부 도시만이면 그 도시를 `[제외]` 로 알리고 `total` 에 세지 않는다. 테마 표에 없는 도시(위치 ID 는 있음)는 테마 없음으로 판정한 것이라 모두 그래도 `total` 0 이다. `search flights` 도 서버가 받지 않는 조건을 걸었는데 가격 있는 항공권 모두가 판정할 값이 없어 모두 뺐으면(`search.py` 의 `unjudged`) `total`·`has_more` 가 `null`(덜 끝났으면 `has_more` 는 `true`)이고 `[제외] … 받은 항공권 N개를 모두 뺐습니다. 조건에 맞는 항공권이 없다는 뜻이 아닙니다` 안내를 붙이며 "(0개 남음)" 안내는 없다. 일부만 판정 못 했으면 `total` 에 세지 않고 `[제외]` 로 알린다 (2026-12-25 응답 값을 바꿔 넣어 확인했다).
- 성인은 8명까지다 (`MAX_ADULTS`). 웹 승객 선택의 `maxQuantity` 가 8 이고 9명이면 서버가 0건을 준다 (2026-11-27). 9명을 조용히 0건으로 두지 않고 `--adults` 입력 오류(`INVALID_ARGUMENT`, `message` 에 네이버 안내)로 막는다. 승객 합계 9명 검사(`validate_passengers`)가 먼저라 합계가 9명을 넘으면 합계 상한 문구가 나온다.
- 직항·경유 횟수·소요시간·항공사·동맹·경유 공항·출발 시각대 조건을 받는 요청 필드를 번들에서 찾지 못했다 (웹도 받은 결과를 브라우저에서 거른다). 그래서 받은 결과에서 직접 거른다
  ([서버 필터 없는 대체 조회](../provider-conventions.md#서버-필터-없는-대체-조회)): 직항은 모든 여정의 `stopCount == 0`, 항공사는 모든 구간의 판매
  항공사(`marketingCarrier.displayCode`)가 준 코드 안에 있을 때만 통과. 출발 시각대는 첫 여정(`--depart-time`)·둘째 여정(`--return-time`)의 현지
  출발 시각(`legs[].departure`)의 시가 시작 시 이상 끝 시 미만일 때만 통과 (경계는 네이버 칸에 맞춘 `core.flight.DEPART_HOUR_BOUNDARIES`). 값이 없으면 통과시키지 않는다. 거른 사실과 남은 수를 `notes` 로 알리고, 판정할
  값이 없어 뺀 항공권은 그 수를 따로 알린다 (실측 202·999건에는 `stopCount`·`displayCode` 가 빠진 것이 없었다, 2026-10-11). 경유 횟수·소요시간·동맹·경유 공항 조건은 판정할 값이 없는 항공권도 뺀다 (동맹 ID 가 없는 항공사는 판정 못 함, 0 이 동맹 없음). 응답 동맹 목록에 고른 동맹이 없으면(목록 키가 없어도 웹 `alliances||[]` 처럼 빈 목록으로 본다) 없는 동맹 이름을 모아 "그 동맹 항공사가 없습니다" 안내 하나를 낸다. 고른 동맹이 모두 없으면 0건이고, 일부만 없으면 목록에 있는 동맹으로 거른다 (웹도 목록에 없는 동맹은 고를 수 없다, `_alliance_ids`).
- 정렬(가격·추천·출발시각·소요시간·오는편출발시각)도 받은 결과를 baenggipyo 가 세운다. 같은 값일 때는 웹과 같은 2·3차 기준을 쓴다 (웹 번들 2963 청크 모듈 36545 의 lodash `sortBy`, 2026-11-28 확인. 모듈 번호는 같고 청크 번호만 바뀌었다): 가격순은 가격 → 소요시간 → 가는 편 출발, 소요시간순은 소요시간 → 가격 → 출발, 출발시각순은 출발 → 가격 → 소요시간, 추천순은 −`score` → 가격 → 소요시간 → 가는 편 출발, 오는편출발시각순은 마지막 구간 출발 → 가격 → 소요시간이고 값이 없으면 그 기준에서 맨 뒤다 (`_sort_key`). 결과가 이미 전부라 세운 뒤 잘라도 빠지는 항공권이 없다. 가격 키는 대표 가격 `price.raw` 가 아니라 첫 판매처 운임의 반올림하지 않은 `pricing_options[0].price.amount`(모듈 77332 `wn`, 가격 없으면 Infinity)라 baenggipyo 도 그 값을 올림하기 전에 세운다 (가격을 주지 않은 운임 `unpricedType` 은 가격 없음으로 본다). 실측 172건은 두 값이 모두 같았다 (2026-11-28 ICN→NRT). 원본 값(첫 판매처 운임 금액,
  첫 여정 `departure`, 여정 `durationInMinutes` 합)으로 세운 뒤 앞의 `--limit` 개만 출력 모델로 바꾼다. 전부 바꾸면 8,484건에서 0.8초를 더 쓴다
  (응답 검증 0.9초와 비슷, 2026-10-11 측정).
- **응답이 매우 클 수 있다.** 폴링 응답마다 그때까지의 결과 전체가 온다. 김포↔제주 왕복은 8,359건 104MB 였다 (받기 8초, JSON 0.7초, 검증 1초).
  결과를 나누는 요청 옵션은 번들에서 찾지 못했다. 사이트 간격(1초)으로 폴링하면 같은 데이터를 여러 번 받으므로 간격을 2·3·5·8·12초로 늘렸다
  (`POLL_WAITS`), 첫 응답 뒤 60초가 지나면 받은 데까지 쓴다. 시간은 POST 응답을 받은 뒤부터 잰다. POST 앞에서 요청 제한 슬롯을 기다린 시간(최대
  60초)까지 세면 바로 앞 명령 때문에 폴링이 일찍 끝난다.
- **중간 폴링 응답도 전부 검증한다 (일부러).** 끝나지 않은 폴링 응답에서 쓰는 것은 `context` 뿐이지만, client 는 검증한 응답 모델을 돌려준다는
  계층 규약([요청 메서드](../provider-conventions.md#요청-메서드))을 지킨다. 8,000건 가상 응답(42MB)으로 재 보니 검증 1.1초, JSON 0.7초였다
  (2026-10-12). 큰 검색에서 폴링 한 번에 받기만 8초라 검증을 건너뛰어도 크게 줄지 않고, 건너뛰려면 client 가 검증하지 않은 응답을 돌려줘야 한다.
  메모리는 다르다: 파싱한 dict 154MB, 모델 233MB 라 앞 응답을 들고 다음 응답을 받으면 두 벌이 겹친다. 그래서 `run_search` 는 다음 폴링 전에 앞
  응답을 놓는다. 놓은 뒤 폴링이 로컬 요청 제한에 걸리면 받은 결과를 잃으므로, 놓기 전에 `RateLimiter.reserve_ahead()` 로 폴링 요청의 슬롯을 먼저
  잡아 두고, 잡지 못하면 받은 데까지 돌려준다 (분당 상한은 검색 도중에 닿을 수 있다). 미리 보기만 하고 놓은 뒤에 예약하면 그 사이 다른 프로세스가
  마지막 슬롯을 가져갈 수 있다 (2026-10-13 리뷰). 슬롯은 폴링 시간 상한까지 남은 시간 안의 것만 잡는다(`reserve_ahead(within=…)`). 상한 검사 뒤에
  슬롯 대기(최대 60초)가 붙으면 검색 한 번이 2분 가까이 걸린다 (2026-10-17 리뷰). 잡은 뒤에 다른 프로세스가 쿨다운을 걸거나 폴링이 봇 차단을 받으면
  여전히 에러로 끝난다. 폴링이 서버 오류(5xx·타임아웃)로 재시도할 때 재시도는 슬롯을 새로 잡으므로, 그때 분당 상한에 닿아도 `RATE_LIMITED` 로
  끝난다 (일부러: 재시도 슬롯까지 미리 잡으면 대개 쓰지 않을 슬롯이 분당 상한을 깎고, 받은 결과를 지키려면 앞 응답을 들고 있어야 해 메모리가 두 벌이 된다).
  client 는 응답을 `model_validate_json(response.content)` 로 바로 검증해 중간 dict 를 만들지 않는다. 37MB 가상 응답에서 최대 메모리가
  290MB → 246MB 로 줄었다 (2026-10-13 측정). 남은 대부분은 모델이 보존하는 모르는 필드(`extra='allow'`)다. 버리면 115MB 까지 줄지만
  응답 모델 규약([요청·응답 모델](../provider-conventions.md#요청응답-모델))과 달라 그대로 둔다.

## 요청 제한

`default_rate_limit` 은 네이버와 같은 1초·분당 30회·시간당 상한 없음·쿨다운 15분(거듭 막혀도 늘지 않는다)이다. 한계를 재서 정한 값이 아니라
막히지 않는다는 보장은 아니고, 막히면 에이전트가 네이버로 넘어가게 안내한다 (`docs/llm.md`).
폴링도 요청 제한 훅을 거친다 (`flight` 한 번은 radar 2~5 + sonar 1~6회라 요청이 많이 든다). 첫 화면(홈)이 스스로 보내는 요청은 세지 않는다 ([봇 차단](#봇-차단)).
재시도 술어는 `should_retry_skyscanner` 다. 공통 술어(`should_retry_idempotent`)에서 API 응답 500 을 뺀다. API 응답 500 은 요청 값 때문에 늘 같은 응답이 오는 경우가 있어
(달력에 도시 IATA `SEL` → 500 `Application error processing RPC`) 다시 보내도 같은 응답이라 같은 실패에 요청을 세 번 쓰지 않는다 (요청이 늘면 봇 차단을 받기 쉽다). 첫 화면 문서 5xx(`EntryStatusError`)는 요청 값과 상관없는 사이트 장애라 빼지 않고 다른 5xx 처럼 다시 보낸다. 502·503·504 같은 중계 오류와
timeout·연결 오류·원격 프로토콜 오류(`RETRYABLE_TRANSPORT_ERRORS`)는 그대로 다시 보낸다 (두 번까지 더, 모두 3번). CORS 막힘·프록시·인증서 오류는 다시 보내도 같아 재시도하지 않는다.

## API 변경 시 점검

번들 경로가 시장마다 다를 수 있으니(`www.skyscanner.co.kr` 홈 = `banana`) 홈 HTML 의 `runtime-main.*.js` 청크 표부터 본다. 브라우저로 홈을 열었을 때 `_px3` 가 생기는지 → 자동완성·검색의 웹 헤더(`X-Skyscanner-*`·`PageType` 등)
→ 검색 본문 `legs`·`childAges`·`options`(주변 공항) 모양 → 폴링 상태값 → `pricingOptions`·`agents`(`rating`) → 달력 본문의 `headers` 객체와 응답 `group` → `suggested-destinations`(`destinations[]`·`indicativePrice`·`usualPrice`·`vibes`) → `flight` 의 sonar(`Grpc-Metadata-x-Skyscanner-*` 헤더 → 본문 `userPreferences`·`searchSessionId` → 응답 `pollingCompleted`·`bookingSessionId`·`itinerary` → `pricingOptions[].price` 의 `amount`·`unit`(`UNIT_CENTI`)·`currencyCode`, `pricingItems[].agent.rating`) 순으로 확인한다.
금액 형식이 바뀌면 `PARSE_ERROR`(`PRICE_UNREADABLE`)로 감시가 고장으로 잡지만, sonar 가 늘 null 만 주면 `SEARCH_INCOMPLETE` 라 `api-blocked` 로만 드러나니 `flight` 묶음이 사흘 확인 못 함이면 sonar 부터 본다.
