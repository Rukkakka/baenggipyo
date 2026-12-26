# 네이버 항공권 개발 가이드

[CLI 사용법](../../naver.md) · [개발 환경·검증](../README.md) · [공통 아키텍처](../architecture.md) · [provider 작성 규약](../provider-conventions.md) · [출력 계약](../output-contract.md) · [코드 형식](../code-style.md)

공통 규약에 없는, 네이버 항공권(flight.naver.com)에만 있는 구현과 예외를 적는다.

> **상태: 구현 완료 (2026-10-11).** 아래 사실은 flight.naver.com 의 JS 번들(빌드 `AKgbJRSghI-_MvY-JjFe3`)을 읽고 실제로 호출해
> 확인했다. 모두 로그인 없이 된다. `getOtaList` 의 예약 URL 서명(`bookingUrlSig`)은 빌드 `swr8J1MDciPCR0aSd9q7C` 에서 확인했다 (2026-10-30).

## 명령과 요청 흐름

| CLI 명령 | 주요 경로 | service 파일 (`service/` 아래) |
| --- | --- | --- |
| `search airports` | GraphQL `autocompleteLocations` 1회 | `airport.py` |
| `search flights` (편도·왕복·다구간) | 공항 해석(입력마다 `autocompleteLocations` 1회) → `route_kind` 로 국제선·국내선 가름 → `bookingPartners`(하루 한 번, 아래 판매처 이름) → `searchFlights` SSE 1회 (끝까지 읽음) | `airport.py` → `flight/search.py` |
| `search flights` (국내선 편도·왕복) | 공항 해석 → `bookingPartners`(하루 한 번) → `/flight/domestic/searchFlights` SSE 1회(가는 편), 왕복이면 캐시 조회 1회(오는 편). 같은 날 왕복의 처음 검색은 받은 가는 편으로 가장 이른 도착이 정해지지 않으면 가는 편 캐시 조회 1회(출발시각순 50편) 더 | `airport.py` → `domestic/search.py` |
| `flight` | `searchFlights` 캐시 조회(`selectedItineraries`) 1회 → GraphQL `getOtaList` 1회 → 출력한 판매처마다 `getPriceTransparency` 1회 (조회 주소가 있는 곳만, 같은 판매처·주소는 1회). 캐시가 만료됐으면 새 검색 1회 + 캐시 조회 1회 더 | `flight/detail.py` (판매처 운임 조건은 `flight/fare_rules.py`) |
| `flight` (국내선 편 1~2개, ID 가 `D-` 로 시작) | `bookingPartners`(하루 한 번) → 편마다 국내선 캐시 조회 1회(만료면 새 검색) → GraphQL `bookingOptions`(DOMESTIC) 1회 | `domestic/detail.py` |
| `calendar` (달·`--depart`·`--anytime`) | 공항 해석 2회 → GraphQL `minPricesByDate` 1회 (세 방식 모두 요청 하나, 변수만 다르다) | `airport.py` → `calendar/calendar.py` |
| `search destinations` | 공항 해석 1회 → GraphQL `minPricesByDestination` 1회 (`size` 없이 전부) | `airport.py` → `explore/explore.py` |
| `price-trend` (국제선만) | 공항 해석(입력마다 1회) → GraphQL `priceGraph` 1회 (사이트 오퍼레이션 `GET_PRICE_GRAPH`) | `airport.py` → `price_graph/price_graph.py` |

국내선 편 ID 는 `D-<성인><소아><유아>-<Y|C|A>-…` 이고 조건 칸은 검색에 쓴 좌석이다. 좌석 전체로 찾았으면(국내선 기본) `A`, `--cabin` 으로 찾았으면 `Y`·`C` 다. 편의 좌석 등급은 ID 끝 글자(`.L`·`.C` 등)에 있어, 같은 좌석 전체 검색의 비즈니스석 가는 편과 일반석 오는 편도 같은 검색으로 읽혀 함께 `flight` 에 넣을 수 있다.

국내선은 국제선과 다른 API 와 화면 구조를 쓴다 (아래 [국내선](#국내선-flightdomesticsearchflights)). 처음에는 범위 밖으로 뒀다가 2026-10-11 에 구현했다.
모든 구간의 출발·도착이 국내(`autocompleteLocations` 의 `isDomestic: true`)면 국내선이고, 국내선 다구간과 국내·국제가 섞인 노선은 요청 전에
`ROUTE_NOT_SUPPORTED` 로 막는다 (`service/airport.py` `route_kind`).

## 소스 고유 구현

### 호스트와 헤더

- API 는 `https://flight-api.naver.com` 하나다 (`/api/runtime-config` 의 `api.flight`). 예전 실험의 `airline-api.naver.com/graphql`
  `internationalList` 쿼리와 `flight-api.naver.com/graphql` `airportAutocomplete` 쿼리는 사라졌다.
- **요청은 첫 화면 `https://flight.naver.com/` 을 연 브라우저 안의 `fetch` 로 보낸다** ([브라우저 요청](../architecture.md#브라우저-요청)).
  브라우저 `User-Agent` 와 `Accept-Language` 가 둘 다 없으면 경로·본문과 상관없이 본문 없는 500(`content-length: 0`)이 온다 (`GET /` 포함, 2026-10-11 실측).
  그래서 `User-Agent`·`Accept-Language`·`Origin`·`Referer`·쿠키는 브라우저가 늘 붙이고 `base_header` 에는 넣지 않는다. 실측(2026-11-24, 첫 화면을 연 페이지에서 `fetch`):
  이 헤더들을 따로 넣지 않아도 GraphQL 은 200, 검색 SSE 는 201 로 응답 모델에 맞는 본문이 온다.
- **웹이 붙이는 헤더만 넣는다.** GraphQL 은 `Accept: */*`(`base_header`), 검색 SSE 는 `Accept: text/event-stream` 이다. 웹이 GraphQL 요청에 붙이는 추적용 `traceparent` 는
  넣지 않는다 (없어도 200·201 이다, 2026-11-24).
- **API 호스트가 첫 화면과 다른 출처다.** 웹은 `credentials: 'include'` 로 `NNB`·`NAC` 등 쿠키를 싣는다. `browser_fetch_credentials = 'include'` 로 웹과 같게 보낸다 (기본
  `same-origin` 이면 쿠키가 안 실리지만 그래도 200 이다). 브라우저가 보내는 CORS 사전 요청(OPTIONS)에는 서버가 204 와 `access-control-allow-credentials: true`,
  `allow-origin: https://flight.naver.com` 으로 답한다.
- **첫 화면과 `NNB` 쿠키.** 첫 화면이 열리면 1초 안에 `NNB` 쿠키가 생긴다 (2026-11-24 실측). 그래서 준비 쿠키로 `NNB` 를 두고 최대 5초 기다린다 (`browser_ready_cookie`).
  첫 화면은 `flight-api.naver.com` 에 `POST /graphql`(`searchHistories`) 2번과 사전 요청 2번을 스스로 보낸다. 쿠키는 `<state_dir>/browser/naver.json` 에 남겨 30분 안이면
  다음 명령이 첫 화면을 다시 열지 않고 남긴 쿠키로 빈 페이지를 띄워 바로 요청한다. 첫 화면을 여는 동안 이미지·글꼴·스타일시트는 받지 않는다. 다른 설정은 기본값이다.
- GraphQL 은 `POST /graphql` 이다. 인트로스펙션은 막혀 있어(`GRAPHQL_VALIDATION_FAILED`) 쿼리 문자열은 번들에 든 것을 그대로 쓴다.
  잘못된 변수는 HTTP 200 + `errors[].extensions.code: BAD_USER_INPUT` 로 온다 (예: `DeviceType` 에 `pc` 를 주면 실패, `PC` 가 맞다).

### 항공권 검색 (`searchFlights`)

- `POST /flight/international/searchFlights`, `Accept: text/event-stream`. 응답은 201 + SSE 이고 `data:` 한 줄이 이벤트 하나다.
- **이벤트마다 그때까지의 결과 전체(누적 스냅숏)** 가 온다. 판매처(파트너) 하나가 끝날 때마다 이벤트가 하나씩 오고
  (`status.completedPartnerCount` / `requestedPartnerCount`, 실측 20곳), 마지막 이벤트에 `status.isCompleted: true` 다.
  마지막 이벤트만 쓰면 된다. 편도 ICN→NRT 9초, 왕복 SEL↔TYO 17초.
- **스트림은 끝까지 읽어야 한다.** 첫 이벤트만 받고 끊으면 서버가 검색을 버려, 바로 뒤 캐시 조회가 `isExpired: true` 다.
  이벤트 간격은 길어야 5초였다 (ICN→NRT 20곳, 2026-10-11). 그래도 다음 이벤트가 읽기 시간 상한(client `timeout` 20초) 안에 오지 않거나
  전체 60초가 지나면 받은 마지막 이벤트로 끝내고(`isCompleted: false`) `notes` 로 알린다 (`core/browser/fetch.py` 의 `FETCH_SCRIPT`). 60초는 스트림이 열린 뒤, 곧 응답 헤더가 브라우저에 온
  때부터 잰다.
  요청 제한 훅이 슬롯을 기다린 시간까지 세면 앞 명령 때문에 검색이 잘린다 (2026-10-12 실측: 슬롯 대기 55초 뒤 ICN↔NRT 왕복이 판매처 12/20곳에서
  끊겼고, 고친 뒤 같은 조건에서 끝까지 받았다).
  받은 이벤트를 남기는 것은 이 두 시간 상한뿐이다. 읽다 연결이 끊긴 것 같은 다른 전송 오류는 받은 이벤트를 쓰지 않고 전송 오류로 올려 `naver_retry` 로 검색을 한 번 더
  한다. 늦은 판매처는 다시 해도 늦지만 끊긴 연결은 대개 일시적이라 다시 하면 끝까지 받기 때문이다 (일부러 그렇게 둔다, 2026-10-11 리뷰).
  끊는 순간 서버가 검색을 버리는 것도 확인했다: 새 검색을 2초에 끊으면(판매처 11/20곳) 그 version 의 캐시 조회가 `isExpired` 였다 (ICN→OKA 12/4).
- 응답이 크다. 이벤트마다 항공편 목록(`itineraries`)을 통째로 다시 보내기 때문이다. 편도 `limit: 200` 은 이벤트 20개 27MB,
  왕복 `limit: 20` 은 4.9MB 였다. `limit` 은 운임 묶음(`fareMappings`) 수만 줄이고 `itineraries` 는 그대로다. 웹 화면의 국제선 검색 한 번은 이벤트 20개(0.9~5.6초에
  걸쳐 최대 1초 간격), 디코드한 전체 약 30MB 이고 마지막 이벤트가 약 270만 자였다 (2026-11-24 실측). 이 본문을 파이썬으로 모두 옮기지 않으려고 스트림은 **브라우저 안에서**
  줄(`'\n'`) 단위로 읽어 마지막 `data:` 줄 하나만 넘긴다 (`STREAM_SECONDS_EXTENSION`, [스트림 모드](../architecture.md#브라우저-요청)). 파이썬 `iter_lines`
  (`api/stream.py`)는 그 한 줄을 받아 다시 가르는데, httpx 가 `str.splitlines` 처럼 U+2028·U+2029·U+0085 에서도 줄을 갈라 JSON 문자열 값에 그런 문자가 있으면 `data:` 줄이
  잘린다. 네이버 응답에는 없어 그대로 둔다 (2026-11-01 검색 원문 약 1,400만 자에 0개). 2xx 가 아닌 응답은 스트림으로 읽지 않고 본문 전체를 에러에 싣는다.
- 본문을 끝까지 읽은 뒤 캐시 조회(`initialRequest: false`, `version`)는 0.13초에 이벤트 1개가 만료 없이 온다 (2026-11-24 실측).
- 요청 본문 (번들의 zod 스키마):

  | 필드 | 값 |
  | --- | --- |
  | `tripType` | `OW`·`RT`·`MD`(다구간) |
  | `device` | `pc`·`mobile` |
  | `seatClass` | `Y`(일반석)·`P`(프리미엄일반석)·`C`(비즈니스석)·`F`(일등석) |
  | `adultCount`·`childCount`·`infantCount` | 0 이상 정수 |
  | `isNonstop` | 직항만 |
  | `itineraries[]` | `departureLocationCode`·`arrivalLocationCode`(IATA), `departureLocationType`·`arrivalLocationType`(`airport`·`city`), `departureDate`(`YYYYMMDD`) |
  | `openReturnDays` | 0 |
  | `initialRequest` | 새 검색이면 `true`, 캐시 조회면 `false` + `version`(`status.__v`). `version` 을 빼면 그 조건의 가장 새 캐시 ([캐시 version](#판매처별-가격-flight)) |
  | `flightFilter` | `{filter: {...}, limit, skip, sort: {키: 1 또는 -1}}`. 필터 키: `airlines`, `departureAirports`, `arrivalAirports`, `departureTime`, `fareTypes`, `flightDurationSeconds`, `viaCount`, `minFare: {min, max}`, `isSameAirlines`, `selectedItineraries` 등 |

  정렬 키는 번들에 `adultMinFare`(가격)·`departureTime`·`returnTime`·`departureDurationSecond`(소요 시간)가 보인다. baenggipyo 가 쓰는
  `adultMinFare`·`departureTime`·`departureDurationSecond` 는 서버가 적용한다 (2026-10-11 ICN→NRT 실측: 출발 시각순, 소요 시간순이고
  소요 시간이 같으면 가격순). 그래서 출발시각·소요시간 정렬은 받은 순서를 그대로 쓰고 다시 확인하지 않는다.
  오는 편 정렬 `returnTime`·`returnDurationSecond` 도 서버가 적용한다 (2026-12-05 인천↔나리타: `returnTime: -1` 은 오는 편 출발 20:25·20:00·13:00 늦은 순, `1` 은 07:10 … 이른 순,
  `returnDurationSecond: 1` 은 12건 모두 오는 편 9000초(그 검색의 최단)). 정렬 값의 방향은 `1` 오름·`-1` 내림이라 `--desc` 는 값에 `-1` 을 곱해 보낸다 (`adultMinFare: -1` 은 6,277,200·3,564,500 … 높은 순).
- **경유 횟수·소요시간·가격대·같은 항공사 필터** (`--stop`·`--duration-max`·`--price-min`·`--price-max`·`--same-airline`, 국제선만, 2026-12-05 실측): `viaCount` 는 경유 횟수 목록(0·1·2, 2 는 2회 이상)이고
  응답 `segments[].hiddenStops` 의 경유도 센다 (인천→아디스아바바 12-17 `--stop 1` 30건 모두 `stops 1`, `--stop 0,1` 은 0 과 1 만, `--stop 2` 는 2 와 3). `flightDurationSeconds` 는 구간마다 상한 초 목록이고(구간 수만큼 같은 값),
  `minFare: {min, max}` 는 성인 1인 모든 결제수단 운임 기준이며 한쪽만 보내도 된다. `isSameAirlines: true` 는 모든 구간의 항공사가 같은 항공권만 남기고 편도에도 걸린다 (인천→아디스아바바 40건 모두 한 항공사, 필터 없이는 40건 중 11건이 여러 항공사).
  인천↔나리타 `--duration-max 2.5 --price-min 480000 --price-max 600000 --same-airline --sort 오는편출발시각 --desc` 2건 모두 조건 안이었다. 다구간에도 걸린다 (2026-12-09 인천→나리타 01-15·나리타→방콕 01-20·방콕→인천 01-25 `--same-airline` 40건 모두 세 구간이 한 항공사, 필터 없이는 40건 중 3건이 여러 항공사). 준 조건만 보내고 항공권 ID 에는 담지 않는다 (`flight` 는 조건 없이 모든 판매처를 본다).
  **`minFare.max` 는 판매처 운임도 거른다**: 상한을 걸면 서버가 항공권을 고를 뿐 아니라 항공권 안에서 상한을 넘는 판매처 운임도 빼고 준다. 인천↔나리타 `--price-max 480000` 은 판매처 23곳이던 항공권을 `seller_count 1` 로 주었고,
  `--card` 와 함께면 모든 결제수단 운임(499,200원)이 빠지고 카드 할인 운임(475,000원)만 남아 대표 가격 `null`·`card_discount_price_per_adult_krw: 475000` 인 항공권이 왔다 (`flight <id> --card` 로는 499,200원부터 모든 판매처가 나온다).
  하한은 항공권만 고른다 (`--price-min 476000`: 최저가가 그 아래인 항공권이 빠지고 남은 항공권의 판매처 수는 그대로). 그래서 상한을 걸고 결과가 있으면 `notes` 로 `seller_count` 가 상한 안의 판매처 수라고 알리고, 카드 할인만 있는 항공권이 있으면 그 안내를 따로 낸다.
  웹도 같다 (2026-12-09 인천→나리타 2027-01-15): 가격 슬라이더를 18만~19만으로 두면 웹이 `searchFlights` 에 `minFare: {min: 183300, max: 190000}` 을 보내고, 결과 카드를 펼친 결제수단별 운임도
  모두 19만 원 안이다. 상세 화면 주소에도 `minFare`·`maxFare` 가 따라가 RS267 의 "성인/모든 결제수단" 판매사가 3곳(185,077~185,864원)만 나왔고, 같은 때 `--price-max 190000` 의
  `seller_count` 도 3 이었다 (상한 없이는 19곳). `flight` 는 조건 없이 모든 판매처를 내 웹에서 상한 없이 상세를 연 것과 같다.
- **배지(`tags`)**: 운임 묶음 `fareMappings[].curation` 코드를 웹 결과 카드 번들(`intl_[...routes]`)의 그리는 순서대로 라벨로 바꾼다: `TOP_BOOKING` 예약 많은, `TOP_CLICK` 많이 찾는, `MIN_PRICE` 최저가, `NONSTOP_MIN_PRICE` 직항 최저가(`MIN_PRICE` 가 없을 때만), `MIN_DURATION` 최단 비행시간.
  모르는 코드는 그리지 않는다. 배지가 있을 때만 키가 있다 (2026-12-05 인천↔나리타 검색 50건 중 1건 `['많이 찾는', '최저가', '최단 비행시간']`). `flight`·국내선에는 없다.
- **숨은 경유(`segments[].hiddenStops`)**: 한 구간(같은 편명) 안에서 비행기를 갈아타지 않고 내렸다 뜨는 경유다 (`airportCode`, `duration` 초). 웹은 "경유 N" 에 센다. 전에는 구간 수 - 1 로 세어 웹보다 적었다
  (인천→아디스아바바 2026-12-17: MH39+MH5973 이 웹 "경유 2" 인데 `stops: 1`·`['KUL']` → 지금 `stops: 2`·`['KUL', 'SIN']`. 그날 50건 중 4건, 다른 때 164개 여정 중 11개). 그래서 `stops`·`stopover_airports` 는 구간의 숨은 경유와 구간 사이 도착 공항을 지나는 순서로 이어 세고,
  구간에 `technical_stops: [{airport, duration_minutes}]` 로 낸다 (있을 때만 키, 요약에서도 남는다). 공항·시간을 비워 주면 `null` 이고 횟수에는 센다 (실측에는 없었다). 서버가 거른 결과는 다시 거르지 않는다.
  - **`--direct`(`isNonstop: true`)는 숨은 경유가 있는 한 구간 편을 직항으로 준다** (2026-12-09 광저우→아디스아바바 2027-01-15): 조건 없이는 CZ8095 가 `hiddenStops` CSX 150분으로 와
    `stops 1`·625,000원·판매처 15곳인데, `isNonstop` 으로 물으면 같은 편이 `hiddenStops` 없이 `stops 0`·719,000원·판매처 4곳으로 온다 (여정 ID 셋째 칸이 0 대신 1, 다른 검색이다).
    웹도 같은 날 "직항만"(`isDirect=true`) 화면에서 이 편을 "직항, 16시간 30분" 으로, 조건 없는 화면에서 "경유 1" 로 그려 baenggipyo 와 같다. `viaCount: [0]`(`--stop 0`)은 이 편을 빼고 ET607 만 준다.
    웹과 같으니 `--direct` 를 `viaCount` 로 바꾸거나 다시 거르지 않고, 사용자 문서에 `--stop 0` 을 안내한다.
  - **`calendar`·`search destinations` 의 `stops` 는 서버 요약 값이라 숨은 경유를 세지 않는 것으로 보인다** (2026-12-09): 인천→아디스아바바 달력 2027-01-17 이 CZ 766,300원·`stops 1` 인데, 그날
    검색의 CZ 항공권 중 그 가격대는 CZ3062+CZ8095(CSX 숨은 경유, 806,000원·`stops 2`)뿐이었다 (달력 값은 지난 검색에서 모은 값이라 단정은 못 한다). 웹 달력 칸은 가격만 그리고,
    "추천일정" 탭이 이 서버 값을 "경유N회"·"직항" 으로 그려 baenggipyo 와 같다. `search destinations` 는 아디스아바바가 소요시간 24시간 상한 밖이라 보지 못했지만 같은 요약 값(`stops`)을 쓴다.
- **출발 시각 필터**(`--depart-time`·`--return-time`): `filter.departureTime` 은 구간마다 출발 시각 칸 이름 목록이다
  (`[["06:00-09:00", "09:00-12:00"], []]`, 빈 목록은 그 구간을 거르지 않는다). 칸은 사이트 `_app` 번들의 출발시각 필터와 같은 `00:00-06:00`·
  `06:00-09:00`·`09:00-12:00`·`12:00-15:00`·`15:00-18:00`·`18:00-21:00`·`21:00-24:00` 이라 CLI 경계도 이 칸에 맞춘다
  (`core.flight.DEPART_HOUR_BOUNDARIES`, 칸 이름은 `service.common.search.hour_slots`). 2026-10-21 실측: ICN→NRT 11/15 06~12시 50건이 모두 06:10~11:20,
  ICN↔TYO 왕복 가는 편 06~12시·오는 편 18~24시 10건이 07:30~08:10·18:45~20:00, 가는 편만 걸면 오는 편은 10:55~14:00 로 걸리지 않았다.
- 마지막 이벤트 구조: `uniqueId`, `isExpired`, `status`, `itineraries[]`, `fareMappings[]`, `popularFlights[]`. 새 검색·캐시 조회·만료된 캐시
  조회 모두 `status` 가 오고 국내선 검색도 그렇다 (2026-10-17 실측). 그래서 `status`·`isExpired` 가 둘 다 없는 마지막 이벤트는 에러 본문 같은 것으로 보고
  `PARSE_ERROR` 로 낸다 (`_search_event`). 응답 모델은 필드가 모두 선택이라 그대로 검증하면 결과 0건인 정상 검색이 된다.
  - `status`: `searchKey`(검색 조건에서 만든 키, 예 `OWY100PN20261115ICNANRTA`), `__v`, `expireAt`(검색 뒤 15분), `airlinesCodeMap`(코드 →
    한국어 이름), `airportsCodeMap`, `fareTypesCodeMap`(운임 종류 코드 → 이름·분류), `lowestFare`, `priceRange`.
  - `itineraries[]`: 한 방향 여정 하나. `itineraryId`(예 `20261115ICNNRTZE0605`, 경유는 `+` 로 이음), `sequence`(1 = 가는 편, 2 = 오는 편),
    `duration`(초), `segments[]` — `departure`·`arrival`(`airportCode`, 현지 시각 `dateTime` `YYYYMMDDHHmm`), `marketingCarrier`·
    `operatingCarrier`(`airlineCode`, `flightNumber`), `flightDuration`·`groundDuration`(초), `aircraftCode`(기종. 이름 `Airbus A321` 과 IATA 기종
    코드 `738` 이 섞여 오고, 모르면 빈 문자열이라 `null` 로 바꾼다. 2026-10-15 ICN→KIX 10편 중 5편이 빈 문자열).
  - `fareMappings[]`: 항공권 하나(여정 조합)의 운임 목록. `itineraryIds` 는 여정 ID 를 `-` 로 이은 것이다 (왕복 예
    `20261115ICNNRTET0672-20261120NRTICNET0673`). 이 값을 항공권 ID 로 쓴다. `fares[]` 는 판매처 × 운임 종류마다 하나:
    `partnerCode`(판매처), `fareType`, `adult`·`child`·`infant` 의 `totalFare`·`tax`·`qCharge`, `baggageFeeType`(`FREE`·`CHARGE`·`PARTIAL`·`UNKNOWN`. `PARTIAL`(일부 유료)도 웹은 "위탁수하물 불포함" 이라 `baggage_included: false` 다),
    `isConfirmed`, `reservationUrl`.
- **운임 종류(`fareType`)에 카드 할인이 섞인다.** `A01` 은 "성인/모든 결제수단", `A01/Bxx` 는 특정 카드·간편결제 할인
  (`A01/B80` "현대 M2/M3 Edition2(이용실적 충족시)" 처럼 조건부도 있음), `A07` 은 장애인 운임이다. 사이트의 최저가 표시(`lowestFare.direct`)
  는 카드 실적 할인가였다 (ICN→NRT 11/15: 164,790원, `A01` 최저 172,238원). 실측 175개 묶음 모두 `A01` 운임이 있었다.
  **대표 가격은 `A01`(모든 결제수단) 최저가다** (2026-10-11 결정, 이벤트 할인 반영은 아래). 조건이 붙은 가격을 대표 가격으로 쓰지 않는다. 카드·간편결제 할인 최저가는
  네이버 전용 필드로 함께 준다 (`NaverItinerary`): `card_discount_price_per_adult_krw`(1인), `card_discount_name`(`fareTypesCodeMap` 의 이름, 예 "현대
  M2/M3 Edition2(이용실적 충족시)"), `card_discount_category`(예 "신용카드(실적충족/청구할인)"). `A01` 보다 싼 할인 운임이 없으면 세 키를 뺀다
  (해당 없음). 장애인 운임(`A07`) 같은 대상 제한 운임은 어느 쪽에도 쓰지 않는다.
  카드 할인 운임은 요청의 `flightFilter.filter.hasCardBenefit` 가 켜졌을 때만 온다. 기본은 `false`(웹의 '카드혜택 끔')라 카드 운임이 오지 않고 `card_discount_*` 키도
  없다. `--card` 가 `true` 로 보낸다 (웹 기본). 웹은 키를 빼지 않고 늘 넣어 보내며 기본이 `true` 다 (2026-11-28 웹 대조: `_app` 번들 `hasCardBenefitFilter` 기본 true, 662 청크 `hasCardBenefit:D`, 새 프로필 결과 화면에서 카드혜택 체크됨). 2026-11-27 ICN↔NRT 실측: 켜면 40건 모두 카드 할인 운임이 있었고, 끄면 0건이었다.
- **이벤트 할인(`promotionTotalFare`)**: 승객 유형 운임(`adult`·`child`·`infant`)마다 `totalFare`(정가) 옆에 `promotionTotalFare` 가 올 수 있다 (웹의 'N만원 할인').
  웹 번들 함수와 같이 할인가가 0 보다 크면 할인가, 아니면 정가를 쓴다 (`_shown_fare`). 합계는 승객 유형별 1인 운임 × 수의 합이다. 대표 가격·`offers` 는 이 값이고,
  정가는 `totalFare` 그대로 `regular_*` 로 낸다 (`regular_fields`, 할인이 있는 항공권만. `--full`).
- 검색 결과의 `reservationUrl` 은 늘 빈 문자열이다 (7,830개 모두). 예약 링크는 아래 캐시 조회에서 채워진다.
- **발권 전용 항공사 편은 운항 항공사를 알 수 없다.** 코드셰어 편은 `operatingCarrier` 로 운항 항공사를 알려 주지만(`KE5721` → `OZ`), `H1`(한 에어
  시스템, 다른 항공사 편을 대신 발권하는 코드)은 `operatingCarrier` 도 H1 자신이다. 2026-11-06 ICN↔OSA 왕복 응답의 H1 6편은 모두 제주항공 편과
  공항·출발·도착 시각이 같았다 (`H19859` = `7C1392` 등). 같은 응답에 다른 항공사끼리 시각이 우연히 같은 편도 4쌍 있어(`7C1391`·`LJ313` 08:05→09:50 등)
  시각으로 같은 편을 판정할 수 없다. [소스의 분류를 다시 판정하지 않는](../provider-conventions.md#서버-필터와-클라이언트-후처리) 규칙대로 출력은 받은
  그대로 두고, 에이전트에게는 `docs/llm.md` 네이버 절과 `docs/naver.md` `search flights` 절로 알린다.
  - 그래서 H1 편은 운항 항공사가 판매 항공사와 같아 `operating_airline*` 키가 빠진다 (해당 없음). 실제로는 모르는 값이지만 `null`(모름)로 바꾸지
    않는다. 바꾸려면 발권 전용 항공사 목록을 코드에 두고 소스가 준 운항 항공사를 다른 기준으로 다시 판정해야 하는데, 목록은 따로 관리해야 하고
    빠뜨린 코드는 틀린 채로 남는다 (2026-11-06 결정). 에이전트 안내는 목록이 아니라 `H1` 을 예로 든 개념으로 적는다.

### 판매처별 가격 (`flight`)

1. 같은 검색 본문에 `initialRequest: false`, `version: <status.__v>`, `flightFilter.filter.selectedItineraries: [<여정 ID…>]` 를 넣어 다시
   부른다. 서버 캐시에서 바로(0초) 이벤트 하나가 오고, 그 항공권의 `fares[]` 에 `reservationUrl` 이 채워진다 (실측 118개).
   캐시가 없거나 만료됐으면 `isExpired: true` 와 빈 결과가 바로 온다 → 검색을 처음부터 다시 한다. 캐시 키는 검색 조건이라 다른 프로세스에서
   만든 검색도 15분 안이면 같은 조건으로 찾을 수 있다. 그래서 `flight` 의 ID 에는 검색 조건(여정·좌석·승객)을 함께 담아야 한다.
   - **캐시 version**: 서버는 같은 조건의 새 검색마다 `status.__v` 를 올리고 version 별 캐시를 따로 두어 각각 약 15분 뒤 지운다. 다른 사용자도 찾는 노선은
     version 0 캐시가 먼저 사라져, version 0 으로 물으면 방금 검색했어도 `isExpired` 가 온다 (ICN→NRT 11/15: v0 만료, v1·v2 있음, 생략하면 v2.
     김포↔제주 12/20: v0·v1 있음, 생략하면 v1. 2026-10-11 실측). 전에는 `flight` 가 version 0 으로 물어 매번 다시 검색하고 '만료' 를 알렸다. 그래서 국제선·
     국내선 `flight` 의 첫 캐시 조회는 version 을 빼 가장 새 캐시를 받는다 (`CACHE_LATEST_VERSION`). 같은 검색 안에서 잇는 조회(국내선 오는 편, 다시 검색한
     뒤의 조회)는 그 검색이 준 version 을 쓰고, `__v` 가 빠졌으면 version 0 이 아니라 생략(가장 새 캐시)으로 묻는다 (김포→제주 11/20 이 v32 일 때 v0 은
     `isExpired`, 생략하면 v32, 2026-10-11 실측).
   - **version 을 빼고 물을 때**: 캐시가 아직 없는 조건이면 만료가 아니라 서버가 그 자리에서 검색해 끝난 결과를 준다 (ICN→UBJ 2027-03-10: 4.1초, v0,
     판매처 20/20). 다른 사람이 돌리는 검색이 진행 중이면 그 검색이 끝날 때까지 이어 보낸다 (ICN→FUK 12/3: 새 검색 3초 뒤 물어 5.2초 뒤 완료,
     2026-10-11 실측). 그래서 이 조회가 덜 끝난 결과(`isCompleted: false`)를 주는 것은 시간 상한(60초)에 끊겼을 때뿐이다.
     검색 15분이 지난 뒤도 같다. ICN→KIX 11/25 를 검색하고 16분 20초 뒤 `flight` 를 부르니 `isExpired` 없이 6초 만에 결과가 와(가격 같음) 만료 `notes`
     가 붙지 않았다 (2026-11-01). 그래서 `get_flight` 의 만료 뒤 다시 검색은 거의 쓰이지 않고, 사용자 문서도 대개 알리지 않는다고 적는다.
     끊긴 결과에서 그 항공권을 찾으면 응답한 판매처의 운임만 담겨 있다. 매진이 아니니 그대로 내되 `notes` 로 알린다 (다시 검색이 끊긴 것도, 국내선
     `flight` 도 같다).
   - **검색 미완료**: 다시 묻는 검색이 시간 상한에 끊겨 그 항공권이 없거나 캐시가 만료로 오면 매진으로 단정하지 않고 `SearchIncompleteError`
     (`UPSTREAM_ERROR`, `reason: SEARCH_INCOMPLETE`)로 낸다. `FARE_UNAVAILABLE` 의 hint(후보에서 빼라)를 따르면 아직 파는 항공권을 버리기 때문이다
     (ICN→TAK 2027-03-03 을 1초에 끊어 판매처 1/20곳 → 캐시 `isExpired` → `SEARCH_INCOMPLETE` 확인, 2026-10-11). 국내선 `_find_flight` 도 같다
     (`isComplete: false` 인 응답에 편이 없을 때).
   - 같은 조건으로 새 검색을 곧바로 거듭 보냈을 때 500 이 오고, 몇 분 동안 다른 국내선 조건도 500 이었다 (2026-10-11 21:20 쯤, 한 번 관찰). 검증할 때 같은
     조건의 새 검색을 연달아 보내지 않는다.
2. GraphQL `getOtaList`(`bookingOptions(input: {…, searchType: INTERNATIONAL})`) 에 `searchParams`(`itinerary[]`, `person`, `trip`,
   `fareType`), `otaFares[]`(`otaId`=`partnerCode`, `fare`, `fareType`, `bookingUrl`=`reservationUrl`, `bookingUrlSig`=`reservationUrlSig`),
   `device: PC`, `scheduleIds`, `curations`, `isFareLoadCompleted` 를 넣으면 판매처 이름(`expName`)·순위·`bookingUrl`·`redirectUrl` 이 온다.
   `reservationUrl` 을 비운 채로 보내거나 `bookingUrlSig` 를 빼면 에러 없이 빈 목록이 온다. 서명은 2026-10-29 부터 필요해졌다 (ICN→NRT 운임 122개:
   빼면 0곳, 넣으면 122곳, 2026-10-30). 사이트는 `adult.gradeMemberFare`(회원 등급 운임)에 예약 URL 이 있으면 그 URL·서명을 쓰지만, 로그인 없는
   캐시 조회에는 그 값이 없었다 (운임 122개 중 0개).
   - `bookingUrl` 은 네이버 클릭 추적 링크(`tivan.naver.com/fotac/…`), `redirectUrl` 은 판매처 랜딩 URL 이고 둘 다 검색 요청 ID·시각이 들어 있다.
     `bookingUrl` 은 경로 전체가 불투명한 값이라 뗄 수 있는 토큰이 없고, 열면 판매처로 307 리디렉트된다. 사이트가 판매처로 넘기는 링크라
     `offers[].url` 로 그대로 낸다 ([내보내지 않는 정보](../output-contract.md#내보내지-않는-정보)의 `url` 예외). 검색 캐시(15분)가 지난 뒤에도
     열린다 (발급 17분 뒤에도 같은 판매처로 307, 2026-10-11 ICN→NRT 와이페이모어). 더 긴 시간은 재지 않았다.
   - 응답에 판매처 연락처(`csInfo`)·사업자 정보가 있지만 내보내지 않는다.
3. **결제당일 무료취소 표시**: `getOtaList` 의 `otaList` 에 `refundPolicy(searchType: INTERNATIONAL){isFreeSameDayRefundable}` 를 더해 받는다 (국내선은 `combined`·`otaList` 둘 다 `refundPolicy(searchType: DOMESTIC)`). 웹 국제선 상세 번들(`nm`)은 이 값과 검색 운임(`fares[]`)의 `isFreeSameDayRefundable` 가 모두 참일 때만 "결제당일 무료취소" 를 단다. 출력 `same_day_free_cancel: true` 는 같은 조건이고(`same_day_free_cancel`), 아니면 키가 없다. 국내선은 판매처 `refundPolicy` 가 참이고 그 운임이 파는 편의 좌석이 환불불가 특가석(`NON_REFUNDABLE_SEAT_CLASS` = `NR`)이 아닐 때다. 판매처 한 곳이 모든 편을 파는 운임은 고른 편 모두, 따로 예약하는 조합 줄은 `combined_fares`·`flights` 를 순서대로 묶은 판매처 코드→좌석 표로 그 줄의 편을 판정하고 표에 없으면 키가 없다. `NR` 은 웹 `_app` 청크(모듈 11054)의 enum `NON_REFUNDABLE="NR"` 로 확인했다 (2026-12-01). 요청은 늘지 않는다 (같은 쿼리에 필드만 더했다). 덤 칸이라 그 칸만의 GraphQL 부분 에러(`errors[].path` 에 `refundPolicy`, `data` 는 옴)는 명령을 실패시키지 않는다 (`unwrap_ota_list`): 판매처 목록을 그대로 쓰고 `same_day_free_cancel` 을 빼며 `결제당일 무료취소 표시를 받지 못해 same_day_free_cancel 없이 냈습니다` 로 알린다. `path` 가 없거나 다른 칸 에러가 섞이면 전처럼 `UPSTREAM_ERROR` 다 (2026-12-05 리뷰. 이 부분 에러는 실측에서 본 적이 없고 GraphQL 표준 모양으로 다룬다).
4. **판매처 운임 조건**(국제선, 사이트 오퍼레이션 `getPriceTransparency`, 루트 필드 `priceTransparency`, action id `price_transparency`): 변수는 검색 운임(`fares[]`)의 `priceTransparencyUrl`·`priceTransparencyUrlSig` 와 판매처 코드(`otaId`)다. 응답의 `tag`(위탁·기내 수하물 `checked`·`cabin` 의 `identified`·`available`·`quantity`·`weight`, 환불·변경 `cancel`·`change` 의 `identified`·`available`·`isFeeNeeded`, `isMileageAvailable`, `isSeatSelectionAvailable`. 이 둘은 참일 때만 낸다: 웹도 참일 때만 태그를 그리고, 2026-12-01 BX265 판매처 7곳 중 false 6곳은 `detail` 이 비었거나 `detail.policy.mileage`·`additionalServices` 가 null 이라 false 는 판매처가 알리지 않은 것이다)와 `detail`(상세규정)을 읽는다. 웹은 `detail` 이 비면 `tag` 가 와 있어도 아무것도 그리지 않으므로 baenggipyo 도 그때 `fare_rules` 키를 뺀다 (2026-12-01 BX265 ICN→NRT 12-17: 판매처 15곳 중 조회 주소가 있는 곳 7곳, `detail` 이 온 곳 2곳(NOL "무료 위탁수하물 1개(15kg) / 환불정보 확인필요", 내일투어). `detail` 이 빈 하나투어·롯데관광·트래블버킷·투어비스는 `tag.cancel` 이 "환불 가능·수수료 없음" 으로 와서 그대로 내면 웹에 없는 "환불가능" 이 된다). `identified` 가 참이 아니면 모름(`null`)이고, 참인데 `available`·`quantity` 중 하나라도 없으면(`available: true` 에 `quantity: null`·무게만 있어도) 웹도 "불포함" 이라 개수 0 이다. 무게는 개수가 1 이상일 때만 낸다 (웹도 그때만 무게를 그린다). 무료 기한(`cancelFeePeriod`·`changeFeePeriod`)·수수료 금액은 값을 본 적이 없어 형식을 모르고 외화일 수 있어 내지 않는다 (쿼리에서도 받지 않는다). 상세규정 표(`detail[].policy`)도 내지 않는다.
   - 출력에 나가는 판매처 운임(광고 운임 제외) 중 조회 주소가 있는 운임마다 한 번, 같은 판매처 코드·주소는 한 번이다 (`with_fare_rules`). 한 판매처의 운임마다 주소가 같은지는 확인하지 못했다. 다르면 같은 판매처를 여러 번 부르지만 상한은 출력한 운임 수(`--limit`)다.
   - 판매처 목록은 이미 받은 뒤라 조회 실패로 명령을 실패시키지 않는다. 응답 상태 오류(`HTTPStatusError`)·형식 오류·GraphQL 에러는 그 판매처·주소만 건너뛰고(`판매처 운임 N개의 조건(수하물·환불)을 받지 못해 fare_rules 없이 냈습니다`), 요청 제한·전송 오류(`TransportError`, 시간 초과 포함)·요청 제한이 아닌 `BaenggipyoError`(재시도가 첫 화면을 다시 열다 난 브라우저·첫 화면 에러)는 같은 길로 더 보내도 같아 남은 조회를 멈춘다. 건너뛰는 실패가 성공 없이 연달아 3번(`MAX_FARE_RULE_FAILURES_IN_A_ROW`)이어도 멈춘다 (서버가 계속 오류를 주면 판매처·주소 쌍 수만큼 헛요청이 나가서다, 2026-12-01 리뷰). 멈춤 안내는 `요청 제한에 닿아`/`연결 오류·시간 초과로`/`브라우저 오류로`/`조회가 연달아 실패해` + `판매처 운임 N개의 조건(수하물·환불)은 받지 못했습니다` 이고, 요청 제한이면 끝에 `(N초 뒤 다시 부르면 받을 수 있습니다)`(에러의 `retry_after_seconds`)를 붙인다. 두 안내의 N 은 출력 운임 중 그 판매처·주소가 건너뛰어졌거나 아직 묻지 않은 줄의 수다 (판매처 곳 수로 세면 한 판매처의 주소 하나만 실패해도 `fare_rules` 가 붙은 줄이 있는 판매처까지 셌다, 2026-12-05 리뷰). 0 이면 내지 않는다. 첫 화면 5xx(`EntryStatusError`)는 `HTTPStatusError` 라 건너뛰는 쪽이다. 리뷰 오탐 (2026-12-01): 환불·변경의 `identified` 참·`available` 거짓·null 을 불가로 내는 것은 웹 환불·일정변경 태그와 같다.
   - `fare_rules` 가 있는 운임의 `baggage_included` 는 위탁 수하물 개수를 따르고, 위탁 수하물을 모르면(`identified` 가 참이 아님) 검색 운임의 `baggageFeeType` 이 알려 줘도 `null` 이다. 그 운임이 대표 운임이면 맨 위 `baggage_included` 도 같은 값이다.
     웹 근거: 국제선 상세 페이지 청크(`pages/flights/international/detail/[...routes]`, 빌드 `eN60pejOGEeIP2jtKHX1f`)의 위탁 수하물 태그 함수 `nP` 는 `detail` 이 있을 때(`hasPriceTransparency = detail.length > 0`) `tag.checked.identified` 가 참이면 `available && quantity` 일 때만 "무료 위탁수하물 N개(Wkg)", 아니면 "위탁수하물 불포함", 참이 아니면 "위탁수하물 포함여부 확인필요" 를 그리고 검색 운임의 `baggageFeeType` 은 `detail` 이 없을 때만 쓴다. 기내 수하물 `nw` 도 같은 꼴이다 (2026-12-05 확인). 리뷰 오탐 (2026-12-05): 판매처가 모를 때 검색 값을 지우는 것, `available: true`·`quantity: null` 을 불포함으로 내는 것은 이 웹 동작과 같다.
5. **해외업체 표시**(국제선, `getOtaList` 의 `otaList`, 2026-12-05): 웹 상세 번들(det_809)은 판매처 유형 `otaType` 이 `GLOBAL_OTA`·`GLOBAL_AIRLINE` 이면 "해외업체" 안내를 붙이고 `isKoreanWebsite`(한국어 사이트), `isCsCenter`(한국어 고객센터 전화)·`isCsCenterEmail`(이메일)로 안내를 고른다.
   그래서 `getOtaList` 쿼리에 이 세 필드를 더했다 (참·거짓만 받고 연락처 `csInfo` 는 받지도 내지도 않는다). 출력 `offers[].overseas_seller` 는 해외업체 유형이면 `true`, 아니면 `false`, 유형을 모르면 `null` 이고 국제선에만 키가 있다 (국내선 `flight` 는 이 필드를 묻지 않아 키가 없다).
   `korean_website`·`korean_cs`(전화·이메일 중 하나라도 참이면 `true`, 둘 다 값이 없으면 `null`)는 해외업체일 때만 키가 있고 해외업체인데 값을 주지 않으면 `null` 이다. 실측(인천↔나리타 한 항공권 22곳): eDreams·트립닷컴·부킹닷컴·mytrip 은 `overseas_seller true`·`korean_website true`·`korean_cs true`,
   Kiwi.com·Gotogate 는 `korean_cs false`, 제주항공·하나투어 등 국내 16곳은 `overseas_seller false` 뿐이었다. `seller_type`(항공사·여행사)은 따로 그대로다.
   리뷰 오탐 (2026-12-05): 전화·이메일 중 한쪽이 거짓이고 다른 쪽이 `null` 일 때 `korean_cs: false` 로 내는 것은 웹과 같다. 웹 상세 번들 det_809 의 모듈 72346 이 `[isCsCenter && "전화", isCsCenterEmail && "이메일"].filter(Boolean)` 으로 `null` 을 거짓으로 보고, 둘 다 없으면 "한국어 CS 불가능" 을 그린다.
   이 세 칸과 `refundPolicy` 에서만 GraphQL 부분 에러가 나면 판매처 목록은 그대로 내고 그 값만 `null` 로 둔다 (`unwrap_ota_list` 의 `OTA_OPTIONAL_FIELDS`). 서버가 이 칸에 에러를 낸 적은 없고 응답에 에러를 넣어 태워 본 갈래다.
- 판매처 이름만 필요하면 GraphQL `bookingPartners`(변수 없음, `otaId`→`expName` 26곳)로도 된다.

### 공항 검색 (`autocompleteLocations`)

GraphQL `autocompleteLocations(airportOnly: Boolean!, query: String!)`. 결과는 `__typename` 으로 나뉜다: `SearchCity`(`cityCode`, `airports[]`),
`SearchAirport`(`airportCode`, `cityCode`), `SearchCountry`, `SearchContinent`. '도쿄' → `TYO`(NRT·HND), `NRT`, `HND`, `IBR`.
요청에 개수 칸이 없고 서버가 한 번에 10개까지만 준다 (나라 후보 포함. 2026-12-19 실측: '산'·'스'·'아'·'런던' 모두 10개, '도쿄' 4개·'서울' 5개). 그래서
`search airports` 는 받은 수가 10개(`AUTOCOMPLETE_MAX_RESULTS`)면 더 있을 수 있다고 보고 `total` 을 `null`·`has_more` 를 `true` 로 낸다.

### 날짜별 최저가 (`minPricesByDate`)

- 변수: `departureLocationCode`·`departureLocationType`, `arrivalLocationCode`·`arrivalLocationType`, `departureDate`, `groupByDepartureDate`,
  `isNonstop`, `tripType`. 사이트는 `groupByDepartureDate: false` 로 부른다.
- 편도는 `departureDate` 없이 한 번에 약 1년치를 준다 (ICN→NRT 2026-10-12 ~ 2027-10-09, 값이 있는 205일만).
- 왕복은 `departureDate` 를 주면 그날 출발의 오는 날별 행을 준다 (2026-12-05 인천→나리타 16~17행, 오는 날이 당일부터 2027-01-14 까지이고 날이 이어지지 않는다. 김포→제주 15행). `--depart` 가 이 요청이고, 변수는 `{tripType: "RT", departureDate, groupByDepartureDate: false}` 이며 `tripDays` 는 보내지 않는다. 받은 행은 모두 준 날 출발이었다.
- 선택 필드 `airlineCodes`·`stops` 를 받으면 날마다 그날 최저가 항공편의 항공사 코드와 경유 횟수가 온다 (2026-12-05 실측, `minPricesByDate` 선택 필드에 더했다. 출력 `items[].airline_codes`·`stops`).
- **전체 기간**(`--anytime`): 달 조회와 같은 요청(`groupByDepartureDate`·`tripDays` 는 `--trip-days` 에 따라)이고 받은 약 1년치를 달로 거르지 않고 싼 순으로 앞 `--limit` 개를 낸다 (2026-12-05 인천→나리타 편도 194일, 왕복 4일 309일). 출력의 `month` 는 `null` 이다. 달을 정하지 않은 `search destinations` 의 `month: null` 과 같은 표기로 맞췄다 (사용자 결정 2026-12-05. 키를 빼면 두 명령의 표기가 갈린다).
- 가는 날 조회가 비면 범위 밖의 날인지 검색이 드문 노선인지 응답으로 가릴 수 없어 두 까닭을 함께 안내한다 (2026-12-05 인천→나리타 `--depart 2028-01-09` 0일. 달 조회와 달리 서버가 준 마지막 날을 볼 행이 없다).
- 덧붙여 받는 `airlineCodes`·`stops`(어디든지는 `origin`·`airlineCodes`·`duration`)에서만 GraphQL 부분 에러가 나면 그 값을 `null` 로 두고 결과는 낸다 (`unwrap_graphql` 의 `optional_fields`). 결과 목록째 null 이면(null 이 될 수 없는 칸의 에러가 위로 올라온 것) 빈 결과가 아니라 `UPSTREAM_ERROR` 다. 서버가 이 칸에 에러를 낸 적은 없고 응답에 에러를 넣어 태워 본 갈래다.
- **실시간 가격이 아니라 최근 검색에서 모은 값이다.** 방금 검색한 날은 그 검색의 최저가(카드 할인가 포함, 164,790원)와 같았다.
  출력에 이 사실을 `notes` 로 알린다.

### 어디든지 (`minPricesByDestination`)

- 네이버에도 있다 (`/flights/everywhere/monthly/{출발}` 페이지). 변수: `departureLocationCode`, `departureMonths`(`["202611"]`), `tripType`,
  `tripDays`, `isNonstop`, `isDomestic`, `continentIds`, `countryCodes`, `price`, `size` 등. `size` 를 주지 않으면 조건에 맞는 목적지를 모두 준다 (웹과 같다. 기본 범위에서 625곳 안팎).
  웹은 늘 `duration: [1, 24]`(소요시간, 시간)·`price: [10000, 3000000]`·`isMappable: true` 를 보낸다. 빼면 24시간 넘는 목적지(란저우·시닝)와 지도에 놓을 수 없는
  목적지(베이징 다싱)가 섞인다 (서울 12월 4일 왕복 505곳 → 넣으면 379곳, 2026-11-28 실측). `isMappable` 을 빼고 `location` 을 물으면 서버가 500 을 준다.
- 결과마다 목적지 공항(`destination.airportCode`, 도시 이름), `minPrice`, `departureDate`·`returnDate`·`tripDays`, `stops`, `airlineCodes`, 출발 공항(`origin.airportCode`), `duration`(초).
  쿼리에 `origin {airportCode}`·`airlineCodes`·`duration` 을 더해 받는다 (2026-12-05 서울 출발 편도 15곳 중 ICN 13·GMP 2: 오사카 68,320원 GMP 출발 MM 105분. 2027-01 왕복 4일은 `stops` 0 이 11곳·1 이 4곳, `--direct` 는 모두 `stops 0`).
  `duration` 은 왕복이어도 한 방향 시간이다 (서울↔도쿄 왕복 9300초). 출력 `stops`·`origin_airport`·`airline_codes`·`duration_minutes` 다.
  서울 출발 11월 왕복 `size: 20` 에 국내선(제주·부산)이 섞여 왔다 → 국제선만 보려면 `isDomestic: false`.
- 가격은 달력과 같이 모은 값이다.
- `countryCodes`(`[String!]`)는 서버가 건다: 청주 출발 2027-01 4일 왕복 `["JP"]` → 24곳 모두 `JP` (2026-11-05). `--country` 가 쓴다.
  ISO 코드가 아닌 값은 에러 없이 0곳이다 (2026-11-08 인천 출발 `["UK"]` 0곳, `["GB"]` 는 LHR·LGW·GLA) → 0곳이면 `notes` 로 원인 후보를 알린다: 웹 기본 필터(소요시간 24시간 이하·가격 1만~300만 원·지도에 놓을 수 있는 목적지) 밖이거나 가격이 없는 것이고, `--country` 면 ISO 2자리인지도 확인하라고 한다 (2026-11-28 인천 출발 `BR` 0곳).
  날짜 범위 변수는 없어 목적지마다 그 달 최저가 하루만 온다 (`departureDate`). 기간이 그 달 일부인 부탁은 `calendar` 로 확인하게 `notes` 로 알린다.
  `departureMonths` 를 주지 않으면 여러 달에서 고른다 (2026-11-08 인천 출발 일본·베트남 51곳: 2026-11 ~ 2027-07).

### 가격 변동 (`priceGraph`)

- 웹 국제선 결과·상세 화면의 "항공권 가격 변동 그래프" 가 쓰는 쿼리 `GET_PRICE_GRAPH`(루트 필드 `priceGraph`)다 (2026-12-05 확인, 로그인 없이 호출된다). `price-trend` 가 쓴다.
- 변수: `searchKey`(좌석 코드 한 글자 + 구간마다 `YYYYMMDD출발도착`, 예 `Y20261217ICNNRT20261221NRTICN`), `includeEventFare: true`(웹 기본), `nonstop`, `period: 60`, `departureLocationType`·`arrivalLocationType`(첫 구간, `airport`·`city`).
- 응답: `averageLowestFare`(소수일 수 있다)와 `fares[] {lowestFare, searchDate}`. `lowestFare` 는 값이 없는 날 `null` 이다 (비즈니스석 인천↔나리타: 60일 중 11일만 값). 기록이 없는 일정은 `priceGraph` 자체가 `null` 로 온다 (청주→아디스아바바).
  baenggipyo 는 달력처럼 가격이 기록된 날만 `items` 에 내고 `total`·`returned` 는 낸 날 수다 (`limit` 은 `null`, `has_more` 는 `false`) (사용자 결정 2026-12-05. 처음에는 값 없는 날을 `null` 로 남기고 `returned` 를 값 있는 날 수로 냈는데, 다른 명령의 `returned`(낸 개수)와 뜻이 달라 리뷰에서 고쳤다).
- **날짜는 여행 날짜가 아니라 그 일정을 검색한 날이다.** 값은 그날 네이버에서 그 일정을 검색했을 때의 최저가라 지금 살 수 있는 가격이 아니다. 실측: 인천↔나리타 12-17/12-21 일반석 평균 368,440원, 2026-10-06 299,900원 … 2026-12-04 446,500원 (60일).
  도시 이름(`서울 도쿄`)도 같은 값이었고, 편도 평균은 150,543원이었다.
- 출력의 평균은 네이버가 준 값을 원 단위로 반올림한 것이다 (`--direct` 인천↔나리타 372075.71 → 372076). .5 는 올린다 (서버가 607339.5 처럼 .5 를 준다. 웹 번들이 금액에 쓰는 `Math.round` 와 같게 하려고 파이썬 내장 `round` 의 짝수 쪽 반올림을 쓰지 않는다). baenggipyo 가 다시 계산하지 않는다. 국내선은 같은 그래프가 웹 국내선 화면에 있는지 보지 못해 `INVALID_ARGUMENT` 로 막는다.
- 요청은 공항 해석 입력마다 1회 + 조회 1회다. 매일 API 감시 목록(`scripts/monitor/api_check.py` 의 `GROUPS`)에 `국제선 가격 변동 인천→도쿄` 로 들어 있다.

### 구현 메모 (2026-10-11 실측)

- **공항 해석** (`service/airport.py` `resolve_locations`): 3글자 코드는 같은 코드의 공항을 먼저(`ICN`·`BKK`), 없으면 도시(`SEL`·`TYO`·`OSA`)를
  고른다. 자동완성은 코드를 넣으면 같은 코드의 도시·공항을 함께 준다 ('ICN' → 도시 ICN + 공항 ICN, 'BKK' → 도시 BKK(BKK·DMK) + 공항 BKK·DMK).
  이름은 이름이 똑같은 도시, 없으면 공항, 후보가 하나뿐이면 그것을 쓰고 아니면 `AIRPORT_AMBIGUOUS` (두 소스 공통 `core.place.pick_place`). 국내선 판정도 자동완성의 `isDomestic` 으로 한다.
  고른 도시의 `airports` 가 하나뿐이면 그 공항 후보로 찾는다 (`_only_airport`). '인천' 은 도시 `ICN`(airports `[ICN]`)인데 도시로 찾으면 서버가 김포 출발까지
  준다 (2026-10-23 인천→오사카 왕복 20건 중 김포 출발 피치항공 4건, 공항 `ICN` 으로는 0건). '인천 출발' 을 찾는데 김포 편이 섞인다.
  '김포'(도시 `GMP`, airports `[GMP]`)는 거꾸로 인천 출발이 섞인다 (2026-10-24 김포→오사카 편도 50건 중 인천 출발 34건·앞 5건 중 4건, 공항 `GMP` 로는
  0건). 공항이 하나뿐인 도착 도시(후쿠오카·나고야·오키나와·홍콩)와 부산→후쿠오카는 도시로 찾든 공항으로 찾든 50건의 구간이 같았다 (2026-10-24).
  이름이 똑같은 후보가 없어도 후보가 모두 같은 공항 하나를 가리키면 그 공항으로 찾는다 (`_same_airport`). '김해' 는 도시 부산(`PUS`, airports `[PUS]`)과
  김해국제공항(`PUS`)을 줘서 `AIRPORT_AMBIGUOUS` 였다 (2026-11-01 실사용 검증에서 에이전트가 PUS 로 한 번 더 불렀다).
  그것도 아니면 도시 이름(`city`)이 입력과 같은 공항이 하나뿐일 때 그 공항으로 찾는다. 스카이스캐너 '부산' 은 자동완성이 부산 김해(공항, city 부산)와
  근처 공항 울산만 줘서(근처 공항은 해석 후보에서 뺀다) 이 규칙으로 `PUS` 가 된다 (2026-11-27). 하나뿐일 때만 고르니 후보 중 임의로 고르기가 아니다.
  없는 3글자 코드에는 자동완성이 대개 후보를 주지 않지만(`ICM`·`NTR`·`GPM` 등 0개), 이름 앞부분처럼 읽히면 다른 곳을 하나 준다 (`SEO` → 도시 `SEL`
  서울 하나). 전에는 후보가 하나라 경고 없이 서울로 찾았다. 3글자 입력이 어느 후보의 코드·이름과도 맞지 않으면 후보가 하나여도 쓰지 않고
  `AIRPORT_NOT_FOUND` 로 내며 hint 에 비슷한 후보를 적는다 (2026-10-11 실측).
- **시각**: 구간의 `dateTime` 이 없고 `date`·`time` 만 오는 여정이 있다 (왕복 ET672 등). `NaverPointModel.local_date_time` 이 둘을 합친다.
- **편명**: `flightNumber` 는 앞에 0 이 붙는다 (`0605` → `ZE605` 로 낸다). 운항사 `flightNumber` 는 빈 문자열로 오기도 한다.
- **판매처 이름**: `bookingPartners` 는 26곳뿐이라 검색 판매처 일부(`ATK201`·`EDR215` 등)는 이름이 없다 (ICN→NRT 50건 중 35건의 대표 운임 판매처가
  이름 없음, 2026-10-11). 대표 운임과 성인 운임·승객 합계·수하물이 모두 같은 운임이 이름을 아는 판매처에도 있으면 그 이름만 `cheapest_seller` 로
  쓰고(가격·수하물은 대표 운임 값), 없으면 `null` 이다. `flight` 는 `getOtaList` 의 `expName` 을 쓰므로 이름이 다 있다.
  검색 응답(`status`)에는 판매처 이름표가 없어 따로 받아야 한다. 가격이 아닌 이름표라 상태 디렉터리(`<state_dir>/naver/booking_partners.json`)에
  하루 동안 두고 다시 쓴다. 그래서 검색마다 요청이 1회 줄어든다 (`partner_names`). 표시용 이름이라 GraphQL 이 실패하거나 빈 이름표(`null`·`[]`)가 와도
  검색을 막지 않고 이름 없이 이어 가며, 빈 이름표는 저장하지 않는다 (저장하면 하루 동안 모든 판매처 이름이 빠진다). 실제 응답은 늘 26곳이었다.
- **항공권 ID**: 서버 캐시 키가 검색 조건이라 `flight_id()` 가 조건을 함께 담는다
  (`Y-100-0-ICNaNRTa20261115_NRTaICNa20261120~20261115ICNNRTZE0605-20261120NRTICNWE0504`). 항공사 필터·정렬은 캐시 키가 아니라 넣지 않는다.
- **정렬**: 가격·출발시각·소요시간은 서버가 걸고 받은 순서를 그대로 쓴다 (위 정렬 키). 서버 가격순(`adultMinFare`)은 `hasCardBenefit` 에 따라 카드 할인을 포함하거나
  (켬) 포함하지 않은(끔) 성인 최저가 기준이다. 기본은 끔이라 웹 '카드혜택 끔' 가격순과 같고, 이벤트 할인을 반영한 대표 가격 순으로 맞다.
  (2026-10-21 에는 이 순서가 대표 가격과 어긋나 보여 `hasCardBenefit` 을 쓰지 않았지만, 그때는 할인 전 정가로 비교해서였다. 2026-11-27 에 할인가로 비교하니 순서가 정확히
  맞았다.) 그래서 가격순은 더 받아 다시 세우지 않는다. 새 `--sort 합계` 는 소아·유아가 있거나 `--card` 일 때만 `--limit` 의 3배(`PRICE_SORT_FETCH_FACTOR`, 최대 200)를 서버 가격순으로 받아 `total_price_krw` 로
  다시 세운 뒤 자른다 (합계를 모르는 항공권은 뒤, 같으면 서버 순서. 받은 수가 그만큼에 닿았을 때만 "받은 범위 밖의 더 싼 합계는 빠질 수 있다" 고 `notes` 로 알리고 (200 에 닿았으면 `--limit` 을 올리라는 말 대신 더 넓힐 수 없다고 알린다), 닿지 않았는데 `--limit` 에 잘리면 일반 안내다. 받은 항공권 모두 합계를 모르면 "합계 순으로 세우지 못해 네이버 가격순" 이라고만 알린다. 국내선은 소아·유아가 있고 합계를 알며 받은 편이 `--limit` 에 닿으면 "앞의 N편 안에서 세웠다" 한 줄(왕복은 방향을 앞붙임), 성인만이면 일반 안내, 합계를 모르면 "세우지 못해 가격순" 에 원인을 괄호로 적고, 닿지 않으면 알림이 없다). `--limit 50`(150건)도 3초·메모리 87MB 였다 (2026-10-21).
- **판매처 목록**: `active.realtime: false` 인 판매처(응답에 `ad: true` 도 온다)는 웹이 판매사 목록 맨 위 광고 칸에 가격과 함께 보여 준다 (응답에서는 가격 순
  자리에 와도 웹은 맨 위, 2026-11-28 7C1109 '제주항공 공식 146,500원 제공'). 배낏표도 맨 위에 `ad: true` 로 낸다. 링크(`tivan.naver.com`)가 하나에 2~3KB 라
  `--limit`(기본 10)으로 자르고, 광고 운임 다음에 모든 결제수단 운임을 먼저, 결제수단 조건 운임(`--card`)을 뒤에 두고 각각 네이버가 준 순서(공식 판매처가 맨 위)를 지킨다 (왕복 한 건에 판매처 운임 64개).
  `--limit` 에 잘려도 가장 싼 운임(광고 운임을 뺀 모든 결제수단 운임 중 합계 최소, 없으면 광고 운임을 뺀 전체)은 앞 `--limit` 개에 없으면 마지막 하나를 빼고 맨 뒤에 넣고, 예약 링크는 고른 운임 중
  결제수단 조건 없는 실시간 운임부터 싼 순(같으면 네이버 순서)으로 `--offer-urls` 개에만 남긴다. 결제수단 조건 운임(`--card`)은 그 뒤, 광고 운임은 맨 뒤다 (`_shown_offers`). 그래서 `--card` 여도 기본 링크 하나는 대표 가격 판매처 운임에 붙는다.
  `flight` 의 `seller_count` 는 낸 판매처를 코드(`otaId`)로 센 수다. 광고 판매처도 세어 `search flights`(운임 묶음의 판매처를 모두 센다)와 같다
  (7C1109 12/16: 둘 다 21곳, 2026-11-28. 판매처 코드와 이름은 1:1 이었다). 광고 운임을 낸 판매처 수는 `notes` 로 알린다.
  `flight` 의 대표 가격·`cheapest_seller`·카드 할인은 `offers` 의 실시간 운임으로 정한다. 검색 운임 전체로 정하면 광고 운임(그 값에 살 수 있는지 모른다)이나
  판매처 조회에 넘기지 못한 운임이 가장 쌀 때, 그 가격을 파는 판매처가 `offers` 에 없고 `cheapest_seller` 가 null 이 된다 (2026-10-13 리뷰).
  `bookingOptions` 가 null 인 응답은 빈 목록으로 내지 않고 `UPSTREAM_ERROR` 로 낸다. 빈 `offers` 는 파는 곳이 없다고 읽히기 때문이다 (국내선과 같다).
  운임을 넘겼는데 `otaList` 가 빈 목록이어도 `UPSTREAM_ERROR` 다. 서버가 요청을 받아들이지 않은 것이다 (서명이 빠졌을 때 그랬다).
- **어디든지**: 서버는 조건에 맞는 목적지를 모두 인기순으로 주고(`size` 없이 묻는다. 웹 기본 필터 `duration`·`price`·`isMappable` 은 그대로 보낸다) 받은 순서를 지키며 가격순(웹 가격순과 같다)으로 자른다. 국제선 목적지만 묻는다(`isDomestic: false`). 나라 이름은 주지 않는다.
- **달력 왕복**: `groupByDepartureDate: true` + `tripDays: [n, n]` 이면 출발일마다 n일 왕복 최저가다 (ICN→NRT 349일, `tripDays [4, 4]` 299일).

### 국내선 (`/flight/domestic/searchFlights`)

2026-10-11 실측. 번들의 `useDomesticFlights`·`useDomesticFlight` 훅과 국내선 상세 페이지를 읽고 확인했다.

- **요청**(zod 스키마): `type: "domestic"`, `device`, `fareType`(`YC` 전체·`C`·`Y`·`D`·`L`·`NR`·`NB`), `itineraries[]`(`departureAirport`·`arrivalAirport`·
  `departureDate` YYYYMMDD — 공항 코드만), `person`(`adult`·`child`·`infant`), `tripType`(OW·RT), `initialRequest`·`version`, `flightFilter`.
  `fareType` 을 `Y` 로 보내도 캐시 키(`status.flightSearchKey`)는 `YC|…` 라, 좌석은 `flightFilter.filter.seatClass`(배열)로 건다. 항공사는
  `filter.segment__airlineCode`, 방향은 `filter.type`(`departure`·`arrival`). 정렬은 `{minFare: 1}`, `{"segment.departure.time": 1, minFare: 1}`,
  `{duration: 1, minFare: 1}`. 출발 시각은 `filter.segment__departure__time` 에 국제선과 같은 칸 이름 목록을 방향마다 넣는다 (사이트 국내선 페이지의
  `timeFilters`). 2026-10-21 김포→제주 11/15 실측: 18~24시 50편이 모두 18:20~21:00, `09:00-12:00` 칸이 09:00 출발을 넣었다(시작 포함). 끝 시각 정각
  출발 편이 없어 끝이 빠지는지는 재지 못했다.
- **응답**: 국제선과 같은 SSE 이고 완료는 `status.isComplete`, 결과는 `flights[]` 다. 김포→제주 편도 30KB, 이벤트 1개, 0.1초 (방금 누가 검색한 캐시였을
  수 있다). 왕복 첫 검색 5.6초, 오는 편 캐시 조회는 바로.
- **편**: `itineraryId`(`202611151910GMPCJUWE6503` — 출발 일시 12자리·출발·도착 공항·항공사·편명), `type`, `seatClass`(`NR` 특가석-환불불가, `NB` 특가석-
  수하물유료, `L` 특가석, `D` 할인석, `Y` 일반석, `C` 비즈니스석 — 번들 이름표), `seatCount`(남은 좌석), `duration`(분), `segment`(하나, 모두 직항),
  `fares[]`.
- **운임**: 판매처(`agtCode`)마다 `adultFare`·`childFare`·`aFuel`·`cFuel`·`aTax`·`cTax`·`publishFee`·`bookingClass`·`etc`·`discountFare`(카드 할인).
  1인 총액은 사이트 계산식대로 운임 + 유류할증료 + 세금 + 발권 수수료다 (`fare_per_person`. `adultTotalFare` 와 같다). 사이트도 유아 운임은 넣지 않는다.
  `childFare: 0` 은 그 판매처가 소아 운임을 주지 않는 것이다 (소아 1명으로 찾은 3노선 운임 1,800개에는 없었다, 2026-10-11). 그래서 유아가 있거나
  소아 운임이 없으면 합계를 모르는 것으로 보고 `total_price_krw` 를 null 로 둔다 (`fare_total`).
- **카드 할인**: `discountFare.adultDiscountFare` 와 `discountInfo.cardType.name`. 국제선과 같이 대표 가격으로 쓰지 않고 `card_discount_*` 로 낸다.
  `discountInfo.discountType` 은 `C`(카드 할인: KB국민 체크카드·롯데카드)와 `S`(이름이 `KB국민카드(이용실적 충족시)`)가 왔다 (김포→제주 11/20 50편 운임,
  2026-11-01). `S` 의 사이트 표기는 확인하지 못해 `card_discount_category` 를 `null`(모름)로 둔다. 실적 조건은 `card_discount_name` 에 있다.
- **실시간이 아닌 판매처**: 국제선과 같이 `ad: true` 로 내되 싼 순 목록의 실시간 운임 뒤에 두고(앞 운임부터 링크를 붙이므로), 편의 대표 가격·`cheapest_seller`·카드
  할인은 실시간 운임으로 정한다. 실시간이 아닌 줄이 섞인 따로 예약 조합은 합계를 실시간 가격으로 말할 수 없어 빼고 `notes` 로 알린다. 국내선에서는
  아직 본 적이 없다 (2026-11-01 편 6개, 판매처 1~14곳 모두 실시간). 그래서 가짜 응답으로 확인했다. `flight` 의 편 `seller_count` 는 search 와 같게 광고 판매처도 센다.
- **판매처 조회**: `bookingOptions(input: {…, searchType: DOMESTIC})`. `otaFares[]` 는 판매처마다 고른 편 전부의 운임을 묶고(`otaId`, `fare` 합계, `fareType: A01`,
  `bookingParams[]` — 편마다 번들 함수 그대로: 항공사·편명·출발/도착 공항과 일시·`bookingClass`·`etc`·남은 좌석·운임 필드), 왕복에서 두 편의 최저가 판매처가
  다르면 그 둘을 `combinedFares` 로 넘긴다. `scheduleIds` 는 `항공사-편명-출발YYYYMMDDHHmm-좌석등급`. 응답은 `otaList`(한 판매처)와 `combined`(편마다 따로).
  응답의 `fare` 는 보낸 `fare` 를 그대로 돌려준 값이다 (2026-10-11 실측). 보내는 값은 사이트와 같게(유아 빼고) 두고, 합계를 모르는 판매처(위 `fare_total`)의
  `offers[].total_price_krw` 는 null 로 낸다.
  링크는 국제선처럼 `tivan.naver.com` 이고 0.5~0.9KB 다.
- **검증**: 김포↔제주 11/15~11/17, 가는 편 WE6503 42,000원 + 오는 편 RS6306 59,900원 = 101,900원이 스카이스캐너의 같은 두 편 조합(101,900원)과 같았다.
  `flight` 두 편은 노랑풍선 101,900원이 최저였다.
- **출력 모양**: 왕복은 가는 편·오는 편을 따로 골라 가격도 편마다 따로라 `items` 대신 방향마다 `legs[].items` 로 낸다(방향마다 페이지 칸도 따로). 결과 모양을
  하나로 두는 [출력 규약](../output-contract.md#항공권-출력)의 예외다. 편도는 목록이 하나라 국제선과 같은 `items` 다.
- **같은 날 왕복의 오는 편**: 웹은 고른 가는 편의 도착 시각으로 오는 편을 거른다. 요청의 `flightFilter.filter.arrivalTypeTimeFilter`(`<HH:mm>-23:59`)가 오는 편 목록을
  그 시각 뒤 출발로 좁힌다. 배낏표는 목록을 한 번에 주므로 가는 편 **전체** 중 가장 이른 도착 시각으로 건다 (`arrival_after`, 찾는 법은 `_same_day_arrival_after`). 처음 검색의 가는 편이 다 끝났고 `--limit` 보다 적게 왔으면 받은 편이 전부라 그 안에서 정한다. 출발시각순(기본·`--sort 출발시각`)이고 받은 편의 가장 늦은 출발이 가장 이른 도착보다 늦거나 같으면 뒤 편은 더 일찍 도착할 수 없어 받은 편으로 정한다. 아니면 같은 검색의 캐시에 가는 편을 출발시각순으로 `EARLIEST_ARRIVAL_PROBE_LIMIT`(50)편 한 번 더 묻는다 (요청 1회, 캐시라 바로 온다). 받은 마지막 출발이 찾은 최저 도착보다 늦거나 같으면(또는 50편보다 적게 왔으면) 그 값이 전체 최저임이 증명된다. 처음 검색이 덜 끝났거나 검색 번호가 없으면 더 묻지 않고 받은 가는 편으로 정한다. 물었는데 캐시가 만료됐거나 다른 검색 번호로 오거나 검색 번호(`__v`) 없이 오면 같은 검색의 가는 편인지 알 수 없어 그 응답은 쓰지 않고 받은 가는 편으로 정한다 (요청 1회는 이미 쓴다). 확인 조회 자체가 실패해도 받은 가는 편으로 정한다. 서버는 도착 시각 정렬(`segment.arrival.time`)을 받지 않고 가격순 그대로 줘서(2026-12-20) 출발시각순으로 받는다 (2026-12-20·23 김포→제주 2027-01-20 같은 날 왕복: `--sort 가격 --limit 5` 로 받은 가는 편 중 가장 이른 도착은 07:25(12-20)·07:40(12-23)이고, 출발시각순 첫 편은 06:00→07:15, 가격순 200편 전체의 최저 도착도 07:15였다). `notes` 는 확인 범위별 `[참고]` 로 낸다: 전체로 증명됨, 출발이 이른 가는 편 N편(또는 받은 편과 50편) 안에서만 확인, 확인하지 못함(`[참고]`, 확인 조회가 실패했으면 `[실패]`), 이어 받기("처음 검색에서 정한 가는 편 중"). `[일부]` 가 아닌 까닭은 오는 편 목록 자체는 기준 뒤 편을 다 받아 `has_more` 가 `false` 일 수 있고, 빠질 수 있는 것은 더 이른 가는 편과의 짝이기 때문이다. 감시(`scripts/monitor/api_check.py`)는 안내의 `가장 이른 도착(HH:MM)` 을 읽어 쓰므로 그 문구를 고치면 감시도 같이 고친다.
- **결과 페이지**: `/flights/domestic/GMP-CJU-20261115/CJU-GMP-20261117?adult=1&fareType=YC` 가 "김포-제주 왕복" 으로 열린다.

## 웹과 다른 점

[웹 화면과의 대응](../provider-conventions.md#웹-화면과의-대응) 원칙에 따라, 웹과 다른 점과 그래도 사실이 어긋나지 않는 까닭을 적는다 (확인한 날짜는 2026-11-27 웹 대조).
기본 동작(이벤트 할인 반영 가격, `--card`, 어디든지의 목적지 전부, 국내선 필터, 국내선 기본 정렬·좌석)은 웹과 같아 적지 않는다.
국내선 기본은 출발시각순(가는 편 `segment.departure.time: 1`, 오는 편 `-1`, 둘 다 다음 기준 `minFare: 1`)이고 `seatClass` 를 보내지 않는다
(2026-11-28 새 브라우저로 김포↔제주를 열어 웹이 보낸 요청을 읽었다. 그 전 대조의 '출발시각순' 화면이 남은 설정인지 가리지 못했던 것을 확인했다).
웹 정렬 메뉴(가격 낮은 순·가격 높은 순·출발시각 빠른 순·출발시각 늦은 순·소요시간 짧은 순)는 방향마다 따로 고르고(주소 `sort0`·`sort1`),
방향별 기본값은 `_app` 번들의 `[DEPARTURE_ASC, DEPARTURE_DESC]` 다. `--sort 출발시각` 은 두 방향 모두 '출발시각 빠른 순'(`segment.departure.time: 1`)을
고른 화면과 같아 오는 편 순서가 기본과 다르다 (2026-11-29 오는 편에서 빠른 순을 고른 요청 `sort1=depTime:asc` 를 읽었다).

- **국제선 기본 카드혜택 끔**: 웹 기본은 켬(카드 할인가로 가격·순서)인데 baenggipyo 기본은 끔이다. 카드 할인가는 그 카드·간편결제가 있어야 살 수 있어, 기본 가격·순서는 누구나 살 수 있는 모든 결제수단 운임으로 둔다. 웹에서도 카드혜택을 끄면 같은 결과라 사실이 어긋나지 않는다. `--card` 를 주면 웹 기본과 같다 (2026-11-28 확인).
- **`--sort 합계`**: 웹에 없는 정렬이다. 출력에 있는 `total_price_krw` 로 순서만 바꾸고 항공권·가격·수는 그대로다 (사용자가 고른 정렬, [되는 것](../provider-conventions.md#되는-것)).
  국제선은 소아·유아가 있거나 `--card` 일 때만 서버 가격순 `--limit` 의 3배(최대 200, 200 에 닿으면 더 넓힐 수 없다고 안내) 안에서 세우고(성인만이고 카드혜택 끔이면 가격순과 같아 `--limit` 만 받는다), 국내선은 받은 `--limit` 편 안에서 세운다.
- **`regular_*` 정가 필드**: 응답의 `totalFare` 그대로라 계산한 값이 아니다. 웹도 취소선으로 보여 주는 값이다 (출력 보강).
- **어디든지 여행기간 하나로 고정**: `--trip-days N` 은 `tripDays [N, N]` 을 보낸다. 웹 슬라이더는 두 손잡이를 같은 값에 둘 수 없어 `[3, 4]` 처럼
  범위만 고를 수 있지만, 서버가 받는 조합이고 낸 목적지·가격은 웹 범위 결과에도 있는 것이다 (웹 UI 에 없지만 서버가 받는 조합, 2026-11-28 웹 대조).
- **어디든지 국제선만**: `isDomestic: false` 로 묻는다. 웹 지역 필터에는 '해외 전체' 가 없고 기본 '전체' 에 국내선이 섞이는데, 그 목록에서 국내선만 뺀 것과 같다.
  소요시간(`duration [1, 24]`)·가격(`price [10000, 3000000]`)·지도에 놓을 수 있는 곳만(`isMappable`)은 웹 기본값 그대로 보낸다.
- **판매처 조회에 보내는 `fare`**: 웹과 같다 (오탐으로 확인). 웹 상세 번들 `_app` 모듈 99101 의 `O`·`x` 가 승객 유형마다 `promotionTotalFare` 가 0·null 이 아니면 그 값, 아니면 `totalFare` 에 인원을 곱해 더한다. 2026-11-28 TW0247 상세 화면 캡처에서 판매처 22곳의 `fare` 가 baenggipyo 가 보낸 값과 같았다 (서버는 보낸 `fare` 를 판매처 목록 `fare` 로 그대로 돌려준다).
- **판매처 운임 조건은 판매처마다 조회**: 웹은 판매사 목록의 판매처마다 `getPriceTransparency` 를 묻고, baenggipyo 는 출력한 운임(`--limit` 개)의 판매처만 묻는다 (광고 운임·조회 주소 없는 운임 제외, 같은 판매처·주소는 1번). 묻지 않은 판매처는 `fare_rules` 키가 없을 뿐 낸 운임의 값이 어긋나지 않는다 (2026-12-01). 조회가 실패하면 명령을 실패시키지 않고 그 운임을 `fare_rules` 없이 내며 `notes` 로 알린다. 웹은 `detail` 이 빈 판매처 태그를 그리지 않아 baenggipyo 도 `fare_rules` 를 뺀다. 상세규정(`detail[].policy`)·무료 기한·수수료 금액은 내지 않는다 (웹에만 있음).
- **도시 왕복 출도착 공항**: 웹은 왕복이면 "출도착 동일 공항 요금만 보기"(`isSameDepArrAirport: true`)를 기본으로 켜지만 baenggipyo 는 이 키를 보내지 않아 도시 왕복(`SEL`→`TYO`)에 갈 때 내린 공항과 다른 공항에서 돌아오거나(ICN→HND / NRT→ICN) 처음 떠난 공항과 다른 공항으로 돌아오는(GMP→NRT / NRT→ICN) 항공권이 섞인다. 서버의 `isSameDepArrAirport: true` 는 두 경우를 모두 뺀다 (2026-12-05 SEL→TYO 12-17/TYO→SEL 12-21 `--limit 50`: 키 없음이면 GMP→NRT / NRT→ICN 38건, `flightFilter.filter` 에 `true` 를 넣으면 0건. 최상위에 넣으면 400 이다). 서버 기본은 `false` 와 같다 (2026-12-01 SEL→TYO 12-17/TYO→SEL 12-21 `--limit 200`: 키 없음·`false` 모두 다른 공항 왕복 42건·순서 같음, `true` 면 0건). 웹 공항 필터의 그 체크박스를 끄면 웹에서도 같은 항공권이 같은 가격으로 보이고(웹 화면에서 고를 수 있는 값), 구간 공항이 `journeys` 에 그대로 나오며, 섞이면 `notes` 로 개수를 알려 사실이 어긋나지 않는다 (사용자 결정 2026-12-01: 지금처럼 섞어 내고 안내). 공항 코드 검색(`ICN`↔`NRT`)은 서버가 같은 공항 왕복만 줘 안내가 나오지 않고, 안내는 항공권의 공항 코드가 다른 왕복(`journeys` 둘)만 센다 (사용자가 고른 도시 입력 기준이 아니다).
- **판매처 `--limit` 자르기**: 웹은 판매처 목록을 모두 같은 순서로 보여 준다. `flight` 는 `--limit` 개만 내되 대표 가격 운임(`cheapest_seller` 의 운임)과 가장 싼 운임은 늘 넣고(뒤에서부터 바꾼다. 소아·유아가 있으면 대표 운임은 성인 1인 최저라 합계 최저와 다를 수 있다) 예약 링크를 가장 싼
  운임(결제수단 조건 없는 운임 먼저)부터 붙인다. 순서는 웹과 같고 고르는 줄만 바뀌며, 낸 운임은 모두 웹 목록에 있는 것이다. 웹에는 없는 덧붙임이다.
- **국내선 같은 날 왕복**: 웹은 고른 가는 편 도착으로 오는 편을 거르고, 배낏표는 목록을 한 번에 주어 가는 편 전체 중 가장 이른 도착으로 거른다. 가는 편 전체를 확인했으면 기준은 `--limit`·`--sort` 와 상관없다 (받은 가는 편으로 정할 수 없으면 가는 편 캐시를 출발시각순 50편 더 묻는다, `EARLIEST_ARRIVAL_PROBE_LIMIT` 근거는 위 "같은 날 왕복의 오는 편", 2026-12-23 실측). 그 확인 조회가 만료·다른 version·version 없음·실패로 오거나 50편으로 다 가리지 못하면 받은 가는 편(과 확인한 편)에서 정해 `--limit`·`--sort` 에 따라 달라질 수 있고, 안내로 알린다 (이어 받기 값 끝 `u` 가 그 표시라 이어 받은 묶음의 `[참고]` 에도 단서가 붙는다). 목록의 모든 오는 편은 기준을 정한 가는 편(확인한 범위에서 가장 일찍 도착하는 편)과 짝이 맞고, 웹에서 그 가는 편을 고른 것과 같은 목록이다. 그 가는 편이 받은 묶음에 없을 수도 있어 오는 편 목록에는 받은 가는 편 중 일부와 시간이 맞지 않는 편이 섞일 수 있고, 맞지 않는 짝은 `flight` 가 `INVALID_ARGUMENT` 로 막는다 (웹은 고르지 못하게 막는다). 가는 편 전체의 가장 이른 도착을 확인하지 못했거나 일부 범위만 확인했으면 `[참고]` 로, 확인 조회 자체가 실패했으면 `[실패]` 로 알린다 (이어 받기에서 건너뛴 방향도 `[참고]` 로 "앞 검색에서 이미 다 받아 이번에는 묻지 않았습니다" 라고 알리고, 오는 편을 건너뛴 `-g` 묶음에도 기준 시각 안내는 붙는다).
- **어디든지 기본 편도**: 웹 어디든지(`/flights/everywhere/monthly/SEL`)는 여정 탭의 "편도"·"다구간" 이 비활성(`aria-disabled="true"`)이고 여행기간 1~15일 왕복만 고른다 (웹이 처음 보내는 변수는 `tripType` 없이 `tripDays [1, 15]`).
  baenggipyo `search destinations` 는 `--trip-days` 를 주지 않으면 `tripType: "OW"` 로 묻는다. 서버가 받는 조합이고 가격은 서버가 준 편도 값이며 출력 `trip_type` 이 편도라고 알려 사실이 어긋나지 않는다 (웹 UI 에 없지만 서버가 받는 조합, 사용자 결정 2026-12-05: 그대로 두고 여기에 적는다).
- **소요시간 상한을 모든 구간에 같은 값으로**: 웹은 구간마다 슬라이더가 따로다. `--duration-max` 는 모든 구간에 같은 상한을 보낸다 (`flightDurationSeconds` 에 구간 수만큼 같은 값). 웹에서도 고를 수 있는 값이라 사실이 어긋나지 않는다 (2026-12-05).
- **가격대 한쪽만**: 웹 가격 슬라이더는 양 끝이 있다. `--price-min`·`--price-max` 는 한쪽만 줄 수 있고 서버가 받는다 (실측 2026-12-05, `minFare` 에 `min` 이나 `max` 만). 상한(`--price-max`)을 걸면 서버가 상한을 넘는 판매처 운임도 빼고 주어 `seller_count` 가 상한 안의 판매처 수가 된다. 서버가 준 값을 그대로 내고 `notes` 로 알린다 (위 항공권 검색).
  웹이 같은 상한을 건 결과에서 판매처 운임을 어떻게 보여 주는지는 확인하지 못했다.
- **`calendar --anytime`**: 웹 날짜 선택 창 "추천일정"(최저가순)과 같은 값이다 (웹 변수 `tripDays [4, 4]`·`duration [1, 24]`·`price [10000, 3000000]` 로 부른 결과와 baenggipyo 요청 결과가 인천→나리타 왕복 4일 309행 모두 같았다, 2026-12-05).
  baenggipyo 는 `--limit` 개만 내고, 편도(`--trip-days` 없음)도 받는다 (같은 편도 요청의 값을 출력 값 기준으로 세운 것이라 웹에 없는 조합이어도 값이 어긋나지 않는다).
- **`calendar --depart`**: 웹 달력에서 가는 날을 고른 뒤 보내는 요청(`departureDate`, `tripType: RT`, `groupByDepartureDate: false`)과 같다. 가격이 없는 행은 뺀다 (2026-12-05).
- **`price-trend`**: 웹 그래프와 같은 쿼리·변수다 (2026-12-05). 웹은 이벤트 운임 포함 여부를 바꿀 수 있지만 baenggipyo 는 웹 기본(포함)으로만 묻는다. 국내선 화면에 같은 그래프가 있는지 보지 못해 국제선만 낸다. 평균을 원 단위로 반올림한다.
- **검색 한 번에 받는 수와 이어 받기** (2026-12-19): 웹은 화면을 내릴 때 이어 받고(국제선 200개씩, 국내선 50개씩) baenggipyo 는 `--limit`(최대 200, 국내선도 200)만큼 받고 `--next` 로 이어 받는다. 국내선 왕복은 한 방향만 꽉 찼으면 방향 표시(`-g`·`-o`)로 그 방향만 묻는데, 같은 API·같은 version·skip 으로 필요한 방향만 부르는 것이라 받는 항공권은 웹과 같고 요청만 줄어든다 (`GMP RSU --depart 2027-01-05 --return 2027-01-09 --limit 8` 은 가는 편 8편·오는 편 7편이었고 이어 받기 요청이 2번에서 1번이 됐다, 2026-12-19). 같은 API·같은 version 캐시·같은 skip 이라 받는 항공권과 순서는 웹 화면과 같다 (국내선은 한 번에 더 받을 뿐이다). 실측: 서울→도쿄 같은 검색의 101~200번째를 이어 받은 결과가 한 번에 200개 받은 것의 뒤 100개와 항공권·가격 모두 같았고, 마지막 묶음 61개는 앞 묶음과 겹치지 않았다. 김포→제주 편도 200+78=278편, 왕복 가는 편 100+178=278·오는 편 100+168=268 로 웹 화면 수와 같다.
- **만료된 이어 받기** (2026-12-19): 웹은 만료 뒤에도 스크롤하면 서버가 새로 한 검색 결과를 이어 붙이지만, baenggipyo 는 처음 묶음과 순서가 맞지 않아 빠지거나 겹칠 수 있어 `NEXT_EXPIRED` 로 처음부터 다시 찾게 한다. 웹에 없는 결과를 만들지 않는 쪽이다.
- **웹과 같은 것**: 경유 횟수(숨은 경유 포함)·`tags`·해외업체 안내·오는 편 정렬·내림차순은 웹 화면의 값·정렬과 같다 (2026-12-05). 웹도 화면마다 경유를 다르게 세며
  (조건 없는 결과는 숨은 경유 포함, "직항만" 결과와 추천일정은 서버 값 그대로) baenggipyo 는 각 화면과 같다 (위 "숨은 경유" 항목, 2026-12-09).

## 상세 링크 형식

국제선 항공권의 `url` 은 `/flights/international/detail/<구간>?…&selectedFlight=1:<journeyId>:A01:HK:N,2:<journeyId>:A01:HK:N` 이다 (2026-11-27 왕복 상세가 열림을 확인했다).
웹의 마지막 칸은 인기 항공권이면 `P`, 아니면 `N` 이고 배낏표는 `N` 으로 둔다.

## Action id 목록

GraphQL 루트 필드 이름을 쓴다 ([명명 규칙](../provider-conventions.md#action-id-명명)). REST 는 경로 규칙대로.

| 요청 | Action id |
| --- | --- |
| `POST /flight/international/searchFlights` (SSE) | `flight_international_search_flights` |
| GraphQL `autocompleteLocations` | `autocomplete_locations` |
| `POST /flight/domestic/searchFlights` (SSE) | `flight_domestic_search_flights` |
| GraphQL `bookingOptions` (국제선, 사이트 오퍼레이션 이름 `getOtaList`) | `booking_options` |
| GraphQL `bookingOptions` (국내선, searchType DOMESTIC) | `booking_options_domestic` (루트 필드가 같아 뜻으로 구분) |
| GraphQL `getPriceTransparency` (`priceTransparency`, 국제선 판매처 운임 조건) | `price_transparency` |
| GraphQL `bookingPartners` | `booking_partners` |
| GraphQL `minPricesByDate` | `min_prices_by_date` |
| GraphQL `minPricesByDestination` | `min_prices_by_destination` |
| GraphQL `priceGraph` (사이트 오퍼레이션 이름 `GET_PRICE_GRAPH`, 가격 변동 그래프) | `price_graph` (메서드 `run_request_price_graph`) |

SSE 응답은 한 줄씩 읽어 마지막 이벤트만 검증하는 단계가 따로 필요하다. [모듈 구성](../provider-conventions.md#모듈-구성)대로 `api/` 안의
별도 모듈(`api/stream.py` 등)로 둔다.

## 원본 금액 단위

모두 원 정수다. 검색 운임은 **승객 유형별 1인 요금**(`adult.totalFare` 등, 세금 `tax`·유류할증료 `qCharge` 포함 총액)이라 총액은
`승객 수 × 1인 요금` 을 더해 만든다 (모르는 값을 추측하는 계산이 아니다). 달력·어디든지의 `minPrice` 는 성인 1명 기준이고 왕복이면 왕복 합계다 (요청에 승객 항목이 없다). 2026-11-06 실측: 서울→도쿄
12/8~12/11 왕복 달력 290,800원, 같은 날 성인 1명 검색 최저 292,048원. 서울 출발 12월 어디든지는 왕복(4일)이 편도의 1.23~3.36배(98곳 중간값 1.91배)였다.

## 페이지네이션과 조건 처리

- 결과는 폴링 없이 SSE 한 번이다. `flightFilter.limit`·`skip` 으로 운임 묶음을 자르고, `limit` 은 응답 크기에 직접 영향을 준다.
- 직항(`isNonstop`)·좌석 등급(`seatClass`)·항공사·출발 시각·경유 횟수(`viaCount`, `--stop`)·소요시간(`flightDurationSeconds`)·가격대(`minFare`)·같은 항공사(`isSameAirlines`)는 서버 필터로 보낸다. 서버가 건 조건은
  [공통 기준](../provider-conventions.md#서버-필터와-클라이언트-후처리)대로 다시 거르지 않는다.
- 운임 종류(`fareTypes` 필터)로 `A01` 만 달라고 할 수 있는지는 구현할 때 확인한다.
- **페이지 칸의 `total` 이 `null` 인 때** ([출력 규약](../output-contract.md#결과-틀)): 이어 받은 묶음(`--next`)은 앞 묶음을 다시 세지 않아 늘 `null` 이다 (아래 이어 받기). 서버가 준 수는 요청한 수(`flightFilter.limit`)에서 잘린 것이라 꽉 채워 왔으면 더 있는지 모른다. 국제선은 받은 운임 묶음이 요청한 수(`--limit`, 합계 순은 그 3배(최대 200))에 닿았거나 SSE 가 완료 표시 없이 시간 상한에 끊겼으면 `total` 이 `null`·`has_more` 가 `true` 이고, 아니면 `total` 은 낸 항공권 수(여정 정보가 없어 뺀 항공권은 세지 않는다)다. 국내선은 구간(편도는 그 구간, 왕복은 방향)마다 같은 규칙이다 (받은 편이 `--limit` 에 닿았거나 끊겼으면 `null`). 마지막 이벤트에 완료 표시(국제선 `isCompleted`, 국내선 `isComplete`)가 없으면(null) 끊겼는지 몰라 안내는 붙이지 않지만(`cut_short`) 다 받았다고 단정하지도 않아 `total`·`has_more` 가 `null` 이다 (리뷰 수정 2026-12-19). 달력·어디든지는 서버가 조건에 맞는 값을 모두 주므로 `total` 이 값이 있는 날·목적지 수이고, 달력 `--depart` 에서 오는 날이나 가격을 받지 못해 뺀 행은 세지 않는다.

### 이어 받기 (`--next`)

`--limit` 최대는 국제선·국내선 모두 200 이고(`MAX_LIMIT`), 더 받는 것은 `--next` 다 (사용자 문서는 [이어 받기](../../naver.md#이어-받기---next)). 실측 2026-12-19.

- **웹이 더 불러오는 방식** (웹 요청 캡처):
  - 국제선: 처음 `flightFilter.limit: 200, skip: 0, initialRequest: true`. 200개가 꽉 차면 끝까지 내렸을 때 `initialRequest: false, version: <처음 응답 status.__v>, limit: 200, skip: 200`. 서울→도쿄 2027-02-10 은 화면 255개(그날 실측)였고, 인천→나리타 166개는 둘째 요청이 없었다.
  - 국내선: `limit: 50` 으로 시작해 `initialRequest: false, version: <__v>, skip: 50, 100, …`. 받은 수가 limit 보다 적으면 멈춘다. 왕복은 방향(`flightFilter.filter.type`)마다 따로 부른다. 김포→제주 편도 278편(250+28), 왕복 오는 편 268편.
- **캐시**:
  - 같은 version 으로 보낸 이어 받기는 5분 뒤에도 바로 보낸 것과 순서·항공권·가격이 같다. 이어 받은 응답에도 같은 `__v` 와 완료 표시(`isCompleted`/`isComplete: true`)가 온다. 끝을 넘긴 skip 은 빈 목록에 완료 `true` 다.
  - 이어 받을 때 limit 을 바꿔도 같은 목록이다 (limit 10 + `limit 20, skip 10` = `limit 30, skip 0`, 국제선·국내선).
  - 캐시는 처음 검색 뒤 약 15분(`status.expireAt`)에 사라지고 이어 받기로 늘지 않는다.
  - 국제선: 만료된 version 으로 물으면 에러도 `isExpired` 도 없이 새 검색이 돌아 다른 `__v` 가 온다 (순서가 처음 묶음과 다르다). 그래서 응답 `__v` 가 보낸 version 과 다르면 `NEXT_EXPIRED` 로 낸다. 응답에 `__v` 가 없으면 만료인지 같은 목록인지 가릴 수 없어 결과를 내지 않고 `PARSE_ERROR`(`reason: NEXT_VERSION_MISSING`)로 낸다 (실측에서는 이어 받은 응답에 늘 `__v` 가 왔다. 2026-12-20 리뷰 수정). version 을 빼고 물어도 새 검색이 된다.
  - 국내선: 만료되면 `isExpired: true` 와 빈 목록·빈 status 가 와서 `NEXT_EXPIRED` 로 낸다. 만료가 아닌데 status 나 `__v` 가 없으면 국제선과 같은 까닭으로 `PARSE_ERROR`(`reason: NEXT_VERSION_MISSING`)로 낸다 (2026-12-23 리뷰 수정).
  - 국내선 왕복의 처음 검색에서 오는 편 응답이 만료(`isExpired`)라 오는 편을 새로 검색했으면 오는 편 캐시의 version 이 가는 편과 달라져 오는 편은 이어 받을 수 없다. 그래서 가는 편만 꽉 찼으면 가는 편 값(`-g`)을 내고, 오는 편이 꽉 찼으면 `next` 를 내지 않는다.
  - 국내선 서버는 `limit: 200` 도 받는다 (김포→제주 200편, 이어서 skip 200 에 78편).
- **`next` 값의 모양**: `<i|d><version>-<skip>-<조건표 8글자>[-<HHMM>[u]][-g|-o]` (`i` 국제선·`d` 국내선, 예: `d0-50-1a2b3c4d-0745-g`, `d0-50-1a2b3c4d-0745u-o`). 조건표는 노선·날짜·승객·좌석·필터·카드 혜택·정렬(`limit` 제외)의 sha256 앞 8글자다. 서버가 같게 보는 조건은 같은 표가 되게, 항공사는 정렬해 넣고 국내선은 쓰지 않는 카드 혜택을 뺀다 (2026-12-25 리뷰: `--airline KE,OZ`·`OZ,KE` 는 결과가 같다). `HHMM` 은 국내선 같은 날 왕복의 오는 편 조건(가는 편 중 가장 이른 도착 시각)이라 이어 받을 때도 처음과 같은 조건으로 묻는다 (안내 문장도 "처음 검색에서 정한 가는 편 중 가장 이른 도착" 으로 처음 검색의 값임을 밝힌다). `HHMM` 뒤 `u` 는 처음 검색이 가는 편 전체의 가장 이른 도착을 확인하지 못했다는 표시다 (확인 조회가 만료·다른 version·실패로 왔거나 일부만 확인). 이어 받은 묶음도 그 표시를 그대로 잇고, 안내에 "처음 검색에서 가는 편 전체의 가장 이른 도착을 확인하지 못해…" 단서와 이 묶음의 가는 편 중 기준보다 일찍 도착하는 편 수를 붙인다. 국내선 왕복이 아닌 값에 붙어 있거나 `HHMM` 없이 붙어 있으면 모양 오류다. 끝의 `-g`·`-o` 는 국내선 왕복에서 한 방향만 꽉 찼을 때 그 방향(가는 편·오는 편)만 이어 받으라는 표시다. 조건표에는 들어가지 않고, 국내선 왕복이 아닌 값(편도·국제선)에 붙어 있으면 모양 오류다. 두 방향 모두 꽉 찼으면 붙지 않고 두 방향 모두 요청한다. 다 받은 방향은 요청 없이 빈 결과(`items: []`·`has_more: false`·`total: null`)를 내고 `[참고] <방향>: 앞 검색에서 이미 다 받아 이번에는 묻지 않았습니다 (빈 items 는 편이 없다는 뜻이 아닙니다)` 안내를 붙인다. 코드는 `providers/naver/service/common/search.py` 의 `next_token`·`read_next`.
- 합계 순(`--sort 합계`)은 받은 묶음 안에서 다시 세우므로 이어 받으면 빠지거나 겹쳐 `--next` 와 함께 쓰지 못하고 `next` 도 만들지 않는다. 합계 순의 국제선 추가 수신(`--limit` 의 3배)은 최대 200 이다 (`min(limit * 3, 200)`, `--limit` 67 이상이면 200, 200 이면 더 받지 않는다). 안내 꼬리의 `(--limit 최대 N)` 은 더 올릴 수 있을 때만 붙고(`core.notes.limit_max_hint`), 200개에 닿았으면 "200개가 한 번에 받을 수 있는 최대라 더 넓힐 수 없습니다" 로 바뀐다 (국내선 합계 순은 `--limit 200` 이 그 경우다).

## 요청 제한

429·차단 한계는 재지 않았다. `default_rate_limit`(1초·분당 30회·쿨다운 15분)은 그대로 둔다.
국제선 `flight` 는 판매처 운임 조건 조회(`getPriceTransparency`)로 출력한 판매처 중 조회 주소가 있는 곳마다 요청이 1번 더 든다 (기본 `--limit 10` 에서 최대 10번, 같은 판매처·주소는 1번). 요청 제한은 요청 간격 1초에 맞춰 이 조회들도 차례로 기다리고, 한도에 닿으면 남은 조회를 멈추고 `notes` 로 알린다.
검색 한 번이 판매처 20곳을 서버에서 부르고 수 MB 를 받으므로, 명령 하나가 검색을 여러 번 하지 않게 한다.

- **첫 화면이 스스로 보낸 요청과 CORS 사전 요청(OPTIONS)도 센다.** 요청 제한 훅을 거치지 않는 이 요청들을 transport 가 `RateLimiter.record` 로 센다
  ([브라우저 요청](../architecture.md#브라우저-요청)). API 호스트가 첫 화면과 다른 출처라 브라우저가 사전 요청을 따로 보낸다. 그래서 검색 한 번은 실제 요청이 3개인데
  사전 요청까지 5개로 세어, 명령을 몰아 부르면 분당 30회에 더 빨리 닿는다. 사용자 결정으로 그대로 둔다.
- **재시도 (`should_retry_naver`).** 429 는 봇 차단이라 짧게 다시 보내면 차단을 늘릴 뿐이라 재시도하지 않는다 (요청 제한이 켜져 있으면 쿨다운으로 끝난다). 5xx 와
  `RETRYABLE_TRANSPORT_ERRORS`(timeout·연결 오류·원격 프로토콜 오류)는 1초 뒤 한 번만 더 보낸다 (모두 2번). CORS 막힘·프록시·인증서와 첫 화면의 차단·다른 출처·시간 초과(`EntryPageError`)는 다시 보내도 같아
  재시도하지 않는다. 첫 화면 연결 실패는 연결 오류라 재시도한다. 5xx 응답에 `Retry-After` 가 있으면 1초가 아니라 그만큼 쉰다. 첫 화면 문서의 5xx 도 한 번 더 열어 본다 (그 `Retry-After` 가 60초를 넘으면 열지 않고 멈춘다).

## API 변경 시 점검

번들의 GraphQL 문서(`{kind:"Document",…}`)와 `searchFlights` 본문 zod 스키마가 출발점이다. 첫 화면(`https://flight.naver.com/`)이 열리고 `NNB` 쿠키가 생기는지 →
그 페이지에서 UA·Accept-Language 를 따로 넣지 않은 `fetch` 가 200(GraphQL)·201(SSE)인지 → SSE 이벤트 구조와 완료 표시 → 캐시 조회(`initialRequest`·`version`) → `fareType` 코드 → `getOtaList` 변수 순으로 확인한다.
`fare_rules` 가 늘 빠지거나 "운임 조건을 받지 못해" `notes` 가 이어지면 `getPriceTransparency` 문서·변수부터 본다 (매일 감시는 명령이 성공으로 끝나 이 실패를 잡지 못한다).
경유 횟수·소요시간·가격대·같은 항공사 필터(`viaCount`·`flightDurationSeconds`·`minFare`·`isSameAirlines`)와 오는 편 정렬 키가 바뀌어 무시되면 조건 없는 결과가 그대로 나와 다른 검색으로는 모른다. `--stop 1` 결과의 `stops` 가 모두 1 인지, `--price-max` 결과가 상한 안인지 본다.
`priceGraph` 의 쿼리 문서와 `searchKey` 형식은 국제선 결과·상세 화면 번들의 `GET_PRICE_GRAPH` 에서 본다. `getOtaList` 의 `isKoreanWebsite`·`isCsCenter`·`isCsCenterEmail`, `minPricesByDate` 의 `airlineCodes`·`stops`, `minPricesByDestination` 의 `origin`·`airlineCodes`·`duration` 은 쿼리에 더한 선택 필드이고, 검색 응답의 `segments[].hiddenStops`·`fareMappings[].curation` 은 이름이 바뀌면 `stops`·`tags` 가 조용히 어긋나거나 빠진다.
`getOtaList` 문서와 변수를 만드는 함수(`otaFares` 를 채우는 곳)는 첫 화면 번들이 아니라 국제선 상세 페이지 번들
(`_buildManifest.js` 의 `/flights/international/detail/[...routes]`)에 있다. 경로에 `[]` 가 있어 curl 은 `-g` 로 받는다.
