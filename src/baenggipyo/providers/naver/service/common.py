"""두 모듈 이상이 쓰는 결과 모델·코드표·URL·안내 문구."""

import json
import logging
import time
from collections.abc import Callable
from urllib.parse import urlencode

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import (
    DEPART_HOUR_BOUNDARIES,
    CabinClass,
    FlightConditions,
    FlightModel,
    Itinerary,
    Offer,
    SearchSummary,
    SellerType,
    TripType,
)
from baenggipyo.core.flight import trip_type_of as route_trip_type
from baenggipyo.core.ratelimit import (
    state_dir,
    write_json_atomic,
)
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.request.common import (
    NaverBookingPartnersRequestPayloadModel,
    NaverLocationType,
    NaverSeatClass,
    NaverTripCode,
)
from baenggipyo.providers.naver.api.response.common import (
    NaverGraphQLResponseModel,
    NaverOtaModel,
)

from typing import (
    Annotated,
    Generic,
    Literal,
    TypeVar,
)


T = TypeVar('T')
DataT = TypeVar('DataT')
ItineraryT = TypeVar('ItineraryT', bound='NaverItinerary')

logger = logging.getLogger(__name__)

SITE_URL: str = 'https://flight.naver.com'

SEAT_CLASS_BY_CABIN: dict[CabinClass, NaverSeatClass] = {
    '일반석': 'Y',
    '프리미엄일반석': 'P',
    '비즈니스석': 'C',
    '일등석': 'F',
}
# 항공권 ID 처럼 문자열에서 되돌릴 때 쓰므로 키를 str 로 둔다
CABIN_BY_SEAT_CLASS: dict[str, CabinClass] = {code: label for label, code in SEAT_CLASS_BY_CABIN.items()}
TRIP_CODE_BY_TYPE: dict[TripType, NaverTripCode] = {
    '편도': 'OW',
    '왕복': 'RT',
    '다구간': 'MD',
}

ESTIMATE_NOTE: str = (
    '이 가격은 실시간이 아니라 네이버가 최근 검색에서 모은 최저가이고, 특정 카드로만 받는 할인가가 섞일 수 있습니다. '
    '고른 날짜·목적지는 search flights 로 실제 가격을 확인하세요'
)


class NaverLocation(BaseModel):
    """검색에 넣을 공항·도시 하나 (자동완성으로 정한 값)."""

    model_config = ConfigDict(
        extra='forbid',
    )

    code: Annotated[
        str,
        Field(description='IATA 공항·도시 코드')
    ]
    type: Annotated[
        NaverLocationType,
        Field(description='airport 또는 city')
    ]
    name: Annotated[
        str | None,
        Field(description='공항 또는 도시 이름')
    ] = None
    domestic: Annotated[
        bool | None,
        Field(description='한국 국내인지')
    ] = None
    airports: Annotated[
        list[str] | None,
        Field(description='도시에 속한 공항 코드 (도시만)')
    ] = None


class NaverLeg(BaseModel):
    """여정 한 구간: 출발지·도착지·날짜."""

    model_config = ConfigDict(
        extra='forbid',
    )

    origin: Annotated[
        NaverLocation,
        Field(description='출발지')
    ]
    destination: Annotated[
        NaverLocation,
        Field(description='도착지')
    ]
    date: Annotated[
        str,
        Field(pattern=r'^\d{4}-\d{2}-\d{2}$', description='출발 날짜 (YYYY-MM-DD)')
    ]

    @property
    def compact_date(self) -> str:
        return self.date.replace('-', '')


def trip_type_of(legs: list[NaverLeg]) -> TripType:
    return route_trip_type([(leg.origin.code, leg.destination.code) for leg in legs])


def results_url(
    legs: list[NaverLeg],
    *,
    adults: int,
    children: int,
    infants: int,
    cabin: CabinClass,
    direct: bool,
    selected: list[str] | None = None,
) -> str:
    """사이트 URL. `selected`(구간별 여정 ID)를 주면 그 항공권의 상세 화면, 안 주면 검색 결과 페이지다.

    상세 링크는 사이트가 쓰는 꼴로 `/flights/international/detail/<구간>?selectedFlight=1:<여정 ID>:A01:HK:N,2:<여정 ID>:A01:HK:N` 이다
    (구간마다 순번 1부터). 사이트의 마지막 칸은 인기 항공권 목록에서 열면 P 이고 아니면 N 이라 늘 N 을 쓴다 (2026-11-27 왕복 실제로
    열어 상세가 열렸다. 옛 `selectedFlight=<여정 ID>` 만 붙인 결과 페이지 링크는 상세가 열리지 않았다).
    """
    routes = '/'.join(
        f'{leg.origin.code}:{leg.origin.type}-{leg.destination.code}:{leg.destination.type}-{leg.compact_date}'
        for leg in legs
    )
    query: dict[str, str | int] = {'adult': adults, 'fareType': SEAT_CLASS_BY_CABIN[cabin]}
    if children:
        query['child'] = children
    if infants:
        query['infant'] = infants
    if direct:
        query['isDirect'] = 'true'
    if selected:
        query['selectedFlight'] = ','.join(f'{index}:{journey_id}:A01:HK:N' for index, journey_id in enumerate(selected, 1))
    path = 'detail/' if selected else ''
    return f'{SITE_URL}/flights/international/{path}{routes}?{urlencode(query)}'


def hour_slots(hours: tuple[int, int] | None) -> list[str]:
    """출발 시각대를 사이트 출발 시각 칸 이름(`06:00-09:00`) 목록으로. 조건이 없으면 빈 목록이다 (그 구간은 거르지 않는다).

    국제선 `filter.departureTime`(구간마다 목록)과 국내선 `filter.segment__departure__time`(방향마다 목록)이 같은 칸 이름을 받는다
    (사이트 번들의 출발시각 필터, 2026-10-21 실측: 국제선 ICN→NRT 06~12시 50건 모두 06:10~11:20, 국내선 김포→제주 18~24시 50편 모두 18:20~21:00).
    """
    if hours is None:
        return []
    bounds = [hour for hour in DEPART_HOUR_BOUNDARIES if hours[0] <= hour <= hours[1]]
    return [f'{start:02d}:00-{end:02d}:00' for start, end in zip(bounds, bounds[1:])]


def only_optional_errors(response: NaverGraphQLResponseModel, optional_fields: frozenset[str]) -> bool:
    """GraphQL 에러가 있고 모두 `optional_fields` 칸(경로에 그 이름이 있는 칸)에서만 났는지. `path` 가 없는 에러는 어느 칸인지 몰라 아니라고 본다."""
    return bool(response.errors) and all(
        error.path and any(part in optional_fields for part in error.path) for error in response.errors
    )


def unwrap_graphql(
    response: NaverGraphQLResponseModel,
    value: T | None,
    what: str,
    optional_fields: frozenset[str] = frozenset(),
) -> T:
    """GraphQL 응답에서 결과(`value`, 응답의 `data` 에서 꺼낸 값)를 꺼낸다.

    잘못된 변수(`BAD_USER_INPUT`)는 입력을 CLI 에서 미리 검사하므로 사이트 API 가 바뀐 경우다.

    GraphQL 부분 에러는 그 칸만 null 이고 나머지 `data` 는 온다. 본 결과에 덧붙여 받는 칸(`optional_fields`: 달력의 항공사 코드·경유 횟수 등)에서만
    에러가 났으면 던지지 않는다. 그 칸은 null(모름)로 나가고 덧붙인 칸 하나 때문에 명령 전체를 잃지 않는다. 서버가 이 칸들에 에러를 낸 적은
    없고(2026-12-05), 응답에 에러를 넣어 태워 본 갈래다.

    Raises:
        BaenggipyoError: `optional_fields` 밖의 GraphQL 에러가 있거나 결과가 없을 때 (`UPSTREAM_ERROR`).
    """
    if value is not None and optional_fields and only_optional_errors(response, optional_fields):
        return value
    if response.errors or value is None:
        message = next((error.message for error in response.errors if error.message), None)
        codes = sorted({str((error.extensions or {}).get('code')) for error in response.errors if error.extensions})
        raise BaenggipyoError(
            code='UPSTREAM_ERROR',
            message=f'네이버 {what} 조회가 실패했습니다' + (f': {message}' if message else '') + (f' ({", ".join(codes)})' if codes else ''),
            hint='네이버 항공권 API 가 바뀌었을 수 있습니다. 스카이스캐너를 쓰거나 baenggipyo 를 업데이트하세요',
        )
    return value


def unwrap_graphql_list(
    response: NaverGraphQLResponseModel,
    data: DataT | None,
    pick: Callable[[DataT], T | None],
    what: str,
    optional_fields: frozenset[str],
) -> T | None:
    """덧붙인 칸을 받는 목록 응답(`data`)에서 목록을 `pick` 으로 꺼낸다 (달력·어디든지). 에러가 없으면 목록만 null 이어도 그대로 `None`(빈 결과)이다.

    에러가 있거나 `data` 가 없을 때만 `unwrap_graphql` 로 가린다: 덧붙인 칸의 에러는 목록이 왔을 때만 넘기고, 목록째 null 이면
    (null 이 될 수 없는 칸의 에러가 위로 올라온 것) 던진다.

    Raises:
        BaenggipyoError: `unwrap_graphql` 과 같다 (`UPSTREAM_ERROR`).
    """
    value = pick(data) if data is not None else None
    if not response.errors and data is not None:
        return value
    return unwrap_graphql(response, value, what, optional_fields)


REFUND_MARK_MISSING_NOTE = '결제당일 무료취소 표시를 받지 못해 same_day_free_cancel 없이 냈습니다'


# 판매처 목록에 덧붙여 받는 칸. 이 칸에서만 GraphQL 에러가 나면 판매처 목록은 그대로 낸다 (`unwrap_ota_list`)
OTA_OPTIONAL_FIELDS: frozenset[str] = frozenset({'refundPolicy', 'isCsCenter', 'isCsCenterEmail', 'isKoreanWebsite'})


def unwrap_ota_list(response: NaverGraphQLResponseModel, value: T | None, what: str) -> tuple[T, bool]:
    """판매처 목록 응답에서 결과를 꺼낸다. 덧붙여 받는 칸(`OTA_OPTIONAL_FIELDS`: 결제당일 무료취소 표시, 해외업체의 한국어 사이트·고객센터)의 에러만 있으면 던지지 않는다.

    GraphQL 부분 에러는 그 칸만 null 이고 나머지 `data` 는 온다. 덧붙인 칸 하나 때문에 판매처 목록 전체를 잃지 않게 한다.
    에러에 `path` 가 없으면 어느 칸인지 몰라 `unwrap_graphql` 처럼 던진다. 한국어 사이트·고객센터 칸이 비면 그 값은 null(모름)로 나가 따로 알리지 않는다.

    Returns:
        tuple[T, bool]: 결과와 결제당일 무료취소 표시(`refundPolicy`)를 못 받았는지.

    Raises:
        BaenggipyoError: 덧붙여 받는 칸 밖의 GraphQL 에러가 있거나 결과가 없을 때 (`UPSTREAM_ERROR`).
    """
    refund_missing = any(error.path and 'refundPolicy' in error.path for error in response.errors)
    return unwrap_graphql(response, value, what, OTA_OPTIONAL_FIELDS), refund_missing


def no_sellers_error(fare_count: int, what: str) -> BaenggipyoError:
    """운임을 보냈는데 판매처 조회가 판매처를 하나도 돌려주지 않았을 때의 에러 (`UPSTREAM_ERROR`).

    서버가 요청을 받아들이지 않은 것이다. 빈 offers 로 내면 파는 곳이 없다고 읽힌다. 예약 URL 서명이 빠졌을 때 에러 없이 빈 목록이 왔다
    (2026-10-30 ICN→NRT 운임 122개: 서명 없이 0곳, 넣으면 122곳).
    """
    return BaenggipyoError(
        code='UPSTREAM_ERROR',
        message=f'네이버 {what}가 운임 {fare_count}개를 받고 판매처를 하나도 돌려주지 않았습니다',
        hint='네이버 항공권 API 가 바뀌었을 수 있습니다. 스카이스캐너를 쓰거나 baenggipyo 를 업데이트하세요',
    )


NaverFlightSort = Literal['가격', '출발시각', '소요시간', '합계', '오는편출발시각', '오는편소요시간']

# 서버 정렬 키. 모두 서버가 적용한다 (2026-10-11 실측 ICN→NRT: departureTime 은 출발 시각순, departureDurationSecond 는 소요
# 시간순이고 같으면 가격순). 그래서 받은 순서를 그대로 쓴다. 가격순(adultMinFare)도 검색에 hasCardBenefit false 를 보내면 서버가
# 모든 결제수단 운임의 할인 반영 성인 1인 운임 순으로 세워 웹과 같다 (2026-11-27 ICN↔NRT 40건). '합계' 는 서버 가격순으로
# 받아(PRICE_SORT_FETCH_FACTOR 배) 소아·유아까지 모든 승객 합계로 국제선 search_flights 가 다시 세운다. 오는 편 정렬(returnTime·
# returnDurationSecond)도 서버가 적용한다 (2026-12-05 인천↔나리타: returnTime -1 은 오는 편 출발 20:25·20:00·13:00 늦은 순, 1 은 07:10 … 이른 순,
# returnDurationSecond 1 은 12건 모두 오는 편 9000초(그 검색의 최단), adultMinFare -1 은 6,277,200·3,564,500 … 높은 순). 방향은 1 오름·-1 내림이다
SORT_BY_LABEL: dict[NaverFlightSort, dict[str, int]] = {
    '가격': {'adultMinFare': 1},
    '출발시각': {'departureTime': 1},
    '소요시간': {'departureDurationSecond': 1},
    '합계': {'adultMinFare': 1},
    '오는편출발시각': {'returnTime': 1},
    '오는편소요시간': {'returnDurationSecond': 1},
}
FLIGHT_SORTS: tuple[NaverFlightSort, ...] = tuple(SORT_BY_LABEL)

# 캐시 조회(initialRequest false)에 version 을 빼면 그 조건의 가장 새 검색 결과가 온다. 서버는 같은 조건의 검색마다 version 을 올리고
# version 별 캐시를 따로 두어 각각 약 15분 뒤 지운다. 그래서 다른 사용자도 찾는 노선은 version 0 캐시가 먼저 사라져, version 0 으로
# 물으면 방금 검색했어도 isExpired 가 온다 (ICN→NRT: v0 만료·v1·v2·생략=v2, 김포↔제주: 생략=최신, 2026-10-11 실측). flight 는 version 을 뺀다
CACHE_LATEST_VERSION: None = None

DEFAULT_LIMIT: int = 10
# limit 은 운임 묶음 수만 줄이고 여정 목록은 늘 전부 온다. 50 이면 편도 응답이 수 MB 안쪽이다
MAX_LIMIT: int = 50
# 국제선 합계 순은 서버 가격순(성인 1인 운임)으로 --limit 의 이만큼 배를 받아 합계로 다시 세운 뒤 자른다. 소아·유아가 있으면 성인 1인
# 운임 순과 합계 순이 갈려 서버 순서의 앞 limit 개에 합계 최저가가 없을 수 있다 (2026-11-05 인천↔다낭 2/5~2/9 성인 2·소아 1·유아 1:
# 성인 요금 1위 합계 2,817,200원, 합계 최저 2,712,200원은 10위)
PRICE_SORT_FETCH_FACTOR: int = 3
# 판매처 링크(tivan.naver.com)가 하나에 2~3KB 라 다 내보내면 출력이 너무 길다 (왕복 한 건 64곳, 2026-10-11 실측)
DEFAULT_OFFER_LIMIT: int = 10
MAX_OFFER_LIMIT: int = 100

# A01 은 '성인/모든 결제수단', A01/Bxx 는 특정 카드·간편결제로만 받는 할인 운임이다 (status.fareTypesCodeMap)
GENERAL_FARE_TYPE: str = 'A01'
CARD_FARE_PREFIX: str = 'A01/'

AIRLINE_OTA_TYPES: frozenset[str] = frozenset({'KR_AIRLINE', 'GLOBAL_AIRLINE'})
# 웹 판매사 목록이 "해외업체" 안내를 붙이는 판매처 유형 (상세 번들, 2026-12-05)
OVERSEAS_OTA_TYPES: frozenset[str] = frozenset({'GLOBAL_OTA', 'GLOBAL_AIRLINE'})

PARTNER_NAMES_FILE: str = 'naver/booking_partners.json'
PARTNER_NAMES_TTL_SECONDS: float = 86400.0


class NaverFlightConditions(FlightConditions):
    """네이버 검색 조건. 직항·경유 횟수·항공사·소요시간·가격대·같은 항공사는 서버 필터로 보낸다."""

    card_benefit: Annotated[
        bool,
        Field(description='카드·간편결제 할인 운임도 받는지 (웹의 카드혜택 켬). 국제선만, 항공권 ID 에는 담지 않는다')
    ] = False
    all_cabins: Annotated[
        bool,
        Field(description='국내선에서 좌석 등급을 거르지 않는지 (웹 기본 전체). true 면 cabin 은 쓰지 않는다. 국제선은 늘 false')
    ] = False
    stop_counts: Annotated[
        list[int],
        Field(description='서버가 거르는 경유 횟수 (0·1·2, 2 는 2회 이상, 숨은 경유도 센다). 비면 거르지 않는다. 국제선만, 항공권 ID 에는 담지 않는다')
    ] = []
    max_duration_minutes: Annotated[
        int | None,
        Field(description='구간마다 소요시간 상한 (분, 경유 대기 포함). 국제선만, 항공권 ID 에는 담지 않는다')
    ] = None
    min_price_krw: Annotated[
        int | None,
        Field(description='성인 1인 가격 하한 (원). 국제선만, 항공권 ID 에는 담지 않는다')
    ] = None
    max_price_krw: Annotated[
        int | None,
        Field(description='성인 1인 가격 상한 (원). 국제선만, 항공권 ID 에는 담지 않는다')
    ] = None
    same_airline: Annotated[
        bool,
        Field(description='모든 구간의 항공사가 같은 항공권만 (웹 "동일한 항공사 조합만 보기"). 국제선만, 항공권 ID 에는 담지 않는다')
    ] = False


def price_sort_key(price: int | None) -> tuple[bool, int]:
    """가격 정렬 키. 가격을 모르면(null) 뒤로."""
    return price is None, price or 0


class NaverItinerary(Itinerary):
    """네이버 항공권 한 건. 카드·간편결제 할인 최저가를 대표 가격과 따로 준다."""

    card_discount_price_per_adult_krw: Annotated[
        int | None,
        Field(description='특정 카드·간편결제로만 받는 성인 1인 최저가 (원). 대표 가격보다 싼 할인이 없으면 키가 없다')
    ] = None
    card_discount_name: Annotated[
        str | None,
        Field(description='할인 결제수단과 조건 (예: 성인/현대카드, 성인/KB국민카드(이용실적 충족시))')
    ] = None
    card_discount_category: Annotated[
        str | None,
        Field(description='할인 분류 (예: 신용카드(즉시할인), 신용카드(실적충족/청구할인), 간편결제)')
    ] = None
    regular_price_per_adult_krw: Annotated[
        int | None,
        Field(description='이벤트 할인 전 성인 1인 운임. 웹이 취소선으로 보여 주는 정가. 할인이 없으면 키가 없고, 할인을 썼지만 정가를 모르면 null')
    ] = None
    regular_total_price_krw: Annotated[
        int | None,
        Field(description='이벤트 할인 전 모든 승객 합계. 할인이 없으면 키가 없고, 승객 유형 운임이 빠져 합계를 모르면 null')
    ] = None
    tags: Annotated[
        list[str] | None,
        Field(description='네이버 웹이 이 항공권에 붙이는 배지 (예약 많은, 많이 찾는, 최저가, 직항 최저가, 최단 비행시간). 배지가 있을 때만 키가 있다')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        fields = super().not_applicable_fields()
        if not self.tags:
            fields = fields | {'tags'}
        if self.card_discount_price_per_adult_krw is None:
            fields = fields | {'card_discount_price_per_adult_krw', 'card_discount_name', 'card_discount_category'}
        if 'regular_price_per_adult_krw' not in self.model_fields_set:
            fields = fields | {'regular_price_per_adult_krw', 'regular_total_price_krw'}
        return fields

    def brief_omitted_fields(self) -> frozenset[str]:
        # 정가는 할인 전 값이라 항공권을 고르는 데 필요하지 않다 (--full 에서 준다)
        return super().brief_omitted_fields() | {'regular_price_per_adult_krw', 'regular_total_price_krw'}


class NaverFareRules(FlightModel):
    """판매처 운임 조건 (수하물·환불·변경). 웹 판매사 선택 목록이 판매처마다 붙이는 태그와 같은 값이다.

    네이버가 상세규정을 줬을 때만 낸다 (`NaverOffer.fare_rules`). 모르면 null, 해당 없으면 키가 없다.
    무료 기한과 수수료 금액은 내지 않는다.
    """

    checked_baggage_pieces: Annotated[
        int | None,
        Field(description='무료 위탁 수하물 개수. 0 이면 불포함, null 이면 판매처가 확인하지 않음 (웹 "확인필요")')
    ] = None
    checked_baggage_kg: Annotated[
        int | float | None,
        Field(description='무료 위탁 수하물 1개 무게 (kg). 개수가 0 보다 클 때 있고 무게를 모르면 null, 개수가 null 이면 null, 개수가 0 이면 키가 없다')
    ] = None
    cabin_baggage_pieces: Annotated[
        int | None,
        Field(description='무료 기내 수하물 개수. 0 이면 불포함, null 이면 판매처가 확인하지 않음')
    ] = None
    cabin_baggage_kg: Annotated[
        int | float | None,
        Field(description='무료 기내 수하물 1개 무게 (kg). 개수가 0 보다 클 때 있고 무게를 모르면 null, 개수가 null 이면 null, 개수가 0 이면 키가 없다')
    ] = None
    refundable: Annotated[
        bool | None,
        Field(description='환불이 되는지. null 이면 판매처가 확인하지 않음 (웹 "환불정보 확인필요")')
    ] = None
    refund_fee_needed: Annotated[
        bool | None,
        Field(description='환불 수수료가 드는지. 환불이 되면(refundable true) 있고 모르면 null, refundable 이 null 이면 null, 환불이 안 되면 키가 없다')
    ] = None
    changeable: Annotated[
        bool | None,
        Field(description='일정 변경이 되는지. null 이면 판매처가 확인하지 않음')
    ] = None
    change_fee_needed: Annotated[
        bool | None,
        Field(description='변경 수수료가 드는지. 변경이 되면(changeable true) 있고 모르면 null, changeable 이 null 이면 null, 변경이 안 되면 키가 없다')
    ] = None
    mileage_earnable: Annotated[
        bool | None,
        Field(description='판매처가 마일리지 적립이 된다고 알렸으면 true. 아니면 키가 없다 (안 된다는 뜻이 아니다)')
    ] = None
    free_seat_selection: Annotated[
        bool | None,
        Field(description='판매처가 사전 좌석 지정이 무료라고 알렸으면 true. 아니면 키가 없다 (안 된다는 뜻이 아니다)')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        fields = super().not_applicable_fields()
        if self.checked_baggage_pieces == 0:
            fields = fields | {'checked_baggage_kg'}
        if self.cabin_baggage_pieces == 0:
            fields = fields | {'cabin_baggage_kg'}
        if self.refundable is False:
            fields = fields | {'refund_fee_needed'}
        if self.changeable is False:
            fields = fields | {'change_fee_needed'}
        # 판매처가 알렸을 때만 true 이고 그 밖은 키를 뺀다 (`fare_rules_of`)
        if self.mileage_earnable is not True:
            fields = fields | {'mileage_earnable'}
        if self.free_seat_selection is not True:
            fields = fields | {'free_seat_selection'}
        return fields


class NaverOffer(Offer):
    """판매처 하나의 운임. 결제수단 조건이 있는 운임은 `payment_condition` 을 단다."""

    payment_condition: Annotated[
        str | None,
        Field(description='결제수단 조건 분류 (예: 신용카드(즉시할인)). 모든 결제수단 운임이면 키가 없다')
    ] = None
    ad: Annotated[
        bool | None,
        Field(description='웹이 광고 칸에 보여 주는 실시간 가격이 아닌 운임이면 true (그 값에 살 수 있는지 모른다). 대표 가격·가장 싼 운임에서 뺀다. 아니면 키가 없다')
    ] = None
    same_day_free_cancel: Annotated[
        bool | None,
        Field(description='네이버가 "결제당일 무료취소"(결제한 날 수수료 없이 취소)로 표시하는 운임이면 true. 표시하지 않으면 키가 없다 (안 된다는 뜻이 아니라 표시가 없다는 뜻)')
    ] = None
    fare_rules: Annotated[
        NaverFareRules | None,
        Field(description='판매처가 알린 운임 조건 (수하물·환불·변경). 네이버가 상세규정을 준 운임에만 있다. 키가 없으면 조건을 받지 않았거나 네이버 웹도 보여 주지 않는 운임이다 (안 된다는 뜻이 아니다)')
    ] = None
    regular_price_per_adult_krw: Annotated[
        int | None,
        Field(description='이벤트 할인 전 성인 1인 운임. 웹이 취소선으로 보여 주는 정가. 할인이 없으면 키가 없고, 할인을 썼지만 정가를 모르면 null')
    ] = None
    regular_total_price_krw: Annotated[
        int | None,
        Field(description='이벤트 할인 전 모든 승객 합계. 할인이 없으면 키가 없고, 승객 유형 운임이 빠져 합계를 모르면 null')
    ] = None
    overseas_seller: Annotated[
        bool | None,
        Field(description='네이버 웹이 "해외업체"로 표시하는 판매처면 true, 아니면 false (판매처 유형을 모르면 null). 국제선에만 키가 있다')
    ] = None
    korean_website: Annotated[
        bool | None,
        Field(description='해외업체가 한국어 사이트를 운영하는지 (모르면 null). 해외업체일 때만 키가 있다')
    ] = None
    korean_cs: Annotated[
        bool | None,
        Field(description='해외업체가 한국어 고객센터(전화나 이메일)를 운영하는지 (모르면 null). 해외업체일 때만 키가 있다')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        fields = super().not_applicable_fields()
        for name in ('overseas_seller', 'korean_website', 'korean_cs'):
            if name not in self.model_fields_set:
                fields = fields | {name}
        if self.payment_condition is None:
            fields = fields | {'payment_condition'}
        if not self.ad:
            fields = fields | {'ad'}
        if not self.same_day_free_cancel:
            fields = fields | {'same_day_free_cancel'}
        if self.fare_rules is None:
            fields = fields | {'fare_rules'}
        if 'regular_price_per_adult_krw' not in self.model_fields_set:
            fields = fields | {'regular_price_per_adult_krw', 'regular_total_price_krw'}
        return fields

    def brief_omitted_fields(self) -> frozenset[str]:
        return super().brief_omitted_fields() | {'regular_price_per_adult_krw', 'regular_total_price_krw'}


class NaverFlightSearchResult(BaseModel, Generic[ItineraryT]):
    """`search flights` 결과. 국제선은 `NaverItinerary`, 국내선 편도는 `NaverDomesticItinerary` 로 매긴다 (같은 모양)."""

    model_config = ConfigDict(
        extra='forbid',
    )

    search: Annotated[
        SearchSummary,
        Field(description='검색 조건')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 항공권 수')
    ]
    itineraries: Annotated[
        list[ItineraryT],
        Field(description='항공권 (정렬 순서대로)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내 (emit 의 notes 로 낸다)')
    ] = []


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


def is_ad_ota(ota: NaverOtaModel) -> bool:
    # 실시간 가격이 아닌 판매처. 웹은 판매사 목록 맨 위 광고 칸에 보여 준다 (국제선·국내선 같은 규칙)
    return ota.active is not None and ota.active.realtime is False


def same_day_free_cancel(ota: NaverOtaModel, *, eligible: bool) -> bool | None:
    """웹이 "결제당일 무료취소" 태그를 보여 주는 운임이면 True, 아니면 None (키 없음).

    웹은 판매처의 `refundPolicy.isFreeSameDayRefundable` 과 운임·좌석 쪽 조건(`eligible`)이 모두 참일 때만 태그를 단다.
    `eligible` 은 국제선이면 그 운임의 `isFreeSameDayRefundable`, 국내선이면 고른 편의 좌석이 환불불가(NR)가 아니라는 것이다.
    """
    refundable = ota.refund_policy is not None and ota.refund_policy.is_free_same_day_refundable is True
    return True if refundable and eligible else None


def seller_type_of(ota_type: str | None) -> SellerType | None:
    """판매처 조회의 판매처 유형(`otaType`)을 항공사·여행사로. 유형이 없으면 None."""
    if not ota_type:
        return None
    return '항공사' if ota_type in AIRLINE_OTA_TYPES else '여행사'


def flight_number_of(airline_code: str, number: str | None) -> str | None:
    # 네이버는 편명 숫자 앞에 0 을 붙인다 (0605 → ZE605). 편 번호가 없으면 없는 편명(KE0)을 만들지 않고 모름(None)으로 둔다
    if not number:
        return None
    digits = number.lstrip('0') or '0'
    return f'{airline_code}{digits}'


def partner_names(client: NaverClient) -> dict[str, str]:
    """판매처 코드 → 이름 (`bookingPartners`). 검색 응답에는 판매처 이름표가 없어 따로 받는다.

    가격이 아닌 이름표(26곳, 거의 바뀌지 않는다)라 하루 동안 상태 디렉터리에 두고 다시 쓴다. 그래서 검색마다 요청이 1회
    줄어든다. 파일을 읽거나 쓰지 못하면 매번 받는다.

    표시용 이름이라 GraphQL 이 실패하거나 빈 이름표가 와도 검색을 막지 않고 빈 표를 돌려준다 (판매처 이름이 null 이 될 뿐이다).
    빈 이름표는 저장하지 않는다. 저장하면 하루 동안 모든 검색의 판매처 이름이 빠진다. 요청 자체가 실패하면(HTTP·네트워크·요청 제한)
    같은 호스트의 검색도 실패하므로 그대로 올린다.
    """
    path = state_dir() / PARTNER_NAMES_FILE
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        # 받은 시각이 미래면(시계가 뒤로 감, 손으로 고친 파일) 언제 받았는지 모르므로 다시 받는다. 두면 그 시간만큼 옛 이름표를 쓴다
        if 0 <= time.time() - float(saved['fetched_at']) < PARTNER_NAMES_TTL_SECONDS:
            return {str(code): str(name) for code, name in saved['names'].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    response = client.run_request_booking_partners(NaverBookingPartnersRequestPayloadModel())
    try:
        data = unwrap_graphql(response, response.data, '판매처 이름')
    except BaenggipyoError as exc:
        logger.warning('%s. 판매처 이름 없이 이어 갑니다', exc.message)
        return {}
    names = {partner.ota_id: partner.exp_name for partner in data.booking_partners or [] if partner.exp_name}
    if not names:
        logger.warning('네이버 판매처 이름표가 비어 왔습니다. 저장하지 않고 판매처 이름 없이 이어 갑니다')
        return names
    try:
        write_json_atomic(path, {'fetched_at': time.time(), 'names': names})
    except OSError:
        pass
    return names
