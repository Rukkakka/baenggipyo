"""여러 명령이 똑같이 쓰는 옵션 별칭(도움말까지 같은 것만, 다르면 각 소스 CLI 에 둔다)과 옵션 값 검사·변환 (두 소스 CLI 와 최상위 `limits`)."""

import math
import re
from collections.abc import Mapping
from datetime import (
    date,
    datetime,
)

import typer

from baenggipyo.core.dates import (
    KST,
)
from baenggipyo.core.flight import (
    AIRPORT_MAX_LIMIT,
    DEPART_HOUR_BOUNDARIES,
    CabinClass,
)

from typing import (
    Annotated,
    TypeVar,
)


# 옵션 값의 다른 이름 → 한국어 허용값. 대소문자·띄어쓰기·끝의 class 는 `_alias_key` 가 가린다. 출력 값은 한국어 그대로다.
# 소스의 허용값(CABIN_CLASSES, 각 소스 FLIGHT_SORTS)에 없는 값을 가리키는 별칭은 그 소스에서 받지 않는다 (`_choice_table`)
CABIN_ALIASES: dict[str, CabinClass] = {
    'economy': '일반석',
    'premium_economy': '프리미엄일반석',
    'business': '비즈니스석',
    'first': '일등석',
    '이코노미': '일반석',
    '프리미엄이코노미': '프리미엄일반석',
    '비즈니스': '비즈니스석',
    '퍼스트': '일등석',
}
SORT_ALIASES: dict[str, str] = {
    'price': '가격',
    'departure': '출발시각',
    'duration': '소요시간',
    'best': '추천',
    'recommended': '추천',
    'total': '합계',
    'return_departure': '오는편출발시각',
    'return_duration': '오는편소요시간',
}
# flight 가 기본으로 예약 링크를 붙이는 판매처 운임 수. 링크 하나가 수백~천 자라 최저가 운임에만 붙인다
DEFAULT_OFFER_URLS: int = 1

PrettyOption = Annotated[
    bool | None,
    typer.Option('--pretty/--compact', help='JSON 들여쓰기. 기본값은 터미널이면 pretty, 파이프나 BAENGGIPYO_PLAIN=1 이면 compact'),
]
AdultsOption = Annotated[int, typer.Option('--adults', min=1, max=9, help='성인 수 (만 12세 이상)')]
ChildrenOption = Annotated[int, typer.Option('--children', min=0, max=8, help='소아 수 (만 2~11세)')]
InfantsOption = Annotated[int, typer.Option('--infants', min=0, max=8, help='유아 수 (만 2세 미만, 성인 수 이하)')]
CabinOption = Annotated[
    str,
    typer.Option('--cabin', help='좌석 등급: 일반석(economy), 프리미엄일반석(premium_economy), 비즈니스석(business), 일등석(first)'),
]
DirectOption = Annotated[bool, typer.Option('--direct', help='직항만')]
MonthOption = Annotated[str | None, typer.Option('--month', help='출발 달 YYYY-MM (기본: 이번 달)')]
TripDaysOption = Annotated[
    int | None,
    typer.Option('--trip-days', min=1, max=60, help='왕복 여행 일수. 가는 날과 오는 날을 모두 센다 (2박 3일 = 3). 주지 않으면 편도'),
]
OriginArgument = Annotated[str | None, typer.Argument(help='출발 IATA 공항·도시 코드 또는 이름 (예: ICN, SEL, 인천)')]
DestinationArgument = Annotated[str | None, typer.Argument(help='도착 IATA 공항·도시 코드 또는 이름 (예: NRT, TYO, 도쿄)')]
DepartOption = Annotated[str | None, typer.Option('--depart', help='가는 날 YYYY-MM-DD')]
ReturnOption = Annotated[str | None, typer.Option('--return', help='오는 날 YYYY-MM-DD. 주면 왕복')]
LegOption = Annotated[
    list[str] | None,
    typer.Option('--leg', help='다구간 구간 출발-도착-YYYY-MM-DD. 구간마다 반복 (예: --leg ICN-NRT-2026-11-01 --leg KIX-ICN-2026-11-05)'),
]
DepartTimeOption = Annotated[
    str | None,
    typer.Option('--depart-time', help='가는 편(다구간은 첫 구간) 출발 시각대 시작시-끝시. 경계는 0·6·9·12·15·18·21·24 (예: 06-12, 18-24)'),
]
ReturnTimeOption = Annotated[str | None, typer.Option('--return-time', help='오는 편 출발 시각대 시작시-끝시 (왕복만, 경계는 --depart-time 과 같다)')]
AirlineOption = Annotated[list[str] | None, typer.Option('--airline', help='항공사 IATA 코드만 (예: KE,OZ). 반복하거나 쉼표로 구분')]
AirportQueryArgument = Annotated[str, typer.Argument(help='공항·도시 이름 또는 코드 (예: 도쿄, 나리타, OSA)')]
AirportLimitOption = Annotated[int, typer.Option('--limit', min=1, max=AIRPORT_MAX_LIMIT, help='후보 수')]
FlightIdArgument = Annotated[str, typer.Argument(metavar='ID', help='search flights 결과의 id')]
BriefOption = Annotated[
    bool,
    typer.Option(
        '--brief/--full',
        help='기본은 요약: 항공권마다 고르는 데 필요한 값만 낸다. --full 이면 구간별 공항·시각·기종, 항공권 url 까지 (결과 모양은 같다)',
    ),
]
OfferUrlsOption = Annotated[
    int,
    typer.Option(
        '--offer-urls',
        min=0,
        help='예약 링크를 붙일 판매처 운임 수. 네이버는 가장 싼 운임부터, 스카이스캐너는 앞 운임부터 세고 나머지 운임은 url 키가 없다 (기본 1, 0 이면 링크 없이)',
    ),
]


ChoiceT = TypeVar('ChoiceT', bound=str)
DATE_INPUT_PATTERN: re.Pattern[str] = re.compile(r'^\d{4}-\d{2}-\d{2}$')
MONTH_INPUT_PATTERN: re.Pattern[str] = re.compile(r'^\d{4}-\d{2}$')
LEG_INPUT_PATTERN: re.Pattern[str] = re.compile(r'^(?P<origin>[^-\s]+)-(?P<destination>[^-\s]+)-(?P<date>\d{4}-\d{2}-\d{2})$')
AIRLINE_CODE_PATTERN: re.Pattern[str] = re.compile(r'^[A-Z0-9]{2}$')
COUNTRY_CODE_PATTERN: re.Pattern[str] = re.compile(r'^[A-Z]{2}$')
HOURS_INPUT_PATTERN: re.Pattern[str] = re.compile(r'^(?P<start>\d{1,2})-(?P<end>\d{1,2})$')
# CLI 가 받는 승객 합계 상한 (validate_passengers). 소스 요청 모델의 유형별 상한(api/models/request/common.py)과는 따로 둔다
MAX_PASSENGERS: int = 9
# `--max-duration` 범위 (시간, 두 소스 공통). 큰 유한수(1e308)는 분으로 바꿀 때 inf 로 넘쳐 round 가 터진다 (2026-12-11 리뷰).
# 100시간이면 경유 대기를 넣어도 넉넉하다
MAX_DURATION_MIN_HOURS: float = 0.5
MAX_DURATION_MAX_HOURS: float = 100
# `--stops` 값: 0 직항, 1 1회, 2 2회 이상 (두 소스 공통)
STOP_COUNT_CHOICES: tuple[str, ...] = ('0', '1', '2')


def _alias_key(value: str) -> str:
    """값·별칭 비교 키. 대소문자, 띄어쓰기·`-`·`_`, 끝의 `class`·`클래스` 를 가리지 않는다.

    (`Premium Economy` → `premiumeconomy`, `business class` → `business`, `프리미엄 일반석` → `프리미엄일반석`)
    """
    key = re.sub(r'[\s_-]+', '', value.strip().lower())
    return re.sub(r'(class|클래스)$', '', key) or key


def _choice_table(allowed: tuple[ChoiceT, ...], aliases: Mapping[str, str]) -> dict[str, ChoiceT]:
    """비교 키(`_alias_key`) → 허용값. 허용값에 없는 값을 가리키는 별칭은 뺀다.

    별칭은 두 소스가 함께 쓰는 표라, 한 소스의 허용값에서 빠진 값으로 바꿔 주면 검증을 건너뛴 값이 서비스까지 간다.
    """
    table = {_alias_key(value): value for value in allowed}
    for alias, target in aliases.items():
        if target in allowed:
            table.setdefault(_alias_key(alias), target)
    return table


def _choice_labels(allowed: tuple[str, ...], aliases: Mapping[str, str]) -> str:
    """에러에 쓰는 허용값 목록. 영어 별칭이 있으면 첫 별칭을 괄호로 붙인다 (`일반석(economy), 비즈니스석(business)`)."""
    labels = []
    for value in allowed:
        english = next((alias for alias, target in aliases.items() if target == value and alias.isascii()), None)
        labels.append(f'{value}({english})' if english else value)
    return ', '.join(labels)


def split_csv(
    values: list[str] | None,
    allowed: tuple[ChoiceT, ...],
    option: str,
    aliases: Mapping[str, str] | None = None,
) -> list[ChoiceT]:
    """`--cabin 일반석 --cabin 비즈니스석` 과 `--cabin 일반석,비즈니스석` 을 모두 받아 검증된 목록으로 만든다.

    값의 타입은 `allowed` 를 따른다. `aliases`(다른 이름 → 허용값)를 주면 영어 등 다른 이름도 받아 허용값으로 바꾼다.
    에이전트는 영어로 옵션 값을 넣기 쉬워(`--cabin economy`) 한국어 값만 받으면 한 번씩 헛걸음한다.
    값과 별칭은 `_alias_key` 로 견주어 대소문자·띄어쓰기가 달라도 받는다 (`프리미엄 일반석`, `Business Class`).
    """
    aliases = aliases or {}
    table = _choice_table(allowed, aliases)
    result: list[ChoiceT] = []
    for value in values or []:
        for part in value.split(','):
            part = part.strip()
            if not part:
                continue
            choice = table.get(_alias_key(part))
            if choice is None:
                raise typer.BadParameter(
                    f"허용되지 않는 값입니다: '{part}'. 가능한 값: {_choice_labels(allowed, aliases)}",
                    param_hint=option,
                )
            if choice not in result:
                result.append(choice)
    return result


def one_of(value: str, allowed: tuple[ChoiceT, ...], option: str, aliases: Mapping[str, str] | None = None) -> ChoiceT:
    """값 하나를 허용값으로 검증한다 (`aliases` 는 `split_csv`). 쉼표로 여러 개를 주면 사용법 오류다."""
    values = split_csv([value], allowed, option, aliases)
    if len(values) != 1:
        raise typer.BadParameter(f'값 하나만 주세요. 가능한 값: {_choice_labels(allowed, aliases or {})}', param_hint=option)
    return values[0]


def today_kst() -> date:
    return datetime.now(KST).date()


def parse_date(value: str, option: str) -> str:
    """`YYYY-MM-DD` 를 검증한다. 없는 날짜와 오늘(한국 날짜)보다 이른 날짜는 사용법 오류다."""
    value = value.strip()
    if DATE_INPUT_PATTERN.fullmatch(value) is None:
        raise typer.BadParameter(f'날짜는 YYYY-MM-DD 로 주세요: {value}', param_hint=option)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise typer.BadParameter(f'없는 날짜입니다: {value}', param_hint=option) from None
    if parsed < today_kst():
        raise typer.BadParameter(f'지난 날짜입니다: {value} (오늘 {today_kst().isoformat()})', param_hint=option)
    return value


def parse_month(value: str | None, option: str) -> str:
    """`YYYY-MM` 을 검증한다. 주지 않으면 이번 달(한국 날짜), 지난 달은 사용법 오류다."""
    this_month = today_kst().isoformat()[:7]
    if value is None:
        return this_month
    value = value.strip()
    if MONTH_INPUT_PATTERN.fullmatch(value) is None or not 1 <= int(value[5:]) <= 12:
        raise typer.BadParameter(f'달은 YYYY-MM 으로 주세요: {value}', param_hint=option)
    if value < this_month:
        raise typer.BadParameter(f'지난 달입니다: {value} (이번 달 {this_month})', param_hint=option)
    return value


def parse_legs(
    origin: str | None,
    destination: str | None,
    depart: str | None,
    return_: str | None,
    leg: list[str] | None,
) -> list[tuple[str, str, str]]:
    """노선 입력(출발·도착 인자 + --depart/--return, 또는 --leg 반복)을 (출발, 도착, YYYY-MM-DD) 구간들로 바꾸고 검사한다."""
    if leg:
        if origin or destination or depart or return_:
            raise typer.BadParameter('--leg 는 출발·도착 인자, --depart, --return 과 함께 쓰지 않습니다', param_hint='--leg')
        legs = []
        for value in leg:
            match = LEG_INPUT_PATTERN.fullmatch(value.strip())
            if match is None:
                raise typer.BadParameter(f'구간은 출발-도착-YYYY-MM-DD 로 주세요: {value}', param_hint='--leg')
            legs.append((match['origin'], match['destination'], parse_date(match['date'], '--leg')))
    else:
        if not (origin and destination and depart):
            raise typer.BadParameter('출발·도착과 --depart 를 주세요 (다구간은 --leg)', param_hint='ORIGIN DESTINATION --depart')
        legs = [(origin, destination, parse_date(depart, '--depart'))]
        if return_:
            legs.append((destination, origin, parse_date(return_, '--return')))
    dates = [date for _, _, date in legs]
    if dates != sorted(dates):
        raise typer.BadParameter('구간 날짜가 앞 구간보다 이릅니다', param_hint='--return / --leg')
    return legs


def parse_hours(value: str | None, option: str) -> tuple[int, int] | None:
    """출발 시각대 `시작시-끝시` (`06-12`) 를 검증한다. 경계는 `DEPART_HOUR_BOUNDARIES` 만, 자정을 넘는 시각대는 받지 않는다."""
    if value is None:
        return None
    boundaries = '·'.join(str(hour) for hour in DEPART_HOUR_BOUNDARIES)
    match = HOURS_INPUT_PATTERN.fullmatch(value.strip())
    if match is None:
        raise typer.BadParameter(f'출발 시각대는 시작시-끝시 로 주세요 (예: 06-12, 경계 {boundaries}시): {value}', param_hint=option)
    start, end = int(match['start']), int(match['end'])
    if start not in DEPART_HOUR_BOUNDARIES or end not in DEPART_HOUR_BOUNDARIES:
        raise typer.BadParameter(f'시각대 경계는 {boundaries}시만 받습니다 (네이버 출발 시각 칸): {value}', param_hint=option)
    if start >= end:
        raise typer.BadParameter(f'시작 시가 끝 시보다 앞서야 합니다 (자정을 넘는 시각대는 둘로 나눠 찾으세요): {value}', param_hint=option)
    return start, end


def parse_leg_hours(
    legs: list[tuple[str, str, str]],
    depart_time: str | None,
    return_time: str | None,
) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    """`--depart-time`(첫 구간)·`--return-time`(둘째 구간) 을 검증한다. 오는 편 시각대는 구간이 둘인 검색(왕복)에서만 받는다."""
    return_hours = parse_hours(return_time, '--return-time')
    if return_hours is not None and len(legs) != 2:
        raise typer.BadParameter('오는 편 시각대는 왕복(구간이 둘인 검색)에서만 씁니다', param_hint='--return-time')
    return parse_hours(depart_time, '--depart-time'), return_hours


def validate_passengers(adults: int, children: int, infants: int) -> None:
    """승객 수 조합을 검사한다 (모두 9명까지, 유아는 성인 수 이하)."""
    if adults + children + infants > MAX_PASSENGERS:
        raise typer.BadParameter(f'승객은 모두 {MAX_PASSENGERS}명까지입니다', param_hint='--adults/--children/--infants')
    if infants > adults:
        raise typer.BadParameter('유아는 성인 수보다 많을 수 없습니다', param_hint='--infants')


def parse_stop_counts(values: list[str] | None, *, direct: bool) -> list[int]:
    """`--stops 0,1` / `--stops 0 --stops 1` 을 경유 횟수 목록(오름차순)으로. 0 직항·1 1회·2 2회 이상이다.

    두 소스의 `search flights` 가 함께 쓴다. `--direct` 와 1·2 는 서로 어긋나는 조건이라 함께 받지 않는다.
    """
    stop_counts = sorted({int(value) for value in split_csv(values, STOP_COUNT_CHOICES, '--stops')})
    if direct and any(count >= 1 for count in stop_counts):
        raise typer.BadParameter('--direct 와 --stops 1·2 는 함께 쓸 수 없습니다', param_hint='--stops')
    return stop_counts


def parse_max_duration_minutes(hours: float | None) -> int | None:
    """`--max-duration 10.5`(시간)를 분으로. 주지 않았으면 None. 두 소스의 `search flights` 가 함께 쓴다.

    click 의 float 는 nan 도 받고 min·max 검사도 지나가 시간을 분으로 바꿀 때 터진다. 범위는 두 소스의 옵션 정의가 `MAX_DURATION_MIN_HOURS`·`MAX_DURATION_MAX_HOURS` 로 막는다.
    """
    if hours is None:
        return None
    if not math.isfinite(hours):
        raise typer.BadParameter('시간을 숫자로 주세요 (예: 10, 10.5)', param_hint='--max-duration')
    return round(hours * 60)


def parse_airlines(values: list[str] | None) -> list[str]:
    """`--airline KE,OZ` / `--airline KE --airline OZ` 를 IATA 2자리 코드 목록으로."""
    airlines = [code.strip().upper() for value in values or [] for code in value.split(',') if code.strip()]
    for code in airlines:
        if AIRLINE_CODE_PATTERN.fullmatch(code) is None:
            raise typer.BadParameter(f'항공사는 IATA 2자리 코드로 주세요: {code}', param_hint='--airline')
    return list(dict.fromkeys(airlines))


def parse_countries(values: list[str] | None) -> list[str]:
    """`--country JP,VN` / `--country JP --country VN` 을 나라 ISO 2자리 코드 목록으로."""
    countries = [code.strip().upper() for value in values or [] for code in value.split(',') if code.strip()]
    for code in countries:
        if COUNTRY_CODE_PATTERN.fullmatch(code) is None:
            raise typer.BadParameter(f'나라는 ISO 2자리 코드로 주세요 (일본 JP, 베트남 VN): {code}', param_hint='--country')
    return list(dict.fromkeys(countries))
