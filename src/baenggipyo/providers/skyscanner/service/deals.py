"""평소보다 싼 도시: 그 달의 지표 가격과 평소 가격 (`deals`)."""

import math
from decimal import (
    Decimal,
    InvalidOperation,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import (
    FlightModel,
    TripType,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.request.common import CURRENCY
from baenggipyo.providers.skyscanner.api.request.deals import (
    SkyscannerDealsEntityModel,
    SkyscannerDealsMonthModel,
    SkyscannerDealsOptionsModel,
    SkyscannerExplorePricingServiceSuggestedDestinationsV1alphaRequestPayloadModel,
)
from baenggipyo.providers.skyscanner.api.response.deals import (
    SkyscannerDealsPriceModel,
    SkyscannerExplorePricingServiceSuggestedDestinationsV1alphaResponseModel,
)
from baenggipyo.providers.skyscanner.service.common import (
    SkyscannerPlace,
    find_dates_phrase,
)

from typing import Annotated


DEALS_DEFAULT_LIMIT: int = 6
"""웹이 늘 보내는 값."""
DEALS_MAX_LIMIT: int = 50
"""2026-12-12 서울 2027-01 왕복에 50 을 보내 34곳을 받았다."""
DEALS_PRICE_UNIT: str = 'UNIT_WHOLE'
DEALS_TAG_PREFIX: str = 'tag_'

DEALS_PICKED_NOTE: str = '스카이스캐너가 고른 도시만 싼 순으로 세운 것이라 더 싼 도시가 빠져 있을 수 있습니다'
DEALS_EMPTY_NOTE: str = '스카이스캐너가 이 출발지·달의 도시를 주지 않았습니다'


def _explore_phrase(round_trip: bool, direct: bool, month: str) -> str:
    """같은 기준의 `explore` 를 가리키는 말.

    `deals` 는 기본이 왕복이고 `explore` 는 기본이 편도라 왕복이면 `--round-trip` 을, 직항만이면 `--direct` 를 함께 알린다. `deals` 는 늘 한 달을
    보고 `explore` 는 `--month` 를 주지 않으면 언제든(약 1년)이라 달도 함께 알린다. 조사를 고르지 않게 옵션은 "옵션으로" 앞에 둔다.
    """
    flags = ['--round-trip'] if round_trip else []
    if direct:
        flags.append('--direct')
    flags.append(f'--month {month}')
    return f'explore 를 {" ".join(flags)} 옵션으로 불러'


class SkyscannerDeal(FlightModel):
    """평소보다 싼 도시 하나."""

    code: Annotated[
        str | None,
        Field(description='목적지 IATA 도시·공항 코드 (TYO, FUK). search flights 의 도착지로 넣을 수 있다. 모르면 null')
    ]
    city: Annotated[
        str | None,
        Field(description='도시 이름')
    ]
    country: Annotated[
        str | None,
        Field(description='나라 이름')
    ]
    indicative_price_per_adult_krw: Annotated[
        int,
        Field(description='그 달의 지표 가격 (원, 추정가. 성인 1명 기준, 왕복이면 왕복 합계). 그 달 최저가가 아니다 (explore 의 최저가와 다를 수 있다)')
    ]
    usual_price_per_adult_krw: Annotated[
        int | None,
        Field(description='스카이스캐너가 주는 평소 가격 (원). 모르면 null')
    ]
    cheaper_than_usual_per_adult_krw: Annotated[
        int | None,
        Field(description='평소 가격보다 얼마 싼지 (원, 성인 1명 기준). 스카이스캐너 웹이 "평소보다 더 저렴"으로 보여 주는 차이. 평소보다 쌀 때만 키가 있다')
    ] = None
    vibes: Annotated[
        list[str] | None,
        Field(description='스카이스캐너가 붙인 여행 분위기 태그 (food, beach, nightlife 등). 태그가 없으면 [], 응답에 태그 칸이 없으면(모름) null')
    ]

    def not_applicable_fields(self) -> frozenset[str]:
        # 평소 가격보다 싸지 않으면(같거나 비싸거나 평소 가격을 모르면) 해당 없음이라 키를 뺀다
        if self.cheaper_than_usual_per_adult_krw is None:
            return super().not_applicable_fields() | {'cheaper_than_usual_per_adult_krw'}
        return super().not_applicable_fields()


class SkyscannerDealsResult(BaseModel):
    """`deals` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='왕복 또는 편도')
    ]
    month: Annotated[
        str,
        Field(description='출발 달 (YYYY-MM)')
    ]
    direct: Annotated[
        bool,
        Field(description='직항만으로 물었는지')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 도시 수')
    ]
    destinations: Annotated[
        list[SkyscannerDeal],
        Field(description='스카이스캐너가 고른 도시를 지표 가격이 싼 순으로 (가장 싼 도시들을 고른 것이 아니다)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []


def _read_price(price: SkyscannerDealsPriceModel | None) -> tuple[Decimal | None, bool]:
    """금액을 원 단위 그대로(올리지 않고) 읽는다 (환율을 추측하지 않는다).

    웹은 올리지 않은 금액으로 세우고 평소 가격과 견준다 (HomepageDealsRail 조각의 `K` 가 `up(금액, false)` 로 읽고, Bootstrap 조각의 `up` 은 둘째 인자가
    false 면 `Number(amount)` 를 그대로 돌려준다, 2026-12-12). 그래서 올림은 출력할 때만 한다 (`_deals_from`).

    Returns:
        tuple[금액 또는 None, 읽을 수 없음 여부]: `price`·`amount` 가 None·빈 글자이거나 0 이하면 (None, False) 다 (가격 없음).
            0 이하는 통화·단위를 보기 전에 가격 없음으로 본다. `service/flight.py` 의 `_read_sonar_price` 와 같은 순서다 (서버가 가격 없는 칸을 통화 없이 0 으로
            채우면 읽을 수 없음이 되어 빈 결과 대신 `PARSE_ERROR` 가 난다, 2026-11-30 sonar 수정).
            KRW·`UNIT_WHOLE` 이 아니거나, 소수로 읽히지 않거나, 유한하지 않으면(`inf`·`nan`) (None, True) 다 (읽을 수 없음).
            아니면 읽은 금액이다. `float()` 로 읽지 않는다 (`inf` 가 `OverflowError` 를 낸다).
    """
    amount = None if price is None else price.amount
    if isinstance(amount, str):
        amount = amount.strip()
    if price is None or amount is None or amount == '':
        return None, False
    try:
        value: Decimal | None = Decimal(str(amount))
    except InvalidOperation:
        value = None
    if value is not None and value.is_finite() and value <= 0:
        return None, False
    if price.currency_code != CURRENCY or price.unit != DEALS_PRICE_UNIT or value is None or not value.is_finite():
        return None, True
    return value, False


def _vibes_of(tag_ids: list[str | None]) -> list[str]:
    names = [tag_id.removeprefix(DEALS_TAG_PREFIX) for tag_id in tag_ids if tag_id]
    return [name for name in names if name]


def _deals_from(
    response: SkyscannerExplorePricingServiceSuggestedDestinationsV1alphaResponseModel,
    origin: SkyscannerPlace,
    *,
    month: str,
    round_trip: bool,
    direct: bool,
    limit: int,
) -> SkyscannerDealsResult:
    """응답을 출력 모델로 바꾼다 (서버를 부르지 않는다).

    웹처럼 지표 가격이 있는 도시만 남기고 올리지 않은 금액의 오름차순으로 세운다. 같은 값이면 서버가 준 순서다. 평소 가격과의 차이도 올리지 않은
    금액으로 가르고(0 보다 클 때만), 출력하는 금액만 올린다 (웹처럼). `limit` 은 서버가 이미 지켜 준 값이라 다시 자르지 않고, 안내에서 `--limit` 을
    더 늘릴 수 있는지 가릴 때만 쓴다.

    빈 글자로 온 코드·도시·나라 이름은 모름(`null`)으로 낸다.

    Raises:
        BaenggipyoError: 낼 도시가 하나도 없는데 지표 가격을 원 단위로 읽을 수 없어 뺀 도시가 있을 때 (`PARSE_ERROR`, `reason: PRICE_UNREADABLE`).
    """
    priced: list[tuple[Decimal, SkyscannerDeal]] = []
    unpriced = 0
    unreadable = 0
    for item in response.destinations or []:
        if item is None:
            continue
        price, price_unreadable = _read_price(item.indicative_price)
        if price_unreadable:
            unreadable += 1
            continue
        if price is None:
            unpriced += 1
            continue
        # 평소 가격을 모르거나 읽을 수 없어도 도시는 남긴다
        usual, _ = _read_price(item.usual_price)
        place = item.destination
        priced.append((price, SkyscannerDeal(
            code=(place.iata_code if place else None) or None,
            city=(place.name if place else None) or None,
            country=item.country_name or None,
            indicative_price_per_adult_krw=math.ceil(price),
            usual_price_per_adult_krw=None if usual is None else math.ceil(usual),
            cheaper_than_usual_per_adult_krw=math.ceil(usual - price) if usual is not None and usual - price > 0 else None,
            vibes=None if item.vibes is None else _vibes_of([vibe.tag_id for vibe in item.vibes if vibe is not None]),
        )))
    explore_phrase = _explore_phrase(round_trip, direct, month)
    if not priced and unreadable:
        raise BaenggipyoError(
            code='PARSE_ERROR',
            message='스카이스캐너 응답의 금액을 원 단위로 읽을 수 없어 도시별 가격을 확인하지 못했습니다',
            hint=f'비공식 API 응답 형식이 바뀌었을 수 있습니다. {explore_phrase} 찾으세요',
            details={'reason': 'PRICE_UNREADABLE'},
        )
    priced.sort(key=lambda pair: pair[0])
    deals = [deal for _, deal in priced]
    notes: list[str] = []
    if deals:
        # --limit 이 이미 상한이면 늘리라고 하지 않는다 (51 부터는 사용법 오류다)
        more = f'--limit 을 늘리면 더 많은 도시가 올 수 있고(최대 {DEALS_MAX_LIMIT}), ' if limit < DEALS_MAX_LIMIT else ''
        notes.append(f'지표 가격(추정가)이고 날짜는 주지 않습니다. 고른 도시는 {find_dates_phrase(round_trip=round_trip, direct=direct, month=month)}. {DEALS_PICKED_NOTE}. {more}모든 도시의 최저가는 {explore_phrase} 보세요')
        if unpriced:
            notes.append(f'지표 가격이 없는 도시 {unpriced}곳은 뺐습니다')
    else:
        # 도시가 왔는데 모두 지표 가격이 없는 것과 도시를 아예 주지 않은 것을 가른다. 직항만으로 물었으면 그것이 까닭일 수 있다
        reason = f'스카이스캐너가 준 도시 {unpriced}곳에 모두 지표 가격이 없습니다' if unpriced else DEALS_EMPTY_NOTE
        direct_tip = '직항만으로 물어 비었을 수 있으니 --direct 를 빼거나, ' if direct else ''
        notes.append(f'{reason}. {direct_tip}달을 바꾸거나 {_explore_phrase(round_trip, False, month)} 찾아 보세요')
    if unreadable:
        notes.append(f'금액을 원 단위로 읽을 수 없는 도시 {unreadable}곳은 뺐습니다')
    return SkyscannerDealsResult(
        origin=origin.code,
        trip_type='왕복' if round_trip else '편도',
        month=month,
        direct=direct,
        returned=len(deals),
        destinations=deals,
        notes=notes,
    )


def get_deals(
    client: SkyscannerClient,
    origin: SkyscannerPlace,
    *,
    month: str,
    round_trip: bool = True,
    direct: bool = False,
    limit: int = DEALS_DEFAULT_LIMIT,
) -> SkyscannerDealsResult:
    """한 달의 평소보다 싼 도시를 지표 가격이 싼 순으로 (요청 1회).

    웹 첫 화면의 '더 저렴한 항공권' 카드와 같은 API 다. 왕복이면 오는 달을 가는 달과 같게 보내고 편도면 뺀다.
    스카이스캐너가 고른 도시만 오므로 `limit` 을 늘리면 더 많이 온다.

    Args:
        client: 스카이스캐너 클라이언트.
        origin: 출발지 (자동완성으로 정한 도시·공항).
        month: 가는 달 (YYYY-MM).
        round_trip: 왕복인지 (웹 기본). False 면 편도.
        direct: 직항만.
        limit: 받을 도시 수 (웹은 늘 6).

    Raises:
        BaenggipyoError: 모든 도시의 지표 가격을 원 단위로 읽을 수 없을 때 (`PARSE_ERROR`).
    """
    # 엔티티 ID 는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (달은 CLI 가 검사했다)
    with built_from_response('스카이스캐너 평소보다 싼 도시'):
        departure = SkyscannerDealsMonthModel(year=int(month[:4]), month=int(month[5:7]))
        payload = SkyscannerExplorePricingServiceSuggestedDestinationsV1alphaRequestPayloadModel(
            origin=SkyscannerDealsEntityModel(travel_entity_id=origin.entity_id),
            departure_date=departure,
            return_date=departure.model_copy() if round_trip else None,
            options=SkyscannerDealsOptionsModel(direct=direct),
            limit=limit,
        )
    response = client.run_request_explore_pricing_service_suggested_destinations_v1alpha(payload)
    return _deals_from(response, origin, month=month, round_trip=round_trip, direct=direct, limit=limit)
