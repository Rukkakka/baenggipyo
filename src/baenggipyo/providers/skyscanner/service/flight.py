"""항공권 검색과 판매처별 가격 (`search flights`, `flight`)."""

import math
import re
import time
from decimal import (
    Decimal,
    InvalidOperation,
)

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from baenggipyo.core.dates import (
    in_hours,
)
from baenggipyo.core.errors import (
    BaenggipyoError,
    SearchIncompleteError,
    fare_missing_error,
)
from baenggipyo.core.flight import (
    FlightConditions,
    Itinerary,
    Journey,
    Offer,
    SearchLeg,
    SearchSummary,
    Segment,
    SegmentAmenities,
    shown_offers,
    url_omitted_notes,
)
from baenggipyo.core.korean import particle
from baenggipyo.core.ratelimit import RateLimitedError
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.request.common import (
    MAX_ADULTS as MAX_ADULTS,  # CLI 가 service 에서 가져다 쓰게 다시 내보낸다
)
from baenggipyo.providers.skyscanner.api.request.common import (
    SkyscannerDateModel,
    SkyscannerPlaceModel,
    SkyscannerRadarOptionsModel,
    SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel,
    SkyscannerSearchLegModel,
)
from baenggipyo.providers.skyscanner.api.request.flight import (
    SkyscannerSonarDateModel,
    SkyscannerSonarItineraryDetailsPollV3RequestPayloadModel,
    SkyscannerSonarItineraryDetailsV3RequestPayloadModel,
    SkyscannerSonarLegModel,
    SkyscannerSonarSearchRequestDetailsModel,
)
from baenggipyo.providers.skyscanner.api.response.common import (
    SkyscannerAgentModel,
    SkyscannerAllianceModel,
    SkyscannerFilterStatsModel,
    SkyscannerItineraryModel,
    SkyscannerLegModel,
    SkyscannerPricingOptionModel,
    SkyscannerSegmentModel,
    SkyscannerSegmentPlaceModel,
)
from baenggipyo.providers.skyscanner.api.response.flight import (
    SkyscannerSonarItineraryDetailsV3ResponseModel,
    SkyscannerSonarPriceModel,
    SkyscannerSonarPricingItemModel,
)
from baenggipyo.providers.skyscanner.service.common import (
    CABIN_BY_LETTER,
    CABIN_CLASS_BY_LABEL,
    CABIN_LETTER_BY_LABEL,
    SITE_URL,
    SkyscannerLeg,
    SkyscannerPlace,
    leg_trip_type,
    passenger_ages,
    poll_wait_seconds,
    results_url,
    run_search,
    stopped_early,
)

from typing import (
    Annotated,
    Literal,
)


SkyscannerFlightSort = Literal['가격', '추천', '출발시각', '소요시간', '오는편출발시각']
FLIGHT_SORTS: tuple[SkyscannerFlightSort, ...] = ('가격', '추천', '출발시각', '소요시간', '오는편출발시각')
SkyscannerAlliance = Literal['스카이팀', '스타얼라이언스', '원월드']
ALLIANCES: tuple[SkyscannerAlliance, ...] = ('스카이팀', '스타얼라이언스', '원월드')
# 응답의 `itineraries.alliances[].name` 을 이름 열쇠(소문자·영문자만)로 바꾼 값과 견주어 동맹 ID 를 찾는다 ("Star Alliance" → `staralliance`)
ALLIANCE_NAME_KEYS: dict[SkyscannerAlliance, str] = {'스카이팀': 'skyteam', '스타얼라이언스': 'staralliance', '원월드': 'oneworld'}
STOP_COUNT_VALUES: tuple[int, ...] = (0, 1, 2)
DEFAULT_LIMIT: int = 10
MAX_LIMIT: int = 50
# 예약 딥링크가 하나에 1~2KB 라 다 내보내면 출력이 길다
DEFAULT_OFFER_LIMIT: int = 10
MAX_OFFER_LIMIT: int = 100

# 판매처 가격(sonar) 폴링. radar 검색 폴링과 같은 늘어나는 간격(`POLL_WAITS`)으로 묻는다. 고정 2초면 서버가 바로 답할 때 40초에 11회를 썼다.
# 늘어나는 간격이면 첫 응답 뒤 40초 안에 폴링이 많아야 5번이라 판매처 가격 조회는 많아야 6회다.
# 서버가 폴링 응답을 붙잡고 있다 주는 일이 있어 폴링 한 번이 8~17초 걸렸고, 조합 운임 왕복은 폴링 2번·25초에 끝났다 (2026-11-29 실측).
# 시간은 첫 상세 응답을 받은 뒤부터 잰다
SONAR_POLL_SECONDS: float = 40.0
# 없는 ID 로 부르면 `pollingCompleted` 가 오지 않고 `itinerary: null` 만 이어져서(상세 1회 + 폴링 2회 모두 null, 2026-11-29)
# 그만큼 이어지면 시간 상한까지 돌지 않고 끊는다. 매진으로 단정하지 않고 `SEARCH_INCOMPLETE` 로 낸다
SONAR_MISSING_RESPONSES: int = 3
# 판매처 가격 조회가 늦게 끝났을 때 `SearchIncompleteError` 에 넣는 단계 이름과, null 이 이어졌을 때의 까닭
SONAR_STAGE: str = '판매처 가격 조회'
SONAR_MISSING_WHY: str = '항공권 정보를 비운 응답만 주어'
# sonar 가 가격 있는 운임에 주는 값. 다르면 가격 없음으로 본다 (환율을 추측하지 않는다)
SONAR_PRICED: str = 'UNPRICED_TYPE_UNSPECIFIED'
# 갱신 중인 가격. 이 값일 때만 '가격 확인 중' 으로 센다 (값이 없을 때의 `UPDATE_STATUS_UNSPECIFIED` 는 갱신 중이 아니다)
SONAR_PENDING: str = 'UPDATE_STATUS_PENDING'
SONAR_PRICE_UNIT: str = 'UNIT_CENTI'
SONAR_CURRENCY: str = 'KRW'
# 웹이 기내 편의 문구를 보여 주는 평가값 (유료·포함). Bootstrap 청크 `ve`, 2026-12-12
SONAR_AMENITY_SHOWN: frozenset[str] = frozenset({'ASSESSMENT_FEE', 'ASSESSMENT_INCLUDED'})
# 비행기일 때만 `transportDescription` 이 기종이다 (기차·버스면 기종이 아니다)
SONAR_PLANE: str = 'TRANSPORT_TYPE_PLANE'

PLACE_ID_PATTERN: str = r'\d+\.[A-Z0-9]{3,5}'
LEG_ID_PATTERN: str = rf'{PLACE_ID_PATTERN}\.{PLACE_ID_PATTERN}\.\d{{8}}'
# 스카이스캐너는 왕복·다구간 항공권 ID 의 여정 ID 를 '|' 로 잇는다. 따옴표 없이 셸에 넣으면 파이프가 되므로 baenggipyo ID 에는
# '_' 로 바꿔 담고 되돌린다 (스카이스캐너 ID 에는 '_' 가 없다). 예전 ID 의 '|' 도 받는다.
# 여정 하나의 판매 항공사가 여럿이면 항공사 코드를 ',' 로 잇는다 (`12409-2611152320--31347,-32514-1-13554-2611161900`, ICN→LHR 202건 중
# 79건, 2026-10-11). 쉼표는 셸에서 따옴표 없이 넣어도 그대로라 바꾸지 않는다
SKYSCANNER_JOURNEY_SEPARATOR: str = '|'
JOURNEY_SEPARATOR: str = '_'
FLIGHT_ID_PATTERN: re.Pattern[str] = re.compile(
    r'^(?P<cabin>[YWCF])-(?P<adults>\d)(?P<children>\d)(?P<infants>\d)-'
    r'(?:a(?P<ages>\d{1,2}(?:\.\d{1,2})*)-)?(?:n(?P<nearby>[01]{2})-)?'
    rf'(?P<legs>{LEG_ID_PATTERN}(?:_{LEG_ID_PATTERN})*)~(?P<itinerary_id>[0-9A-Za-z,|_-]+)$'
)
LEG_ID_PARTS: re.Pattern[str] = re.compile(r'(\d+)\.([A-Z0-9]{3,5})\.(\d+)\.([A-Z0-9]{3,5})\.(\d{4})(\d{2})(\d{2})')


class SkyscannerFlightConditions(FlightConditions):
    """스카이스캐너 검색 조건. 직항·경유 횟수·소요시간·항공사·동맹·경유 공항 제외·출발 시각대는 스카이스캐너가 받지 않아 받은 뒤 거른다.

    스카이스캐너는 아이를 나이(0~17)로 받는다. `child_ages` 를 주면 그 나이 그대로 보내고(`children`·`infants` 는 그 나이로 센 수와 같아야 한다),
    주지 않으면 소아는 8세·유아는 1세로 보낸다. 주변 공항(`nearby_origin`·`nearby_destination`)은 웹 검색 폼의 "주변 공항 추가" 체크박스다.
    """

    child_ages: Annotated[
        list[int] | None,
        Field(description='아이마다의 나이 (0~17). 주면 그대로 보낸다. None 이면 소아는 8세·유아는 1세로 보낸다')
    ] = None
    nearby_origin: Annotated[
        bool,
        Field(description='출발지 주변 공항도 함께 찾을지 (웹 "주변 공항 추가")')
    ] = False
    nearby_destination: Annotated[
        bool,
        Field(description='도착지 주변 공항도 함께 찾을지 (웹 "주변 공항 추가")')
    ] = False
    stop_counts: Annotated[
        list[int],
        Field(description='경유 횟수만: 0(직항)·1(1회)·2(2회 이상). 빈 목록이면 거르지 않는다')
    ] = []
    max_duration_minutes: Annotated[
        int | None,
        Field(description='소요시간 상한 (분). 왕복은 가는 편·오는 편 각각, 다구간은 모든 구간 합계')
    ] = None
    alliances: Annotated[
        list[SkyscannerAlliance],
        Field(description='항공 동맹만. 모든 구간의 판매 항공사가 고른 동맹에 들어야 한다')
    ] = []
    excluded_layovers: Annotated[
        list[str],
        Field(description='이 공항(IATA 코드, 대문자)에서 갈아타는 항공권은 뺀다')
    ] = []

    @field_validator('stop_counts')
    @classmethod
    def stops_in_range(cls, value: list[int]) -> list[int]:
        if any(count not in STOP_COUNT_VALUES for count in value):
            raise ValueError('경유 횟수는 0·1·2 이어야 합니다')
        return value

    @field_validator('child_ages')
    @classmethod
    def ages_in_range(cls, value: list[int] | None) -> list[int] | None:
        if value is None or not value:
            # 빈 목록은 주지 않은 것과 같게 다룬다 (ID 에 `a` 칸을 붙이지 않고 출력에 `child_ages` 키도 없다)
            return None
        if any(not 0 <= age <= 17 for age in value):
            raise ValueError('아이 나이는 0~17 이어야 합니다')
        return value

    @model_validator(mode='after')
    def ages_match_counts(self) -> 'SkyscannerFlightConditions':
        if self.child_ages is not None:
            older = sum(1 for age in self.child_ages if age >= 2)
            if (older, len(self.child_ages) - older) != (self.children, self.infants):
                raise ValueError('아이 나이의 소아·유아 수가 children·infants 와 다릅니다')
        return self


SELF_TRANSFER_WARNING: str = '표를 따로 사서 갈아타는 셀프 환승이라 연결편을 놓쳐도 보호받지 못하고 짐을 찾아 다시 부쳐야 할 수 있습니다'


class SkyscannerItinerary(Itinerary):
    """스카이스캐너 항공권 한 건. 셀프 환승(`isSelfTransfer`)이면 표시한다."""

    self_transfer: Annotated[
        bool | None,
        Field(description=f'셀프 환승인지: {SELF_TRANSFER_WARNING}. 셀프 환승일 때만 키가 있다 (스카이스캐너가 알려 주지 않으면 null)')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        fields = super().not_applicable_fields()
        return fields | {'self_transfer'} if self.self_transfer is False else fields


class SkyscannerOffer(Offer):
    """판매처 하나의 운임. 스카이스캐너는 운임 이름을 주지 않아 판매처 여러 곳에서 따로 예약하는 조합의 줄에만 `fare_name` 이 있다.

    판매처 평점·후기 수는 스카이스캐너가 주는 값이다 (웹 상세 패널도 보여 준다).
    """

    seller_rating: Annotated[
        float | None,
        Field(description='스카이스캐너가 주는 판매처 평점 (0~5). 평점이나 후기 수가 없으면(0 포함) null (웹은 "평점이 충분하지 않음" 으로 보여 준다)')
    ] = None
    seller_review_count: Annotated[
        int | None,
        Field(description='평점의 후기 수. 모르면 null')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        # 조합이 아닌 운임에는 운임 이름이 없다 (모름이 아니라 해당 없음)
        fields = super().not_applicable_fields()
        return fields | {'fare_name'} if self.fare_name is None else fields


class SkyscannerItineraryDetail(SkyscannerItinerary):
    """`flight` 결과: 항공권 한 건과 판매처별 가격."""

    offers: Annotated[
        list[SkyscannerOffer],
        Field(description='판매처별 가격 (스카이스캐너가 준 순서, 보통 싼 순. 연결 운임은 원래 판매처 운임 뒤)')
    ]


class SkyscannerStopPrice(BaseModel):
    """경유 횟수 한 칸의 최저가."""

    model_config = ConfigDict(
        extra='forbid',
    )

    stops: Annotated[
        int,
        Field(description='경유 횟수: 0 직항·1 1회·2 2회 이상 (--stops 값과 같다)')
    ]
    min_total_price_krw: Annotated[
        int | None,
        Field(description='그 칸의 최저가 (모든 승객 합계, 원). 그런 항공권은 있는데 스카이스캐너가 가격을 주지 않으면(0원 포함) null')
    ]


class SkyscannerSearchSummary(SearchSummary):
    """어떤 조건으로 찾았는지. 스카이스캐너가 준 항공권 수를 함께 준다."""

    total_count: Annotated[
        int,
        Field(description='스카이스캐너가 준 항공권 수 (조건을 걸기 전)')
    ]
    sort: Annotated[
        SkyscannerFlightSort,
        Field(description='결과 순서')
    ]
    stop_counts: Annotated[
        list[int],
        Field(description='경유 횟수 조건 (0 직항·1 1회·2 2회 이상). --stops 를 준 검색에만 키가 있다')
    ] = []
    max_duration_minutes: Annotated[
        int | None,
        Field(description='소요시간 상한 (분). --max-duration 을 준 검색에만 키가 있다')
    ] = None
    alliances: Annotated[
        list[SkyscannerAlliance],
        Field(description='항공 동맹 조건. --alliance 를 준 검색에만 키가 있다')
    ] = []
    excluded_layovers: Annotated[
        list[str],
        Field(description='뺀 경유 공항 코드. --exclude-layover 를 준 검색에만 키가 있다')
    ] = []
    min_prices_by_stops: Annotated[
        list[SkyscannerStopPrice] | None,
        Field(description='스카이스캐너가 준 경유 횟수별 최저가 (조건을 걸기 전 받은 결과 전체 기준, 모든 승객 합계). 웹 경유 필터 옆에 보이는 값. 그런 항공권이 없는 칸은 줄이 없다. 검색이 덜 끝났거나(받은 데까지만 센 값이라 줄이 없어도 그런 항공권이 없다는 뜻이 아니다) 응답에 없거나 일부 칸이 빠져 오면 null')
    ] = None
    child_ages: Annotated[
        list[int] | None,
        Field(description='아이마다의 나이. --child-age 로 준 검색에만 키가 있다')
    ] = None
    nearby_origin: Annotated[
        bool,
        Field(description='출발지 주변 공항도 함께 찾았는지. 켠 검색에만 키가 있다')
    ] = False
    nearby_destination: Annotated[
        bool,
        Field(description='도착지 주변 공항도 함께 찾았는지. 켠 검색에만 키가 있다')
    ] = False

    @model_serializer(mode='wrap')
    def drop_unused(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if not self.stop_counts:
            data.pop('stop_counts', None)
        if self.max_duration_minutes is None:
            data.pop('max_duration_minutes', None)
        if not self.alliances:
            data.pop('alliances', None)
        if not self.excluded_layovers:
            data.pop('excluded_layovers', None)
        if self.child_ages is None:
            data.pop('child_ages', None)
        if not self.nearby_origin:
            data.pop('nearby_origin', None)
        if not self.nearby_destination:
            data.pop('nearby_destination', None)
        return data


class SkyscannerFlightSearchResult(BaseModel):
    """`search flights` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

    search: Annotated[
        SkyscannerSearchSummary,
        Field(description='검색 조건')
    ]
    returned: Annotated[
        int,
        Field(description='돌려준 항공권 수')
    ]
    itineraries: Annotated[
        list[SkyscannerItinerary],
        Field(description='항공권')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []


def flight_id(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, itinerary_id: str) -> str:
    """`flight` 에 넘길 항공권 ID. 같은 조건으로 다시 검색해 찾으므로 조건을 함께 담는다.

    형식: `<좌석>-<성인><소아><유아>-[a<나이를 . 로 이은 값>-][n<출발 0|1><도착 0|1>-]<구간>[_<구간>…]~<항공권 ID>`,
    구간은 `<출발 엔티티>.<출발 스카이 ID>.<도착 엔티티>.<도착 스카이 ID>.<YYYYMMDD>`. `a` 칸은 --child-age 로 나이를 준 검색에만,
    `n` 칸은 주변 공항을 켠 검색에만 있다 (예: `Y-110-a15-n11-95673659.ICN.128668889.NRT.20270112~11876-2701120815--32184-0-12234-2701121020`).
    두 칸이 없는 ID 는 나이를 주지 않고 주변 공항을 끈 검색이다.
    스카이스캐너 항공권 ID 는 장소·시각·항공사로 만든 값이라 다시 검색해도 같다. 여정 사이의 '|' 는 셸에서 안전한 '_' 로 바꾼다.
    """
    leg_ids = '_'.join(
        f'{leg.origin.entity_id}.{leg.origin.sky_id}.{leg.destination.entity_id}.{leg.destination.sky_id}.{leg.date.replace("-", "")}'
        for leg in legs
    )
    letter = CABIN_LETTER_BY_LABEL[conditions.cabin]
    shell_safe_id = itinerary_id.replace(SKYSCANNER_JOURNEY_SEPARATOR, JOURNEY_SEPARATOR)
    ages = f"a{'.'.join(str(age) for age in conditions.child_ages)}-" if conditions.child_ages else ''
    nearby = f'n{int(conditions.nearby_origin)}{int(conditions.nearby_destination)}-' if conditions.nearby_origin or conditions.nearby_destination else ''
    return f'{letter}-{conditions.adults}{conditions.children}{conditions.infants}-{ages}{nearby}{leg_ids}~{shell_safe_id}'


def parse_flight_id(value: str) -> tuple[list[SkyscannerLeg], SkyscannerFlightConditions, str]:
    """`flight_id` 를 되돌린다.

    Raises:
        BaenggipyoError: 형식이 다를 때 (`INVALID_ARGUMENT`).
        pydantic.ValidationError: 나이가 17 을 넘거나 소아·유아 수와 맞지 않을 때. 감싸지 않는다 (`handle_errors` 가 요청 모델 검증 실패로 `INVALID_ARGUMENT` 를 낸다).
    """
    match = FLIGHT_ID_PATTERN.fullmatch(value.strip())
    if match is None:
        raise BaenggipyoError(
            code='INVALID_ARGUMENT',
            message=f'스카이스캐너 항공권 ID 형식이 아닙니다: {value}',
            hint='skyscanner search flights 결과의 id 를 그대로 넣으세요',
        )
    legs = []
    for origin_entity, origin_sky, destination_entity, destination_sky, year, month, day in LEG_ID_PARTS.findall(match['legs']):
        legs.append(SkyscannerLeg(
            origin=_place_from_id(origin_entity, origin_sky),
            destination=_place_from_id(destination_entity, destination_sky),
            date=f'{year}-{month}-{day}',
        ))
    conditions = SkyscannerFlightConditions(
        adults=int(match['adults']),
        children=int(match['children']),
        infants=int(match['infants']),
        cabin=CABIN_BY_LETTER[match['cabin']],
        child_ages=[int(age) for age in match['ages'].split('.')] if match['ages'] else None,
        nearby_origin=match['nearby'][0] == '1' if match['nearby'] else False,
        nearby_destination=match['nearby'][1] == '1' if match['nearby'] else False,
    )
    return legs, conditions, match['itinerary_id'].replace(JOURNEY_SEPARATOR, SKYSCANNER_JOURNEY_SEPARATOR)


def _place_from_id(entity_id: str, sky_id: str) -> SkyscannerPlace:
    # 공항 스카이 ID 는 IATA 코드(3자)다. 도시는 4자 이상이고 IATA 로 되돌릴 수 없는 것도 있어(런던 LOND) 스카이 ID 를 그대로 코드로 쓴다
    return SkyscannerPlace(code=sky_id, type='airport' if len(sky_id) == 3 else 'city', sky_id=sky_id, entity_id=entity_id)


def _search_payload(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions) -> SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel:
    return SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel(
        cabin_class=CABIN_CLASS_BY_LABEL[conditions.cabin],
        child_ages=passenger_ages(conditions.children, conditions.infants, conditions.child_ages),
        adults=conditions.adults,
        legs=[
            SkyscannerSearchLegModel(
                leg_origin=SkyscannerPlaceModel(type='entity', entity_id=leg.origin.entity_id),
                leg_destination=SkyscannerPlaceModel(type='entity', entity_id=leg.destination.entity_id),
                dates=SkyscannerDateModel(type='date', year=leg.date[:4], month=leg.date[5:7], day=leg.date[8:]),
            )
            for leg in legs
        ],
        options=SkyscannerRadarOptionsModel(
            include_origin_nearby_airports=True if conditions.nearby_origin else None,
            include_destination_nearby_airports=True if conditions.nearby_destination else None,
        ) if conditions.nearby_origin or conditions.nearby_destination else None,
    )


def _local_minute(value: str | None) -> str | None:
    # 스카이스캐너는 YYYY-MM-DDTHH:MM:SS 로 준다. 출력 규칙(YYYY-MM-DDTHH:MM)에 맞춰 초를 뗀다
    return value[:16] if value else None


def _sonar_segment_details(sonar: SkyscannerSonarItineraryDetailsV3ResponseModel | None) -> dict[str, tuple[str | None, SegmentAmenities | None]]:
    """sonar 응답의 구간 ID → (기종, 기내 정보). 웹 상세 패널이 읽는 식이다 (빈 값은 없음, 편의 문구는 유료·포함일 때만)."""
    details: dict[str, tuple[str | None, SegmentAmenities | None]] = {}
    for leg in (sonar.itinerary.legs or []) if sonar and sonar.itinerary else []:
        for segment in leg.segments or []:
            info = segment.amenity_info
            if not segment.id:
                continue
            if info is None:
                details[segment.id] = (None, None)
                continue
            aircraft = (info.transport_description or None) if info.transport_type in (None, SONAR_PLANE) else None
            shown = {
                name: ((amenity.description or None) if amenity and amenity.assessment in SONAR_AMENITY_SHOWN else None)
                for name, amenity in (('meals', info.meals), ('wifi', info.wifi), ('entertainment', info.entertainment), ('power', info.power))
            }
            values = {'seat_layout': info.layout or None, 'seat_pitch': info.seat_pitch or None, **shown}
            details[segment.id] = (aircraft, SegmentAmenities(**values) if any(values.values()) else None)
    return details


def _segment(segment: SkyscannerSegmentModel, details: dict[str, tuple[str | None, SegmentAmenities | None]] | None = None) -> Segment:
    marketing = segment.marketing_carrier
    operating = segment.operating_carrier
    # 모르는 코드는 빈 문자열이 아니라 None(모름)으로 둔다. 코드나 편 번호 중 하나라도 없으면 편명도 모른다
    code = (marketing.display_code or marketing.alternate_id or None) if marketing else None
    extra: dict[str, object] = {}
    if details is not None:
        # 상세: 값이 없어도 키를 넘겨 null 로 낸다 (검색은 넘기지 않아 amenities 키가 없다)
        aircraft, amenities = details.get(segment.id or '', (None, None))
        extra = {'aircraft': aircraft, 'amenities': amenities}
    return Segment(
        airline_code=code,
        airline=marketing.name if marketing else None,
        flight_number=f'{code}{segment.flight_number}' if code and segment.flight_number else None,
        operating_airline_code=(operating.display_code or operating.alternate_id or None) if operating else None,
        operating_airline=operating.name if operating else None,
        departure_airport=segment.origin.display_code or None,
        arrival_airport=segment.destination.display_code or None,
        departure_at=_local_minute(segment.departure),
        arrival_at=_local_minute(segment.arrival),
        duration_minutes=segment.duration_in_minutes,
        **extra,
    )


def _journey(leg: SkyscannerLegModel, details: dict[str, tuple[str | None, SegmentAmenities | None]] | None = None) -> Journey:
    segments = [_segment(segment, details) for segment in leg.segments]
    return Journey(
        departure_airport=segments[0].departure_airport,
        arrival_airport=segments[-1].arrival_airport,
        departure_at=_local_minute(leg.departure),
        arrival_at=_local_minute(leg.arrival),
        duration_minutes=leg.duration_in_minutes,
        stops=leg.stop_count if leg.stop_count is not None else len(segments) - 1,
        stopover_airports=[segment.arrival_airport for segment in segments[:-1]],
        segments=segments,
    )


def _priced_options(result: SkyscannerItineraryModel) -> list[SkyscannerPricingOptionModel]:
    """가격을 준 판매처 운임. 가격 없음 표시(`unpricedType`)가 있는 운임은 가격이 0 으로 와서 살 수 있는 값이 아니다."""
    return [option for option in result.pricing_options if option.unpriced_type is None]


def _cheapest_option(result: SkyscannerItineraryModel) -> SkyscannerPricingOptionModel | None:
    """대표 가격(`price`)의 판매처 운임. 운임 ID 로만 찾는다.

    대표 가격에 운임 ID 가 없으면 어느 운임인지 모르므로 None 이다. ID 가 없는 운임끼리 None == None 으로 짝지으면 다른 판매처를 대표 판매처로 낸다.
    """
    option_id = result.price.pricing_option_id if result.price else None
    if option_id is None:
        return None
    return next((option for option in result.pricing_options if option.pricing_option_id == option_id), None)


def _search_url(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, sort: SkyscannerFlightSort | None = None) -> str:
    """검색 조건의 사이트 결과 페이지 주소. `search.url` 과 항공권 `url` 이 같은 값이다.

    `sort` 를 주면 웹도 같은 순서로 열고, 직항만(`--direct`·`--stops 0`)이면 웹이 경유 필터를 직항만 켠 채로 연다.
    """
    return results_url(
        legs,
        adults=conditions.adults,
        children=conditions.children,
        infants=conditions.infants,
        cabin=conditions.cabin,
        ages=conditions.child_ages,
        nearby_origin=conditions.nearby_origin,
        nearby_destination=conditions.nearby_destination,
        sort=sort,
        prefer_directs=conditions.direct or set(conditions.stop_counts) == {0},
    )


def _shared_fields(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, sort: SkyscannerFlightSort | None = None) -> dict[str, object]:
    """검색 조건만으로 정해져 결과의 모든 항공권이 같은 값인 키. 검색마다 한 번 만든다."""
    return {
        'source': 'skyscanner',
        'url': _search_url(legs, conditions, sort),
        'trip_type': leg_trip_type(legs),
        'cabin': conditions.cabin,
    }


def _per_adult(total: int | None, conditions: SkyscannerFlightConditions) -> int | None:
    # 스카이스캐너 가격은 모든 승객 합계다. 성인 1명만 찾았을 때만 1인 요금과 같다 (나눗셈으로 만들지 않는다)
    return total if conditions.only_one_adult else None


def _route_fields(
    result: SkyscannerItineraryModel,
    *,
    legs: list[SkyscannerLeg],
    conditions: SkyscannerFlightConditions,
    shared: dict[str, object],
    details: dict[str, tuple[str | None, SegmentAmenities | None]] | None = None,
) -> dict[str, object]:
    """가격과 상관없이 항공권 자체로 정해지는 키 (ID·여정·셀프 환승)."""
    return {
        **shared,
        'id': flight_id(legs, conditions, result.id),
        'journeys': [_journey(leg, details) for leg in result.legs],
        'baggage_included': None,
        'self_transfer': result.is_self_transfer,
    }


def _price_fields(
    total: int | None,
    conditions: SkyscannerFlightConditions,
    *,
    seller_count: int,
    cheapest_seller: str | None,
) -> dict[str, object]:
    """대표 가격 키 (총액·1인 요금·판매처 수·대표 판매처)."""
    return {
        'total_price_krw': total,
        'price_per_adult_krw': _per_adult(total, conditions),
        'seller_count': seller_count,
        'cheapest_seller': cheapest_seller,
    }


def _itinerary_fields(
    result: SkyscannerItineraryModel,
    agents: dict[str, SkyscannerAgentModel],
    *,
    legs: list[SkyscannerLeg],
    conditions: SkyscannerFlightConditions,
    shared: dict[str, object],
) -> dict[str, object]:
    # 웹은 금액을 올림해 보여 준다 (결과 카드 Math.ceil, 2026-11-28 raw 323149.05 → 웹 ₩323,150)
    total = math.ceil(result.price.raw) if result.price and result.price.raw is not None else None
    cheapest = _cheapest_option(result)
    # 따로 예약하는 조합이면 판매처가 여럿이다
    sellers = [agents[agent_id].name for agent_id in cheapest.agent_ids if agent_id in agents] if cheapest else []
    return {
        **_route_fields(result, legs=legs, conditions=conditions, shared=shared),
        **_price_fields(
            total,
            conditions,
            # 한 판매처 운임은 판매처마다 하나라 가격을 준 운임 수가 판매처 수다 (ICN→BCN 203건 모두 같았다, 2026-10-11).
            # 판매처 여러 곳에서 따로 예약하는 조합은 운임 하나로 센다
            seller_count=len(_priced_options(result)),
            cheapest_seller=' + '.join(name for name in sellers if name) or None,
        ),
    }


def _has_route(result: SkyscannerItineraryModel) -> bool:
    """여정·구간이 있어 보여 줄 수 있는 항공권인지."""
    return bool(result.legs) and all(leg.segments for leg in result.legs)


def _carrier_code(segment: SkyscannerSegmentModel) -> str | None:
    return segment.marketing_carrier.display_code if segment.marketing_carrier else None


def _layover_codes(result: SkyscannerItineraryModel) -> list[str | None]:
    """항공권의 경유 공항 코드 (웹 `stop_ids`, Bootstrap 청크, 2026-12-12). 코드를 모르면 None.

    구간마다 이어진 두 비행(앞·뒤)의 앞 비행 도착 공항을 넣고, 공항을 옮겨 갈아타면(앞 도착 공항과 뒤 출발 공항의 엔티티가 다르고 두 공항이
    같은 도시에 속할 때) 뒤 출발 공항도 넣는다. 엔티티나 도시 정보가 없으면 옮겨 갈아탄다고 보지 않는다 (웹 식이 그렇다).
    """
    codes: list[str | None] = []
    for leg in result.legs:
        for before, after in zip(leg.segments, leg.segments[1:]):
            codes.append(before.destination.display_code or None)
            arrival, departure = before.destination, after.origin
            if (
                arrival.entity_id != departure.entity_id
                and arrival.parent is not None and departure.parent is not None
                and arrival.parent.entity_id is not None and arrival.parent.entity_id == departure.parent.entity_id
            ):
                codes.append(departure.display_code or None)
    return codes


def _verifiable(result: SkyscannerItineraryModel, conditions: SkyscannerFlightConditions) -> bool:
    """서버가 받지 않는 조건(직항·경유 횟수·소요시간·항공사·동맹·경유 공항 제외·출발 시각대)을 판정할 값이 응답에 있는지.

    판정할 값은 경유 수·구간 소요시간·판매 항공사 코드·판매 항공사 동맹 ID·경유 공항 코드·출발 시각이다.
    """
    if (conditions.direct or conditions.stop_counts) and any(leg.stop_count is None for leg in result.legs):
        return False
    if conditions.max_duration_minutes is not None and any(leg.duration_in_minutes is None for leg in result.legs):
        return False
    hours = conditions.leg_hours(len(result.legs))
    if any(in_hours(_local_minute(leg.departure), leg_hours) is None for leg, leg_hours in zip(result.legs, hours)):
        return False
    segments = [segment for leg in result.legs for segment in leg.segments]
    if conditions.airlines and not all(_carrier_code(segment) for segment in segments):
        return False
    # 알려진 동맹이 하나도 없어도(alliance_ids 가 비어도) 판정은 된다. 값 없음(None)과 동맹 없음(0)을 가른다
    if conditions.alliances and any(segment.marketing_carrier is None or segment.marketing_carrier.alliance_id is None for segment in segments):
        return False
    return not conditions.excluded_layovers or all(code is not None for code in _layover_codes(result))


def _matches(result: SkyscannerItineraryModel, conditions: SkyscannerFlightConditions, *, multi_city: bool, alliance_ids: frozenset[int]) -> bool:
    """직항·경유 횟수·소요시간·항공사·동맹·경유 공항 제외·출발 시각대 조건을 응답 값으로 판정한다. 판정할 값이 있는 항공권(`_verifiable`)만 넣는다.

    경유 횟수·소요시간·동맹·경유 공항은 스카이스캐너 웹 결과 화면의 필터 식과 같다 (2316 청크 모듈 2546 의 경유 수·소요시간·동맹·경유 공항 제외 식,
    Bootstrap 청크의 `stop_ids` 식, 2026-12-12 확인). 경유 횟수는 구간 가운데 경유가 가장 많은 구간으로 가리고(2회 이상은 2),
    소요시간은 다구간만 구간 합계에 건다. 동맹은 판매 항공사 하나라도 동맹이 없거나 고른 동맹이 아니면 뺀다.

    Args:
        multi_city: 다구간이면 소요시간 상한을 구간 합계에 건다.
        alliance_ids: 고른 동맹의 응답 안 ID. 고른 동맹이 응답에 없으면 비어 있어 동맹 조건이 모든 항공권을 뺀다.
    """
    if conditions.direct and any(leg.stop_count != 0 for leg in result.legs):
        return False
    if conditions.stop_counts and min(max((leg.stop_count or 0 for leg in result.legs), default=0), 2) not in conditions.stop_counts:
        return False
    limit = conditions.max_duration_minutes
    if limit is not None:
        durations = [leg.duration_in_minutes or 0 for leg in result.legs]
        if (sum(durations) if multi_city else max(durations, default=0)) > limit:
            return False
    hours = conditions.leg_hours(len(result.legs))
    if not all(in_hours(_local_minute(leg.departure), leg_hours) for leg, leg_hours in zip(result.legs, hours)):
        return False
    segments = [segment for leg in result.legs for segment in leg.segments]
    if conditions.airlines and not all(_carrier_code(segment) in conditions.airlines for segment in segments):
        return False
    # `_verifiable` 이 marketing_carrier·alliance_id 가 있는 항공권만 넣어 둔다. 동맹 없음(0)은 거짓이라 걸러진다
    if conditions.alliances and not all(
        segment.marketing_carrier is not None and segment.marketing_carrier.alliance_id and segment.marketing_carrier.alliance_id in alliance_ids
        for segment in segments
    ):
        return False
    return not any(code in conditions.excluded_layovers for code in _layover_codes(result))


def _sort_key(sort: SkyscannerFlightSort, result: SkyscannerItineraryModel) -> tuple[tuple[bool, object], ...]:
    """원본 값으로 세운다. 가격은 웹처럼 첫 판매처 운임의 올림하지 않은 원래 값(`pricing_options[0].price.amount`)으로 세우고, 세운 뒤 앞의 limit 개만 출력 모델로 바꾼다.

    결과 전부를 바꾼 뒤 세우면 큰 검색에서 낭비가 크다 (8,484건 변환 0.8초, 2026-10-11 측정).

    웹은 같은 값일 때 2·3차 기준으로 순서를 정한다 (웹 번들 2963 청크 모듈 36545 의 lodash sortBy, 2026-11-28 다시 확인: 가격 키는 반올림하지 않은 원래 값).
    가격순은 [가격, 소요시간, 가는 편 출발], 소요시간순은 [소요시간, 가격, 가는 편 출발],
    출발시각순은 [가는 편 출발, 가격, 소요시간] 이고, 값이 없으면 그 기준에서 맨 뒤다 (웹은 Infinity).
    추천순(웹 기본 순서)은 [추천 점수가 큰 순, 가격, 소요시간, 가는 편 출발] 이고 점수가 없으면 맨 뒤다 (웹 2316 청크 모듈 36545, 2026-12-12 다시 확인).
    오는편출발시각순은 [마지막 구간 출발, 가격, 소요시간] 이고 왕복에만 쓴다 (웹 정렬 메뉴도 왕복에만 있다).
    다구간의 출발시각순은 웹에 없지만 사용자가 고른 정렬이라 첫 구간 출발 기준으로 허용한다.
    """
    # 웹 가격 키는 대표 가격(price.raw)이 아니라 첫 판매처 운임 금액이다 (모듈 77332 `wn`, 없으면 Infinity). 실측 172건은 둘이 모두 같았지만
    # (2026-11-28 ICN→NRT), 서버가 첫 줄에 다른 운임을 주면 갈린다. 가격을 주지 않은 운임(unpricedType, 금액 0)은 가격 없음으로 본다
    first = result.pricing_options[0] if result.pricing_options else None
    price = first.price.amount if first is not None and first.price is not None and not first.unpriced_type else None
    durations = [leg.duration_in_minutes for leg in result.legs]
    duration = None if not durations or any(d is None for d in durations) else sum(d or 0 for d in durations)
    departure = _local_minute(result.legs[0].departure) if result.legs else None
    price_key = (price is None, price if price is not None else 0.0)
    duration_key = (duration is None, duration or 0)
    departure_key = (departure is None, departure or '')
    if sort == '추천':
        score_key = (result.score is None, -(result.score or 0.0))
        return score_key, price_key, duration_key, departure_key
    if sort == '오는편출발시각':
        returning = _local_minute(result.legs[-1].departure) if result.legs else None
        return (returning is None, returning or ''), price_key, duration_key
    if sort == '출발시각':
        return departure_key, price_key, duration_key
    if sort == '소요시간':
        return duration_key, price_key, departure_key
    return price_key, duration_key, departure_key


def _reject_nearby_multi_city(legs: list[SkyscannerLeg], conditions: SkyscannerFlightConditions, hint: str) -> None:
    """다구간에 주변 공항 조건이 붙었으면 막는다. 웹 다구간 주소에는 주변 공항 매개변수가 없다.

    검색(`search_flights`)과 상세(`get_flight`, 손으로 고친 ID 의 `n` 칸)가 함께 쓴다.

    Raises:
        BaenggipyoError: 다구간인데 주변 공항이 켜졌을 때 (`INVALID_ARGUMENT`).
    """
    if (conditions.nearby_origin or conditions.nearby_destination) and leg_trip_type(legs) == '다구간':
        raise BaenggipyoError(code='INVALID_ARGUMENT', message='주변 공항 포함은 편도·왕복 검색에만 씁니다', hint=hint)


def _differs_from_search(itinerary: SkyscannerItinerary, legs: list[SkyscannerLeg]) -> bool:
    """여정의 출발·도착 공항이 검색 구간의 공항과 다른지. 도시로 검색한 쪽과 공항 코드를 모르는 쪽은 견주지 않는다."""
    for journey, leg in zip(itinerary.journeys, legs):
        if leg.origin.type == 'airport' and journey.departure_airport and journey.departure_airport != leg.origin.code:
            return True
        if leg.destination.type == 'airport' and journey.arrival_airport and journey.arrival_airport != leg.destination.code:
            return True
    return False


def _name_key(name: str | None) -> str:
    """동맹 이름 열쇠: 소문자로 바꾸고 영문자 아닌 글자를 지운다 ("Star Alliance" → `staralliance`)."""
    return re.sub(r'[^a-z]', '', (name or '').lower())


def _alliance_ids(
    alliances: list[SkyscannerAllianceModel] | None,
    chosen: list[SkyscannerAlliance],
) -> tuple[frozenset[int], list[SkyscannerAlliance]]:
    """고른 동맹의 응답 안 ID 와, 응답 동맹 목록에 없는 고른 동맹. 응답에 없는 동맹은 웹도 고를 수 없다."""
    ids: set[int] = set()
    missing: list[SkyscannerAlliance] = []
    for alliance in chosen:
        found = [item.id for item in alliances or [] if item.id is not None and _name_key(item.name) == ALLIANCE_NAME_KEYS[alliance]]
        if found:
            ids.update(found)
        else:
            missing.append(alliance)
    return frozenset(ids), missing


def _stop_prices(stats: SkyscannerFilterStatsModel | None) -> list[SkyscannerStopPrice] | None:
    """경유 횟수별 최저가 (직항·1회·2회 이상 순). 그런 항공권이 없는 칸은 넣지 않고, 응답에 없거나 칸이 하나라도 빠지면 None(모름).

    그런 항공권이 있는지는 웹처럼 `isPresent` 로만 가른다. 웹은 `disabled: !stopPrices.direct.isPresent` 라 `isPresent` 가 없어도(undefined)
    고를 수 없는 칸(없음)으로 두고, 세 칸이 늘 있다고 보고 읽어 칸이 빠지면 그 식에서 오류가 난다 (Bootstrap 청크의 `filterStats` → `filter_hints`
    변환, 2026-12-12 번들). 그래서 `isPresent` 가 참인 칸만 줄을 두고, 칸이 빠지면 없다고 단정하지 않고 전체를 None 으로 낸다 (리뷰 수정
    2026-12-15: 전에는 `isPresent` 없는 칸을 있음으로, 빠진 칸을 없음으로 냈다). 있다고 했는데 가격이 없거나 0 이하면 줄은 두고 금액을
    None(모름)으로 낸다. 실측 응답 5개는 세 칸 모두 `isPresent: true` 와 가격이 왔다.

    스카이스캐너가 준 값이다. 2026-12-12 실측 응답 5개에서 `stopPrices.*.rawPrice` 는 그 칸(구간 가운데 경유가 가장 많은 구간 기준)의 항공권
    대표 가격(`price.raw`) 최솟값과 같았고 (성인 2·아이 1 검색에서도 같아 모든 승객 합계다), 서버가 만든 표시 문자열은 올림이었다
    (`rawMinPrice` 753710.25 → `₩753,711`). 그래서 항공권 가격과 같게 올림한다.
    """
    prices = stats.stop_prices if stats else None
    if prices is None or prices.direct is None or prices.one is None or prices.two_or_more is None:
        return None
    # 0 이하는 가격 없음이다 (이 API 는 가격 없는 운임을 0 으로 준다). 웹도 `rawPrice > 0` 일 때만 가격을 그리고 아니면 줄은 둔 채 "없음" 이라 쓴다
    # (FlightsDayView 모듈 19418 `K`, 고를 수 있는지는 `isPresent` 만 본다. 2026-12-12 번들, 리뷰 수정 2026-12-12)
    return [
        SkyscannerStopPrice(stops=stops, min_total_price_krw=math.ceil(cell.raw_price) if cell.raw_price is not None and cell.raw_price > 0 else None)
        for stops, cell in ((0, prices.direct), (1, prices.one), (2, prices.two_or_more))
        if cell.is_present
    ]


def search_flights(
    client: SkyscannerClient,
    legs: list[SkyscannerLeg],
    *,
    conditions: SkyscannerFlightConditions | None = None,
    sort: SkyscannerFlightSort = '가격',
    limit: int = DEFAULT_LIMIT,
) -> SkyscannerFlightSearchResult:
    """편도·왕복·다구간 항공권을 찾는다 (검색 1회 + 폴링, 보통 10~25초).

    스카이스캐너는 폴링이 끝난 결과를 한 번에 주고 직항·경유 횟수·소요시간·항공사·동맹·경유 공항 제외·출발 시각대 조건을 받지 않는다. 그래서 받은 결과에서
    조건을 거르고(스카이스캐너 웹 결과 화면의 필터와 같은 기준), 정한 순서로 세운 뒤 자른다 (서버 필터 없는 대체 조회).
    기본 정렬은 가격순이다 (웹 기본 순서는 `추천`).
    """
    conditions = conditions or SkyscannerFlightConditions()
    _reject_nearby_multi_city(legs, conditions, '--nearby-origin·--nearby-destination 을 빼거나 편도·왕복으로 찾으세요')
    if sort == '오는편출발시각' and leg_trip_type(legs) != '왕복':
        raise BaenggipyoError(code='INVALID_ARGUMENT', message='오는 편 정렬은 왕복에만 씁니다', hint='--sort 를 바꾸거나 --return 으로 왕복을 찾으세요')
    # 엔티티 ID 는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (flight 는 ID 에서 만들어 입력 오류가 맞으니 감싸지 않는다)
    with built_from_response('스카이스캐너 항공권 검색'):
        payload = _search_payload(legs, conditions)
    response, completed, stopped, _ = run_search(client, payload)
    found = response.itineraries.results if response.itineraries else []
    agents = {agent.id: agent for agent in response.itineraries.agents} if response.itineraries else {}
    routed = [result for result in found if _has_route(result)]
    # 판매처 운임이 모두 가격 없음(unpricedType, 0원)이면 살 수 있는 가격이 없다. 가격순 맨 앞에 0원으로 오지 않게 뺀다
    # (ICN→BCN 203건 중 0건, 2026-10-11. 일부 운임만 가격 없음인 항공권은 36건)
    priced = [result for result in routed if _priced_options(result)]
    multi_city = leg_trip_type(legs) == '다구간'
    alliance_ids, missing_alliances = _alliance_ids(response.itineraries.alliances if response.itineraries else None, conditions.alliances)
    verifiable = [result for result in priced if _verifiable(result, conditions)]
    matched = sorted(
        (result for result in verifiable if _matches(result, conditions, multi_city=multi_city, alliance_ids=alliance_ids)),
        key=lambda result: _sort_key(sort, result),
    )
    notes = []
    if not completed:
        notes.append(f'{stopped_early(stopped)} 받은 데까지만 보여 줍니다. 더 싼 항공권이 빠졌을 수 있습니다')
    if len(routed) < len(found):
        notes.append(f'여정 정보가 응답에 없는 항공권 {len(found) - len(routed)}개는 뺐습니다')
    if len(priced) < len(routed):
        notes.append(f'판매처 운임이 모두 가격 없음으로 온 항공권 {len(routed) - len(priced)}개는 뺐습니다')
    filters = [
        label for label, on in (
            ('직항', conditions.direct),
            ('항공사', bool(conditions.airlines)),
            ('출발 시각', conditions.depart_hours is not None or conditions.return_hours is not None),
            ('경유 횟수', bool(conditions.stop_counts)),
            ('소요시간', conditions.max_duration_minutes is not None),
            ('동맹', bool(conditions.alliances)),
            ('경유 공항 제외', bool(conditions.excluded_layovers)),
        ) if on
    ]
    # 리뷰 오탐 (2026-12-12): --exclude-layover 에 도시 코드(TYO)를 주면 아무것도 빠지지 않는데 "걸렀습니다" 로 읽힌다는 지적. 남은 수가 받은 수와 같아
    # 빠진 것이 없음이 그대로 보이고, help 가 도시 코드는 아무것도 빼지 않는다고 적었다. 맞는 공항이어도 이 검색에 안 나오는 코드와 출력이 같아 따로 가를 수 없다
    if filters:
        notes.append(f"{'·'.join(filters)} 조건은 스카이스캐너가 받지 않아 받은 {len(found)}개에서 걸렀습니다 ({len(matched)}개 남음)")
    # 조건이 없으면 `_verifiable` 이 늘 참이라 여기 오면 filters 가 있고 바로 위 "걸렀습니다" 안내가 먼저 붙는다
    if len(verifiable) < len(priced):
        notes.append(f"{'·'.join(filters)} 여부를 판정할 값(경유 수·소요시간·판매 항공사·동맹·출발 시각·경유 공항)이 응답에 없는 항공권 {len(priced) - len(verifiable)}개도 뺐습니다")
    # 동맹 목록 키가 없어도 빈 목록과 같이 "그 동맹 항공사가 없다" 로 본다. 웹도 `alliances||[]` 로 둘을 같게 다루고 보일 동맹이 없으면
    # 동맹 칩 줄을 그리지 않는다 (Bootstrap 모듈 11962·FlightsDayView 모듈 20628 `zl`, 2026-12-12 번들. 리뷰 수정 2026-12-15:
    # 전에는 키 없음을 "판정하지 못했습니다" 로 따로 알렸다)
    if missing_alliances:
        names = '·'.join(missing_alliances)
        # 동맹 목록은 마지막 폴링 응답의 값이라 덜 끝났으면 받은 데까지의 목록이다. 그때 "없습니다" 로 단정하지 않는다
        # (리뷰 수정 2026-12-15, min_prices_by_stops 를 덜 끝나면 null 로 내는 것과 같은 까닭)
        scope = '이 검색 결과에' if completed else '받은 데까지의 결과에는'
        notes.append(f'스카이스캐너 응답의 동맹 목록에 {names}{particle(missing_alliances[-1], "이/가")} 없습니다 ({scope} 그 동맹 항공사가 없습니다)')
    if len(matched) > limit:
        notes.append(f'조건에 맞는 항공권 {len(matched)}개 중 앞의 {limit}개만 보여 줍니다 (--limit 최대 {MAX_LIMIT})')
    if not conditions.only_one_adult:
        notes.append('스카이스캐너는 모든 승객 합계만 주므로 price_per_adult_krw 는 null 입니다')
    summary = SkyscannerSearchSummary(
        trip_type=leg_trip_type(legs),
        legs=[SearchLeg(origin=leg.origin.code, destination=leg.destination.code, date=leg.date) for leg in legs],
        cabin=conditions.cabin,
        adults=conditions.adults,
        children=conditions.children,
        infants=conditions.infants,
        direct=conditions.direct,
        total_count=len(found),
        sort=sort,
        stop_counts=conditions.stop_counts,
        max_duration_minutes=conditions.max_duration_minutes,
        alliances=conditions.alliances,
        excluded_layovers=conditions.excluded_layovers,
        min_prices_by_stops=_stop_prices(response.itineraries.filter_stats if response.itineraries else None) if completed else None,
        child_ages=conditions.child_ages,
        nearby_origin=conditions.nearby_origin,
        nearby_destination=conditions.nearby_destination,
        url=_search_url(legs, conditions, sort),
    )
    shared = _shared_fields(legs, conditions, sort)
    shown = [
        SkyscannerItinerary.model_validate(_itinerary_fields(result, agents, legs=legs, conditions=conditions, shared=shared))
        for result in matched[:limit]
    ]
    if conditions.nearby_origin or conditions.nearby_destination:
        different = sum(1 for itinerary in shown if _differs_from_search(itinerary, legs))
        check_airports = 'journeys 의 공항 코드를 확인하세요'
        if different:
            notes.append(f'주변 공항 포함으로 찾아 출발·도착 공항이 검색한 공항과 다른 항공권 {different}개가 섞여 있습니다. {check_airports}')
        # 도시로 검색한 쪽은 그 도시의 공항 목록을 몰라 견줄 기준이 없다. 그 도시 밖 공항이 올 수 있어 알린다
        # (2026-12-12 서울→도쿄 + 주변 공항: 인천→이바라키(IBR)가 왔고, 주변 공항을 끈 같은 검색 앞 50건에는 IBR 이 없었다)
        city_sides = [
            label for label, on, place in (
                ('출발지', conditions.nearby_origin, legs[0].origin),
                ('도착지', conditions.nearby_destination, legs[0].destination),
            ) if on and place.type != 'airport'
        ]
        if city_sides:
            # 위 안내가 이미 붙었으면 같은 행동 문장을 되풀이하지 않는다
            tail = '' if different else f'. {check_airports}'
            notes.append(f"{'·'.join(city_sides)}를 도시로 검색해 주변 공항 항공권이 섞였는지 가리지 못합니다 (그 도시 밖의 공항이 올 수 있습니다){tail}")
    self_transfers = sum(1 for itinerary in shown if itinerary.self_transfer)
    if self_transfers:
        notes.append(f'self_transfer 가 true 인 항공권 {self_transfers}개는 {SELF_TRANSFER_WARNING}')
    return SkyscannerFlightSearchResult(search=summary, returned=len(shown), itineraries=shown, notes=notes)


def _deeplink(url: str | None) -> str | None:
    # 예약 딥링크는 사이트 기준 상대 경로로 온다 (실측 4,693개 모두, 2026-10-11). 절대 주소로 오면 그대로 쓴다
    if not url:
        return None
    return url if url.startswith(('https://', 'http://')) else f'{SITE_URL}{url}'


def _part_label(result: SkyscannerItineraryModel, segment_ids: list[str]) -> str:
    """예약 단위가 사는 구간 (`PUS→FUK`). 구간 ID 를 찾지 못하면 '일부 구간'."""
    def place(point: SkyscannerSegmentPlaceModel) -> str:
        # 공항 코드를 모르면 이름, 그것도 모르면 '?' 다. f-string 에 None 을 넣으면 'None→None' 이 나온다
        return point.display_code or point.name or '?'

    segments = {segment.id: segment for leg in result.legs for segment in leg.segments if segment.id}
    routes = [
        f'{place(segments[segment_id].origin)}→{place(segments[segment_id].destination)}'
        for segment_id in segment_ids if segment_id in segments
    ]
    return ', '.join(routes) or '일부 구간'


def _read_sonar_price(price: SkyscannerSonarPriceModel | None) -> tuple[int | None, bool]:
    """sonar 금액을 원 정수로 읽는다 (환율을 추측하지 않는다).

    Returns:
        tuple[원 정수 또는 None, 읽을 수 없음 여부]: 가격이 없거나(`price`·`amount` 가 None·빈 글자) 0 이하면 통화·단위와 상관없이
            (None, False) 다 (가격 없음). 가격이 있는데 KRW·`UNIT_CENTI` 가 아니거나 정수 값으로 읽히지 않으면 (None, True) 다 (읽을 수 없음).
            글자는 소수로 읽어 0 이하인지 먼저 본다 (`"0.00"` 도 가격 없음, `"100.00"` 은 100. 리뷰 수정 2026-11-30: `int()` 로 읽어 `"0.00"` 이
            '읽을 수 없음' 이 되면 매진이 PARSE_ERROR 가 됐다).

    0 은 통화·단위를 보기 전에 가격 없음이다 (리뷰 수정 2026-11-30: 통화가 빈 0 을 '읽을 수 없음' 으로 봐 매진이 PARSE_ERROR 가 됐다). 웹 상세 패널도 금액이 0·없음이면 항공사 운임은 거르고(DetailsPanel-Acorn `On = e => e.isAirline && !e.price.amount`)
    여행사 운임은 가격 칸을 비운다(224 청크 `$a` 의 `total: !!e ? … : ""`, 2026-11-29). 실측 운임 26개에는 0 이 없었다.

    웹은 금액을 올림해 보여 준다. 상세 패널도 결과 카드와 같은 식이다: sonar 금액을 `Number(amount)/100` 으로 나누기만 해 두고(Bootstrap 청크 모듈 23924 `up`)
    판매처 행 가격을 4695 청크 formatCurrency(`Math.ceil`)로 그린다 (224 청크 모듈 71926 `$a`, 2026-11-29). centi 를 100 으로 나눌 때 부동소수 오차가
    끼지 않게 정수 나눗셈으로 올린다.
    """
    amount = None if price is None else price.amount
    if isinstance(amount, str):
        amount = amount.strip()
    if amount is None or amount == '':
        return None, False
    if isinstance(amount, float):
        return None, amount > 0
    try:
        value = Decimal(amount)
    except InvalidOperation:
        return None, True
    if not value.is_finite():
        return None, True
    if value <= 0:
        return None, False
    if value != value.to_integral_value():
        return None, True
    centi = int(value)
    if price is None or price.currency_code != SONAR_CURRENCY or price.unit != SONAR_PRICE_UNIT:
        return None, True
    return -(-centi // 100), False


def _sonar_stopped_note(stopped: BaenggipyoError | httpx.HTTPError | None) -> str:
    """판매처 가격 갱신(폴링)이 끝나기 전에 멈춘 까닭 (`notes` 문구). 요청 제한에 걸렸으면 언제 풀리는지 넣는다."""
    if stopped is None:
        return f'스카이스캐너 판매처 가격 갱신이 끝나기 전에(시간 상한 {SONAR_POLL_SECONDS:g}초) 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다'
    # RateLimitedError 가 BaenggipyoError 의 하위라 먼저 본다
    if isinstance(stopped, RateLimitedError):
        return f"스카이스캐너 판매처 가격 갱신이 끝나기 전에 요청 제한에 걸려({stopped.details['retry_after_seconds']}초 뒤 풀림) 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다"
    if isinstance(stopped, BaenggipyoError):
        return '스카이스캐너 판매처 가격 응답에 세션 ID 가 없어 갱신을 이어서 묻지 못하고 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다'
    return '스카이스캐너 판매처 가격 갱신 요청이 실패해 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다'


def _sonar_payload(
    legs: list[SkyscannerLeg],
    conditions: SkyscannerFlightConditions,
    itinerary_id: str,
    session_id: str | None,
) -> SkyscannerSonarItineraryDetailsV3RequestPayloadModel:
    """sonar 상세 요청 본문. 구간은 웹처럼 검색한 구간의 엔티티로 보낸다.

    주변 공항을 켠 검색에서는 찾은 항공권이 검색한 공항이 아니라 주변 공항(예: 검색 ICN→NRT 의 GMP→HND)일 수 있다. 웹 상세 패널은 그래도 검색 구간의
    엔티티를 보내고 구간마다 검색의 주변 공항 켬 여부(`addAlternativeOrigins`·`addAlternativeDestinations`)를 붙인다 (5980 조각의 구간 변환 `c` 와 셀렉터 `es`,
    2026-12-12). 이 두 표시 없이 검색 공항만 보내면 폴링이 404(`Itinerary not found in state`)였고, 표시를 붙이면 판매처가 왔다
    (2026-12-12·13 실측: 편도 양쪽 켬 17곳, 왕복 16곳, 도시 검색 17곳, 출발 쪽만 켬 12곳. 항공권의 실제 공항 엔티티를 보내도 같은 판매처·가격이 왔다).
    주변 공항을 끈 검색은 두 표시를 보내지 않아 지금까지의 요청과 같다.
    """
    nearby = conditions.nearby_origin or conditions.nearby_destination
    return SkyscannerSonarItineraryDetailsV3RequestPayloadModel(
        itinerary_id=itinerary_id,
        search_session_id=session_id or None,
        search_request_details=SkyscannerSonarSearchRequestDetailsModel(
            adults=conditions.adults,
            child_ages=passenger_ages(conditions.children, conditions.infants, conditions.child_ages),
            cabin_class=CABIN_CLASS_BY_LABEL[conditions.cabin],
            legs=[
                SkyscannerSonarLegModel(
                    origin_entity_id=leg.origin.entity_id,
                    add_alternative_origins=conditions.nearby_origin if nearby else None,
                    destination_entity_id=leg.destination.entity_id,
                    add_alternative_destinations=conditions.nearby_destination if nearby else None,
                    date=SkyscannerSonarDateModel(year=int(leg.date[:4]), month=int(leg.date[5:7]), day=int(leg.date[8:])),
                )
                for leg in legs
            ],
        ),
    )


def _has_sonar_options(sonar: SkyscannerSonarItineraryDetailsV3ResponseModel) -> bool:
    """응답이 판매처 운임 목록을 비지 않게 담고 있는지 (가격이 있는지는 `_sonar_offers` 가 가른다)."""
    return sonar.itinerary is not None and bool(sonar.itinerary.pricing_options)


def _has_sonar_legs(sonar: SkyscannerSonarItineraryDetailsV3ResponseModel) -> bool:
    """응답이 구간 정보(`itinerary.legs`)를 비지 않게 담고 있는지."""
    return sonar.itinerary is not None and bool(sonar.itinerary.legs)


def _run_sonar(
    client: SkyscannerClient,
    legs: list[SkyscannerLeg],
    conditions: SkyscannerFlightConditions,
    itinerary_id: str,
    session_id: str | None,
    value: str,
) -> tuple[SkyscannerSonarItineraryDetailsV3ResponseModel, bool, BaenggipyoError | httpx.HTTPError | None, SkyscannerSonarItineraryDetailsV3ResponseModel | None]:
    """항공권의 판매처 운임을 웹 상세 화면처럼 받는다 (상세 1회 + 완료 표시가 올 때까지 폴링).

    첫 상세 요청이 실패하거나 요청 제한에 걸리면 받은 것이 없어 에러로 올린다. 폴링이 요청 제한(슬롯이 시간 상한 안에 없는 경우 포함)에 걸리거나
    요청이 실패하거나 시간 상한(`SONAR_POLL_SECONDS`)에 닿으면 그때까지 받은 응답을 돌려준다. 폴링 응답이 `bookingSessionId` 를 빠뜨려도 처음 받은 값으로
    계속 묻고, 한 번도 받지 못했으면 더 묻지 못해 `PARSE_ERROR` 를 멈춘 까닭으로 돌려준다. 응답은 마지막 응답이 아니라 마지막으로 판매처 운임 목록이 비지 않은
    응답이다 (한 번도 없으면 마지막 응답). `itinerary` 를 한 번도 받지 못한 채 null 이 `SONAR_MISSING_RESPONSES` 번 이어지면 더 묻지 않고
    `SearchIncompleteError` 를 멈춘 까닭으로 돌려준다 (완료가 아니다). 없는 ID 로 부르면 서버가 `pollingCompleted` 없이 null 만 이어 줘 시간 상한까지 돌기 때문에
    세 번에 끊고, radar 에서 찾았어도 sonar 가 항공권을 주지 않을 수 있어 매진으로 단정하지 않는다
    (`itinerary` 를 한 번이라도 받았으면 항공권은 있으니 뒤의 null 은 세지 않고 완료 표시나 시간 상한까지 계속 묻는다).

    Args:
        value: 사용자가 넣은 항공권 ID (에러 문구에 쓴다. `itinerary_id` 는 내부 ID 라 쓰지 않는다).

    Returns:
        tuple[응답, 완료 여부, 멈춘 까닭, 구간 응답]: 구간 응답은 `itinerary.legs` 가 비지 않은 마지막 응답이다 (기종·기내 정보를 읽는다. 운임이 든 응답이 구간을 비워도
            앞 응답에서 읽도록 따로 든다. 한 번도 없으면 None). 멈춘 까닭은 요청 제한(`RateLimitedError`), 세션 ID 없음(`PARSE_ERROR`), `itinerary` null 만 이어짐(`SearchIncompleteError`),
            폴링 요청 실패(`httpx.HTTPError`, 서버 오류 재시도 끝·전송 오류)일 때 있고, 시간 상한에 닿았거나 끝까지 받았으면 None 이다.
    """
    # 앞 응답의 값(세션 ID)으로 만드는 요청이라 검증 실패는 입력 오류(INVALID_ARGUMENT)가 아니다
    with built_from_response('스카이스캐너 판매처 가격 조회'):
        payload = _sonar_payload(legs, conditions, itinerary_id, session_id)
    response = client.run_request_sonar_itinerary_details_v3(payload)
    # 리뷰 수정 (2026-11-29): 뒤 응답이 null·빈 운임이어도 받은 운임을 버리지 않는다 (review-checklist correctness-1). 완료 여부·멈춘 까닭은 마지막 응답·상황으로 정한다
    # 운임 목록이 비지 않은 새 응답은 그 운임이 모두 가격 없음이어도 이긴다 (같은 판매처 목록에 대한 서버의 새 판단으로 본다. 가격 있음 판정은 `_sonar_offers` 한 곳에만 둔다)
    kept = response if _has_sonar_options(response) else None
    legged = response if _has_sonar_legs(response) else None
    seen_itinerary = response.itinerary is not None
    # 시간은 첫 응답을 받은 뒤부터 잰다. 요청 제한 훅이 첫 요청 앞에서 슬롯을 기다린 시간이 폴링 시간을 깎지 않게 한다
    started = time.monotonic()
    booking_session_id: str | None = None
    missing = 0
    polls = 0
    while not response.polling_completed:
        # `itinerary` 를 받은 적이 없을 때만 null 이 이어진 수를 센다
        missing = 0 if seen_itinerary or response.itinerary is not None else missing + 1
        if missing >= SONAR_MISSING_RESPONSES:
            return kept or response, False, SearchIncompleteError('skyscanner', value, 'naver', stage=SONAR_STAGE, why=SONAR_MISSING_WHY), legged
        booking_session_id = response.booking_session_id or booking_session_id
        if not booking_session_id:
            return kept or response, False, BaenggipyoError(
                code='PARSE_ERROR',
                message='스카이스캐너 판매처 가격 응답에 세션 ID 가 없어 갱신을 이어서 묻지 못했습니다',
                hint='비공식 API 응답 형식이 바뀌었을 수 있습니다. 다른 소스를 쓰세요',
                details={'reason': 'SESSION_ID_MISSING'},
            ), legged
        wait = poll_wait_seconds(polls)
        if time.monotonic() - started + wait > SONAR_POLL_SECONDS:
            return kept or response, False, None, legged
        time.sleep(wait)
        # 슬롯은 시간 상한 안의 것만 잡는다 (`run_search` 와 같은 판정). 받은 응답을 잃지 않으려고 폴링 요청 전에 예약한다
        try:
            client.rate_limiter.reserve_ahead(within=max(0.0, SONAR_POLL_SECONDS - (time.monotonic() - started)))
        except RateLimitedError as exc:
            return kept or response, False, exc, legged
        with built_from_response('스카이스캐너 판매처 가격 폴링'):
            poll = SkyscannerSonarItineraryDetailsPollV3RequestPayloadModel(itinerary_id=itinerary_id, booking_session_id=booking_session_id)
        polls += 1
        # 리뷰 오탐 (2026-11-29): 폴링 하나가 요청 시간 상한을 넘어 재시도되면 40초를 넘길 수 있지만 출력은 맞다. 상한은 요청을 보내기 전에만 본다(radar 폴링과 같다).
        # 재시도가 다 실패하면 아래에서 받은 운임을 그대로 내고 '갱신 요청이 실패해 멈춤' 을 알린다
        # 응답을 들고 있어 폴링이 실패해도 앞에서 받은 운임을 잃지 않는다
        try:
            response = client.run_request_sonar_itinerary_details_poll_v3(poll)
        except (RateLimitedError, httpx.HTTPError) as exc:
            return kept or response, False, exc, legged
        seen_itinerary = seen_itinerary or response.itinerary is not None
        if _has_sonar_options(response):
            kept = response
        if _has_sonar_legs(response):
            legged = response
    return kept or response, True, None, legged


def _sonar_offers(
    result: SkyscannerItineraryModel,
    sonar: SkyscannerSonarItineraryDetailsV3ResponseModel,
    conditions: SkyscannerFlightConditions,
) -> tuple[list[tuple[int, list[SkyscannerOffer], tuple[str, ...] | None]], int, int, int]:
    """sonar 판매처 운임별 (운임 합계, `offers` 줄 묶음, 판매처 열쇠)를 원래 판매처 운임 → 연결 운임(`linkedItinerary`) 순으로, 각 묶음 안은 sonar 가 준 순서대로, 뺀 운임 수(읽을 수 없음 + 가격 없음), 그 가운데 읽을 수 없는 운임 수, 가격 확인 중인 운임 수.

    판매처 열쇠는 예약 단위마다 `agent.id`(없으면 `agent.name`)를 모은 튜플이다 (조합은 튜플 하나라 하나로 센다). 예약 단위 하나라도 열쇠가 없으면 `None` 이다.

    연결 운임(공동운항편을 다른 편명으로 파는 운임)은 웹 상세 패널처럼 원래 판매처 운임 뒤에 둔다 (DetailsPanel 청크 `[...Ee, ...Te]`·DetailsPanel-Acorn 청크
    `q = e => !e.linked_itinerary`, 2026-11-30). 각 묶음 안은 다시 세우지 않고 sonar `pricingOptions` 순서 그대로다. 웹 상세 패널도 다시 정렬하지 않고
    이 순서로 그린다 (Bootstrap `mapSonarV3PricingOptions` 와 284 청크 모듈 95903 은 거르고 바꾸기만 한다, 2026-11-29 번들. 리뷰 수정 2026-11-30: 올림한
    원과 '조합은 뒤' 로 다시 세워 동점일 때 웹과 순서가 달랐다). 실측 응답 6개 운임 75개는 모두 금액 오름차순이었고 조합도 금액 자리에 왔다. 그래서 첫 묶음
    (대표 가격 `total_price_krw`·`cheapest_seller`)은 웹 맨 윗줄과 같은 원래 판매처 첫 운임이고(실측에서는 가장 싼 운임), 모두 연결 운임일 때만 첫 연결 운임이다.
    판매처 여러 곳에서 따로 예약하는 조합도 그 자리에 둔다. 조합은 예약 단위마다 한 줄이다
    (판매처·가격·링크가 단위마다 따로다. 한 줄로 내면 다른 구간의 예약 링크가 빠진다). 그래서 운임 하나가 여러 줄일 수 있고, `--limit` 은 줄이 아니라
    이 묶음으로 세어 조합의 줄을 가르지 않는다 (한 줄만 남으면 나머지 구간을 예약할 수 없다).

    가격 없음이거나 읽을 수 없는 운임은 뺀다. radar 의 `unpricedType` 규칙을 옮긴 것이라 sonar 의 가격 없음 운임이 실제로 어떤 모양인지는 아직 보지 못했다
    (78개 운임 모두 `UNPRICED_TYPE_UNSPECIFIED` 라 가격 있음이었다, 2026-11-29). 한 운임 안에서 먼저 걸리는 것으로 센다:
    ① `unpricedType` 이 있고 `UNPRICED_TYPE_UNSPECIFIED` 가 아니면 가격 없음, ② 예약 단위(`pricingItems`)가 None·빈 목록이면 가격 없음 (웹도 예약 단위가 없는 운임은
    보여 주지 않는다), ③ 운임 합계 가격을 읽을 수 없으면(`_read_sonar_price`) 읽을 수 없음, 가격 없음(None·0 이하)이면 가격 없음,
    ④ 조합이면 예약 단위 가격 중 하나라도 읽을 수 없으면 읽을 수 없음, 아니고 하나라도 가격 없음이면 가격 없음 (조합 전체). 단일 운임의 예약 단위 가격은 보지 않는다.
    가격 확인 중은 `updateStatus` 가 `UPDATE_STATUS_PENDING` 인 운임이다 (가격 있는 운임 가운데, 운임 단위로 센다). sonar 는 값이 없을 때도 기본값
    `UPDATE_STATUS_UNSPECIFIED` 를 보낼 수 있어(같은 응답의 `unpricedType` 이 그렇게 온다) CURRENT 가 아닌 값을 모두 세면 틀린 안내가 나간다 (리뷰 수정 2026-11-30).
    """
    def offer(item: SkyscannerSonarPricingItemModel, total: int, fare_name: str | None = None) -> SkyscannerOffer:
        agent = item.agent
        # 웹은 평점과 후기 수가 모두 있을 때만(`!!rating && !!feedback_count`) 별점을 그리고, 아니면 "평점이 충분하지 않음" 을 쓴다
        # (4552 조각 `gt`·1403 조각 `b`·2316 조각 모듈 10618, 2026-12-12). 그래서 평점이 0·없음이거나 후기 수가 0·없음이면 평점을 null 로 낸다
        rating = agent.rating if agent else None
        return SkyscannerOffer(
            seller=agent.name if agent else None,
            seller_type=('항공사' if agent.carrier else '여행사') if agent and agent.carrier is not None else None,
            total_price_krw=total,
            price_per_adult_krw=_per_adult(total, conditions),
            fare_name=fare_name,
            url=_deeplink(item.uri),
            seller_rating=rating.value if rating is not None and rating.value and rating.count else None,
            seller_review_count=rating.count if rating is not None else None,
        )

    groups: list[tuple[bool, int, list[SkyscannerOffer], tuple[str, ...] | None]] = []
    unpriced = 0
    unreadable = 0
    pending = 0
    # 리뷰 오탐 (2026-11-30): 응답의 `itinerary.id` 를 요청 ID 와 맞춰 보지 않아도 다른 항공권의 운임을 내지 않는다. sonar 응답은 항공권을
    # `itinerary` 하나로만 담고, 연결 항공권(`enableLinkedItineraries`)은 다른 itinerary 가 아니라 이 `pricingOptions` 안의 운임에 `linkedItinerary`
    # 표시로 온다 (웹 Bootstrap 청크 mapSonarV3PricingOptions). 판매처 여러 곳 조합도 이 목록 안의 운임 하나다. 웹도 응답을 `itinerary.id` 키로 저장해
    # 요청 ID 로 꺼낼 뿐 맞춰 보는 단계가 없다 (Bootstrap `Le=(e,t)=>e.byId[t]`). 실측 응답 35개 모두 요청 ID 와 같았다
    # `pending` 은 돌려받은 응답의 `updateStatus` 로 센다. 완료 응답보다 앞선 응답의 값일 수 있지만 그 운임에 대해 받은 마지막 상태라 사실대로다
    for option in (sonar.itinerary.pricing_options or []) if sonar.itinerary else []:
        items = option.pricing_items or []
        if (option.unpriced_type not in (None, SONAR_PRICED)) or not items:
            unpriced += 1
            continue
        total, total_unreadable = _read_sonar_price(option.price)
        if total_unreadable:
            unpriced += 1
            unreadable += 1
            continue
        if total is None:
            unpriced += 1
            continue
        if len(items) == 1:
            rows = [offer(items[0], total)]
        else:
            item_reads = [_read_sonar_price(item.price) for item in items]
            item_totals = [item_total for item_total, _ in item_reads]
            if any(item_unreadable for _, item_unreadable in item_reads):
                unpriced += 1
                unreadable += 1
                continue
            if any(item_total is None for item_total in item_totals):
                unpriced += 1
                continue
            names = [(item.agent.name if item.agent else None) or '다른 판매처' for item in items]
            rows = [
                offer(
                    item,
                    item_total or 0,
                    fare_name=f"{_part_label(result, item.segment_ids or [])}만 (나머지는 {', '.join(n for j, n in enumerate(names) if j != i)}에서 따로 예약)",
                )
                for i, (item, item_total) in enumerate(zip(items, item_totals))
            ]
        if option.update_status == SONAR_PENDING:
            pending += 1
        keys = [(item.agent.id or item.agent.name) if item.agent else None for item in items]
        seller_key = tuple(key for key in keys if key) if all(keys) else None
        groups.append((bool(option.linked_itinerary), total, rows, seller_key))
    # 연결 운임만 뒤로 보낸다. 정렬은 안정 정렬이라 각 묶음 안은 sonar 순서 그대로다 (웹 `[...Ee, ...Te]`)
    groups.sort(key=lambda group: group[0])
    return [(total, rows, seller_key) for _, total, rows, seller_key in groups], unpriced, unreadable, pending


def get_flight(
    client: SkyscannerClient,
    value: str,
    *,
    offer_limit: int = DEFAULT_OFFER_LIMIT,
    url_limit: int | None = None,
) -> tuple[SkyscannerItineraryDetail, list[str]]:
    """항공권 하나의 판매처별 가격과 예약 링크. 같은 조건으로 다시 검색해 찾고(검색 1회 + 폴링), 판매처 가격은 웹 상세 화면처럼 sonar 로 받는다(상세 1회 + 폴링).

    여정·셀프 환승 여부는 검색 결과의 항공권에서, 판매처 운임과 대표 가격(`total_price_krw`·`price_per_adult_krw`·`cheapest_seller`·`seller_count`),
    구간별 기종(`aircraft`)·기내 정보(`amenities`)도 sonar 에서 받는다.
    그래서 `search flights` 와 같은 때 불러도 가격·판매처 수가 다를 수 있다 (웹도 목록과 상세 화면이 따로 받는다).
    `url_limit` 을 주면 앞의 그만큼 운임에만 예약 링크를 붙인다 (`shown_offers`).

    Raises:
        FareUnavailableError: 검색이 끝났는데 그 항공권이 없거나, 판매처 가격 조회가 끝났는데 가격 있는 판매처 운임이 없고 읽을 수 없는 운임도 없을 때 (매진·운항 변경).
        SearchIncompleteError: 검색이 시간 상한 안에 끝나지 않아 그 항공권을 아직 받지 못했거나, 판매처 가격 갱신이 시간 상한 안에 끝나지 않아 판매처 운임을 아직 받지 못했거나,
            판매처 가격 조회가 `itinerary` null 만 이어 줄 때 (`UPSTREAM_ERROR`, `reason: SEARCH_INCOMPLETE`).
        RateLimitedError: 검색이 요청 제한에 걸려 멈췄는데 그 항공권을 아직 받지 못했거나, 판매처 가격 첫 요청이 요청 제한에 걸렸거나 폴링이 걸려 멈췄는데 판매처 운임을 아직 받지 못했을 때.
        BaenggipyoError: 검색 응답에 세션 ID 가 없거나 진행 상태를 알 수 없어 더 묻지 못했는데 그 항공권을 아직 받지 못했을 때, 판매처 가격 응답에 세션 ID 가 없어 더 묻지 못했는데
            판매처 운임을 아직 받지 못했을 때 (`PARSE_ERROR`), 판매처 가격 응답의 금액을 읽을 수 없어 가격 있는 운임이 하나도 없을 때 (`PARSE_ERROR`, `reason: PRICE_UNREADABLE`).
        httpx.HTTPError: 판매처 가격 폴링 요청이 실패했는데(서버 오류 재시도 끝·전송 오류) 판매처 운임을 아직 받지 못했을 때. 원래 종류대로 올려 `handle_errors` 가 코드·힌트를 붙인다.
    """
    legs, conditions, itinerary_id = parse_flight_id(value)
    # search_flights 는 이런 ID 를 만들지 않는다. 손으로 고친 ID 에서만 온다
    _reject_nearby_multi_city(legs, conditions, 'search flights 결과의 id 를 그대로 넣으세요')
    response, completed, stopped, session_id = run_search(client, _search_payload(legs, conditions))
    found = response.itineraries.results if response.itineraries else []
    result = next((result for result in found if result.id == itinerary_id), None)
    # 여정·구간 정보가 없는 항공권은 search flights 도 빼므로 결과에 없는 것으로 낸다. ID 에는 직항·항공사 같은 거르는 조건이 없어 구조만 본다.
    # 판매처 가격은 sonar 로 받으므로 검색 응답의 판매처 운임이 비었다는 이유로는 막지 않는다
    if result is None or not _has_route(result):
        if stopped is not None:
            # 요청 제한에 걸려 멈춘 검색이라 아직 팔고 있을 수 있다. 언제 다시 부를 수 있는지 알리는 요청 제한 에러로 낸다.
            # 세션 ID 가 없거나 진행 상태를 알 수 없어 멈췄으면 다시 불러도 같으므로 SEARCH_INCOMPLETE(잠시 뒤 다시) 대신 그 PARSE_ERROR 로 낸다
            raise stopped
        raise fare_missing_error('skyscanner', value, cut_short=not completed, reason='NOT_IN_RESULTS', alternative='naver')
    # 큰 검색 응답은 수백 MB 라 판매처 가격 폴링 동안 들고 있지 않는다
    del response, found
    sonar, sonar_completed, sonar_stopped, sonar_legs = _run_sonar(client, legs, conditions, itinerary_id, session_id, value)
    groups, unpriced, unreadable, pending = _sonar_offers(result, sonar, conditions)
    if not groups:
        # 가격 있는 판매처 운임을 하나도 받지 못했다. 멈춘 까닭(요청 제한·세션 ID 없음·null 이 이어짐·폴링 실패)이 있으면 그 에러로 내고,
        # 읽을 수 없는 금액이 있으면 PARSE_ERROR, 아니면 끝났는지에 따라 매진·늦게 끝남으로 낸다
        if sonar_stopped is not None:
            raise sonar_stopped
        if unreadable:
            raise BaenggipyoError(
                code='PARSE_ERROR',
                message=f'스카이스캐너 판매처 가격 응답의 금액을 원 단위로 읽을 수 없어 이 항공권의 가격을 확인하지 못했습니다: {value}',
                hint='비공식 API 응답 형식이 바뀌었을 수 있습니다. naver 로 찾으세요',
                details={'itinerary_id': value, 'reason': 'PRICE_UNREADABLE'},
            )
        # 리뷰 오탐 (2026-11-29): 매진(`FARE_UNAVAILABLE`)이 맞는 것은 판매처 가격 조회가 완료 표시(`pollingCompleted`)까지 끝났는데 가격 있는 운임이 없고
        # 가격을 읽을 수 없는 운임도 없을 때뿐이다. hint 가 '이 항공권은 빼고 다시 찾으세요'(`core/errors.py` `FareUnavailableError`)라도 웹 상세 화면에도 보여 줄 판매처가 없다.
        # `itinerary` null 이 이어진 경우는 `SEARCH_INCOMPLETE`, 읽을 수 없는 금액은 `PARSE_ERROR` 다 (2026-11-29 리뷰)
        raise fare_missing_error('skyscanner', value, cut_short=not sonar_completed, reason='NOT_IN_RESULTS', alternative='naver', stage=SONAR_STAGE)
    fares = [rows for _, rows, _ in groups]
    shown = shown_offers(fares, offer_limit, url_limit)
    # 검색이 끝나지 않았어도 찾은 항공권의 여정·셀프 환승 값은 맞고 판매처는 sonar 에서 오므로 그 때문에 notes 를 내지 않는다
    notes: list[str] = []
    if not sonar_completed:
        notes.append(_sonar_stopped_note(sonar_stopped))
    if unpriced:
        notes.append(f'가격을 읽을 수 없거나 가격 없음으로 온 판매처 운임 {unpriced}개는 뺐습니다')
    if pending:
        # 리뷰 오탐 (2026-11-29): 어느 운임이 갱신 중인지 `offers[]` 에 표시하지 않는 것은 결함이 아니다. 안내는 sonar `updateStatus` 대로 센 사실이고,
        # 운임마다 표시를 더하는 것은 출력 계약을 넓히는 일이라 따로 정한다
        notes.append(f'가격 확인 중(갱신 전)인 판매처 운임 {pending}개가 섞여 있습니다')
    if any(offer.fare_name for offer in shown):
        notes.append('판매처 여러 곳에서 따로 예약하는 조합은 웹과 같은 순서 자리에 구간마다 한 줄씩 둡니다 (줄의 가격·url 은 fare_name 의 구간만이라 같은 조합의 줄을 모두 각 url 에서 따로 예약)')
    # 판매처 수는 서로 다른 판매처 열쇠 수다 (열쇠 없는 운임은 따로 하나씩). 같은 판매처가 원래 운임과 연결 운임을 함께 주면 운임 수와 다르다
    seller_count = len({key for _, _, key in groups if key is not None}) + sum(1 for _, _, key in groups if key is None)
    if len(fares) > offer_limit:
        if seller_count == len(fares):
            notes.append(f'판매처 운임 {len(fares)}개 중 앞의 {offer_limit}개만 보여 줍니다 (--limit 최대 {MAX_OFFER_LIMIT})')
        else:
            notes.append(f'판매처 {seller_count}곳의 운임 {len(fares)}개 중 앞의 {offer_limit}개만 보여 줍니다 (--limit 최대 {MAX_OFFER_LIMIT})')
    elif seller_count != len(fares):
        notes.append(f'판매처 {seller_count}곳이 운임 {len(fares)}개를 줍니다 (seller_count 는 판매처 수, offers 는 운임마다 따로)')
    notes.extend(url_omitted_notes(shown, url_limit))
    cheapest_total, cheapest_rows, _ = groups[0]
    # 대표 가격과 판매처는 sonar 가 준 원래 판매처 첫 운임이다 (웹 맨 윗줄. 실측에서는 가장 싼 운임. 모두 연결 운임이면 첫 연결 운임)
    fields = {
        **_route_fields(result, legs=legs, conditions=conditions, shared=_shared_fields(legs, conditions), details=_sonar_segment_details(sonar_legs)),
        **_price_fields(
            cheapest_total,
            conditions,
            seller_count=seller_count,
            cheapest_seller=' + '.join(row.seller for row in cheapest_rows if row.seller) or None,
        ),
    }
    detail = SkyscannerItineraryDetail.model_validate({**fields, 'offers': shown})
    if detail.self_transfer:
        notes.append(f'이 항공권은 {SELF_TRANSFER_WARNING}')
    return detail, notes
