# baenggipyo LLM 사용 가이드

셸로 `baenggipyo` 를 불러 항공권을 찾는 LLM 에이전트용 요약이다. `baenggipyo guide` 는 공통 부분을, `baenggipyo guide naver`·`baenggipyo guide skyscanner` 는 그 소스만의 주의점을 출력한다. 쓸 소스의 주의점도 함께 읽는다. 옵션은 `baenggipyo <소스> <명령> --help` 로 본다.

## 꼭 지킬 규칙

- 결과는 stdout 에 JSON, 에러는 stderr 에 `{"error": {"code", "message", "hint", ...}}` 다 (exit 0 성공, 1 실행 에러, 2 입력 오류).
- 금액은 모두 **원 정수**(`*_krw`)다. 총액(`total_price_krw`, 모든 승객·세금 포함)과 성인 1인 요금(`price_per_adult_krw`)을 섞어 말하지 않는다.
- 시각은 **각 공항의 현지 시각**이고 도착 날짜가 출발 날짜와 다를 수 있다. 비행 시간은 시각끼리 빼지 말고 `duration_minutes` 를 쓴다.
- 출발·도착은 IATA 코드(`ICN`, 도시 `TYO`)나 한글 이름(`도쿄`)으로 바로 넣는다. `search airports` 를 먼저 부르지 않는다. 도시 코드는 그 도시의 모든 공항을 찾는다. 대문자 4글자(`CJUA`, `RKSI`, `JEJU`)는 받지 않는다.
- 값이 없을 때: **키 없음** = 해당 없음, **`null`** = 모름 (0·없음이 아니다), **`[]`** = 비어 있음. `baggage_included` 가 `null` 이면 "수하물 미포함"이라고 말하지 않는다.
- 결과는 `{"notes": [...], "result": {...}}` 하나다. 맨 위 `notes` 는 안내가 없어도 `[]` 로 늘 있고 꼭 읽는다. 일부만 돌려줬는지, 검색이 덜 끝났는지, 뺀 항공권이 있는지를 알려 준다. 안내는 태그로 시작한다: `[일부]` 같은 조건으로 더 있을 수 있다, `[범위]` 찾은 범위가 요청과 다르다(주변 공항·다른 공항으로 돌아옴), `[제외]` 받은 것 중 뺀 것이 있다, `[실패]` 덤 조회가 실패했다, `[참고]` 그 밖.
- 목록 결과(`search airports`·`search flights`·`calendar`·`search destinations`·`price-trend`·`deals`)는 `result.items` 에 항목이 있고 그 앞에 페이지 칸이 있다. `has_more` 가 `true` 면 같은 조건으로 더 있을 수 있고(`[일부]` 안내), `null` 은 모름이다. `total` 이 `null` 이면 전체 수를 모른다. `next` 는 네이버 `search flights` 가 꽉 찼을 때만 값이 있고 나머지는 늘 `null` 이다.
- 목록은 `--limit` 만큼의 일부다. "직항이 없다"·"그 항공사 편이 없다"처럼 없다고 말하려면 그 조건(`--direct`·`--airline`)으로 찾아 확인한다.
- 가격은 조회 시점 값이라 예약 단계에서 바뀔 수 있다고 알린다. baenggipyo 는 예약·결제를 하지 않으니 결과의 `url` 로 안내한다.
- `id` 는 받은 그대로 같은 소스의 `flight` 에 넣는다. 소스끼리 통하지 않는다.
- 명령은 하나씩 차례로 부른다. `--verbose` 는 쓰지 않는다 (stderr 에 로그가 섞인다).
- 결과 JSON 이 여러 줄로 들여쓰기돼 오면 `BAENGGIPYO_PLAIN=1 baenggipyo …` 로 부른다. 한 줄 JSON 이면 붙이지 않아도 된다.

## 명령

`<소스>` 는 `naver` 또는 `skyscanner` 다. 국내선은 네이버가 가볍고 빠르다.

- 편도·왕복: `<소스> search flights <출발> <도착> --depart YYYY-MM-DD [--return YYYY-MM-DD]`. 다구간은 `--leg ICN-NRT-2026-11-01 --leg KIX-ICN-2026-11-05`
- 판매처별 가격·예약 링크: `<소스> flight <id>`
- 날짜별 최저가(추정가): `<소스> calendar <출발> <도착> --month YYYY-MM` (왕복은 네이버 `--trip-days N`)
- 목적지 미정(어디든지, 추정가): `<소스> search destinations <출발> --month YYYY-MM`
- 가격 변동(지난 60일, 네이버 국제선만): `naver price-trend <출발> <도착> --depart YYYY-MM-DD [--return YYYY-MM-DD]`
- 평소보다 싼 도시(추정가, 스카이스캐너만): `skyscanner deals <출발> --month YYYY-MM`
- 공항 후보: `<소스> search airports <이름>` (후보를 사용자에게 보여 줄 때만)
- 요청 제한 상태: `baenggipyo limits` (요청 없음)
- 처음 한 번(업데이트한 뒤에도 한 번): `baenggipyo install-browser`. 요청에 쓰는 Chromium 을 받는다 (수백 MB). 안 했으면 조회가 `BROWSER_UNAVAILABLE` 로 멈춘다. 조회 명령은 브라우저를 띄우느라 몇 초 더 걸린다

날짜가 미정이면 `calendar`, 목적지가 미정이면 `search destinations` 로 고른 뒤 `search flights` → `flight <id>` 로 간다. `calendar`·`search destinations` 가격은 최근 검색에서 모은 추정가라 `search flights` 로 실제 가격을 확인한다. 이 가격(`min_price_per_adult_krw`)은 성인 1명 기준이고 왕복이면 왕복 합계다. 가장 싼 좌석 하나의 값이라 여러 명이면 같은 가격 좌석이 모자라 성인 수를 곱한 값보다 비쌀 수 있다. 곱한 값은 어림값이라고만 말하고, 실제 총액은 `search flights --adults N`(소아·유아도 넣어)으로 확인한다.

## 응답 줄이기

결과 JSON 은 그대로 대화에 쌓인다. 필요한 만큼만 받는다.

- `search flights` 는 기본이 요약이다. 경유 대기 시간·기종이 필요할 때만 `--full` 을 붙인다. `--limit` 은 보여 줄 만큼만.
- "오전 출발"·"저녁에 돌아오는"처럼 시각대가 정해졌으면 `--depart-time 06-12`·`--return-time 18-24` 를 쓴다 (경계는 0·6·9·12·15·18·21·24시).
- 날짜가 미정이면 여러 날을 `search flights` 하지 말고 `calendar` 의 `cheapest_days`(싼 순 3일)부터 본다.
- `flight <id>` 는 기본으로 가장 싼 운임에만 예약 링크를 붙인다. 링크 하나가 수백~2천 자라 더 필요할 때만 `--offer-urls N`, 가격만 비교하려면 `--offer-urls 0` 을 쓴다. 네이버 국제선은 맨 위 `url`(200자쯤)이 그 항공권을 고른 화면이라 사용자에게 링크 하나만 주면 될 때도 `--offer-urls 0` 으로 충분하다. 링크를 뺀 운임은 `url` 키가 없고(`notes` 에 알림) 링크가 없는 판매처가 아니니, 그 판매처는 맨 위 `url`(원 사이트)에서 고르게 안내한다.

## 에러가 나면

`hint` 를 먼저 읽는다.

| code | 할 일 |
| --- | --- |
| `INVALID_ARGUMENT` | `message` 대로 옵션을 고친다. 같은 명령을 그대로 다시 부르지 않는다 |
| `AIRPORT_NOT_FOUND`, `AIRPORT_AMBIGUOUS` | 한글 도시 이름이나 `candidates` 의 IATA 코드로 다시 부른다 |
| `ROUTE_NOT_SUPPORTED` | `hint` 의 다른 소스로 찾는다 |
| `NOT_FOUND`, `FARE_UNAVAILABLE` | ID 를 그대로 복사했는지 본다. 매진·만료면 후보에서 빼고 `search flights` 로 다시 찾는다 |
| `RATE_LIMITED` | 바로 다시 부르지 않는다. `retry_after_seconds` 만큼 기다리거나 다른 소스를 쓴다 |
| `NETWORK_ERROR` | 잠시 뒤 한 번만 다시 부른다. `hint` 가 프록시 설정·인증서 설치를 가리키면 다시 불러도 같으니 사용자에게 알린다 |
| `UPSTREAM_ERROR`, `PARSE_ERROR` | 다른 소스를 쓰고 업데이트(`uv tool upgrade baenggipyo`)를 권한다. 단 `blocked: true`(사이트가 이 접속을 막음)는 업데이트로 풀리지 않으니 다른 소스만 쓴다. 첫 화면 5xx(사이트 장애)는 잠시 뒤 한 번만 다시 부르고 같으면 다른 소스를 쓴다. `reason: SEARCH_INCOMPLETE` 는 잠시 뒤 한 번 다시 부른다 |
| `BROWSER_UNAVAILABLE` | `hint` 를 따른다. 보통 `baenggipyo install-browser` 를 실행하고(셸을 쓸 수 있으면 직접, 수백 MB 라 시간이 걸린다. 아니면 사용자에게 실행하게 한다) 같은 명령을 한 번 다시 부른다 |
| `BROWSER_INSTALL_FAILED` | 에러의 `output`·`hint` 에 있는 원인(네트워크·권한)을 사용자에게 알린다 |
| `INTERNAL_ERROR`, `CLI_ERROR` | 에러 JSON 을 `baenggipyo --version` 과 함께 사용자에게 보여 준다. `hint` 가 `PYTHONUTF8=1` 이면 붙여 한 번 다시 부른다. `BAENGGIPYO_STATE_DIR` 이면 다른 소스도 같이 실패하니, 쓸 수 있는 절대 경로를 붙여 한 번 다시 부른다 |

더 자세한 설명: [설치](https://github.com/Rukkakka/baenggipyo/blob/main/docs/install.md) · [공통 규칙](https://github.com/Rukkakka/baenggipyo/blob/main/docs/common.md) · [네이버](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md) · [스카이스캐너](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md)

## 네이버

`baenggipyo guide naver` 가 이 절을 출력한다.

- **국내선 왕복은 결과 모양이 다르다.** `result.items` 대신 `result.legs[]`(가는 편·오는 편)에서 하나씩 고르고(항목은 `legs[].items`, 페이지 칸도 방향마다 따로), 가격은 편마다 따로다. 두 편의 `id` 를 함께 넣으면(`flight <가는 편 id> <오는 편 id>`) 왕복 예약 판매처와 가격이 나온다. 국내선 편도는 국제선과 같은 `result.items` 다.
- 국내선 기본은 웹처럼 출발시각순·좌석 전체다 (비즈니스석 줄도 섞인다). 가장 싼 편을 찾을 때는 `--sort price` 를 준다.
- 국내선은 공항 코드로 찾는다 (서울은 `GMP`). 국내선 다구간과 국내·국제가 섞인 노선은 `ROUTE_NOT_SUPPORTED` 다.
- 국내선에 유아가 있으면 네이버가 유아 운임을 주지 않아 `total_price_krw` 가 `null` 이다. 유아를 뺀 금액은 `price_per_adult_krw`·`price_per_child_krw` × 인원으로 말하고, 유아 요금은 예약 화면에서 확인하라고 한다. 소아 요금을 성인 요금으로 짐작하지 않는다.
- `search flights` 는 `--limit` 이 최대 200 이다. 결과가 `--limit` 만큼 꽉 차 `result.next` 가 있으면(국내선 왕복은 `legs[].next`) 같은 조건에 `--next <값>` 을 붙여 다음 묶음을 받는다 (처음 검색 뒤 약 15분 안, 값은 그대로, `--sort total` 과는 못 쓴다). 에러 `reason` 이 `NEXT_EXPIRED` 면 `--next` 를 빼고 처음부터, `NEXT_MISMATCH` 면 처음 검색과 같은 조건으로 다시 부른다. `notes` 가 이어 받을 값을 만들지 못했다고 하면 같은 `--next` 값으로 잠시 뒤 다시 부른다. [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#이어-받기---next)
- `search flights` 는 10~20초 걸린다. 같은 검색을 되풀이하지 않는다.
- `H1`(한 에어 시스템)처럼 표만 대신 파는 발권 전용 항공사의 편은 실제로는 다른 항공사가 운항하는데, 네이버가 운항 항공사도 H1 로 줘서 `operating_airline` 이 나오지 않는다. 고를 수 있는 항공사로 세지 않는다. 출발·도착 시각이 같은 다른 항공사 편이 있으면 같은 비행기일 수 있다고만 말하고 단정하지 않는다. 다른 항공사끼리 시각이 우연히 같기도 하고, `--airline`·`--limit` 때문에 실제 운항 편이 결과에 없을 수도 있다. 경유 항공권의 H1 구간은 기본 출력에 구간 시각이 없으니 `--full` 로 본다.
- 대표 가격은 어떤 결제수단으로도 받는 운임의 최저가이고 이벤트 할인을 반영한 값이다 (할인 전 정가는 `--full` 의 `regular_*`, 키가 없으면 할인이 없다). 카드 할인은 `--card` 를 줘야 나오고(기본은 끔), `card_discount_price_per_adult_krw` 는 특정 카드·결제수단으로만(실적 조건이 붙기도 한다) 받는 성인 1인 가격이라, 대표 가격처럼 말하지 말고 `card_discount_name` 과 함께 알린다.
- `search flights --card` 로 찾은 항공권(특히 대표 가격이 `null` 이고 `card_discount_*` 만 있는 것)은 `flight` 에도 `--card` 를 준다. 안 주면 카드 운임을 받지 않아 `FARE_UNAVAILABLE` 이 날 수 있다 (`hint` 가 알려 준다).
- 아이 동반으로 가족 합계가 싼 순을 보려면 `--sort total` (기본 가격순은 성인 1인 가격 순이다). 앞쪽 일부 안에서 세우니 `notes` 를 읽는다.
- `flight` 의 `offers` 순서는 국제선은 네이버 순서(광고 운임 `ad: true` 맨 위, 모든 결제수단 운임, 결제수단 조건 운임)이고 대표 가격 운임과 가장 싼 운임은 `--limit` 에 잘려도 들어 있다. 국내선은 싼 순(광고 운임은 뒤)이다. `ad: true` 운임은 웹 광고 칸의 실시간이 아닌 가격이라 최저가로 말하지 않는다. 검색 뒤 15분이 지났으면 다시 검색하고 `notes` 로 알린다.
- 국내선 같은 날 왕복의 오는 편은 가는 편 전체 중 가장 이른 도착(`notes` 의 `가장 이른 도착(HH:MM)`) 뒤에 떠나는 것만 나와, 받은 가는 편 중 일부와는 시간이 맞지 않을 수 있다. 고른 가는 편의 도착 뒤에 떠나는 오는 편을 고르고, 맞지 않는 짝을 `flight` 에 넣으면 `INVALID_ARGUMENT` 다.
- 국제선 `flight` 의 판매처 운임에는 `same_day_free_cancel: true`(네이버가 "결제당일 무료취소" 로 표시, 국내선도. 키가 없으면 표시가 없다는 뜻이지 안 된다는 뜻이 아니다)와 `fare_rules`(판매처가 알린 위탁·기내 수하물·환불·변경 조건, 판매처가 줄 때만 키가 있다. `null` 은 판매처가 확인하지 않은 것이라 가능·불가로 말하지 않는다)가 붙는다. `fare_rules` 조회로 `flight` 요청이 많아야 출력 운임 수(`--limit`)만큼 늘고, 실패하면 그 운임만 `fare_rules` 없이 나오며 `notes` 로 알린다.
- 도시 왕복(`SEL`→`TYO` 등) `search flights` 에는 갈 때 내린 공항과 다른 공항에서 돌아오거나 처음 떠난 공항과 다른 공항으로 돌아오는 항공권이 섞일 수 있다 (`notes` 로 알린다). 사용자에게 보여 줄 때 `journeys` 의 공항 코드를 확인한다.
- `--trip-days` 는 가는 날과 오는 날을 모두 센다 (3박 4일 = 4).
- `search flights`·`flight` 여정의 `stops` 는 갈아타지 않고 중간 공항에 내렸다 뜨는 경유(구간의 `technical_stops`)도 센다. 웹 "경유 N" 과 같다. 다만 `--direct` 는 웹 "직항만" 처럼 그런 편도 직항(`stops: 0`)으로 주니, 내렸다 뜨는 편까지 빼려면 `--stop 0` 을 쓴다. `calendar`·`search destinations` 의 `stops` 는 그런 경유를 세지 않아 더 적을 수 있다.
- 국제선 `search flights` 만 `--stop`·`--duration-max`·`--price-min`·`--price-max`·`--same-airline`·`--desc`·오는 편 정렬(`--sort 오는편출발시각`)이 된다. 국내선에 주면 `INVALID_ARGUMENT` 다. `--price-max` 를 걸면 네이버가 상한을 넘는 판매처 운임을 빼 `seller_count` 가 상한 안의 판매처 수다 (모든 판매처는 `flight`). `tags` 는 웹 배지이고, `flight` 의 `overseas_seller: true` 는 웹이 "해외업체" 로 표시하는 판매처다. [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#2-search-flights--항공권-찾기)
- `calendar --depart YYYY-MM-DD` 는 가는 날이 정해졌을 때 오는 날별 왕복 최저가, `--anytime` 은 달이 미정일 때 약 1년 중 싼 순이다. 날마다 `airline_codes`·`stops` 가 붙는다. [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#4-calendar--날짜별-최저가)
- `price-trend` 의 `items[].date` 는 여행 날짜가 아니라 그 일정을 검색한 날이고, 값은 그날의 최저가라 지금 살 수 있는 가격이 아니다. 지금 가격은 `search flights` 로 보고 평소보다 싼지 견줄 때만 쓴다. [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/naver.md#6-price-trend--가격-변동)
- `search destinations` 는 나라가 정해졌으면 `--country JP` 로 거른다 (ISO 코드라 영국은 `GB`). 목적지마다 날짜는 그 달(`--month` 가 없으면 여러 달)에서 가장 싼 하루라, 기간이 정해졌으면 `--month` 를 주고, 기간이 그 달 일부("12월 둘째 주")면 날짜가 기간 밖인 목적지도 빼지 말고 `calendar` 로 그 기간 가격을 본다.

## 스카이스캐너

`baenggipyo guide skyscanner` 가 이 절을 출력한다.

- 성인은 8명까지다 (네이버는 9명). `search airports` 결과에 `near` 가 있는 후보는 검색한 장소가 아니라 그 근처 공항이다 (예: '부산' 의 울산. `near: null` 이면 근처 공항인데 기준 장소 이름을 모르는 것이다). 금액은 웹처럼 올림한 원 정수다.
- **봇 차단으로 몇 시간씩 막힐 수 있다.** 막히면 `RATE_LIMITED`(`reason: blocked`·`cooldown`), 분당 상한 때문에 60초 넘게 기다려야 하면 `RATE_LIMITED`(`reason: budget`)다. 어느 쪽이든 기다리지 말고 네이버로 같은 조회를 한다. 사이트 첫 화면 자체가 막혀도 같은 `RATE_LIMITED`(`reason: blocked`)다. 네이버로 안 되는 것(국내선 다구간, 국내·국제가 섞인 노선)이나 비교가 꼭 필요할 때만 부른다. 검색 한 번에 4~7회 들고, 첫 화면 준비에 명령마다 몇 초(이어 쓸 때 실측 6~7초) 들고, 사이트가 느리면 1분 남짓 든다.
- 가격은 **모든 승객 합계**뿐이라 성인이 2명 이상이면 `price_per_adult_krw` 가 null 이다. 나눠서 1인 요금이라고 말하지 않는다.
- 직항·경유 횟수(`--stop`)·소요시간(`--duration-max`)·항공사·동맹(`--alliance`)·경유 공항 제외(`--exclude-layover`) 조건과 정렬은 받은 결과에서 baenggipyo 가 하고, `search.total_count` 는 거르기 전 수다. 국내선 왕복은 결과가 수천 건이라 느리다.
- 기본 정렬은 가격순이고 웹 결과 화면과 같은 순서는 `--sort 추천` 이다. `search.min_prices_by_stops` 는 스카이스캐너가 준 경유 횟수별 최저가(모든 승객 합계, 조건을 걸기 전 기준)라 "직항 최저가가 얼마냐" 에 바로 쓴다. 검색이 덜 끝났으면 받은 데까지만 센 값이라 `null` 이다. `url` 에는 정렬과 직항만 담겨 다른 필터는 링크에서 빠진다.
- `flight <id>` 는 같은 조건으로 다시 검색해 찾고, 판매처 가격은 웹 상세 화면과 같은 값이라 `search flights` 의 가격·`seller_count` 와 다를 수 있다. 사용자에게는 `flight` 값을 말한다. `flight` 의 대표 가격은 웹 맨 윗줄 가격이라 `offers` 의 최저가보다 비쌀 수 있으니, 최저가는 `offers` 에서 고른다. 한 번에 3~11회 들어 꼭 필요한 항공권만 연다.
- `self_transfer: true` 는 표를 따로 사서 갈아타는 셀프 환승이다. 연결편을 놓쳐도 보호받지 못하고 짐을 다시 부쳐야 할 수 있으니, 일반 경유편처럼 말하지 말고 이 위험을 함께 알린다. `self_transfer` 키가 없으면 셀프 환승이 아니다 (`null` 은 모름).
- `calendar` 는 편도만 된다. `search destinations` 는 목적지 IATA 코드를 주지 않고(`code: null`) `sky_code`(`CJUA`)는 검색에 쓸 수 없으니 `city` 이름으로 찾는다. `search destinations` 가격은 그 기간 어느 날의 최저가라 편도면 `calendar`(그 달 `--month`)로 그날을 찾은 뒤 `search flights` 하고, 왕복이나 `--direct` 면 그 기간 날짜로 `search flights` 한다 (`calendar` 는 편도만, 직항 거르기 없음). `min_price_per_adult_krw` 가 `null` 인 도시는 가격을 모르는 곳이니(맨 뒤에 온다) 싸다고도 비싸다고도 말하지 않는다.
- `deals` 는 스카이스캐너가 고른 도시만 싼 순으로 세운 것이라 가장 싼 도시가 빠질 수 있고(더 많은 도시(출발지마다 최대 약 200곳)의 최저가는 같은 달 `--month` 를 준 `search destinations`, 왕복은 `--round-trip`, 직항은 `--direct` 도) 날짜가 없다. 값(`indicative_price_per_adult_krw`)은 지표 가격이지 그 달 최저가가 아니다. 고른 도시는 `search destinations` 처럼 날짜를 찾는다. `cheaper_than_usual_per_adult_krw` 는 평소보다 쌀 때만 있다. [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#6-deals--평소보다-싼-도시)
- 12~17세 아이는 `--child-age 15` 처럼 나이로 준다 (`--adults` 에 넣으면 조금 비싸게, `--children` 에 넣으면 8세 요금으로 나온다). [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#2-search-flights--항공권-찾기)
- `--nearby-origin`·`--nearby-destination` 을 켜면 `journeys` 의 공항이 입력과 다를 수 있으니 사용자에게 보여 줄 때 공항 코드를 확인한다 (편도·왕복만).
- `search destinations` 는 출발지마다 도시가 최대 약 200곳까지만 온다 (꽉 차면 `[일부]` 안내). 목록에 없는 도시나 조건으로 0곳이 된 지역도 항공권이 없다는 뜻이 아니니 `search flights` 로 그 도시를 직접 찾는다. `search destinations` 는 `--theme`(여러 개면 모두에 드는 도시)·`--continent`(여러 개면 하나에 드는 도시)·`--price-max` 로 거르고 도시마다 `continent`·`themes` 가 있다. `themes` 는 `[]` 가 테마 없음, `null` 이 모름이다. [자세히](https://github.com/Rukkakka/baenggipyo/blob/main/docs/skyscanner.md#5-search-destinations--어디든지)
- `flight` 의 구간마다 `aircraft`(기종)와 `amenities`(좌석 배열·간격·기내식·와이파이·엔터테인먼트·전원)가 있다. 스카이스캐너가 유료·포함으로 알려 주지 않은 값은 `null` 이고, 없는지 모르는지는 가리지 않는다. `search flights` 에는 `amenities` 가 없다.
- `flight` 의 `seller_rating` 은 스카이스캐너가 주는 판매처 평점(0~5)이고 평점이나 후기가 없으면 `null` 이다. `calendar` 의 `price_level`(`낮음`·`보통`·`높음`)은 스카이스캐너가 날짜마다 매긴 등급이다.
