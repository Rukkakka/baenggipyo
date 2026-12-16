"""어디든지: 출발지만 정하고 목적지별 최저가를 찾는다 (`explore`)."""

from pydantic import Field

from baenggipyo.core.dates import (
    compact_date,
    seconds_to_minutes,
)
from baenggipyo.core.flight import (
    Destination,
    FlightModel,
    TripType,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.request.explore import (
    NaverMinPricesByDestinationRequestPayloadModel,
)
from baenggipyo.providers.naver.service.common import (
    ESTIMATE_NOTE,
    unwrap_graphql_list,
)

from typing import Annotated


# 서버는 조건에 맞는 목적지를 모두 인기순으로 준다 (웹과 같이 size 없이 묻는다, 2026-11-27 웹 대조).
# 받은 순서를 지키며 가격순으로 세워 웹 가격순(가격, 인기)과 같다
EXPLORE_DEFAULT_LIMIT: int = 20
EXPLORE_MAX_LIMIT: int = 100
# 웹 어디든지가 늘 보내는 필터 기본값 (소요시간 칸·가격 칸의 전체 범위, 2026-11-28 실측). 빼면 웹에 없는 목적지가 섞인다:
# 서울 12월 4일 왕복은 505곳(24시간 넘는 란저우·시닝, 지도에 없는 베이징 다싱 포함), 넣으면 웹과 같은 379곳
WEB_DURATION_HOURS: list[int] = [1, 24]
WEB_PRICE_RANGE_KRW: list[int] = [10000, 3000000]
# 목적지별 최저가에 덧붙여 받는 칸 (출발 공항·항공사 코드·소요시간). 이 칸에서만 GraphQL 에러가 나면 그 값을 null 로 두고 목적지는 낸다
# (`unwrap_graphql_list`). `stops` 는 `direct` 를 정하는 칸이라 넣지 않는다
EXPLORE_OPTIONAL_FIELDS: frozenset[str] = frozenset({'origin', 'airlineCodes', 'duration'})


def _man_won(amount_krw: int) -> str:
    """원 금액을 만 원 단위 글자로 (10000 → '1만', 3000000 → '300만')."""
    return f'{amount_krw // 10000}만' if amount_krw % 10000 == 0 else f'{amount_krw:,}'


EXPLORE_MONTH_DATE_NOTE: str = (
    '날짜는 목적지마다 그 달에서 가장 싼 하루입니다. 원하는 기간이 그 달 일부라면 날짜가 기간 밖인 목적지도 빼지 말고 '
    'calendar 로 그 기간 가격을 확인하세요'
)
EXPLORE_RANGE_DATE_NOTE: str = (
    '날짜는 목적지마다 네이버 기본 범위(여러 달)에서 가장 싼 하루입니다. 원하는 기간이 있으면 --month 로 그 달을 정해 찾으세요'
)


class NaverExploreResult(FlightModel):
    """`explore` 결과. 편도에는 여행 일수가 없어 `trip_days` 키를 뺀다 (해당 없음)."""

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도 또는 왕복')
    ]
    month: Annotated[
        str | None,
        Field(description='출발 달 (YYYY-MM). 주지 않았으면 null')
    ] = None
    trip_days: Annotated[
        int | None,
        Field(description='왕복 여행 일수. 왕복일 때만 키가 있다')
    ] = None
    returned: Annotated[
        int,
        Field(description='돌려준 목적지 수')
    ]
    destinations: Annotated[
        list[Destination],
        Field(description='목적지 (싼 순)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    def not_applicable_fields(self) -> frozenset[str]:
        return frozenset({'trip_days'}) if self.trip_type == '편도' else frozenset()


def explore(
    client: NaverClient,
    origin_code: str,
    *,
    month: str | None = None,
    trip_days: int | None = None,
    direct: bool = False,
    countries: list[str] | None = None,
    limit: int = EXPLORE_DEFAULT_LIMIT,
) -> NaverExploreResult:
    """국제선 목적지별 최저가를 싼 순으로 (요청 1회).

    국내선 목적지는 1차 범위 밖이라 `isDomestic: false` 로 묻는다. 서버는 조건에 맞는 목적지를 모두 인기순으로 주므로(`size` 를 보내지 않는다)
    받은 순서를 지키며 가격순으로 세운 뒤 자른다. 나라 조건은 서버가 건다 (`countryCodes`).
    웹이 늘 붙이는 소요시간·가격 범위와 지도에 놓을 수 있는 목적지만이라는 조건도 웹 기본값 그대로 보낸다.

    Args:
        origin_code: 출발 IATA 공항·도시 코드.
        month: `YYYY-MM`. None 이면 서버 기본 범위.
        trip_days: 왕복 여행 일수 (가는 날·오는 날 포함). None 이면 편도.
        countries: 목적지 나라 ISO 2자리 코드. None 이나 빈 목록이면 모든 나라.
    """
    round_trip = trip_days is not None
    # 출발·도착 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (달·일수는 CLI 가 검사했다)
    with built_from_response('네이버 어디든지'):
        payload = NaverMinPricesByDestinationRequestPayloadModel(
            departure_location_code=origin_code,
            trip_type='RT' if round_trip else 'OW',
            departure_months=[month.replace('-', '')] if month else None,
            trip_days=[trip_days, trip_days] if trip_days is not None else None,
            is_nonstop=True if direct else None,
            is_domestic=False,
            country_codes=countries or None,
            duration=WEB_DURATION_HOURS,
            price=WEB_PRICE_RANGE_KRW,
            is_mappable=True,
        )
    response = client.run_request_min_prices_by_destination(payload)
    listed = unwrap_graphql_list(
        response,
        response.data,
        lambda data: data.min_prices_by_destination,
        '어디든지',
        EXPLORE_OPTIONAL_FIELDS,
    )
    found = listed or []
    rows = sorted((row for row in found if row.min_price is not None), key=lambda row: row.min_price or 0)
    destinations = [
        Destination(
            code=row.destination.airport_code,
            city=row.destination.city_name,
            country_code=row.country_code,
            min_price_per_adult_krw=row.min_price,
            direct=row.stops == 0 if row.stops is not None else None,
            stops=row.stops,
            origin_airport=row.origin.airport_code if row.origin else None,
            airline_codes=row.airline_codes,
            duration_minutes=seconds_to_minutes(row.duration),
            departure_date=compact_date(row.departure_date),
            return_date=compact_date(row.return_date),
            round_trip=round_trip,
        )
        for row in rows[:limit]
    ]
    # 결과마다 붙는 안내는 가격의 뜻(추정가)과 날짜의 뜻(그 달 최저가 하루) 둘만 둔다. 나라 이름이 없는 것은 country: null 과 country_code
    # 로 보인다 (docs/naver.md). 날짜 안내가 없으면 기간이 그 달 일부인 부탁에서 날짜가 기간 밖인 목적지를 빼 버린다 (2026-11-05 서울 12월
    # 둘째 주 4일 직항: 연태는 12/6 이 최저가라 빠졌지만 달력으로 그 주 152,043~171,455원, 홍콩도 12/1 이 최저가였지만 그 주 247,300원).
    # 달을 주지 않으면 여러 달에서 고른다 (2026-11-08 인천 출발 일본·베트남 51곳: 날짜가 2026-11 ~ 2027-07)
    notes = [ESTIMATE_NOTE, EXPLORE_MONTH_DATE_NOTE if month else EXPLORE_RANGE_DATE_NOTE]
    if not found:
        # 빈 목록만 나가면 "갈 곳이 없다" 로 읽힌다. 나라 코드는 형식만 검사해 ISO 가 아닌 코드도 서버에 가고, 서버는 에러 없이 0곳을 준다
        # (2026-11-08 인천 출발 --country UK 0곳, GB 는 LHR·LGW·GLA). 웹 기본 필터 밖이라 0곳일 수도 있다
        # (2026-11-28 인천 출발 --country BR 0곳: BR 은 올바른 코드라 24시간 필터 안에 드는 목적지가 없을 수 있다)
        note = (
            '조건에 맞는 목적지가 없습니다. 네이버가 최근 검색에서 모은 가격이 없거나, 웹 어디든지처럼 '
            f'소요시간 {WEB_DURATION_HOURS[1]}시간 이하·가격 {_man_won(WEB_PRICE_RANGE_KRW[0])}~{_man_won(WEB_PRICE_RANGE_KRW[1])} 원·'
            '지도에 놓을 수 있는 목적지만 받아 그 밖입니다'
        )
        if countries:
            note += f'. 나라 코드는 ISO 2자리인지도 확인하세요 (영국 GB, 미국 US): {",".join(countries)}'
        notes.append(note)
    if len(rows) < len(found):
        # 가격순으로 세울 수 없어 뺀다. 알리지 않으면 인기 목적지가 말없이 빠진다
        notes.append(f'최저가를 주지 않은 목적지 {len(found) - len(rows)}곳은 뺐습니다')
    if len(rows) > limit:
        notes.append(f'목적지 {len(rows)}곳 중 싼 순 {limit}곳만 보여 줍니다 (--limit 최대 {EXPLORE_MAX_LIMIT})')
    return NaverExploreResult(
        origin=origin_code,
        trip_type='왕복' if round_trip else '편도',
        month=month,
        trip_days=trip_days,
        returned=len(destinations),
        destinations=destinations,
        notes=notes,
    )
