"""가격 변동 그래프: 같은 일정의 지난 60일 날짜별 최저가 (`price-history`)."""

import math

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import (
    CabinClass,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.request.price_graph import (
    NaverPriceGraphRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.response.price_graph import (
    NaverPriceGraphModel,
)
from baenggipyo.providers.naver.service.common.constants import SEAT_CLASS_BY_CABIN
from baenggipyo.providers.naver.service.common.models import (
    NaverLeg,
)
from baenggipyo.providers.naver.service.common.response import unwrap_graphql
from baenggipyo.providers.naver.service.common.search import (
    trip_type_of,
)
from baenggipyo.providers.naver.service.price_graph.constants import (
    NO_DIRECT_HISTORY_NOTE,
    NO_HISTORY_NOTE,
    PRICE_HISTORY_NOTE,
)
from baenggipyo.providers.naver.service.price_graph.models import (
    NaverPriceHistoryDay,
    NaverPriceHistoryResult,
)


def _won(amount: int | float) -> int:
    """원 단위로 반올림한다 (.5 는 올림). 내장 `round` 는 .5 를 짝수 쪽으로 보내 웹의 `Math.round` 와 1원 어긋날 수 있다 (서버 평균 607339.5 실측, 2026-12-05)."""
    return math.floor(amount + 0.5)


def _history_from(
    graph: NaverPriceGraphModel | None,
    legs: list[NaverLeg],
    *,
    cabin: CabinClass,
    direct: bool,
    period: int,
) -> NaverPriceHistoryResult:
    """응답을 출력 모델로 바꾼다 (서버를 부르지 않는다)."""
    # 서버는 기간의 모든 날을 주고 그날 기록이 없으면 lowestFare 가 null 이다 (2026-12-05 비즈니스석 인천↔나리타 60일 중 49일).
    # 달력처럼 가격이 있는 날만 낸다 (사용자 결정 2026-12-05). 날짜를 못 읽는 행도 쓸 수 없어 뺀다
    # 리뷰 오탐 (2026-12-11): 날짜 없는 행을 notes 없이 빼도 평균과 새로 어긋나지 않는다. 평균은 서버 값이라 원래 items 의 평균이 아니다
    # (인천→리스본 편도 평균 718,350원, items 30일 평균 748,943원). 날짜를 모르는 행은 낼 자리도 없다. 달력 달 모드도 같다
    days = [
        NaverPriceHistoryDay(date=fare.search_date, lowest_price_per_adult_krw=_won(fare.lowest_fare))
        for fare in (graph.fares if graph is not None and graph.fares else [])
        if fare.search_date and fare.lowest_fare is not None
    ]
    days.sort(key=lambda day: day.date)
    # 가격이 있는 날이 없으면 평균도 모른다 (서버가 빈 기간의 평균을 0 으로 줘도 내지 않는다. 그런 응답은 실측에 없었다)
    average = graph.average_lowest_fare if graph is not None and days else None
    notes = [PRICE_HISTORY_NOTE]
    if not days:
        notes.append(NO_HISTORY_NOTE)
        if direct:
            notes.append(NO_DIRECT_HISTORY_NOTE)
    round_trip = len(legs) == 2
    return NaverPriceHistoryResult(
        origin=legs[0].origin.code,
        destination=legs[0].destination.code,
        trip_type='왕복' if round_trip else '편도',
        depart_date=legs[0].date,
        return_date=legs[1].date if round_trip else None,
        cabin=cabin,
        direct=direct,
        period_days=period,
        average_price_per_adult_krw=None if average is None else _won(average),
        total=len(days),
        limit=None,
        has_more=False,
        items=days,
        notes=notes,
    )


def get_price_history(
    client: NaverClient,
    legs: list[NaverLeg],
    *,
    cabin: CabinClass = '일반석',
    direct: bool = False,
) -> NaverPriceHistoryResult:
    """같은 일정의 지난 60일 날짜별 최저가 (요청 1회).

    지금 살 수 있는 가격이 아니라 날짜마다 그날 네이버에서 이 일정을 검색했을 때의 최저가다.
    첫 구간의 출발지·도착지 종류(공항·도시)를 함께 보낸다 (웹과 같다).

    Args:
        legs: 편도 구간 하나 또는 왕복 구간 둘.
        cabin: 좌석 등급.
        direct: 직항만.

    Raises:
        BaenggipyoError: 다구간일 때 (`INVALID_ARGUMENT`), GraphQL 에러일 때 (`UPSTREAM_ERROR`).
    """
    if trip_type_of(legs) == '다구간':
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message='가격 변동은 편도·왕복만 봅니다',
            hint='구간 하나(편도)나 가는 날·오는 날(왕복)로 다시 부르세요',
        )
    # 코드는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다
    with built_from_response('네이버 가격 변동'):
        payload = NaverPriceGraphRequestPayloadModel(
            search_key=SEAT_CLASS_BY_CABIN[cabin] + ''.join(
                f'{leg.compact_date}{leg.origin.code}{leg.destination.code}' for leg in legs
            ),
            nonstop=direct,
            departure_location_type=legs[0].origin.type,
            arrival_location_type=legs[0].destination.type,
        )
    response = client.run_request_price_graph(payload)
    data = unwrap_graphql(response, response.data, '가격 변동')
    return _history_from(data.price_graph, legs, cabin=cabin, direct=direct, period=payload.period)
