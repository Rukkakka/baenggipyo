# 네이버 항공권 CLI 사용법 (`baenggipyo naver`)

[설치](install.md) · [공통 사용 규칙](common.md) · [개발 가이드](development/providers/naver.md)

> 금액은 **원**, 시각은 **각 공항 현지 시각**이다. 출력 형식·누락값·에러 대응·요청 제한 같은 공통 규칙은
> [공통 사용 규칙](common.md)에 있고, 이 문서는 네이버에만 있는 내용을 적는다.
>
> 국제선과 국내선을 모두 찾는다. **국내선 왕복은 결과 모양이 다르다** ([국내선](#국내선-김포제주-등)). 국내선 다구간과 국내·국제가 섞인 노선은
> `ROUTE_NOT_SUPPORTED` 이니 [스카이스캐너](skyscanner.md)를 쓴다.

## 한눈에 보기

| 명령 | 하는 일 | 무엇을 넣나 | 요청 수 | 다음에 쓰는 곳 |
| --- | --- | --- | --- | --- |
| `search airports` | 공항·도시 IATA 코드 찾기 | 이름 또는 코드 | 1 | `search flights`, `calendar`, `explore` |
| `search flights` | 편도·왕복·다구간 항공권 (국내선은 편도·왕복) | 출발·도착과 날짜 | 공항 입력마다 1 + 1~2 (국제선 10~20초, 국내선 수 초) | `flight` |
| `flight` | 항공권의 판매처별 가격·예약 링크 | 항공권 ID (국내선 왕복은 둘) | 2~4 (국내선 왕복이 가장 많다. 만료됐으면 더). 국제선은 운임 조건 조회로 출력한 판매처 운임 중 조회 주소가 있는 판매처·주소마다 1 더 (많아야 `--limit` 회, 기본 10) | — |
| `calendar` | 날짜별 최저가 (추정가). 한 달, 가는 날을 정한 오는 날별(`--depart`), 달을 정하지 않은 싼 순(`--anytime`) | 출발·도착과 달 (또는 가는 날, 또는 `--anytime`) | 3 | `search flights` |
| `explore` | 어디든지: 목적지별 최저가 (추정가) | 출발지와 달 | 2 | `calendar`, `search flights` |
| `price-history` | 같은 일정의 지난 60일 가격 변동 (국제선만, 지금 살 수 있는 가격이 아님) | 출발·도착과 날짜 | 공항 입력마다 1 + 1 | — |

표의 요청 수는 명령이 보내는 API 요청 수다. `limits` 에는 CORS 사전 요청 때문에 대개 두 배가, 첫 화면을 새로 열 때(30분마다)는 몇 건이 더 쌓인다 (예: `search airports` 가 2, 첫 화면을 새로 열면 5). 자세한 것은 [요청 제한](common.md#요청-제한과-limits)에 있다.

### 보통 이렇게 이어서 쓴다

```
항공권 찾기   search airports ─▶ search flights ─▶ flight
날짜 고르기   calendar ─▶ search flights --depart <싼 날> ─▶ flight
목적지 고르기 explore ─▶ calendar / search flights
싼지 견주기   search flights ─▶ price-history (국제선)
```

### 출발지·도착지 넣는 법

모든 명령이 IATA 코드나 이름을 받는다.

- 3글자 코드는 같은 코드의 **공항**을 먼저 고르고, 공항이 없으면 **도시**를 고른다. `ICN`·`NRT`·`BKK` 는 공항, `SEL`·`TYO`·`OSA` 는 도시다.
  도시 코드는 그 도시의 모든 공항을 찾는다 (`SEL` = 인천·김포, `TYO` = 나리타·하네다).
- 이름은 이름이 똑같은 도시, 없으면 공항을 고른다 (`도쿄` → `TYO`). 그 도시의 공항이 하나뿐이면 그 공항으로 찾는다 (`인천` → 인천국제공항 `ICN`. 도시 인천으로
  찾으면 네이버가 김포 출발까지, 도시 김포로 찾으면 인천 출발까지 준다). 이름이 똑같은 곳이 없어도 후보가 모두 같은 공항 하나를 가리키면 그 공항으로
  찾는다 (`김해` → 도시 부산·김해국제공항 모두 `PUS`). 그것도 아니면 도시 이름이 입력과 같은 공항이 하나뿐일 때 그 공항으로 찾는다
  (스카이스캐너 `부산` → 부산 김해 `PUS`, 자동완성에 부산 도시 후보가 없다). 정하지 못하거나 이름이 똑같은 곳이 여럿이면 `AIRPORT_AMBIGUOUS` 와 후보를 준다
  (`포틀랜드` → `PDX`·`PWM` 두 도시).
- 없는 3글자 코드는 비슷한 후보가 하나뿐이어도 그곳으로 찾지 않고 `AIRPORT_NOT_FOUND` 다. `hint` 에 비슷한 후보를 적는다 (`SEO` → 후보 `SEL` 서울).
- 대문자 4글자(ICAO `RKSI`, 대문자로만 쓴 이름 `JEJU`)는 요청 없이 `AIRPORT_NOT_FOUND` 다 ([공통 규칙](common.md#출력-규칙)). 한글 도시
  이름(`제주`)이나 IATA 코드로 다시 넣는다.
- 공항·도시를 고르는 데 입력마다 요청이 1회 든다.

---

## 1. `search airports` — 공항·도시 코드 찾기

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<이름>` | 공항·도시 이름 (한국어·영어) 또는 코드 |
| `--limit` | 후보 수 (1~20, 기본 10) |

반환: `query`, `returned`, `airports[]` — `code`, `type`(`공항`·`도시`), `name`, `city`, `country`, `airports`(도시만, 속한 공항 코드), `domestic`. (`near`·`distance_km` 는 [스카이스캐너](skyscanner.md#1-search-airports--공항도시-코드-찾기)만 준다.)

```bash
baenggipyo naver search airports 오사카
```

## 2. `search flights` — 항공권 찾기

| 분류 | 옵션 | 넣을 수 있는 값 |
| --- | --- | --- |
| 노선 | `<출발>`, `<도착>` | IATA 공항·도시 코드 또는 이름 |
| | `--depart` | 가는 날 `YYYY-MM-DD` (오늘 이후) |
| | `--return` | 오는 날. 주면 왕복 |
| | `--leg` | 다구간 구간 `출발-도착-YYYY-MM-DD`. 구간마다 반복. `<출발> <도착>`·`--depart`·`--return` 과 함께 쓰지 않는다 |
| 승객 | `--adults` / `--children` / `--infants` | 성인(1~9, 기본 1)·소아(만 2~11세)·유아(만 2세 미만, 성인 수 이하). 모두 9명까지 |
| 조건 | `--cabin` | `일반석`·`프리미엄일반석`·`비즈니스석`·`일등석`. 기본은 웹과 같이 국제선 `일반석`, 국내선 전체(`search.cabin` 이 `전체`). 영어 `economy`·`premium_economy`·`business`·`first` 도 받는다 |
| | `--direct` | 직항만. 웹 "직항만" 과 같아 한 편명 안에서 갈아타지 않고 내렸다 뜨는 편도 `stops: 0` 직항으로 온다 (그런 편까지 빼려면 국제선 `--stops 0`) |
| | `--stops` | 경유 횟수만: `0`(직항)·`1`·`2`(2회 이상). 반복하거나 쉼표 (`--stops 0,1`). 한 구간 안에서 갈아타지 않고 내렸다 뜨는 경유도 센다. 국제선만. `--direct` 와 `--stops 1`·`2` 는 함께 못 쓴다 |
| | `--max-duration` | 구간마다 소요시간 상한 (시간, 0.5~100, `10.5` 처럼 소수 가능. 경유 대기 포함). 왕복이면 가는 편·오는 편 각각에 건다. 국제선만 |
| | `--min-price` / `--max-price` | 성인 1인 가격 하한·상한 (원). 한쪽만 줘도 된다. 하한이 상한보다 크면 사용법 오류다. 국제선만. 상한은 `seller_count` 에도 영향을 준다 (아래 "가격 상한") |
| | `--same-airline` | 모든 구간의 항공사가 같은 항공권만 (웹 "동일한 항공사 조합만 보기"). 편도에도 걸린다. 국제선만 |
| | `--airline` | 항공사 IATA 코드만 (`KE,OZ`). 반복하거나 쉼표 |
| | `--depart-time` | 가는 편(다구간은 첫 구간) 출발 시각대 `시작시-끝시` (`06-12`, `18-24`). 경계는 0·6·9·12·15·18·21·24시만 받고 시작 시는 넣고 끝 시는 뺀다. 자정을 넘는 시각대(`21-06`)는 받지 않으니(`INVALID_ARGUMENT`) `21-24` 와 `00-06` 으로 두 번 찾는다 |
| | `--return-time` | 오는 편 출발 시각대. 왕복(구간이 둘인 검색)에서만, 값은 `--depart-time` 과 같다 |
| 결과 | `--sort` | `가격`·`출발시각`·`소요시간`·`합계`(소아·유아까지 모든 승객 합계 순)·`오는편출발시각`·`오는편소요시간`(오는 편 기준, 왕복 국제선만). 기본은 웹과 같이 국제선 `가격`, 국내선 가는 편 출발시각 빠른 순·오는 편 늦은 순. 국내선에 `출발시각` 을 주면 두 방향 모두 빠른 순이다 (웹에서 두 방향 모두 "출발시각 빠른 순" 을 고른 것과 같다). 영어 `price`·`departure`·`duration`·`total`·`return_departure`·`return_duration` 도 받는다 |
| | `--desc` | 정렬을 내림차순으로 (가격 높은 순, 출발 늦은 순, 소요시간 긴 순). 국제선만이고 `--sort 합계` 와는 함께 못 쓴다 |
| | `--limit` | 돌려줄 항공권 수 (1~50, 기본 10) |
| | `--card` | 카드·간편결제 할인 운임도 받는다 (네이버 웹의 카드혜택 켬). 국제선만이고, 국내선은 늘 카드 할인을 따로 낸다 (국내선에 주면 무시한다) |
| | `--brief`(기본) / `--full` | 기본은 고르는 데 필요한 키만 낸다. `--full` 이면 구간별 공항·시각·기종, 항공권 `url` 까지 ([응답 줄이기](common.md#응답-줄이기)) |

조건(직항·경유 횟수·좌석·항공사·출발 시각대·소요시간·가격대·같은 항공사)과 정렬(`합계` 제외)은 네이버 서버가 건다. "오전 출발"처럼 시각대가 정해졌으면 `--limit` 을 늘려 직접 고르지 말고
`--depart-time`·`--return-time` 을 쓴다 (서버가 그 시각대에서 싼 순으로 준다). 경유 횟수·소요시간·가격대·같은 항공사 조건과 오는 편 정렬·`--desc` 도 같다.
이 옵션들은 국제선만이다. 국내선 노선에 하나라도 주면 `INVALID_ARGUMENT` 이고 `message` 가 준 옵션을 알린다 (예: `국내선 검색에는 쓸 수 없는 옵션입니다: --stops, --desc, --sort 오는편출발시각`). 옵션을 빼고 다시 부른다.
항공권 ID 에는 이 조건을 담지 않는다. `flight <id>` 는 조건 없이 그 항공권의 모든 판매처를 보여 준다 (`--airline`·시각대와 같다).

반환: `search`(검색 조건과 원 사이트 결과 페이지 `url`), `returned`, `itineraries[]`
([공통 항공권 필드](common.md#공통-항공권-필드)). 네이버만 주는 필드:

| 필드 | 의미 |
| --- | --- |
| `regular_price_per_adult_krw` | 이벤트 할인 전 **성인 1인** 정가. `search flights` 는 `--full` 에서만 나오고 (`flight` 의 `offers[]` 에는 늘 나온다), 할인이 없으면 키가 없고 할인가를 썼는데 정가를 모르면 `null` 이다 |
| `regular_total_price_krw` | 이벤트 할인 전 모든 승객 합계 정가. `search flights` 는 `--full` 에서만 (`flight` 의 `offers[]` 에는 늘), 할인이 없으면 키가 없고 할인가를 썼는데 정가 합계를 모르면 `null` 이다 |
| `card_discount_price_per_adult_krw` | `--card` 를 줄 때만 나온다. 특정 카드·간편결제로만 받는 **성인 1인** 최저가. 대표 가격보다 싼 할인이 없으면 키가 없다 |
| `card_discount_name` | 그 결제수단과 조건 (예: `성인/KB국민카드(이용실적 충족시)`) |
| `card_discount_category` | 분류 (`신용카드(즉시할인)`, `신용카드(실적충족/청구할인)`, `간편결제`) |
| `tags` | 국제선만. 네이버 웹이 그 항공권에 붙이는 배지. 값은 `예약 많은`·`많이 찾는`·`최저가`·`직항 최저가`·`최단 비행시간` 이고 이 순서다 (웹처럼 "직항 최저가" 는 "최저가" 가 없을 때만). 배지가 있을 때만 키가 있고 `flight`(상세)에는 없다 |

- **대표 가격**(`price_per_adult_krw`, `total_price_krw`)은 어떤 결제수단으로도 받을 수 있는 운임의 최저가이고, 웹이 보여 주는 값처럼 이벤트 할인
  (웹의 'N만원 할인')이 있으면 할인 뒤 가격이다. 승객 유형마다 할인가가 0 보다 크면 할인가, 아니면 정가다. 할인 전 정가는 `regular_*` (`--full`)로 준다.
  기본은 카드혜택을 끄고(`--card` 없이) 찾아 카드 할인 운임이 오지 않고 `card_discount_*` 키도 없다. `--card` 를 주면 카드 할인가를 `card_discount_*` 로
  따로 내고, 그 할인가는 해당 카드로 결제하고 실적 조건 등을 채워야 받을 수 있으니 사용자에게 조건과 함께 알린다.
- 모든 결제수단 운임이 없으면 대표 가격이 `null` 이다. 카드 할인 운임만 있으면 `card_discount_*` 로만 살 수 있고, 그것도 없으면 가격을 모르니
  `flight` 로 판매처별 운임을 본다. 어느 쪽인지 `notes` 로 알린다.
- `total_price_krw` 는 승객 유형별 1인 운임 × 인원의 합이다.
- `--sort 가격` 은 네이버 웹의 '카드혜택 끔' 가격순(할인 반영 성인 1인 가격 순)과 같고 서버 순서 그대로다. 소아·유아가 있어도 합계 순으로 바뀌지
  않는다. `--card` 를 주면 웹 기본(카드혜택 켬)과 같은 카드 할인가 기준 순서다. 웹은 카드혜택을 기본 켬으로 두지만 baenggipyo 는 기본 끔이다 (카드 할인가는 그 카드가 있어야 살 수 있어서, [이유](https://github.com/Rukkakka/baenggipyo/blob/main/docs/development/providers/naver.md#웹과-다른-점)).
- `--sort 합계` 는 소아·유아까지 모든 승객 합계(`total_price_krw`) 순이고 웹에 없는 정렬이다. 소아·유아가 있거나 `--card` 일 때만 가격순으로 `--limit` 의 3배를 받아 합계로 다시 세운 뒤
  자른다. 성인만이고 카드혜택 끔이면 합계 순이 가격순과 같아 `--limit` 만 받는다 (`--card` 면 서버 가격순이 카드 할인가 기준이라 합계 순과 다르다). 받은 수가 3배만큼이면 범위 밖에 합계가 더 싼 항공권이 있을 수 있어 `notes` 로 알리고, 3배를 받지 않았거나(성인만·카드혜택 끔) 3배에 못 닿았는데 `--limit` 에 잘리면 일반 안내(더 있을 수 있음)가 나온다.
  합계가 `null` 인 항공권은 맨 뒤이고, 받은 항공권 모두 합계를 모르면 합계 순으로 세우지 못하고 네이버 가격순이라고 `notes` 로 알린다.
- 조건에 맞는 항공권이 하나도 없으면 `itineraries` 가 `[]` 이고 `notes` 로 알린다. 매진인지, 운항하지 않는지, 판매처가 결과를 주지 않았는지는
  알 수 없다. 같은 조건도 잠시 뒤에 다시 찾으면 나오기도 한다.
- `cheapest_seller` 는 네이버가 이름을 알려 주지 않는 판매처면 `null` 이다.
- `aircraft`(기종)는 네이버가 준 그대로라 이름(`Airbus A321`)과 IATA 기종 코드(`738`)가 섞여 온다. 모르면 `null` 이다.
- 운항 항공사(`operating_airline`)는 네이버가 판매 항공사와 다른 운항 항공사를 줄 때(코드셰어)만 있다. `H1`(한 에어 시스템)처럼 표만 대신 파는
  발권 전용 항공사의 편은 실제로는 다른 항공사가 운항하는데, 네이버가 운항 항공사도 H1 로 줘서 이 키가 없다. 출발·도착 시각이 같은 다른 항공사 편과
  같은 비행기일 수 있지만 다른 항공사끼리 시각이 우연히 같기도 해, baenggipyo 는 합치거나 거르지 않고 받은 그대로 낸다.
- `--limit` 만큼 받았으면 더 있을 수 있다고 `notes` 로 알린다. 늘리면 응답이 커지고 느려진다.
- 국제선 도시 왕복(`SEL`→`TYO` 등)은 갈 때 내린 공항과 다른 공항에서 돌아오거나(예: 인천 출발 → 하네다 도착 / 나리타 출발 → 인천 도착) 처음 떠난 공항과 다른 공항으로 돌아오는(예: 김포 출발 → 나리타 도착 / 나리타 출발 → 인천 도착) 항공권이 섞일 수 있다. 네이버 웹은 "출도착 동일 공항 요금만 보기" 를 기본으로 켜 빼지만 baenggipyo 는 서버에 그 조건을 보내지 않아 같이 온다 (웹에서 그 체크박스를 끄면 같은 항공권이 보인다). 섞이면 `notes` 로 개수를 알리고, 구간별 공항은 `journeys` 에서 확인한다. 공항 코드(`ICN`↔`NRT`)로 찾으면 서버가 같은 공항 왕복만 준다.
- 수하물 `baggage_included`: 네이버가 일부만 유료로 알려도(`PARTIAL`) 웹처럼 `false`(불포함)다.
- 판매처가 60초 안에 다 응답하지 않으면 받은 데까지 돌려주고 `notes` 로 알린다.
- **경유(`stops`·`stopover_airports`)** 는 네이버 웹의 "경유 N" 과 같게 센다. 한 구간 안에서 비행기를 갈아타지 않고 중간 공항에 내렸다 뜨는 경유(같은 편명으로 이어지는 기착)도
  세고, 그 구간의 `technical_stops`(`airport`, `duration_minutes`)로 알린다 (그런 경유가 있을 때만 키가 있고 요약(`--brief`)에서도 남는다). 지나는 순서대로 `stopover_airports` 에
  들어가므로 `stops` 가 구간 수 - 1 보다 클 수 있다. 네이버가 공항이나 머무는 시간을 주지 않으면 그 값은 `null` 이다 (그래도 경유 횟수에는 센다). `--stops` 는 서버가 숨은 경유까지 세어 거른다.
  `--direct` 는 다르다. 웹 "직항만" 과 같은 조건이라 네이버가 그런 편을 숨은 경유 없이 직항으로 준다 (웹도 그 화면에서는 "직항" 으로 그린다). 내렸다 뜨는 편까지 빼려면 `--stops 0` 을 쓴다.
  ```json
  {"airline": "중국남방항공", "flight_number": "CZ8095", "technical_stops": [{"airport": "CSX", "duration_minutes": 150}]}
  ```
- **가격 상한**(`--max-price`): 네이버가 항공권을 고를 뿐 아니라 항공권 안에서 상한을 넘는 판매처 운임도 빼고 준다. 그래서 `seller_count` 가 **상한 안의 판매처 수**가 되고
  (판매처 23곳이던 항공권이 1곳으로 올 수 있다), 결과가 있으면 `notes` 로 알린다. 모든 판매처는 `flight` 로 확인한다. `--card` 와 함께면 모든 결제수단 운임이 상한을 넘어 빠지고 카드 할인 운임만
  남은 항공권이 대표 가격 `null`·`card_discount_*` 만 있는 항공권으로 올 수 있다 (이때 `notes` 가 `flight` 에 `--card` 를 줘서 확인하라고 한다). 하한(`--min-price`)은 항공권만 고르고 판매처 수는 그대로다.
- **오는 편 정렬**(`--sort 오는편출발시각`·`오는편소요시간`)은 왕복에만 쓴다. `--desc` 는 가격·출발시각·소요시간 정렬을 거꾸로 세운다.
- 조건에 맞는 항공권이 없으면 `itineraries` 가 `[]` 이고 안내가 직항·경유 횟수·항공사·시각대·소요시간·가격대·좌석 등급 조건이나 날짜를 바꿔 보라고 한다.
- 옵션 오류: 사용법 오류(exit 2, 서버를 부르기 전)는 `--direct` 와 `--stops 1`·`2` 함께, `--min-price` 가 `--max-price` 보다 큼, `--sort 합계 --desc`, 구간이 하나(편도)이거나 셋 이상인
  검색에 오는 편 정렬이다. `INVALID_ARGUMENT` 는 구간이 둘이어도 왕복이 아닌 다구간에 오는 편 정렬(`오는 편 정렬은 왕복에만 씁니다`)과 국내선 노선에 국제선 전용 옵션을 준 경우다.

```bash
baenggipyo naver search flights ICN NRT --depart 2026-11-15 --return 2026-11-20
baenggipyo naver search flights SEL OSA --depart 2026-12-01 --direct --adults 2 --limit 5
baenggipyo naver search flights --leg ICN-NRT-2026-11-15 --leg KIX-ICN-2026-11-20
baenggipyo naver search flights ICN ADD --depart 2026-12-17 --stops 0,1 --limit 30
baenggipyo naver search flights ICN NRT --depart 2026-12-17 --return 2026-12-21 --max-duration 2.5 --min-price 480000 --max-price 600000 --same-airline --sort 오는편출발시각 --desc --limit 20
```

### 국내선 (김포↔제주 등)

출발·도착이 모두 국내면 국내선 API 로 찾는다. 네이버 화면처럼 **가는 편과 오는 편을 따로 고르는** 구조라 왕복은 결과 모양이 다르다.

- 편도 반환: 국제선과 같다 — `search`, `returned`, `itineraries[]`.
- 왕복 반환: `search`, `legs[]` — 방향마다 `direction`(`가는 편`·`오는 편`), `origin`, `destination`, `date`, `returned`, `itineraries[]`.
  `itineraries` 가 맨 위에 없다.
- `itineraries[]` 의 항목은 편 하나다 (`trip_type: 편도`, 여정 1개). 국내선에만 있는 필드: `direction`, `seat_class`(`특가석`·`특가석-환불불가`·
  `특가석-수하물유료`·`할인석`·`일반석`·`비즈니스석`), `seats_left`(남은 좌석). `baggage_included` 는 수하물 유료 특가석만 `false` 이고 나머지는 모름(null).
- 가격은 편마다 따로다. 왕복 비용은 고른 두 편의 합이고, 두 편 `id` 를 함께 `flight` 에 넣으면 왕복으로 파는 판매처와 가격이 나온다.
- 공항 코드로 찾는다. 공항이 하나뿐인 도시(`CJU`, `PUS`, 이름 `제주`)는 그 공항으로 바꾸고, 공항이 여럿인 도시(`SEL`)는 `INVALID_ARGUMENT` 다 (서울은 `GMP`).
- 기본은 네이버 국내선 웹 기본과 같다: 좌석 전체(같은 편의 특가석·할인석·일반석·비즈니스석이 줄마다 따로 나온다), 가는 편은 출발시각 빠른 순, 오는 편은
  출발시각 늦은 순. `--sort 출발시각` 을 주면 오는 편도 빠른 순이라 기본과 다르다. 싼 편을 찾으려면 `--sort 가격`, 일반석만 보려면 `--cabin 일반석` 을 준다.
- `--sort 가격` 은 네이버 국내선 가격순 그대로다. 국내선 가격순은 카드 할인이 있어도 대표 가격 순이라 더 받아 다시 세우지 않는다. `--sort 합계` 는
  받은 `--limit` 편 안에서 합계로 다시 세운다. 소아·유아가 있고 합계를 알며 받은 편이 `--limit` 에 닿으면 "합계 순은 앞의 `--limit` 편 안에서 세웠다" 는 `notes` 한 줄을 낸다 (왕복은 `가는 편·오는 편: ` 을 앞에 붙인다). 성인만이면 합계 순이 가격순과 같아 일반 "더 있을 수 있다" 안내 한 줄뿐이다. 합계를 몰라 세우지 못하면 가격순이라고 `notes` 로 알리고 원인을 괄호에 적는다 (유아 / 소아 운임을 주지 않는 판매처 운임뿐 / 가격을 모르는 편뿐). 닿지 않으면 알림이 없다. `--card` 는 쓰지 않는다.
- **같은 날 왕복**이면 오는 편은 받은 가는 편(`--limit`·`--sort` 로 고른 목록) 중 가장 이른 도착 뒤에 떠나는 편만 받는다 (웹에서 그 가는 편을 고른 것과 같은 조건, `notes` 로 알린다). `flight` 에 오는 편이 가는 편
  도착보다 먼저 떠나는 짝을 넘기면 `INVALID_ARGUMENT` 다 (같은 시각은 된다).
- 카드 할인은 `card_discount_name` 이 카드 이름과 조건(`KB국민카드(이용실적 충족시)`)이고, `card_discount_category` 는 `카드 할인` 이거나
  분류 이름을 모르는 할인(실적 조건 할인 등)이면 `null` 이다.
- 좌석은 주지 않으면 전체이고, `--cabin 일반석`(특가·할인·일반석) 또는 `비즈니스석` 만 된다. `--direct` 는 의미가 없다 (모두 직항).
- 국제선 전용 옵션(`--stops`·`--max-duration`·`--min-price`·`--max-price`·`--same-airline`·`--desc`·오는 편 정렬)을 주면 `INVALID_ARGUMENT` 다 ([옵션 표 아래](#2-search-flights--항공권-찾기) 참고).
- `total_price_krw` 는 성인·소아 1인 운임 × 인원의 합이다. 유아 운임은 네이버가 계산에 넣지 않아 유아가 있으면 `null` 이다.
- `price_per_child_krw` 는 대표 운임의 소아 1인 요금이다. 소아를 넣어 찾았을 때만 키가 있고(`search flights`·`flight` 의 `flights[]`), 그 판매처가
  소아 운임을 주지 않으면 `null` 이다. 유아가 있어 합계가 `null` 이면 성인·소아 1인 요금 × 인원으로 유아를 뺀 금액을 알 수 있다.

```bash
baenggipyo naver search flights GMP 제주 --depart 2026-11-15 --return 2026-11-17
baenggipyo naver flight <가는 편 id> <오는 편 id>
```

## 3. `flight` — 판매처별 가격

`search flights` 의 `id` 를 그대로 넣는다. ID 에 검색 조건이 들어 있어 다른 명령 실행이 끼어도 된다.

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<id>…` | `search flights` 결과의 `id`. 국제선은 하나, 국내선은 편도 검색의 편 하나 또는 왕복 검색의 가는 편·오는 편 둘 (왕복 검색의 편 하나만 주면 `INVALID_ARGUMENT`) |
| `--limit` | 판매처 운임 수 (1~100, 기본 10) |
| `--offer-urls` | 예약 링크를 붙일 판매처 운임 수 (0 이상, 기본 1. 가장 싼 운임(결제수단 조건 없는 운임 먼저)부터 붙는다. [응답 줄이기](common.md#응답-줄이기)) |
| `--card` | 카드·간편결제 할인 운임도 받는다 (국제선만). 주지 않으면 모든 결제수단 운임만 나온다 (웹 상세 기본 '성인/모든 결제수단'과 같다). `search flights --card` 로 찾은 항공권, 특히 대표 가격이 `null` 이고 `card_discount_*` 만 있는 것은 `flight` 에도 `--card` 를 준다. 안 주면 카드 운임을 받지 않아 `FARE_UNAVAILABLE` 이 날 수 있고 hint 가 `--card` 를 권한다 |

반환: 항공권 필드(대표 가격·정가·카드 할인 포함) + `offers[]` — `seller`, `seller_type`(`항공사`·`여행사`), `total_price_krw`, `price_per_adult_krw`,
`regular_price_per_adult_krw`·`regular_total_price_krw`(이벤트 할인 전 정가, 할인이 없으면 키 없음, `--full` 과 상관없이 늘), `fare_name`(예: `성인/모든 결제수단`, `성인/현대카드`), `payment_condition`(결제수단 조건이 있을 때만, `--card` 일 때), `baggage_included`, `same_day_free_cancel`(네이버가 "결제당일 무료취소" 로 표시하는 운임일 때만 `true`), `fare_rules`(국제선, 아래), `overseas_seller`·`korean_website`·`korean_cs`(국제선, 아래), `ad`(광고 운임일 때만 `true`), `url`(네이버를 거쳐 판매처
예약 페이지로 가는 링크). 항공권마다 있는 `url`(`search flights --full`·`flight` 맨 위)은 그 항공권을 고른 웹 상세 화면(판매사 선택)이 바로 열리는 링크다 (국제선, `search.url` 은 결과 목록 페이지).

- **`same_day_free_cancel: true`** 는 네이버가 그 운임에 "결제당일 무료취소" 를 표시한다는 뜻이다 (국제선·국내선). 키가 없으면 표시가 없다는 뜻이지 취소가 안 된다는 뜻이 아니다. 국내선 판매처 한 곳이 모든 편을 파는 운임은 고른 편이 모두 환불불가 특가석(`특가석-환불불가`)이 아닐 때, 편마다 다른 판매처 조합의 줄은 그 줄의 편이 환불불가 특가석이 아닐 때만 표시한다. 네이버가 이 표시 칸만 오류로 주면 명령은 실패하지 않고 키 없이 내며 `notes` 로 "결제당일 무료취소 표시를 받지 못해" 라고 알린다 (이때 키가 없는 것은 모름이다).
- **`fare_rules`** (국제선, 판매처가 상세 규정을 줬을 때만 키가 있다. 네이버 웹 판매사 목록이 판매처마다 붙이는 수하물·환불 태그와 같은 값). 키가 없으면 판매처가 규정을 주지 않았거나 조회하지 못한 운임이다 (광고 운임·조회 주소가 없는 운임도 없다). 값이 `null` 이면 판매처가 확인하지 않은 것이고(웹 "확인필요"), 해당 없음은 키가 없다. 무료 기한과 수수료 금액은 내지 않는다.

  | 필드 | 의미 |
  | --- | --- |
  | `checked_baggage_pieces`·`cabin_baggage_pieces` | 무료 위탁·기내 수하물 개수. `0` 이면 불포함, `null` 이면 확인하지 않음 |
  | `checked_baggage_kg`·`cabin_baggage_kg` | 1개 무게(kg, 소수일 수 있다). 개수가 1 이상일 때 있고 무게를 모르면 `null`, 개수가 `null` 이면 `null`, 개수가 0 이면 키 없음 |
  | `refundable`·`changeable` | 환불·일정 변경이 되는지 (`null` 이면 확인하지 않음) |
  | `refund_fee_needed`·`change_fee_needed` | 수수료가 드는지. 되는 운임에만 있고 모르면 `null`, 판단 근거인 `refundable`·`changeable` 이 `null` 이면 `null`, 안 되면 키 없음 |
  | `mileage_earnable`·`free_seat_selection` | 판매처가 마일리지 적립·사전 좌석 지정 무료를 알렸으면 `true`. 아니면 키가 없다 (안 된다는 뜻이 아니다. 웹도 될 때만 표시한다) |

  `fare_rules` 가 있는 운임의 `baggage_included` 는 이 `checked_baggage_pieces` 로 정한다 (1 이상이면 `true`, `0` 이면 `false`, `null` 이면 `null`. 웹 판매처 줄의 위탁 수하물 표시와 같다). 그 운임이 대표 가격 운임이면 맨 위 `baggage_included` 도 같은 값이다. 조회는 출력한 판매처 운임 중 조회 주소가 있는 판매처·주소마다 1회(같은 판매처·주소는 1회, 광고 운임 제외)라 요청이 그만큼 늘고(많아야 출력 운임 수 `--limit` 회. 기본 `--limit 10` 에서 최대 10회라 판매처 요청 간격 1초로 몇 초 느려지고, `--limit` 을 수십으로 늘리면 수십 회라 1분 넘게 걸릴 수 있다. 한 판매처의 운임끼리 조회 주소가 다르면 판매처 수보다 많이 묻는다) 요청 제한을 더 쓴다. 조회가 실패하면 `flight` 는 실패하지 않고 그 운임을 `fare_rules` 없이 내며 `notes` 로 알린다 (판매처 응답 오류는 그 운임만 "판매처 운임 N개의 조건…을 받지 못해", 요청 제한·연결 오류·시간 초과·브라우저 오류나 응답 오류가 연달아 3번이면 남은 조회를 멈추고 "판매처 운임 N개의 조건…은 받지 못했습니다". N 은 `fare_rules` 없이 나간 운임 수이고, 요청 제한이면 몇 초 뒤 다시 부르면 되는지 덧붙인다).
- **`overseas_seller`·`korean_website`·`korean_cs`** (국제선만, 국내선 `flight` 에는 없다): `overseas_seller` 는 네이버 웹이 "해외업체" 로 표시하는 판매처면 `true`, 아니면 `false`, 판매처 유형을 모르면 `null` 이다.
  해외업체일 때만 `korean_website`(한국어 사이트 운영)·`korean_cs`(한국어 고객센터 전화나 이메일 운영)가 있고, 해외업체인데 네이버가 그 값을 주지 않으면 `null` 이다. `overseas_seller` 가 `false` 나 `null` 이면 두 키는 없다.
  `seller_type`(항공사·여행사)은 따로 그대로다. 판매처 연락처는 내지 않는다.
  ```json
  {"seller": "Kiwi.com", "seller_type": "여행사", "overseas_seller": true, "korean_website": true, "korean_cs": false, …}
  ```
- `offers` 는 네이버가 주는 순서 그대로다 (공식 판매처가 맨 위, 싼 순이 아니다). 웹처럼 광고 운임(`ad`)을 맨 위에, 그다음 모든 결제수단 운임, 결제수단 조건이 있는 운임(`--card`)을 뒤에 둔다.
  `--limit` 에 잘려도 대표 가격 운임(`cheapest_seller` 의 운임)과 가장 싼 운임은 늘 들어가고(앞 운임에 없으면 뒤에서부터 빼고 넣는다. 소아·유아가 있으면 대표 운임은 성인 1인 최저라 합계 최저와 다를 수 있다), 예약 링크(`--offer-urls`)는 가장 싼 운임부터 붙는다. 결제수단 조건 운임(`--card`)은 그 뒤, 광고 운임은 맨 뒤라 `--card` 여도 기본 링크 하나는 대표 가격 운임에 붙는다. `seller_count` 는 `offers` 에 낸 판매처 수다.
  판매처마다 운임(모든 결제수단·카드)이 여럿이라 운임 수보다 적고, 운임이 `--limit` 보다 많으면 `notes` 로 판매처 수와 운임 수를 함께 알린다
  (`판매처 21곳의 운임 114개 중 앞의 10개`).
- **`ad: true` 운임**은 실시간 가격이 아니라 웹이 판매사 목록 맨 위 광고 칸에 보여 주는 값이다 (예: `제주항공` 공식 146,500원). 그 값에 살 수 있는지 몰라
  최저가로 쓰지 않는다. 대표 가격(`price_per_adult_krw`, `total_price_krw`)·`cheapest_seller`·카드 할인, 가장 싼 운임 넣기, 예약 링크 순서는 광고 운임을 뺀
  실시간 운임으로 정한다. 그래서 대표 가격으로 살 판매처가 늘 `offers` 에 있고, 광고 운임이 가장 쌌으면 `search flights` 의 가격보다 높을 수 있다 (`notes` 로 알린다).
  `seller_count` 는 국제선·국내선 모두 광고 판매처도 세어 `search flights` 의 `seller_count` 와 같다. 국내선은 광고 운임을 실시간 운임 뒤에 둔다.
- 다시 묻는 검색이 시간 상한에 끊긴 채 항공권을 찾았으면 응답한 판매처의 운임만 담겨 있다. 그대로 내되 `notes` 로 알린다 (더 싼 판매처 운임이 빠졌을 수 있다. 국내선도 같다).
- 네이버 검색 결과는 검색 뒤 약 15분 남는다. 지나면 대개 네이버가 같은 조건으로 새로 검색한 결과를 바로 주어 따로 알리지 않는다. 그래서 가격이
  `search flights` 때와 다를 수 있다. 만료로 오면 같은 조건으로 다시 검색하고 `notes` 로 알린다.
  다시 찾아도 없으면 `FARE_UNAVAILABLE` 이다. 다시 묻는 검색이 시간 상한에 끊겨 확인하지 못했으면 매진이 아니라 `UPSTREAM_ERROR`
  (`reason: SEARCH_INCOMPLETE`)이니 후보에서 빼지 말고 잠시 뒤 다시 부른다 (국내선도 같다).
- 판매처 조회가 판매처를 하나도 돌려주지 않으면 빈 `offers` 대신 `UPSTREAM_ERROR` 다. 파는 곳이 없는 것이 아니라 네이버 API 가 바뀐 것이니 스카이스캐너로 찾는다.
- **국내선**은 `flights[]`(고른 편, 방금 다시 조회한 값), `total_price_krw`(고른 편 대표 가격의 합), `seller_count`, `offers[]` 를 준다 (`fare_rules` 는 없고 `same_day_free_cancel` 만 있다). `offers` 는
  싼 순이다. 고른 편 전부를 한 판매처에서 사는 운임(`fare_name: 성인/모든 결제수단`)과, 왕복에서 두 편의 최저가 판매처가 다를 때 편마다 따로 사는 조합
  (`fare_name: 가는 편만 …`/`오는 편만 …`, 줄마다 그 편 가격)을 조합 합계로 함께 세운다 (같은 값이면 한 판매처 운임이 앞). 조합의 두 줄은 함께 예약해야 하는 운임 하나라 `--limit`·`seller_count` 에서 하나로 세고 가르지 않는다. 유아가 있으면 국내선 `total_price_krw`(항공권·`offers` 모두)는 `null` 이다 (네이버가 유아
  운임을 주지 않는다). `price_per_adult_krw` 는 그대로 성인 1인 요금이고, 합계를 모를 때 `offers` 는 이 값으로 싼 순이다.

## 4. `calendar` — 날짜별 최저가

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<출발>`, `<도착>` | IATA 공항·도시 코드 또는 이름 |
| `--month` | `YYYY-MM` (기본 이번 달). `--depart`·`--anytime` 과 함께 못 쓴다 |
| `--trip-days` | 왕복 여행 일수. 가는 날과 오는 날을 모두 센다 (2박 3일 = 3). 주면 출발일마다 그 일수의 왕복 최저가. `--depart` 와 함께 못 쓴다. `--anytime` 과는 같이 쓰면 그 일수의 왕복이다 |
| `--depart` | 가는 날 `YYYY-MM-DD` 를 정하고 오는 날별 왕복 최저가를 본다. `--month`·`--trip-days`·`--anytime` 과 함께 못 쓴다 (사용법 오류). 국내선도 된다 |
| `--anytime` | 달을 정하지 않고 네이버가 주는 범위(약 1년)에서 싼 순으로 본다. `--trip-days` 를 주면 그 일수의 왕복, 없으면 편도. `--month`·`--depart` 와 함께 못 쓴다 |
| `--limit` | `--anytime` 으로 볼 날 수 (1~100, 기본 20). `--anytime` 과 함께만 쓴다 |
| `--direct` | 직항만 |

조회 방식이 셋이다. 기본은 한 달(`--month`), `--depart` 는 가는 날을 하나 고른 오는 날별 왕복 최저가(날짜가 정해졌고 오는 날을 고를 때), `--anytime` 은 달을 정하지 않은 싼 날 찾기다.

반환: `origin`, `destination`, `trip_type`, `trip_days`(여행 일수를 정한 왕복만), `month`(`--anytime` 이면 `null`, `--depart` 이면 키 없음), `depart_date`(`--depart` 일 때만), `direct`(`--direct` 로 찾았는지), `returned`, `cheapest_days[]`(싼 순 3일),
`days[]` — `date`, `return_date`(왕복만), `min_price_per_adult_krw`(성인 1명, 왕복이면 왕복 합계), `airline_codes`(그날 최저가 항공편의 항공사 IATA 코드 목록), `stops`(그 항공편의 경유 횟수, 0 = 직항). 값이 있는 날만 온다.
날마다 최저가 항공편의 경유 횟수(`stops`)와 항공사 코드(`airline_codes`)가 붙는다 (네이버가 값을 비워 주면 `null`).
이 `stops` 는 네이버가 최저가와 함께 준 요약 값(웹 "추천일정" 의 "경유N회")이라, 갈아타지 않고 내렸다 뜨는 경유를 세지 않아 `search flights` 의 `stops` 보다 적을 수 있다.

- 달 조회(`--month`): `days` 는 날짜 순이다.
- **`--depart`**: 출력에 `depart_date` 가 있고 `month`·`trip_days` 키는 없다. `days` 는 오는 날 순이고 모든 날의 `date` 가 준 가는 날이다. 가격이 없는 행은 뺀다. 값이 없는 노선은 `days: []` 와 안내다.
  ```json
  {"date": "2026-12-17", "return_date": "2026-12-18", "min_price_per_adult_krw": 458700, "airline_codes": ["ZE"], "stops": 0}
  ```
- **`--anytime`**: `month` 가 `null` 이고 `days` 는 싼 순이다 (같은 값이면 이른 날 먼저). `--limit` 개만 내고, 값이 있는 날이 더 있으면 `notes` 로 전체 일수와 보여 준 일수를 알린다.
- **실시간 가격이 아니다.** 네이버가 최근 검색에서 모은 최저가이고 카드 할인가가 섞인다. 고른 날은 `search flights` 로 확인한다.
- 네이버는 지금부터 약 1년 뒤까지만 준다. 그 뒤 달은 비어 오고 `notes` 로 범위 끝 날짜를 알린다 (아직 판매하지 않는 달이라 `search flights` 도
  비어 올 수 있다).

```bash
baenggipyo naver calendar ICN 도쿄 --month 2026-11
baenggipyo naver calendar SEL OSA --month 2026-12 --trip-days 4
baenggipyo naver calendar ICN NRT --depart 2026-12-17
baenggipyo naver calendar ICN NRT --trip-days 4 --anytime --limit 5
```

## 5. `explore` — 어디든지

출발지만 주고 국제선 목적지별 최저가를 싼 순으로 찾는다.

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<출발>` | IATA 공항·도시 코드 또는 이름 |
| `--month` | 출발 달 `YYYY-MM` (주지 않으면 네이버 기본 범위) |
| `--trip-days` | 왕복 여행 일수. 주지 않으면 편도 |
| `--direct` | 직항만 |
| `--country` | 목적지 나라 ISO 2자리 코드만 (`JP`, `VN`, 영국 `GB`). 반복하거나 쉼표. 한글 이름(`일본`)은 받지 않는다 |
| `--limit` | 목적지 수 (1~100, 기본 20) |

반환: `origin`, `trip_type`, `month`, `trip_days`(왕복만), `returned`, `destinations[]` — `code`(목적지 공항 IATA 코드), `city`, `country_code`,
`min_price_per_adult_krw`(성인 1명, 왕복이면 왕복 합계), `direct`, `departure_date`, `return_date`(왕복만). `country`(나라 이름)는 네이버가 주지 않아 `null` 이다.
목적지마다 최저가 항공편의 `stops`(경유 횟수, 0 = 직항), `origin_airport`(떠나는 공항. 서울처럼 도시로 물으면 `ICN` 인지 `GMP` 인지), `airline_codes`(항공사 IATA 코드 목록),
`duration_minutes`(한 방향 소요시간, 분. 왕복이어도 한 방향 값이다)가 붙는다. 이 네 필드는 네이버만 준다.
`stops`(와 그것으로 정하는 `direct`)는 [`calendar`](#4-calendar--날짜별-최저가) 처럼 네이버가 준 요약 값이라 갈아타지 않고 내렸다 뜨는 경유를 세지 않을 수 있다.

```json
{"code": "KIX", "city": "오사카", "country": null, "country_code": "JP", "min_price_per_adult_krw": 68320, "direct": true, "stops": 0, "origin_airport": "GMP", "airline_codes": ["MM"], "duration_minutes": 105, "departure_date": "2027-03-04"}
```

- 실시간이 아닌 추정가다 (`calendar` 와 같다).
- 조건에 맞는 목적지를 모두 받아(웹과 같다) 싼 순으로 자른다 (`--limit` 최대 100). 웹 어디든지처럼 소요시간 24시간 이하·가격 1만~300만 원·지도에 놓을 수 있는 목적지만 받는다. 최저가를 주지 않은 목적지는 빼고 그 수를 `notes` 로 알린다.
- 나라 조건(`--country`)은 네이버 서버가 건다. "일본이면 어디든"처럼 나라가 정해졌으면 `--limit` 을 늘려 직접 고르지 말고 이 옵션을 쓴다.
  형식(대문자 2자)만 검사하므로 ISO 코드가 아닌 값(영국을 `UK`)은 에러 없이 목적지가 없다.
- 목적지가 하나도 없으면 `destinations` 가 `[]` 이고 `notes` 로 알린다. 네이버가 모은 가격이 없거나 위 웹 기본 범위 밖이라는 뜻이지 항공권이 없다는 뜻은 아니다.
- `departure_date` 는 목적지마다 **그 달에서 가장 싼 하루**다. `--month` 를 주지 않으면 네이버 기본 범위의 여러 달 중 하루다. 네이버가 달 단위로만
  찾아 주 단위 기간은 받지 않는다. "12월 둘째 주"처럼 기간이 그 달 일부라면 날짜가 기간 밖인 목적지도 빼지 말고 `calendar` 로 그 기간 가격을 본다.

```bash
baenggipyo naver explore 서울 --month 2026-11 --trip-days 4
baenggipyo naver explore 청주 --month 2027-01 --trip-days 4 --country JP
```

## 6. `price-history` — 가격 변동

같은 일정을 지난 60일 동안 날짜별로 검색했을 때의 최저가와 평균을 준다. 네이버 웹 국제선 결과·상세 화면의 "항공권 가격 변동 그래프" 와 같은 값이다. 국제선 편도·왕복만이다.

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<출발>`, `<도착>` | IATA 공항·도시 코드 또는 이름 |
| `--depart` | 가는 날 `YYYY-MM-DD` (필수) |
| `--return` | 오는 날. 주면 왕복 |
| `--cabin` | `일반석`(기본)·`프리미엄일반석`·`비즈니스석`·`일등석`. 영어 별칭도 받는다 |
| `--direct` | 직항만의 최저가로 본다 |

반환: `origin`, `destination`, `trip_type`, `depart_date`, `return_date`(왕복만), `cabin`, `direct`, `period_days`(60), `average_price_per_adult_krw`, `returned`(돌려준 날 수),
`days[]` — `date`, `lowest_price_per_adult_krw` (검색한 날짜 순).

```json
{"origin": "ICN", "destination": "NRT", "trip_type": "왕복", "depart_date": "2026-12-17", "return_date": "2026-12-21", "cabin": "일반석", "direct": false, "period_days": 60, "average_price_per_adult_krw": 368440, "returned": 60, "days": [{"date": "2026-10-06", "lowest_price_per_adult_krw": 299900}, …, {"date": "2026-12-04", "lowest_price_per_adult_krw": 446500}]}
```

- **`days[].date` 는 여행 날짜가 아니라 그 일정을 검색한 날이다.** 값은 그날 네이버에서 그 일정을 검색했을 때의 최저가다 (성인 1인, 왕복이면 왕복 합계). **지금 살 수 있는 가격이 아니다.**
  지금 가격은 `search flights` 로 보고, 이 값은 평소보다 싼지 비싼지 견주는 데 쓴다.
- `days` 에는 가격이 기록된 날만 있다. 그날 그 일정을 검색한 기록이 없는 날은 빠지므로 60일보다 적을 수 있다 (비즈니스석 인천↔나리타는 11일). 기록이 없는 일정은 `days: []`·`returned: 0`·평균 `null` 과 안내이고 에러가 아니다. `--direct` 는 직항 비행편이 없는 노선이어도 비고 (인천→말레·레이캬비크), 그때는 그 까닭도 안내한다.
- 평균은 네이버가 준 값을 원 단위로 반올림한 것이다 (.5 는 올림. baenggipyo 가 다시 계산하지 않는다). **`days` 의 가격을 평균한 값이 아니라 크게 다를 수 있다**
  (2026-12-11 인천→리스본 편도: 평균 718,350원, `days` 30일의 평균 748,943원. 직항은 평균 2,685,870원, `days` 15일의 평균 1,535,407원). `days` 의 평균이 필요하면 직접 계산한다.
- 국내선 노선은 `INVALID_ARGUMENT` 다 (`국내선은 calendar 로 날짜별 최저가를 보세요`). 다구간(`--leg`)은 받지 않는다.

```bash
baenggipyo naver price-history ICN NRT --depart 2026-12-17 --return 2026-12-21
baenggipyo naver price-history ICN NRT --depart 2026-12-17
baenggipyo naver price-history ICN NRT --depart 2026-12-17 --return 2026-12-21 --cabin business
```
