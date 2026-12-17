"""네이버 국제선 상수: 좌석·여정 코드표, 정렬, 운임 종류, 수하물, ID 형식, 배지 이름표, 안내 문구 (`search flights`·`flight`)."""

import re

from baenggipyo.core.flight import (
    CabinClass,
    TripType,
)
from baenggipyo.providers.naver.api.models.request.common import (
    NaverTripCode,
)
from baenggipyo.providers.naver.service.common.constants import (
    SEAT_CLASS_BY_CABIN,
    NaverFlightSort,
)

from typing import (
    Literal,
)


# 항공권 ID 처럼 문자열에서 되돌릴 때 쓰므로 키를 str 로 둔다
CABIN_BY_SEAT_CLASS: dict[str, CabinClass] = {code: label for label, code in SEAT_CLASS_BY_CABIN.items()}


TRIP_CODE_BY_TYPE: dict[TripType, NaverTripCode] = {
    '편도': 'OW',
    '왕복': 'RT',
    '다구간': 'MD',
}


# 서버 정렬 키. 모두 서버가 적용한다 (2026-10-11 실측 ICN→NRT: departureTime 은 출발 시각순, departureDurationSecond 는 소요
# 시간순이고 같으면 가격순). 그래서 받은 순서를 그대로 쓴다. 가격순(adultMinFare)도 검색에 hasCardBenefit false 를 보내면 서버가
# 모든 결제수단 운임의 할인 반영 성인 1인 운임 순으로 세워 웹과 같다 (2026-11-27 ICN↔NRT 40건). '합계' 는 서버 가격순으로
# 받아(PRICE_SORT_FETCH_FACTOR 배) 소아·유아까지 모든 승객 합계로 국제선 search_flights 가 다시 세운다. 오는 편 정렬(returnTime·
# returnDurationSecond)도 서버가 적용한다 (2026-12-05 인천↔나리타: returnTime -1 은 오는 편 출발 20:25·20:00·13:00 늦은 순, 1 은 07:10 … 이른 순,
# returnDurationSecond 1 은 12건 모두 오는 편 9000초(그 검색의 최단), adultMinFare -1 은 6,277,200·3,564,500 … 높은 순). 방향은 1 오름·-1 내림이다
SORT_BY_LABEL: dict[NaverFlightSort, dict[str, int]] = {
    '가격': {'adultMinFare': 1},
    '출발시각': {'departureTime': 1},
    '소요시간': {'departureDurationSecond': 1},
    '합계': {'adultMinFare': 1},
    '오는편출발시각': {'returnTime': 1},
    '오는편소요시간': {'returnDurationSecond': 1},
}


FLIGHT_SORTS: tuple[NaverFlightSort, ...] = tuple(SORT_BY_LABEL)


# 국제선 합계 순은 서버 가격순(성인 1인 운임)으로 --limit 의 이만큼 배를 받아 합계로 다시 세운 뒤 자른다. 소아·유아가 있으면 성인 1인
# 운임 순과 합계 순이 갈려 서버 순서의 앞 limit 개에 합계 최저가가 없을 수 있다 (2026-11-05 인천↔다낭 2/5~2/9 성인 2·소아 1·유아 1:
# 성인 요금 1위 합계 2,817,200원, 합계 최저 2,712,200원은 10위)
PRICE_SORT_FETCH_FACTOR: int = 3


# A01 은 '성인/모든 결제수단', A01/Bxx 는 특정 카드·간편결제로만 받는 할인 운임이다 (status.fareTypesCodeMap)
GENERAL_FARE_TYPE: str = 'A01'


CARD_FARE_PREFIX: str = 'A01/'


# 웹 판매사 목록이 "해외업체" 안내를 붙이는 판매처 유형 (상세 번들, 2026-12-05)
OVERSEAS_OTA_TYPES: frozenset[str] = frozenset({'GLOBAL_OTA', 'GLOBAL_AIRLINE'})


# 운임 조건 조회가 성공 없이 이만큼 연달아 실패하면(5xx·400·GraphQL 에러) 서버가 계속 거절하는 것이라 남은 조회를 멈춘다
MAX_FARE_RULE_FAILURES_IN_A_ROW: int = 3


# 웹은 CHARGE·PARTIAL(일부 유료) 모두 "위탁수하물 불포함" 으로 보여 준다. UNKNOWN 은 모른다
BAGGAGE_BY_FEE_TYPE: dict[str, bool] = {
    'FREE': True,
    'CHARGE': False,
    'PARTIAL': False,
}


LEG_ID_PATTERN: str = r'[A-Z]{3}[ac][A-Z]{3}[ac]\d{8}'


FLIGHT_ID_PATTERN: re.Pattern[str] = re.compile(
    r'^(?P<seat>[YPCF])-(?P<adults>\d)(?P<children>\d)(?P<infants>\d)-(?P<direct>[01])-'
    rf'(?P<legs>{LEG_ID_PATTERN}(?:_{LEG_ID_PATTERN})*)~(?P<itinerary_ids>[0-9A-Z+-]+)$'
)


LEG_ID_PARTS: re.Pattern[str] = re.compile(r'([A-Z]{3})([ac])([A-Z]{3})([ac])(\d{4})(\d{2})(\d{2})')


LOCATION_TYPE_BY_LETTER: dict[str, Literal['airport', 'city']] = {
    'a': 'airport',
    'c': 'city',
}


CARD_ONLY_MISSING_HINT: str = (
    '매진됐거나 검색 결과가 만료된 항공권입니다. search flights 에 --card 를 줘서 찾은 항공권이면 flight 에도 --card 를 주고 다시 부르세요. '
    '아니면 이 항공권은 빼고 search flights 로 다시 찾으세요'
)


NO_RESULT_NOTE: str = (
    '조건에 맞는 항공권이 없습니다 (매진인지, 운항하지 않는지, 판매처가 결과를 주지 않았는지는 알 수 없습니다). '
    '잠시 뒤 같은 조건으로 다시 찾거나, 직항·경유 횟수·항공사·시각대·소요시간·가격대·좌석 등급 조건이나 날짜를 바꿔 찾아 보세요'
)


# 웹 결과 카드 배지(fareMappings[].curation 코드 → 라벨). 그리는 순서 (상세 번들 intl 목록): 예약 많은, 많이 찾는, 최저가, 직항 최저가, 최단 비행시간
BADGE_ORDER: tuple[str, ...] = ('TOP_BOOKING', 'TOP_CLICK', 'MIN_PRICE', 'NONSTOP_MIN_PRICE', 'MIN_DURATION')


BADGE_LABELS: dict[str, str] = {
    'TOP_BOOKING': '예약 많은',
    'TOP_CLICK': '많이 찾는',
    'MIN_PRICE': '최저가',
    'NONSTOP_MIN_PRICE': '직항 최저가',
    'MIN_DURATION': '최단 비행시간',
}
