"""네이버 국내선 상수: 좌석 등급·정렬·방향·카드 할인 이름표, 상세 조회 한도, ID 형식, 안내 문구 (`search flights`·`flight` 의 국내선)."""

import re

from baenggipyo.core.flight import (
    CabinClass,
)
from baenggipyo.providers.naver.service.common.constants import (
    NaverFlightSort,
)

from typing import (
    Literal,
)


DomesticDirection = Literal['departure', 'arrival']


DirectionLabel = Literal['가는 편', '오는 편']


# 번들의 좌석 등급 이름표 (NON_REFUNDABLE·NO_FREE_BAGGAGE·SPECIAL_DEAL·DISCOUNT·ECONOMY·BUSINESS)
SEAT_CLASS_LABELS: dict[str, str] = {
    'NR': '특가석-환불불가',
    'NB': '특가석-수하물유료',
    'L': '특가석',
    'D': '할인석',
    'Y': '일반석',
    'C': '비즈니스석',
}


# 환불불가 특가석 좌석 코드. 웹 `_app` 청크(https://flight.naver.com/_next/static/chunks/pages/_app-83013bfdf1cc78c9.js) 모듈 11054 의
# enum `NON_REFUNDABLE="NR"` 로 확인했다 (2026-12-01). 웹은 이 좌석이면 "결제당일 무료취소" 를 달지 않는다
NON_REFUNDABLE_SEAT_CLASS: str = 'NR'


# 국내선에는 프리미엄일반석·일등석이 없다. 서버 캐시 키는 늘 YC(전체)라 좌석은 filter.seatClass 로 건다 (2026-10-11 실측)
SEAT_FILTER_BY_CABIN: dict[CabinClass, list[str]] = {
    '일반석': ['NR', 'NB', 'L', 'D', 'Y'],
    '비즈니스석': ['C'],
}


CABIN_LETTER_BY_LABEL: dict[CabinClass, str] = {
    '일반석': 'Y',
    '비즈니스석': 'C',
}


CABIN_BY_LETTER: dict[str, CabinClass] = {letter: label for label, letter in CABIN_LETTER_BY_LABEL.items()}


# 같은 날 왕복의 오는 편 기준 시각(가는 편 전체 중 가장 이른 도착)을 찾으려고 가는 편을 출발시각순으로 받는 수.
# 가격순·소요시간순으로 받은 몇 편 밖에 더 일찍 도착하는 가는 편이 있어서다 (2026-12-23 김포→제주 같은 날 왕복: --sort 가격 --limit 5 의
# 기준 07:40, 출발시각순 첫 편은 06:00 출발·07:15 도착. 2026-12-20 같은 검색 캐시에서 가격순 200편 전체의 최저 도착도 07:15).
# 서버는 도착시각 정렬(segment.arrival.time)을 받지 않고 가격순 그대로 주고(2026-12-20 실측), 응답 status 에도 시각 범위 요약이 없다
EARLIEST_ARRIVAL_PROBE_LIMIT: int = 50


# 국내선 가격순(minFare)은 카드 할인이 있어도 대표 가격 순이라 국제선처럼 더 받아 다시 세우지 않는다 (2026-11-01 김포↔제주 11/20·22 왕복
# 50+50편: 카드 할인 있는 편 43·40편이 섞여도 price_per_adult_krw 가 오름차순).
# '합계' 는 서버 가격순(minFare)으로 받아 search_domestic_flights 가 모든 승객 합계(total_price_krw)로 다시 세운다
DOMESTIC_SORT_BY_LABEL: dict[NaverFlightSort, dict[str, int]] = {
    '가격': {'minFare': 1},
    '출발시각': {'segment.departure.time': 1, 'minFare': 1},
    '소요시간': {'duration': 1, 'minFare': 1},
    '합계': {'minFare': 1},
}


# --sort 를 주지 않았을 때의 웹 기본 정렬. 가는 편은 출발시각 빠른 순, 오는 편은 출발시각 늦은 순이다 (2026-11-28 새 브라우저로 김포↔제주 왕복을 열어
# 웹이 보낸 첫 요청과 가는 편을 고른 뒤의 오는 편 요청을 읽었다). 웹 메뉴의 '출발시각 빠른 순' 은 두 방향 모두 segment.departure.time 1 이라
# --sort 출발시각 은 오는 편도 빠른 순이다 (2026-11-29 _app 번들의 방향별 기본값 [DEPARTURE_ASC, DEPARTURE_DESC], 오는 편에서 고른 요청 sort1=depTime:asc)
DOMESTIC_WEB_DEFAULT_SORT: dict[DomesticDirection, dict[str, int]] = {
    'departure': {'segment.departure.time': 1, 'minFare': 1},
    'arrival': {'segment.departure.time': -1, 'minFare': 1},
}


DIRECTION_LABELS: dict[DomesticDirection, DirectionLabel] = {
    'departure': '가는 편',
    'arrival': '오는 편',
}


CARD_DISCOUNT_TYPE_LABELS: dict[str, str] = {
    'C': '카드 할인',
}


# 판매처 조회에서 편 하나를 찾을 때 받을 편 수 (같은 항공사·좌석 등급 안에서 찾는다)
DETAIL_FETCH_LIMIT: int = 100


# 국내선 편 ID 는 좌석 등급마다 다르고(끝의 .L·.D), 한 등급만 팔려도 같은 편의 다른 등급은 남아 있기도 하다 (2026-10-21 CJU→GMP
# RS6306 11/17: 특가석 L 이 결과에서 빠졌고 할인석 D 는 100원 비싸게 남았다). 기본 hint(이 항공권은 빼고)대로면 그 편을 통째로 버린다
SEAT_CLASS_GONE_HINT: str = (
    '이 좌석 등급의 운임은 팔렸거나 바뀌었습니다. 같은 편의 다른 좌석 등급(id 끝 글자가 다른 것)이 남아 있을 수 있으니 '
    'search flights 로 다시 찾으세요'
)


# 국제선 ID 의 구간(service/flight/constants.py 의 LEG_ID_PATTERN, 공항·도시 구분 글자 포함)과 모양이 달라 DOMESTIC_ 을 붙여 구분한다
DOMESTIC_LEG_ID_PATTERN: str = r'[A-Z]{3}[A-Z]{3}\d{8}'


DOMESTIC_FLIGHT_ID_PATTERN: re.Pattern[str] = re.compile(
    r'^D-(?P<adults>\d)(?P<children>\d)(?P<infants>\d)-(?P<cabin>[YCA])-'
    rf'(?P<legs>{DOMESTIC_LEG_ID_PATTERN}(?:_{DOMESTIC_LEG_ID_PATTERN})?)~(?P<direction>departure|arrival)\.(?P<itinerary_id>[0-9A-Z]+)\.(?P<seat_class>[A-Z]{{1,2}})$'
)


DOMESTIC_LEG_ID_PARTS: re.Pattern[str] = re.compile(r'([A-Z]{3})([A-Z]{3})(\d{4})(\d{2})(\d{2})')


ITINERARY_AIRLINE_PATTERN: re.Pattern[str] = re.compile(r'^\d{12}[A-Z]{3}[A-Z]{3}([A-Z0-9]{2})')
