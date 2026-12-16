"""날짜·시각 변환: 네이버의 `YYYYMMDD`·`YYYYMMDDHHmm` 을 출력 꼴로 바꾸고, 초를 분으로 바꾸고, 출발 시각대를 가른다.

시각은 각 공항의 현지 시각 `YYYY-MM-DDTHH:MM`, 소요 시간은 분이다 (docs/development/output-contract.md '항공권 출력').
"""

import re
from datetime import (
    timedelta,
    timezone,
)


KST: timezone = timezone(timedelta(hours=9), 'KST')

COMPACT_DATE_PATTERN: re.Pattern[str] = re.compile(r'^(\d{4})(\d{2})(\d{2})$')
COMPACT_DATETIME_PATTERN: re.Pattern[str] = re.compile(r'^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})$')


def compact_date(value: str | None) -> str | None:
    """`YYYYMMDD` 를 `YYYY-MM-DD` 로 바꾼다. 형식이 다르면 None."""
    match = COMPACT_DATE_PATTERN.fullmatch(value or '')
    return '-'.join(match.groups()) if match else None


def compact_datetime(value: str | None) -> str | None:
    """`YYYYMMDDHHmm` 을 현지 시각 `YYYY-MM-DDTHH:MM` 으로 바꾼다. 형식이 다르면 None."""
    match = COMPACT_DATETIME_PATTERN.fullmatch(value or '')
    if match is None:
        return None
    year, month, day, hour, minute = match.groups()
    return f'{year}-{month}-{day}T{hour}:{minute}'


def seconds_to_minutes(seconds: int | None) -> int | None:
    return None if seconds is None else round(seconds / 60)


def in_hours(local_datetime: str | None, hours: tuple[int, int] | None) -> bool | None:
    """현지 시각 `YYYY-MM-DDTHH:MM` 이 출발 시각대 (시작 시 이상, 끝 시 미만) 안인지. 조건이 없으면 True, 시각을 모르면 None."""
    if hours is None:
        return True
    if not local_datetime or len(local_datetime) < 16:
        return None
    hour = int(local_datetime[11:13])
    return hours[0] <= hour < hours[1]
