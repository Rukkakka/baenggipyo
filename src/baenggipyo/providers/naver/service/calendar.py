"""날짜별 최저가 (`calendar`)."""

from pydantic import Field

from baenggipyo.core.dates import (
    compact_date,
)
from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import (
    CalendarDay,
    CheapestDays,
    FlightModel,
    TripType,
    cheapest_days,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.request.calendar import (
    NaverMinPricesByDateRequestPayloadModel,
)
from baenggipyo.providers.naver.service.common import (
    ESTIMATE_NOTE,
    NaverLocation,
    unwrap_graphql_list,
)

from typing import Annotated


# 전체 기간 모드(--anytime)에서 싼 순으로 내는 날 수
CALENDAR_ANYTIME_DEFAULT_LIMIT: int = 20
CALENDAR_ANYTIME_MAX_LIMIT: int = 100
# 날짜별 최저가에 덧붙여 받는 칸. 이 칸에서만 GraphQL 에러가 나면 그 값을 null 로 두고 날짜별 최저가는 낸다 (`unwrap_graphql_list`)
CALENDAR_OPTIONAL_FIELDS: frozenset[str] = frozenset({'airlineCodes', 'stops'})


class NaverCalendarResult(FlightModel):
    """`calendar` 결과. 세 모드가 있다: 달 조회(기본), 가는 날을 정한 조회(`--depart`), 전체 기간 조회(`--anytime`).

    해당 없는 키를 뺀다: 편도에는 `trip_days`, 가는 날을 정한 조회에는 `month`, 그 밖의 조회에는 `depart_date`.
    """

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    destination: Annotated[
        str,
        Field(description='도착 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도 또는 왕복')
    ]
    trip_days: Annotated[
        int | None,
        Field(description='왕복 여행 일수 (가는 날·오는 날 포함). 여행 일수를 정한 왕복일 때만 키가 있다')
    ] = None
    month: Annotated[
        str | None,
        Field(description='조회한 달 (YYYY-MM). 전체 기간(--anytime)이면 null, 가는 날을 정한 조회(--depart)면 키가 없다')
    ] = None
    depart_date: Annotated[
        str | None,
        Field(description='가는 날 (YYYY-MM-DD). 가는 날을 정한 조회(--depart)일 때만 키가 있다')
    ] = None
    direct: Annotated[
        bool,
        Field(description='직항만 찾았는지 (--direct). 날마다의 경유 횟수는 days[].stops')
    ]
    returned: Annotated[
        int,
        Field(description='값이 있는 날 수')
    ]
    cheapest_days: CheapestDays
    days: Annotated[
        list[CalendarDay],
        Field(description='날짜별 최저가 (값이 있는 날만). 달 조회는 날짜 순, 가는 날을 정한 조회는 오는 날 순, 전체 기간은 싼 순')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    def not_applicable_fields(self) -> frozenset[str]:
        omitted: set[str] = set()
        if self.trip_days is None:
            omitted.add('trip_days')
        if self.depart_date is None:
            omitted.add('depart_date')
        else:
            omitted.add('month')
        return frozenset(omitted)


def get_calendar(
    client: NaverClient,
    origin: NaverLocation,
    destination: NaverLocation,
    *,
    month: str | None = None,
    trip_days: int | None = None,
    direct: bool = False,
    depart_date: str | None = None,
    anytime: bool = False,
    limit: int = CALENDAR_ANYTIME_DEFAULT_LIMIT,
) -> NaverCalendarResult:
    """날짜별 최저가 (요청 1회). 모드는 셋이다: `depart_date` 가 있으면 가는 날, 아니면 `anytime` 이면 전체 기간, 아니면 달.

    - 달: 편도는 약 1년치를 받아 그 달만 남긴다. `trip_days` 를 주면 왕복이고, 출발일마다 그 일수의 왕복 최저가를 받는다
      (`groupByDepartureDate`, 2026-10-11 실측: tripDays [4, 4] → 10/12~10/15).
    - 가는 날: 왕복으로 `departureDate` 를 주고 `groupByDepartureDate` 와 `tripDays` 는 보내지 않는다. 그날 출발의 오는 날별 행이
      오는 날 순으로 온다 (2026-12-05 인천→나리타 17행, 김포→제주 15행, 국내선도 된다). 웹 달력에서 가는 날을 고른 뒤 보이는 값이다.
    - 전체 기간: 달 모드와 같은 요청이고 받은 약 1년치(2026-12-05 인천→나리타 왕복 4일 309행, 편도 195행)를 달로 거르지 않고 싼 순으로 앞 `limit` 개를 낸다.
      웹 날짜 선택 창 "추천일정" 이 보내는 변수로 부른 결과와 날짜·오는 날·가격이 같았다.

    날마다 최저가 항공편의 항공사 코드·경유 횟수가 붙는다 (2026-12-05 실측).

    Args:
        month: `YYYY-MM`. 달 모드에서만 쓴다.
        trip_days: 왕복 여행 일수 (가는 날과 오는 날 포함, 2박 3일 = 3). None 이면 편도. 가는 날 모드에서는 쓰지 않는다.
        direct: 직항만.
        depart_date: 가는 날 `YYYY-MM-DD`. 주면 가는 날 모드.
        anytime: True 면 전체 기간 모드.
        limit: 전체 기간 모드에서 낼 날 수.
    """
    depart_mode = depart_date is not None
    if not depart_mode and not anytime and month is None:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='달(--month)이 없습니다',
            hint='--month YYYY-MM 을 주거나 --depart·--anytime 을 쓰세요',
        )
    round_trip = depart_mode or trip_days is not None
    # 가는 날 모드는 여행 일수 없이 그날 출발의 오는 날별 행을 받는다
    day_count = None if depart_mode else trip_days
    # 출발·도착 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (달·일수·날짜는 CLI 가 검사했다)
    with built_from_response('네이버 날짜별 최저가'):
        payload = NaverMinPricesByDateRequestPayloadModel(
            departure_location_code=origin.code,
            departure_location_type=origin.type,
            arrival_location_code=destination.code,
            arrival_location_type=destination.type,
            trip_type='RT' if round_trip else 'OW',
            departure_date=depart_date.replace('-', '') if depart_date is not None else None,
            group_by_departure_date=round_trip and not depart_mode,
            is_nonstop=True if direct else None,
            trip_days=[day_count, day_count] if day_count is not None else None,
        )
    response = client.run_request_min_prices_by_date(payload)
    found = unwrap_graphql_list(
        response,
        response.data,
        lambda data: data.min_prices_by_date,
        '날짜별 최저가',
        CALENDAR_OPTIONAL_FIELDS,
    )
    days = []
    # 서버가 준 가장 늦은 날 (달 모드). 그 뒤 달은 검색한 사람이 적어서가 아니라 범위 밖이라 빈다
    last_date: str | None = None
    # 가는 날 모드에서 오는 날이나 가격을 몰라 뺀 행 수
    skipped = 0
    for row in found or []:
        date = compact_date(row.departure_date)
        if date is None:
            continue
        if last_date is None or date > last_date:
            last_date = date
        return_date = compact_date(row.return_date)
        if depart_mode:
            # 받은 행은 모두 준 날 출발이다 (2026-12-05 실측). 다른 날 행은 묻지 않은 날이라 뺀다
            if date != depart_date:
                continue
            # 오는 날이나 가격을 모르는 행은 쓸 수 없어 빼고 notes 로 알린다 (실측에는 없었다)
            if return_date is None or row.min_price is None:
                skipped += 1
                continue
        elif anytime:
            if row.min_price is None:
                continue
        elif month is None or not date.startswith(month):
            continue
        # 달 모드에서 값이 null 인 날은 실측에 없었다 (2026-11-01 ICN→NRT 2026-12 편도 31일 모두 값). 그래서 거르지 않는다
        days.append(CalendarDay(
            date=date,
            return_date=return_date,
            min_price_per_adult_krw=row.min_price,
            airline_codes=row.airline_codes,
            stops=row.stops,
            round_trip=round_trip,
        ))
    found_count = len(days)
    if depart_mode:
        days.sort(key=lambda day: day.return_date or '')
    elif anytime:
        days.sort(key=lambda day: (day.min_price_per_adult_krw or 0, day.date, day.return_date or ''))
        days = days[:limit]
    else:
        days.sort(key=lambda day: day.date)
    notes = [ESTIMATE_NOTE]
    if depart_mode and skipped:
        notes.append(
            f'{depart_date} 출발 행 {skipped}개는 오는 날이나 가격을 받지 못해 뺐습니다'
            + ('. search flights 로 찾으세요' if not days else '')
        )
    elif depart_mode and not days:
        # 빈 응답만으로는 범위 밖의 날인지 검색이 드문 노선인지 가릴 수 없다 (달 모드처럼 서버가 준 마지막 날을 볼 행이 없다).
        # 2026-12-05 인천→나리타 --depart 2028-01-09(약 13개월 뒤)는 0일이었다
        notes.append(
            f'{depart_date} 출발의 오는 날별 최저가가 없습니다. 네이버가 날짜별 최저가를 주는 범위(지금부터 약 1년) 밖의 날이거나 '
            '최근에 이 노선을 검색한 사람이 적은 날입니다. search flights 로 찾으세요'
        )
    elif anytime and not days:
        notes.append('값이 있는 날이 없습니다. 최근에 이 노선을 검색한 사람이 적으면 비어 있을 수 있으니 search flights 로 찾으세요')
    elif anytime and found_count > limit:
        notes.append(f'값이 있는 {found_count}일 중 싼 순 {limit}일만 보여 줍니다 (--limit 최대 {CALENDAR_ANYTIME_MAX_LIMIT})')
    elif month is not None and not depart_mode and not anytime and not days and last_date is not None and month > last_date[:7]:
        # 인기 노선도 약 1년 뒤까지만 온다 (2026-11-01 ICN→NRT: 편도 2027-10-30·왕복 2027-10-27 까지, 2027-12 는 0일. 같은 달 search flights 도 0건)
        notes.append(
            f'네이버가 날짜별 최저가를 주는 범위(지금부터 약 1년, {last_date} 까지) 밖의 달이라 비었습니다. '
            '아직 판매하지 않는 달일 수 있어 search flights 도 비어 올 수 있습니다'
        )
    elif month is not None and not depart_mode and not anytime and not days:
        notes.append(f'{month} 에 값이 있는 날이 없습니다. 최근에 이 노선을 검색한 사람이 적으면 비어 있을 수 있으니 search flights 로 찾으세요')
    return NaverCalendarResult(
        origin=origin.code,
        destination=destination.code,
        trip_type='왕복' if round_trip else '편도',
        trip_days=day_count,
        month=None if depart_mode else month,
        depart_date=depart_date,
        direct=direct,
        returned=len(days),
        cheapest_days=cheapest_days(days),
        days=days,
        notes=notes,
    )
