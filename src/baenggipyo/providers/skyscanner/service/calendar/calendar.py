"""날짜별 최저가 (`calendar`)."""

import math

from baenggipyo.core.flight import (
    CalendarDay,
    cheapest_days,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.calendar import (
    SkyscannerSearchIntentPricecalendarV1RequestPayloadModel,
)
from baenggipyo.providers.skyscanner.service.calendar.constants import (
    ESTIMATE_NOTE,
    PRICE_LEVEL_BY_GROUP,
)
from baenggipyo.providers.skyscanner.service.calendar.models import (
    SkyscannerCalendarResult,
)
from baenggipyo.providers.skyscanner.service.common.models import SkyscannerPlace


def get_calendar(client: SkyscannerClient, origin: SkyscannerPlace, destination: SkyscannerPlace, *, month: str) -> SkyscannerCalendarResult:
    """한 달의 편도 날짜별 추정 최저가 (요청 1회. 366일치를 받아 그 달만 남긴다). 날마다 응답의 `group` 으로 가격 등급을 붙인다."""
    # 스카이 ID 는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다
    with built_from_response('스카이스캐너 날짜별 최저가'):
        payload = SkyscannerSearchIntentPricecalendarV1RequestPayloadModel(
            origin_relevant_flight_sky_id=origin.sky_id,
            destination_relevant_flight_sky_id=destination.sky_id,
        )
    response = client.run_request_search_intent_pricecalendar_v1(payload)
    # 웹 달력도 금액을 올림해 보여 준다 (Math.ceil, 2026-11-28)
    days = [
        CalendarDay(
            date=day.day,
            min_price_per_adult_krw=math.ceil(day.price),
            price_level=PRICE_LEVEL_BY_GROUP.get(day.group or ''),
        )
        for day in (response.flights.days if response.flights else [])
        if day.day.startswith(month) and day.price is not None
    ]
    days.sort(key=lambda day: day.date)
    notes = [ESTIMATE_NOTE]
    if not days:
        notes.append(f'{month} 에 값이 있는 날이 없습니다. search flights 로 찾으세요')
    return SkyscannerCalendarResult(
        origin=origin.code,
        destination=destination.code,
        month=month,
        total=len(days),
        limit=None,
        has_more=False,
        cheapest_days=cheapest_days(days),
        items=days,
        notes=notes,
    )
