# 스카이스캐너 CLI 사용법 (`baenggipyo skyscanner`)

[설치](install.md) · [공통 사용 규칙](common.md) · [개발 가이드](development/providers/skyscanner.md)

> 금액은 **원**, 시각은 **각 공항 현지 시각**이다. 출력 형식·누락값·에러 대응·요청 제한 같은 공통 규칙은
> [공통 사용 규칙](common.md)에 있고, 이 문서는 스카이스캐너에만 있는 내용을 적는다.
>
> 국내선도 찾는다. 국내선은 네이버가 더 가볍고 빠르다. 스카이스캐너는 봇 차단이 있어 몇 시간씩 막힐 수 있다. 막히면 15분 동안 요청을 보내지 않고 `RATE_LIMITED` 를 내며,
> 분당 30회까지만 보낸다 ([요청 제한](common.md#요청-제한과-limits)). 사이트 첫 화면 자체가 막혀도(401·403·451) 같은 차단 쿨다운을 걸고 `RATE_LIMITED`(`reason: blocked`)로 온다. 어느 쪽이든 네이버로 찾는다.
> 요청은 첫 화면을 연 브라우저로 보내서 첫 화면 준비에 명령마다 몇 초(기록 폴더를 이어 쓸 때 실측 6~7초) 들고, 사이트가 느리면 1분 남짓 든다 ([브라우저](common.md#브라우저-첫-실행과-속도)).

## 한눈에 보기

| 명령 | 하는 일 | 무엇을 넣나 | 요청 수 | 다음에 쓰는 곳 |
| --- | --- | --- | --- | --- |
| `search airports` | 공항·도시 IATA 코드 찾기 | 이름 또는 코드 | 1 | `search flights`, `calendar`, `explore` |
| `search flights` | 편도·왕복·다구간 항공권 | 출발·도착과 날짜 | 공항 입력마다 1 + 검색 1 + 폴링 (보통 10~25초) | `flight` |
| `flight` | 항공권 하나의 판매처별 가격·예약 링크 | 항공권 ID | 검색 1 + 폴링 + 판매처 가격 1 + 폴링 (한 번에 대략 3~11회) | — |
| `calendar` | 한 달의 편도 날짜별 최저가 (추정가) | 출발·도착과 달 | 3 | `search flights` |
| `explore` | 어디든지: 도시별 최저가 (추정가) | 출발지와 달 | 2 | `calendar`, `search flights` |
| `deals` | 평소보다 싼 도시: 스카이스캐너가 고른 도시의 그 달 지표 가격과 평소 가격 (추정가) | 출발지와 달 | 2 | `calendar`, `search flights` |

### 보통 이렇게 이어서 쓴다

```
항공권 찾기   search airports ─▶ search flights ─▶ flight
날짜 고르기   calendar ─▶ search flights --depart <싼 날> ─▶ flight
목적지 고르기 explore ─▶ calendar / search flights (도시 이름으로)
평소보다 싼 곳 deals ─▶ calendar / search flights (코드나 도시 이름으로)
```

### 출발지·도착지 넣는 법

[네이버와 같다](naver.md#출발지도착지-넣는-법): 3글자 코드는 같은 코드의 공항을 먼저, 없으면 도시를 고르고, 이름은 이름이 똑같은 도시·공항을
고른다. 대문자 4글자 코드(`explore` 의 `sky_code` `CJUA` 등)는 요청 없이 거르니 한글 도시 이름으로 넣는다. 입력마다 요청이 1회 든다.

---

## 1. `search airports` — 공항·도시 코드 찾기

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<이름>` | 공항·도시 이름 (한국어·영어) 또는 코드 |
| `--limit` | 후보 수 (1~20, 기본 10) |

반환: `query`, `returned`, `airports[]` — `code`, `type`, `name`, `city`, `country`, `airports`(스카이스캐너가 주지 않아 도시도 null), `domestic`, `near`·`distance_km`(근처 공항일 때만. 근처 공항이 아닌 후보는 키가 없다).
후보와 순서는 웹 자동완성과 같다. 웹이 근처 공항으로 보여 주는 후보(예: '부산' → 울산 `USN`, '서울' → 청주 `CJJ`·원주 `WJU`)도 나오고, 그 후보에는 `near`(검색한 장소 이름)와
`distance_km`(km, 소수 첫째 자리)가 붙는다. 기준 장소 이름을 스카이스캐너가 주지 않으면 `near` 가 `null`, 거리를 주지 않으면 `distance_km` 가 `null` 이다 (근처 공항이다). 근처 공항은 출발·도착 이름 해석에는 쓰지 않는다 ('부산' 은 김해 공항 `PUS` 로 해석된다).
IATA 코드를 주지 않은 도시는 `code` 가 null 이다 (스카이스캐너 도시 코드는 4글자라 검색에 쓸 수 없다). 그 도시는 이름으로 넣는다.

## 2. `search flights` — 항공권 찾기

옵션은 [네이버 `search flights`](naver.md#2-search-flights--항공권-찾기)와 같다 (`--depart`·`--return`·`--leg`, 승객, `--cabin`, `--direct`,
`--airline`, `--depart-time`·`--return-time`, `--sort`, `--limit` 1~50·기본 10, `--brief`(기본)/`--full`). 다른 점과 스카이스캐너에만 있는 옵션:

| 옵션 | 넣을 수 있는 값 |
| --- | --- |
| `--child-age` | 아이마다의 나이 0~17 (만 나이). 반복하거나 쉼표 (`--child-age 15,8`). `--children`·`--infants` 와 함께 쓸 수 없다 |
| `--nearby-origin` | 출발지 주변 공항도 함께 찾는다 (웹 검색 폼의 "주변 공항 추가"). 편도·왕복만 |
| `--nearby-destination` | 도착지 주변 공항도 함께 찾는다. 편도·왕복만 |

- `--sort 합계`·`--card` 는 네이버만 있다. **성인은 8명까지**다 (웹과 같다, 네이버는 9명). 9명 이상이면 `INVALID_ARGUMENT`(exit 2)다. 성인 9명뿐이면 `message` 가 네이버로 찾으라고 안내하고, 승객 합계가 9명을 넘으면(성인 10명, 성인 9명과 소아 등) 승객 합계 상한 문구가 나온다.
  승객 합계 9명 상한은 그대로다.
- 금액은 웹처럼 원래 값을 **올림**한 원 정수다 (`search flights`·`flight`·`calendar`). 웹 화면과 같은 값이다. `explore` 는 스카이스캐너가 준 값 그대로 정수다.
- 정렬은 웹과 같은 2·3차 기준으로 같은 값을 가른다: 가격순은 가격 → 소요시간 → 가는 편 출발, 소요시간순은 소요시간 → 가격 → 출발, 출발시각순은 출발 → 가격 → 소요시간이다.

- **가격은 모든 승객 합계**(`total_price_krw`)다. 1인 요금을 주지 않아 `price_per_adult_krw` 는 성인 1명만 찾을 때만 값이 있고(합계와 같다) 그 밖에는
  `null` 이다.
- 스카이스캐너는 아이를 나이로 받는다. `--child-age` 를 주면 그 나이 그대로 찾고, 주지 않으면 소아(`--children`)는 만 8세, 유아(`--infants`)는 만 1세로 보내 찾는다.
  12~17세 아이는 `--child-age 15` 처럼 나이로 준다. `--adults` 에 넣으면 성인 요금으로, `--children` 에 넣으면 8세 요금으로 찾아 웹과 가격이 다르다 (2026-12-12 인천→나리타 2027-01-12: 성인 1 + 15세 아이와 성인 2명은 같은 항공권 168건 중 94건만 가격이 같고 나머지는 아이 쪽이 몇 천 원 쌌고,
  8세로 넣은 값과는 168건이 모두 달랐다). 2세 미만은 유아로 세어 "유아는 성인 수 이하" 규칙이 그대로 걸린다 (`--child-age 1,1` + 성인 1 → 사용법 오류 `2세 미만 아이(유아로 셉니다) 2명은 성인 수(1)보다 많을 수 없습니다`). 성인과 아이를 합쳐 9명까지다.
  `flight` 도 그 나이로 판매처 가격을 받는다.
- **주변 공항 포함**(`--nearby-origin`·`--nearby-destination`)은 켠 쪽 주변 공항의 항공권도 함께 찾는다 (인천 → 나리타를 찾으면서 김포·하네다 항공권도 받는다).
  실측 (인천→나리타 2027-01-12 편도): 켜지 않으면 172~187건, 둘 다 켜면 482~487건이고 가격순 앞 50건에 ICN→NRT 36, GMP→HND 7, ICN→HND 4, GMP→NRT 2, ICN→IBR(이바라키) 1건이 섞여 있었다.
  `journeys` 에는 실제 공항이 그대로 나오고, 검색한 공항과 다른 항공권이 보여 주는 결과(`--limit` 으로 자른 뒤)에 있으면 `notes` 로 그 수를 알린다 (검색한 쪽이 공항일 때만 센다). 도시로 검색한 쪽은 그 도시의 공항 목록을 몰라 견주지 못하므로, 주변 공항을 켠 쪽을 도시로 검색했으면 "그 도시 밖의 공항이 올 수 있으니 `journeys` 의 공항 코드를 확인하라" 는 안내가 따로 붙는다 (2026-12-12 서울→도쿄에 주변 공항을 켜니 인천→이바라키가 왔다). 검색한 공항과 다른 항공권 수를 알리는 안내가 이미 붙었으면 도시 쪽 안내 끝에 "journeys 의 공항 코드를 확인하세요" 가 다시 붙지 않는다.
  직항·항공사·출발 시각대 조건과 정렬은 주변 공항 항공권에도 똑같이 건다. 도시로 검색해도 된다. 구간이 셋 이상(`--leg` 셋)이면 사용법 오류(exit 2)이고, 구간이 둘인 다구간이면 `INVALID_ARGUMENT` 다 (`주변 공항 포함은 편도·왕복 검색에만 씁니다`).
- 스카이스캐너는 결과를 한 번에 다 준다. **직항·항공사·출발 시각대 조건과 정렬은 받은 결과에서 baenggipyo 가 한다** (조건으로 거른 수는 `notes` 로 알린다.
  정렬은 늘 baenggipyo 가 하니 알리지 않는다. 스카이스캐너 사이트의 기본 순서는 추천순이라 `search.url` 로 열면 순서가 다르다). `search.total_count` 는
  조건을 걸기 전 결과 수다. 여정 정보나 조건을 판정할 값(경유 수·판매 항공사)이 응답에 없는 항공권, 판매처 운임이 모두 가격 없음으로 온 항공권은
  빼고 그 수를 `notes` 로 알린다.
- 검색 도중 결과를 다시 묻는 요청이 [요청 제한](common.md#요청-제한과-limits)(분당 상한·쿨다운)에 걸리면 에러로 끝내지 않고 받은 데까지 돌려주며,
  언제 풀리는지 `notes` 로 알린다.
- `baggage_included` 는 주지 않아 `null` 이다.
- 스카이스캐너 전용 필드 `self_transfer`: 표를 따로 사서 갈아타는 **셀프 환승**이면 `true` 이고, 아니면 키가 없다 (스카이스캐너가 알려 주지 않으면
  `null`). 연결편을 놓쳐도 보호받지 못하고 짐을 다시 부쳐야 할 수 있어 `notes` 로도 알린다. `flight` 결과도 같다.
- **국내선 왕복은 결과가 매우 많다** (김포↔제주 왕복 8,359건, 응답 약 100MB, 10~40초). 가능하면 편도 둘로 나눠 찾는다.
- 반환의 `search` 에 `--child-age` 를 준 검색에만 `child_ages`(예 `[15]`), 주변 공항을 켠 쪽에만 `nearby_origin`·`nearby_destination`(`true`)이 있다. 이때 `children` 은 2세 이상인 아이 수(`--child-age` 로 준 12~17세도 센다)이고 `infants` 는 2세 미만 수다.
  `search.url` 도 그 나이와 주변 공항 조건을 담는다. 예: `{"trip_type": "편도", "cabin": "일반석", "adults": 1, "children": 0, "infants": 0, "direct": false, "url": "https://www.skyscanner.co.kr/transport/flights/icn/nrt/270112/?adultsv2=1&cabinclass=economy&childrenv2=&rtn=0&outboundaltsenabled=true&inboundaltsenabled=true", "total_count": 487, "nearby_origin": true, "nearby_destination": true, …}`.
- 항공권 `id` 는 `flight` 가 같은 검색을 다시 돌리는 데 쓰는 조건을 담는다 (`<좌석>-<성인><소아><유아>-[a<나이를 . 로 이은 값>-][n<출발 0|1><도착 0|1>-]<구간>[_<구간>…]~<항공권 ID>`). 나이를 준 검색은 `a15`·`a15.1` 같은 칸이,
  주변 공항을 켠 검색은 `n11`(둘 다)·`n10`(출발만) 같은 칸이 생긴다. 두 옵션을 쓰지 않은 검색의 ID 는 전과 같고 전에 받은 ID 도 그대로 열린다. ID 를 고쳐 넣어 나이가 17 을 넘거나 소아·유아 수와 맞지 않으면 `INVALID_ARGUMENT` 다. `id` 는 받은 그대로 넣는다.

```bash
baenggipyo skyscanner search flights GMP CJU --depart 2026-11-15 --return 2026-11-17
baenggipyo skyscanner search flights ICN NRT --depart 2026-11-20 --direct --airline KE,OZ
baenggipyo skyscanner search flights ICN NRT --depart 2027-01-12 --nearby-origin --nearby-destination --limit 50
baenggipyo skyscanner search flights ICN NRT --depart 2027-01-12 --child-age 15,1 --limit 2
```

## 3. `flight` — 판매처별 가격

`search flights` 의 `id` 를 그대로 넣는다 (여러 항공사를 타는 항공권은 ID 에 쉼표가 들어 있다). 같은 조건으로 **다시 검색해** 그 항공권을 찾아 여정을 정한 뒤,
판매처 운임과 대표 가격은 웹 상세(예약) 화면이 쓰는 판매처 가격 조회로 따로 받는다. 그래서 가격·판매처가 **웹 상세 화면과 같은 값**이고,
`search flights` 의 가격·`seller_count` 와는 출처가 달라 같은 때 봐도 다를 수 있다. 사용자에게는 `flight` 값을 말한다.
요청이 많이 들어(검색 보통 2~5회, 큰 검색은 더 + 판매처 가격 1~6회) 봇 차단을 받기 쉬우니 꼭 필요한 항공권만 연다.
검색이 끝났는데 그 항공권이 없으면 `FARE_UNAVAILABLE` 이다. 판매처 가격 조회가 끝났다는 표시 없이 항공권 정보를 거듭 주지 않으면 매진이 아니라 `UPSTREAM_ERROR`(`reason: SEARCH_INCOMPLETE`)이니 잠시 뒤 다시 부른다 (끝났다는 표시와 함께 정보가 없으면 `FARE_UNAVAILABLE` 이다). 검색이 60초 안에 끝나지 않아 아직 못 받았으면 매진이 아니라 `UPSTREAM_ERROR`
(`reason: SEARCH_INCOMPLETE`)이니 잠시 뒤 다시 부른다. 검색이 요청 제한에 걸려 그 항공권을 아직 못 찾았거나 판매처 가격 조회(첫 요청이나 다시 묻는 요청)가 요청 제한에 걸려 가격 있는 판매처 운임을 못 받았으면 `RATE_LIMITED` 다 (검색이 제한에 걸려도 항공권을 찾았으면 판매처 가격을 묻는다). 검색 응답에 세션 ID 나
진행 상태가 없거나 판매처 가격 응답에 세션 ID 가 없어 더 묻지 못해 운임을 못 받았거나 가격을 준 운임 없이 금액을 원 단위로 읽을 수 없는 운임이 섞였으면 다시 불러도 같아 `PARSE_ERROR` 다.

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<id>` | `search flights` 결과의 `id` |
| `--limit` | 판매처 운임 수 (1~100, 기본 10) |
| `--offer-urls` | 예약 링크를 붙일 앞쪽 판매처 운임 수 (0 이상, 기본 1. [응답 줄이기](common.md#응답-줄이기)). 링크를 뺀 판매처는 맨 위 `url`(검색 결과 페이지)에서 고른다 |

반환: 항공권 필드 + `offers[]` — `seller`, `seller_type`(`항공사`·`여행사`), `total_price_krw`, `price_per_adult_krw`, `fare_name`(판매처 여러 곳에서 따로
예약하는 조합일 때만), `baggage_included`(스카이스캐너가 주지 않아 늘 null), `seller_rating`·`seller_review_count`(판매처 평점과 후기 수), `url`(스카이스캐너를 거쳐 판매처로 가는 예약 링크, `https://www.skyscanner.net/transport_deeplink/…`).

- 금액은 모든 승객 합계다 (`price_per_adult_krw` 는 성인 1명일 때만). 가격을 읽을 수 없거나 가격 없음으로 온 판매처 운임(가격 없음 표시, KRW 가 아닌 통화,
  읽을 수 없는 금액, 예약 단위가 없는 운임, 조합 중 한 단위라도 가격을 읽을 수 없는 운임)은 빼고 그 수를 `notes` 로 알린다. 가격을 갱신하는 중인 운임이 섞였으면 그 수도 `notes` 로 알린다.
  `seller_count` 도 가격을 준 판매처만 센다. 가격을 준 판매처 운임이 없으면 금액을 원 단위로 읽을 수 없는 운임이 있을 때 `PARSE_ERROR`(`reason: PRICE_UNREADABLE`), 아니면 판매처 가격 조회가 끝났을 때 `FARE_UNAVAILABLE`, 시간 상한에 끝나지 않았으면 `SEARCH_INCOMPLETE` 다.
- 판매처 가격 갱신이 끝나기 전에(첫 응답 뒤 40초) 멈추면 받은 데까지만 내고 `notes` 로 알린다 (첫 응답 뒤 폴링 요청이 실패하거나 세션 ID 가 없어 멈춘 때도 같다. 가격 있는 운임을 못 받았으면 그 에러다). 웹은 갱신이 끝날 때까지 기다리므로 판매처가 더 있거나 가격이 바뀔 수 있다.
- 수하물·변경·취소 같은 운임 조건은 스카이스캐너가 주지 않아 내지 않는다.
- `seller_rating`(0~5, 소수)·`seller_review_count`(후기 수)는 스카이스캐너가 판매처마다 주는 값이고 두 키는 늘 있다. 스카이스캐너가 평점을 주지 않으면 둘 다 `null`, 후기 수가 0 이면 평점은 `null`·후기 수는 `0`(0점으로 읽히지 않게), 후기 수만 없으면 평점은 그대로·후기 수는 `null` 이다.
  판매처 여러 곳에서 따로 예약하는 조합은 줄마다 그 줄 판매처의 평점이다. 예: `{"seller": "Kiwi.com", "seller_type": "여행사", "total_price_krw": 240047, "seller_rating": 2.49, "seller_review_count": 1231, …}`.
- `offers` 는 판매처 운임을 웹 상세 화면과 같은 순서(스카이스캐너가 준 순서, 보통 싼 순)로 두되, 공동운항편을 다른 편명으로 파는 연결 운임은 웹처럼 원래 판매처 운임 뒤에 둔다 (대표 가격·`cheapest_seller` 는 웹 맨 윗줄과 같은 원래 판매처 첫 운임, 모두 연결 운임이면 첫 연결 운임. `seller_count` 는 판매처 수라 같은 판매처가 원래 운임과 연결 운임을 둘 다 주면 한 번만 세고, 판매처 수와 운임 수가 다르면 `notes` 로 둘을 함께 알린다. 연결 운임이 더 싸면 대표 가격이 `offers` 의 최저가보다 비쌀 수 있다). 판매처 여러 곳에서 따로 예약하는 조합(예: 가는 편은 이스타항공, 오는 편은 티웨이)도 웹과 같은 자리에
  두고, 예약 단위마다 한 줄씩 낸다. 그 줄의 가격·`url` 은 `fare_name` 의 구간(`PUS→FUK만 (나머지는 … 에서 따로 예약)`)만이라
  같은 조합의 줄을 모두 예약해야 한다. 대표 가격이 조합이면 `cheapest_seller` 는 판매처를 ` + ` 로 잇는다.
- `--limit` 은 줄이 아니라 판매처 운임 수다. 조합 하나는 운임 하나로 세고 줄을 가르지 않으므로, 조합이 들어가면 `offers` 줄 수가 `--limit` 보다 많을 수 있다.

## 4. `calendar` — 날짜별 최저가 (편도)

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<출발>`, `<도착>` | IATA 공항·도시 코드 또는 이름 |
| `--month` | `YYYY-MM` (기본 이번 달) |

반환: `origin`, `destination`, `trip_type`(`편도`), `month`, `returned`, `cheapest_days[]`(싼 순 3일), `days[]`(날짜 순) — `date`, `min_price_per_adult_krw`(성인 1명), `price_level`.
날마다 직항인지는 스카이스캐너가 주지 않는다. `price_level`(`낮음`·`보통`·`높음`)은 스카이스캐너가 날짜마다 매긴 가격 등급 그대로다 (그 달 안에서 따로 매기지 않고, 기준은 알 수 없다). 값이 비거나 모르는 등급이면 `null` 이고 네이버 달력에는 키가 없다.
예: `{"date": "2027-01-28", "min_price_per_adult_krw": 139693, "price_level": "보통"}` (인천→나리타 2027-01 은 31일 중 `높음` 18일, `보통` 13일이었고 `낮음` 은 없었다).

- **편도만 된다.** 왕복·직항 달력은 [네이버](naver.md#4-calendar--날짜별-최저가)를 쓴다.
- 실시간이 아닌 추정가다. 고른 날은 `search flights` 로 확인한다.

## 5. `explore` — 어디든지

출발지만 주고 도시별 지표 최저가를 싼 순으로 찾는다. 국내 도시도 나온다.

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<출발>` | IATA 공항·도시 코드 또는 이름 |
| `--month` | 출발 달 `YYYY-MM` (주지 않으면 언제든) |
| `--round-trip` | 같은 달 안의 왕복 (여행 일수는 정할 수 없다) |
| `--direct` | 직항 지표 가격만 (직항이 없는 도시는 빠지고 그 수를 `notes` 로 알린다) |
| `--limit` | 도시 수 (1~100, 기본 20) |

반환: `origin`, `trip_type`, `month`, `returned`, `destinations[]` — `code`(IATA 코드를 주지 않아 null), `city`, `country`·`country_code`(주면),
`min_price_per_adult_krw`(성인 1명, `--round-trip` 이면 왕복 합계), `direct`, `departure_date`(주지 않아 null)·`return_date`(왕복만, 주지 않아 null), `sky_code`(스카이스캐너 도시 코드, 예 `CJUA`).

- 지표 가격(추정가)이고 날짜를 주지 않는다. 가격은 그 기간 어느 날의 최저가라 다른 날은 몇 배 비쌀 수 있다 (인천→제주 11월 26,928원은 9·23일 같은
  날의 값이고 15일은 315,865원이었다, 2026-10-20). 고른 도시는 `calendar` 로 그 가격의 날을 찾은 뒤 `search flights` 한다 (`--month` 로 본 가격이면
  `calendar` 에도 그 달을 준다). `calendar` 는 편도만 되고 직항 거르기가 없어, `--round-trip` 이나 `--direct` 면 그 기간 날짜로 `search flights` 를 하고
  직항이면 `--direct` 를 준다 (`notes` 가 조건에 맞게 이렇게 알린다).
- `sky_code` 는 IATA 가 아니라 검색에 쓸 수 없다 (`AIRPORT_NOT_FOUND`). 고른 도시는 도시 **이름**(`city`)이나 `search airports` 의 코드로 넣는다.
- 지표 가격이 없는 도시는 웹 어디든지 목록처럼 `min_price_per_adult_krw: null`(모름)·`direct: null` 로 맨 뒤에 둔다 (싼 순은 가격이 있는 도시끼리, 가격 없는 도시는 받은 순서). `--limit` 에 잘릴 수 있고, 맨 뒤에 둔 수와 잘린 수를 `notes` 로 알린다. 검색이 덜 끝났으면 아직 못 받은 가격일 수 있다고 함께 알린다. `--direct` 는 직항 지표 가격이 없는 도시를 빼고 그 수를 `notes` 로 알린다.

```bash
baenggipyo skyscanner explore SEL --month 2026-11 --round-trip
```

## 6. `deals` — 평소보다 싼 도시

출발지와 달을 주면 **스카이스캐너가 고른 도시**의 그 달 지표 가격과 평소 가격을 싼 순으로 준다 (스카이스캐너 웹 첫 화면의 "더 저렴한 항공권" 카드가 쓰는 요청과 같다). 모든 도시의 최저가를 훑는 `explore` 와 달리 스카이스캐너가 고른 도시만 오고, 도시마다 평소보다 얼마 싼지를 함께 준다.

| 인자·옵션 | 넣을 수 있는 값 |
| --- | --- |
| `<출발>` | IATA 공항·도시 코드 또는 이름 (`ICN`, `SEL`, `청주`) |
| `--month` | 출발 달 `YYYY-MM` (기본 이번 달. 한국 날짜 기준이고 지난 달은 사용법 오류다. `deals` 는 늘 한 달을 본다) |
| `--one-way` | 편도 가격으로 본다 (기본은 같은 달 안의 왕복) |
| `--direct` | 직항만 |
| `--limit` | 스카이스캐너에 청하는 도시 수 (1~50, 기본 6). 받는 수는 이보다 적을 수 있다 |

반환: `origin`, `trip_type`(`왕복`·`편도`), `month`, `direct`, `returned`, `destinations[]` — `code`(IATA 도시·공항 코드, `search flights` 의 도착지로 넣을 수 있다. 스카이스캐너가 주지 않으면 `null`), `city`·`country`(주지 않으면 `null`),
`indicative_price_per_adult_krw`(그 달의 지표 가격, 추정가. 성인 1명 기준이고 왕복이면 왕복 합계. **그 달 최저가가 아니다**), `usual_price_per_adult_krw`(스카이스캐너가 주는 평소 가격, 모르면 `null`),
`cheaper_than_usual_per_adult_krw`(평소 가격 − 지표 가격, **평소보다 쌀 때만 키가 있다**), `vibes`(여행 분위기 태그. `food`·`beach`·`nightlife`·`hiking_walking`·`city_break`·`ski`·`family` 같은 영어 낱말. 태그가 없으면 `[]`, 응답에 태그 칸이 없으면 `null`).

```json
{"origin": "SEL", "trip_type": "왕복", "month": "2027-01", "direct": false, "returned": 4, "destinations": [{"code": "DAD", "city": "다낭", "country": "베트남", "indicative_price_per_adult_krw": 291100, "usual_price_per_adult_krw": 368792, "cheaper_than_usual_per_adult_krw": 77692, "vibes": ["beach", "solo_travel"]}, …]}
```

- **가장 싼 도시 목록이 아니다.** 스카이스캐너가 고른 도시만 오고 baenggipyo 는 그것을 싼 순으로 세운다 (웹 스크립트도 그렇게 세운다, 2026-12-12). 서울 2027-01 왕복에 6곳을 청하면 도쿄·후쿠오카·다낭·나트랑·제주가 왔는데, 50곳을 청해 받은 34곳 가운데 싼 다섯은 제주·부산·칭다오·상하이·다카마쓰였다 (2026-12-12).
  그래서 도시가 하나라도 있으면 `notes` 한 줄로 지표 가격이라 날짜가 없다는 것과 더 싼 도시가 빠져 있을 수 있다는 것을 함께 알린다. `--limit` 을 늘리면 더 많은 도시가 올 수 있고(최대 50, 이미 50 이면 이 말은 붙지 않는다), 모든 도시의 최저가는 `explore` 로 본다.
  `deals` 는 기본이 왕복이고 `explore` 는 기본이 편도라, 왕복으로 본 `deals` 와 견주려면 `explore` 에 `--round-trip` 을 주고 직항이면 `--direct` 도 준다. `explore` 는 `--month` 를 주지 않으면 언제든(약 1년)이라 같은 달 `--month` 도 준다 (`notes` 도 그렇게 알린다).
- 지표 가격은 `explore` 의 최저가와 다를 수 있다 (2026-12-12 서울 2027-01 왕복을 같은 때 견주니 같은 도시 31곳 중 26곳은 같고 5곳이 달랐다. 호치민시티는 `deals` 325,035원·`explore` 310,903원, 푸꿕은 298,904원·300,292원). 그래서 필드 이름이 `min_price…` 가 아니라 `indicative_price…` 다.
- 지표 가격(추정가)이고 날짜를 주지 않는다. 편도면 고른 도시를 `calendar`(같은 달 `--month`)로 날짜를 찾은 뒤 `search flights` 로 실제 가격을 확인한다. `calendar` 는 편도만 되고 직항 거르기가 없어서, 왕복이거나 `--direct` 면 그 달 날짜로 `search flights` 를 하고 직항이면 `--direct` 를 준다 (`notes` 의 한 줄이 조건에 맞게 이렇게 알린다).
- `--limit` 은 스카이스캐너에 청하는 수이고 받는 수는 그보다 적을 수 있다 (6 → 4~5곳, 인천 편도 `--direct --limit 30` → 21곳, 50 → 34곳). 국내 도시(제주)도 온다. 공항 출발(`ICN`)과 도시 출발(`SEL`·`청주`) 모두 된다.
- `cheaper_than_usual_per_adult_krw` 가 없으면 평소와 같거나 비싸거나 평소 가격을 모르는 도시다. 예 (2026-12-12 서울 2027-01 왕복): 제주 54,597원 / 평소 63,466원 (8,869원 쌈), 도쿄 319,522 / 327,624 (8,102원 쌈), 나트랑 319,895 / 420,251 (100,356원 쌈).
- 지표 가격이 없는 도시는 빼고 `notes` 로 그 수를 알린다. 금액을 원 단위로 읽을 수 없는 도시(통화·단위가 다름)도 빼고 따로 알리며, 낼 도시가 하나도 없는데 읽을 수 없는 도시가 있으면 `PARSE_ERROR`(`reason: PRICE_UNREADABLE`)다.
  평소 가격만 읽을 수 없으면 도시는 남고 `usual_price_per_adult_krw` 가 `null` 이다. 낼 도시가 없으면 `destinations: []` 와 안내이고 에러가 아니다 (이때는 이유 줄 하나만 나온다). 안내는 스카이스캐너가 도시를 주지 않은 것과 도시는 줬지만 모두 지표 가격이 없는 것을 가려 말하고, `--direct` 로 물었으면 직항 때문에 비었을 수 있다고 함께 알린다.
  도시·나라 이름이나 코드가 빈 글자로 오면 `null` 이다. 싼 순과 "평소보다 쌈" 판정은 웹처럼 올리기 전 금액으로 하고 출력하는 금액만 올린다.

```bash
baenggipyo skyscanner deals SEL --month 2027-01
baenggipyo skyscanner deals ICN --month 2027-01 --one-way --direct --limit 30
baenggipyo skyscanner deals 청주 --month 2027-01
```
