"""여러 기능이 같이 쓰는 검색 도우미: 여정 종류, 시간대 칸, 가격 정렬 키, 잘림 판정과 안내, 편명."""

from baenggipyo.core.flight import (
    DEPART_HOUR_BOUNDARIES,
    TripType,
)
from baenggipyo.core.flight import trip_type_of as route_trip_type
from baenggipyo.providers.naver.service.common.models import (
    NaverLeg,
)


def trip_type_of(legs: list[NaverLeg]) -> TripType:
    return route_trip_type([(leg.origin.code, leg.destination.code) for leg in legs])


def hour_slots(hours: tuple[int, int] | None) -> list[str]:
    """출발 시각대를 사이트 출발 시각 칸 이름(`06:00-09:00`) 목록으로. 조건이 없으면 빈 목록이다 (그 구간은 거르지 않는다).

    국제선 `filter.departureTime`(구간마다 목록)과 국내선 `filter.segment__departure__time`(방향마다 목록)이 같은 칸 이름을 받는다
    (사이트 번들의 출발시각 필터, 2026-10-21 실측: 국제선 ICN→NRT 06~12시 50건 모두 06:10~11:20, 국내선 김포→제주 18~24시 50편 모두 18:20~21:00).
    """
    if hours is None:
        return []
    bounds = [hour for hour in DEPART_HOUR_BOUNDARIES if hours[0] <= hour <= hours[1]]
    return [f'{start:02d}:00-{end:02d}:00' for start, end in zip(bounds, bounds[1:])]


def price_sort_key(price: int | None) -> tuple[bool, int]:
    """가격 정렬 키. 가격을 모르면(null) 뒤로."""
    return price is None, price or 0


def cut_short(completed: bool | None) -> bool:
    """시간 상한에 닿아 끝나기 전에 끊은 검색인지. 국제선(`isCompleted`)·국내선(`isComplete`)이 같이 쓴다.

    끊은 스트림의 마지막 이벤트만 완료 표시가 false 다. 완료 표시가 없으면(None) 끝났는지 알 수 없어 끊긴 것으로 보지 않는다.
    """
    return completed is False


def incomplete_note(completed: bool | None, done: int | None, total: int | None, *, missing: str = '더 싼 항공권') -> list[str]:
    """검색이 끝나기 전에 스트림을 끊었으면(`cut_short`) 알린다.

    Args:
        completed: 마지막 이벤트의 완료 표시.
        done: 응답한 판매처 수.
        total: 검색한 판매처 수.
        missing: 빠졌을 수 있는 것 (받침으로 끝나는 말, 뒤에 '이' 를 붙인다). `flight` 는 항공권이 아니라 판매처 운임이 빠진다.
    """
    if not cut_short(completed):
        return []
    progress = f'판매처 {done}/{total}곳이 응답한 뒤 ' if done is not None and total is not None else ''
    return [f'{progress}시간 상한에 닿아, 받은 데까지만 보여 줍니다. {missing}이 빠졌을 수 있습니다']


def flight_number_of(airline_code: str, number: str | None) -> str | None:
    # 네이버는 편명 숫자 앞에 0 을 붙인다 (0605 → ZE605). 편 번호가 없으면 없는 편명(KE0)을 만들지 않고 모름(None)으로 둔다
    if not number:
        return None
    digits = number.lstrip('0') or '0'
    return f'{airline_code}{digits}'
