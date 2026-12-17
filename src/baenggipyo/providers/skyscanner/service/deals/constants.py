"""스카이스캐너 평소보다 싼 도시 상수: 개수 기본값·상한, 가격 단위, 안내 문구 (`deals`)."""



DEALS_DEFAULT_LIMIT: int = 6
"""웹이 늘 보내는 값."""


DEALS_MAX_LIMIT: int = 50
"""2026-12-12 서울 2027-01 왕복에 50 을 보내 34곳을 받았다."""


DEALS_PRICE_UNIT: str = 'UNIT_WHOLE'


DEALS_TAG_PREFIX: str = 'tag_'


DEALS_PICKED_NOTE: str = '스카이스캐너가 고른 도시만 싼 순으로 세운 것이라 더 싼 도시가 빠져 있을 수 있습니다'


DEALS_EMPTY_NOTE: str = '스카이스캐너가 이 출발지·달의 도시를 주지 않았습니다'
