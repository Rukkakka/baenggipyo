"""스카이스캐너 어디든지 상수: 개수 기본값·상한, 테마·대륙 이름표와 코드표 (`search destinations`)."""

import re

from typing import (
    Literal,
)


EXPLORE_DEFAULT_LIMIT: int = 20


EXPLORE_MAX_LIMIT: int = 200


# 어디든지에 청하는 결과 수(`options.maxDestinations`, 광고 포함)이자 서버가 한 번에 주는 최대. 다음 목록을 받는 방법은 없다.
# 2026-12-19 실측: 키를 빼면 서버 기본 100(도시 100 + 광고 2), 웹 화면은 110 을 청한다. 인천 출발 200·500 은 모두 결과 200(도시 198 + 광고 2)이고 명단·순서가 같았다.
# 부산은 500 을 청해도 190(도시 188), 군산은 5 라 그보다 적으면 받은 것이 전부다. 웹보다 많이 받는 까닭은 개발 가이드 '웹과 다른 점'
EXPLORE_MAX_DESTINATIONS: int = 200


CITY_LOCATION_TYPE: str = 'City'


SkyscannerTheme = Literal['해변', '야외', '음식', '문화', '저평가', '나이트라이프']


EXPLORE_THEMES: tuple[SkyscannerTheme, ...] = ('해변', '야외', '음식', '문화', '저평가', '나이트라이프')


# dict 순서가 웹 테마 칩 순서다 (웹 CombinedExplorePlaces 청크, 2026-12-12)
THEME_BUCKET_IDS: dict[SkyscannerTheme, str] = {
    '해변': 'BEACH',
    '야외': 'OUTDOOR_ADVENTURES',
    '음식': 'GREAT_FOOD',
    '문화': 'ART_AND_CULTURE',
    '저평가': 'UNDERRATED_DESTINATIONS',
    '나이트라이프': 'NIGHTLIFE_AND_ENTERTAINMENT',
}


# 묶음 ID → --theme 옵션 낱말. 서버가 묶음 이름(label)을 비워 줄 때 출력 themes 에 대신 낸다
THEME_BY_BUCKET_ID: dict[str, SkyscannerTheme] = {bucket_id: theme for theme, bucket_id in THEME_BUCKET_IDS.items()}


VIBES_CATEGORY: str = 'VIBES'


SkyscannerContinent = Literal['아시아', '유럽', '북아메리카', '남아메리카', '오세아니아', '아프리카']


EXPLORE_CONTINENTS: tuple[SkyscannerContinent, ...] = ('아시아', '유럽', '북아메리카', '남아메리카', '오세아니아', '아프리카')


CONTINENT_CODES: dict[SkyscannerContinent, str] = {
    '아시아': 'AS',
    '유럽': 'EU',
    '북아메리카': 'NA',
    '남아메리카': 'SA',
    '오세아니아': 'OC',
    '아프리카': 'AF',
}


# 대륙 코드 → --continent 옵션 낱말. 서버가 대륙 이름을 비워 줄 때 출력 continent 에 대신 낸다
CONTINENT_BY_CODE: dict[str, SkyscannerContinent] = {code: continent for continent, code in CONTINENT_CODES.items()}


LOCATION_RESULT_ID = re.compile(r'^location-(\d+)$')
