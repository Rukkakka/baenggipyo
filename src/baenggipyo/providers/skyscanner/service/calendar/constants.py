"""스카이스캐너 달력 상수: 추정가 안내 문구, 가격 등급 이름표 (`calendar`)."""

from typing import (
    Literal,
)


ESTIMATE_NOTE: str = (
    '이 가격은 실시간이 아니라 스카이스캐너가 최근 검색에서 모은 추정가입니다. 고른 날짜·목적지는 search flights 로 실제 가격을 확인하세요'
)


# 스카이스캐너 달력의 가격 등급(`group`). 웹 날짜 선택 창이 범례에 쓰는 등급이다 (DatePicker 조각, 2026-12-12). 한국어 낱말은 baenggipyo 가 정했다
PRICE_LEVEL_BY_GROUP: dict[str, Literal['낮음', '보통', '높음']] = {
    'low': '낮음',
    'medium': '보통',
    'high': '높음',
}
