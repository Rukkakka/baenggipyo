"""네이버 service 공통 상수: 사이트 URL, 좌석 등급 코드, 정렬 이름, 조회 개수 한도, 판매처 종류, 안내 문구."""

from baenggipyo.core.flight import (
    CabinClass,
)
from baenggipyo.providers.naver.api.models.request.common import (
    NaverSeatClass,
)

from typing import (
    Literal,
)


SITE_URL: str = 'https://flight.naver.com'


SEAT_CLASS_BY_CABIN: dict[CabinClass, NaverSeatClass] = {
    '일반석': 'Y',
    '프리미엄일반석': 'P',
    '비즈니스석': 'C',
    '일등석': 'F',
}


ESTIMATE_NOTE: str = (
    '이 가격은 실시간이 아니라 네이버가 최근 검색에서 모은 최저가이고, 특정 카드로만 받는 할인가가 섞일 수 있습니다. '
    '고른 날짜·목적지는 search flights 로 실제 가격을 확인하세요'
)


REFUND_MARK_MISSING_NOTE = '결제당일 무료취소 표시를 받지 못해 same_day_free_cancel 없이 냈습니다'


# 판매처 목록에 덧붙여 받는 칸. 이 칸에서만 GraphQL 에러가 나면 판매처 목록은 그대로 낸다 (`unwrap_ota_list`)
OTA_OPTIONAL_FIELDS: frozenset[str] = frozenset({'refundPolicy', 'isCsCenter', 'isCsCenterEmail', 'isKoreanWebsite'})


NaverFlightSort = Literal['가격', '출발시각', '소요시간', '합계', '오는편출발시각', '오는편소요시간']


# 캐시 조회(initialRequest false)에 version 을 빼면 그 조건의 가장 새 검색 결과가 온다. 서버는 같은 조건의 검색마다 version 을 올리고
# version 별 캐시를 따로 두어 각각 약 15분 뒤 지운다. 그래서 다른 사용자도 찾는 노선은 version 0 캐시가 먼저 사라져, version 0 으로
# 물으면 방금 검색했어도 isExpired 가 온다 (ICN→NRT: v0 만료·v1·v2·생략=v2, 김포↔제주: 생략=최신, 2026-10-11 실측). flight 는 version 을 뺀다
CACHE_LATEST_VERSION: None = None


DEFAULT_LIMIT: int = 10


# limit 은 운임 묶음 수만 줄이고 여정 목록은 늘 전부 온다. 200 은 웹 국제선이 한 번에 청하는 수와 같다. 국내선 웹은 50씩 청하지만
# 서버는 200도 준다 (김포→제주 200개 + 이어서 skip 200 에 78개 = 웹 화면 278개, 2026-12-19 실측)
MAX_LIMIT: int = 200


# 이어 받기(--next)할 수 있는 시간(분). 서버 캐시가 처음 검색 뒤 약 15분(`status.expireAt`)에 사라지고 이어 받아도 늘지 않는다 (2026-12-19 실측)
NEXT_TTL_MINUTES: int = 15


# 판매처 링크(tivan.naver.com)가 하나에 2~3KB 라 다 내보내면 출력이 너무 길다 (왕복 한 건 64곳, 2026-10-11 실측)
DEFAULT_OFFER_LIMIT: int = 10


MAX_OFFER_LIMIT: int = 100


AIRLINE_OTA_TYPES: frozenset[str] = frozenset({'KR_AIRLINE', 'GLOBAL_AIRLINE'})


PARTNER_NAMES_FILE: str = 'naver/booking_partners.json'


PARTNER_NAMES_TTL_SECONDS: float = 86400.0
