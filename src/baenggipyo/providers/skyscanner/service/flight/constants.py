"""스카이스캐너 항공권 상수: 사이트 주소, 좌석·정렬·항공 동맹 코드표, 개수 기본값·상한, 판매처 가격 조회(sonar) 값, 항공권 ID 형식, 안내 문구 (`search flights`·`flight`)."""

import re

from baenggipyo.core.flight import (
    CabinClass,
)
from baenggipyo.providers.skyscanner.api.models.request.common import (
    SkyscannerCabinClass,
)

from typing import (
    Literal,
)


SITE_URL: str = 'https://www.skyscanner.co.kr'


CABIN_CLASS_BY_LABEL: dict[CabinClass, SkyscannerCabinClass] = {
    '일반석': 'ECONOMY',
    '프리미엄일반석': 'PREMIUM_ECONOMY',
    '비즈니스석': 'BUSINESS',
    '일등석': 'FIRST',
}


# 항공권 ID 에 넣는 한 글자 (IATA 예약 등급 관례)
CABIN_LETTER_BY_LABEL: dict[CabinClass, str] = {
    '일반석': 'Y',
    '프리미엄일반석': 'W',
    '비즈니스석': 'C',
    '일등석': 'F',
}


CABIN_BY_LETTER: dict[str, CabinClass] = {letter: label for label, letter in CABIN_LETTER_BY_LABEL.items()}


# 스카이스캐너는 소아·유아를 나이로 받는다. 소아(만 2~11세) 운임은 나이에 따라 달라지지 않는다고 보고 대표 나이를 넣는다
CHILD_AGE: int = 8


INFANT_AGE: int = 1


# `--sort` 값 → 웹 결과 화면 주소의 `sortby` (Bootstrap 청크 `Ae`, 2026-12-12). 주소에 없으면 웹은 추천순이다
SORT_BY_PARAM: dict[str, str] = {
    '가격': 'cheapest',
    '추천': 'best',
    '소요시간': 'fastest',
    '출발시각': 'departure_outbound_asc',
    '오는편출발시각': 'departure_inbound_asc',
}


# 웹 다구간 정렬 메뉴에 있는 것 (출발시각순·오는 편 출발순은 없다)
MULTI_CITY_SORTS: tuple[str, ...] = ('가격', '추천', '소요시간')


SkyscannerFlightSort = Literal['가격', '추천', '출발시각', '소요시간', '오는편출발시각']


FLIGHT_SORTS: tuple[SkyscannerFlightSort, ...] = ('가격', '추천', '출발시각', '소요시간', '오는편출발시각')


SkyscannerAlliance = Literal['스카이팀', '스타얼라이언스', '원월드']


ALLIANCES: tuple[SkyscannerAlliance, ...] = ('스카이팀', '스타얼라이언스', '원월드')


# 응답의 `itineraries.alliances[].name` 을 이름 열쇠(소문자·영문자만)로 바꾼 값과 견주어 동맹 ID 를 찾는다 ("Star Alliance" → `staralliance`)
ALLIANCE_NAME_KEYS: dict[SkyscannerAlliance, str] = {'스카이팀': 'skyteam', '스타얼라이언스': 'staralliance', '원월드': 'oneworld'}


STOP_COUNT_VALUES: tuple[int, ...] = (0, 1, 2)


DEFAULT_LIMIT: int = 10


MAX_LIMIT: int = 50


# 예약 딥링크가 하나에 1~2KB 라 다 내보내면 출력이 길다
DEFAULT_OFFER_LIMIT: int = 10


MAX_OFFER_LIMIT: int = 100


# 판매처 가격(sonar) 폴링. radar 검색 폴링과 같은 늘어나는 간격(`POLL_WAITS`)으로 묻는다. 고정 2초면 서버가 바로 답할 때 40초에 11회를 썼다.
# 늘어나는 간격이면 첫 응답 뒤 40초 안에 폴링이 많아야 5번이라 판매처 가격 조회는 많아야 6회다.
# 서버가 폴링 응답을 붙잡고 있다 주는 일이 있어 폴링 한 번이 8~17초 걸렸고, 조합 운임 왕복은 폴링 2번·25초에 끝났다 (2026-11-29 실측).
# 시간은 첫 상세 응답을 받은 뒤부터 잰다
SONAR_POLL_SECONDS: float = 40.0


# 없는 ID 로 부르면 `pollingCompleted` 가 오지 않고 `itinerary: null` 만 이어져서(상세 1회 + 폴링 2회 모두 null, 2026-11-29)
# 그만큼 이어지면 시간 상한까지 돌지 않고 끊는다. 매진으로 단정하지 않고 `SEARCH_INCOMPLETE` 로 낸다
SONAR_MISSING_RESPONSES: int = 3


# 판매처 가격 조회가 늦게 끝났을 때 `SearchIncompleteError` 에 넣는 단계 이름과, null 이 이어졌을 때의 까닭
SONAR_STAGE: str = '판매처 가격 조회'


SONAR_MISSING_WHY: str = '항공권 정보를 비운 응답만 주어'


# sonar 가 가격 있는 운임에 주는 값. 다르면 가격 없음으로 본다 (환율을 추측하지 않는다)
SONAR_PRICED: str = 'UNPRICED_TYPE_UNSPECIFIED'


# 갱신 중인 가격. 이 값일 때만 '가격 확인 중' 으로 센다 (값이 없을 때의 `UPDATE_STATUS_UNSPECIFIED` 는 갱신 중이 아니다)
SONAR_PENDING: str = 'UPDATE_STATUS_PENDING'


SONAR_PRICE_UNIT: str = 'UNIT_CENTI'


SONAR_CURRENCY: str = 'KRW'


# 웹이 기내 편의 문구를 보여 주는 평가값 (유료·포함). Bootstrap 청크 `ve`, 2026-12-12
SONAR_AMENITY_SHOWN: frozenset[str] = frozenset({'ASSESSMENT_FEE', 'ASSESSMENT_INCLUDED'})


# 비행기일 때만 `transportDescription` 이 기종이다 (기차·버스면 기종이 아니다)
SONAR_PLANE: str = 'TRANSPORT_TYPE_PLANE'


PLACE_ID_PATTERN: str = r'\d+\.[A-Z0-9]{3,5}'


LEG_ID_PATTERN: str = rf'{PLACE_ID_PATTERN}\.{PLACE_ID_PATTERN}\.\d{{8}}'


# 스카이스캐너는 왕복·다구간 항공권 ID 의 여정 ID 를 '|' 로 잇는다. 따옴표 없이 셸에 넣으면 파이프가 되므로 baenggipyo ID 에는
# '_' 로 바꿔 담고 되돌린다 (스카이스캐너 ID 에는 '_' 가 없다). 예전 ID 의 '|' 도 받는다.
# 여정 하나의 판매 항공사가 여럿이면 항공사 코드를 ',' 로 잇는다 (`12409-2611152320--31347,-32514-1-13554-2611161900`, ICN→LHR 202건 중
# 79건, 2026-10-11). 쉼표는 셸에서 따옴표 없이 넣어도 그대로라 바꾸지 않는다
SKYSCANNER_JOURNEY_SEPARATOR: str = '|'


JOURNEY_SEPARATOR: str = '_'


FLIGHT_ID_PATTERN: re.Pattern[str] = re.compile(
    r'^(?P<cabin>[YWCF])-(?P<adults>\d)(?P<children>\d)(?P<infants>\d)-'
    r'(?:a(?P<ages>\d{1,2}(?:\.\d{1,2})*)-)?(?:n(?P<nearby>[01]{2})-)?'
    rf'(?P<legs>{LEG_ID_PATTERN}(?:_{LEG_ID_PATTERN})*)~(?P<itinerary_id>[0-9A-Za-z,|_-]+)$'
)


LEG_ID_PARTS: re.Pattern[str] = re.compile(r'(\d+)\.([A-Z0-9]{3,5})\.(\d+)\.([A-Z0-9]{3,5})\.(\d{4})(\d{2})(\d{2})')


SELF_TRANSFER_WARNING: str = '표를 따로 사서 갈아타는 셀프 환승이라 연결편을 놓쳐도 보호받지 못하고 짐을 찾아 다시 부쳐야 할 수 있습니다'
