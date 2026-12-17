"""네이버 달력 상수: 어느 때나 조회 개수 한도, 선택 필드 (`calendar`)."""



# 전체 기간 모드(--anytime)에서 싼 순으로 내는 날 수
CALENDAR_ANYTIME_DEFAULT_LIMIT: int = 20


CALENDAR_ANYTIME_MAX_LIMIT: int = 100


# 날짜별 최저가에 덧붙여 받는 칸. 이 칸에서만 GraphQL 에러가 나면 그 값을 null 로 두고 날짜별 최저가는 낸다 (`unwrap_graphql_list`)
CALENDAR_OPTIONAL_FIELDS: frozenset[str] = frozenset({'airlineCodes', 'stops'})
