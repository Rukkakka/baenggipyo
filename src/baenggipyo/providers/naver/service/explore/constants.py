"""네이버 어디든지 상수: 조회 개수 한도, 웹 기본 조건, 선택 필드, 날짜 안내 문구 (`search destinations`)."""



# 서버는 조건에 맞는 목적지를 모두 인기순으로 준다 (웹과 같이 size 없이 묻는다, 2026-11-27 웹 대조).
# 받은 순서를 지키며 가격순으로 세워 웹 가격순(가격, 인기)과 같다
EXPLORE_DEFAULT_LIMIT: int = 20


EXPLORE_MAX_LIMIT: int = 100


# 웹 어디든지가 늘 보내는 필터 기본값 (소요시간 칸·가격 칸의 전체 범위, 2026-11-28 실측). 빼면 웹에 없는 목적지가 섞인다:
# 서울 12월 4일 왕복은 505곳(24시간 넘는 란저우·시닝, 지도에 없는 베이징 다싱 포함), 넣으면 웹과 같은 379곳
WEB_DURATION_HOURS: list[int] = [1, 24]


WEB_PRICE_RANGE_KRW: list[int] = [10000, 3000000]


# 목적지별 최저가에 덧붙여 받는 칸 (출발 공항·항공사 코드·소요시간). 이 칸에서만 GraphQL 에러가 나면 그 값을 null 로 두고 목적지는 낸다
# (`unwrap_graphql_list`). `stops` 는 `direct` 를 정하는 칸이라 넣지 않는다
EXPLORE_OPTIONAL_FIELDS: frozenset[str] = frozenset({'origin', 'airlineCodes', 'duration'})


EXPLORE_MONTH_DATE_NOTE: str = (
    '날짜는 목적지마다 그 달에서 가장 싼 하루입니다. 원하는 기간이 그 달 일부라면 날짜가 기간 밖인 목적지도 빼지 말고 '
    'calendar 로 그 기간 가격을 확인하세요'
)


EXPLORE_RANGE_DATE_NOTE: str = (
    '날짜는 목적지마다 네이버 기본 범위(여러 달)에서 가장 싼 하루입니다. 원하는 기간이 있으면 --month 로 그 달을 정해 찾으세요'
)
