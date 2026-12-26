"""항공권 공통 정의: 소스·여정·좌석 등급 이름, 검색 조건 베이스, 소스와 상관없는 출력 모델.

출력 규칙은 docs/development/output-contract.md '항공권 출력' 을 따른다. 금액은 원 정수(`*_krw`), 시각은 각 공항의 현지 시각
`YYYY-MM-DDTHH:MM`, 소요 시간은 분이다. 그 항공권·조회에 원래 없는 값은 `not_applicable_fields()` 로 키째 뺀다.
"""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializationInfo,
    SerializerFunctionWrapHandler,
    ValidationInfo,
    field_validator,
    model_serializer,
)

from baenggipyo.core.notes import (
    in_parens,
    limit_max_hint,
    note,
)
from baenggipyo.core.result import PageFields
from baenggipyo.core.schema import RequestModel

from typing import (
    Annotated,
    Any,
    Literal,
    TypeVar,
)


OfferT = TypeVar('OfferT', bound='Offer')

Source = Literal['naver', 'skyscanner']
TripType = Literal['편도', '왕복', '다구간']
CabinClass = Literal['일반석', '프리미엄일반석', '비즈니스석', '일등석']
LocationType = Literal['공항', '도시']
SellerType = Literal['항공사', '여행사']

CABIN_CLASSES: tuple[CabinClass, ...] = ('일반석', '프리미엄일반석', '비즈니스석', '일등석')

# 항공권 ID 가 승객 수를 유형별 한 자리 숫자로 담아 조건 모델은 유형별 9명까지 받는다. 소스 요청 모델의 상한·CLI 합계 상한과는 뜻이 달라 따로 둔다
MAX_PASSENGERS_PER_TYPE: int = 9
# 요약 출력(`--brief`)을 출력 모델에 알리는 직렬화 context 키 (`FlightModel.brief_omitted_fields`)
BRIEF_CONTEXT_KEY: str = 'brief'
# 달력 결과 맨 위 `cheapest_days` 에 싼 순으로 올리는 날 수
CHEAPEST_DAY_COUNT: int = 3
# 출발 시각대 조건(--depart-time·--return-time)이 받는 경계 (시). 네이버 사이트의 출발 시각 칸(00-06·06-09·…·21-24, 서버 필터 값)에 맞춰
# 두 소스가 같은 값을 받는다. 시작 시는 넣고 끝 시는 뺀다 (네이버 국내선 09-12 칸이 09:00 출발을 넣었다, 2026-10-21 실측)
DEPART_HOUR_BOUNDARIES: tuple[int, ...] = (0, 6, 9, 12, 15, 18, 21, 24)


def trip_type_of(routes: list[tuple[str, str]]) -> TripType:
    """(출발, 도착) 구간들로 편도·왕복·다구간을 정한다. 2구간이라도 처음 출발지로 돌아오지 않으면 다구간이다."""
    if len(routes) == 1:
        return '편도'
    if len(routes) == 2 and routes[0] == (routes[1][1], routes[1][0]):
        return '왕복'
    return '다구간'


class FlightConditions(RequestModel):
    """어떤 항공권을 찾을지 (승객·좌석·직항·항공사). 소스마다 `<Source>FlightConditions` 로 상속한다.

    직항·항공사 조건을 서버가 거르는지, 받은 뒤 baenggipyo 가 거르는지는 소스마다 다르다 (상속한 모델 docstring).
    """

    adults: Annotated[
        int,
        Field(ge=1, le=MAX_PASSENGERS_PER_TYPE, description='성인 수')
    ] = 1
    children: Annotated[
        int,
        Field(ge=0, le=MAX_PASSENGERS_PER_TYPE, description='소아 수 (만 2~11세. 스카이스캐너에서 아이 나이를 따로 줬으면 2~17세)')
    ] = 0
    infants: Annotated[
        int,
        Field(ge=0, le=MAX_PASSENGERS_PER_TYPE, description='유아 수 (만 2세 미만)')
    ] = 0
    cabin: Annotated[
        CabinClass,
        Field(description='좌석 등급')
    ] = '일반석'
    direct: Annotated[
        bool,
        Field(description='직항만')
    ] = False
    airlines: Annotated[
        list[str],
        Field(description='항공사 IATA 코드')
    ] = []
    depart_hours: Annotated[
        tuple[int, int] | None,
        Field(description='가는 편(다구간은 첫 구간) 출발 시각대 (시작 시, 끝 시). 항공권 ID 에는 담지 않는다 (항공사 조건과 같다)')
    ] = None
    return_hours: Annotated[
        tuple[int, int] | None,
        Field(description='오는 편(구간이 둘인 검색의 둘째 구간) 출발 시각대 (시작 시, 끝 시). 항공권 ID 에는 담지 않는다')
    ] = None

    @field_validator('infants')
    @classmethod
    def infants_need_adults(cls, value: int, info: ValidationInfo) -> int:
        # 항공권 ID 에서 되돌린 조건도 막는다 (CLI 검색 입력은 validate_passengers 가 먼저 막는다). 네이버 국내선 검색·판매처 조회와 스카이스캐너
        # 요청 모델에는 이 검사가 없어, 여기서 막지 않으면 유아가 성인보다 많은 ID 로 가격·예약 링크를 낸다 (2026-10-12 실측 네이버 국내선 D-109-…)
        adults = info.data.get('adults', 1)
        if value > adults:
            raise ValueError(f'유아는 성인 수({adults})보다 많을 수 없습니다')
        return value

    @property
    def only_one_adult(self) -> bool:
        return self.adults == 1 and self.children == 0 and self.infants == 0

    def leg_hours(self, leg_count: int) -> list[tuple[int, int] | None]:
        """구간마다 출발 시각대 (첫 구간은 `depart_hours`, 둘째 구간은 `return_hours`, 나머지는 조건 없음)."""
        return [(self.depart_hours, self.return_hours)[index] if index < 2 else None for index in range(leg_count)]


class FlightModel(BaseModel):
    """출력 모델 공통 베이스. 해당 없는 필드(`not_applicable_fields`)는 출력에서 키째 뺀다.

    요약(`--brief`, 직렬화 context 의 `BRIEF_CONTEXT_KEY`)이면 `brief_omitted_fields` 도 뺀다. 모양은 그대로라 요약을 읽는 쪽도
    같은 경로로 읽는다.
    """

    model_config = ConfigDict(
        extra='forbid',
    )

    def not_applicable_fields(self) -> frozenset[str]:
        """이 값에 원래 없는 필드. 서브클래스가 넓힌다."""
        return frozenset()

    def brief_omitted_fields(self) -> frozenset[str]:
        """요약에서 빼는 필드 (같은 결과의 다른 곳에 있거나 고르는 데 필요 없는 값). 서브클래스가 넓힌다."""
        return frozenset()

    def restore_brief(self, data: dict[str, Any]) -> None:
        """요약에서 하위 값이 뺀 키 중 이 값 안에서만 필요하다고 알 수 있는 것을 `data` 에 되돌린다. 서브클래스가 넓힌다."""

    @model_serializer(mode='wrap')
    def drop_fields(self, handler: SerializerFunctionWrapHandler, info: SerializationInfo) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        omitted = self.not_applicable_fields()
        brief = bool(info.context and info.context.get(BRIEF_CONTEXT_KEY))
        if brief:
            omitted = omitted | self.brief_omitted_fields()
        for field in omitted:
            data.pop(field, None)
        if brief:
            self.restore_brief(data)
        return data


class Airport(FlightModel):
    """공항·도시 후보 하나 (`search airports`)."""

    code: Annotated[
        str | None,
        Field(description='IATA 공항·도시 코드. 소스가 IATA 코드를 주지 않은 도시면 null 이다 (검색에는 이름으로 넣는다)')
    ]
    type: Annotated[
        LocationType,
        Field(description='공항 또는 도시. 도시 코드는 그 도시의 모든 공항')
    ]
    name: Annotated[
        str | None,
        Field(description='공항 이름 (도시면 도시 이름)')
    ] = None
    city: Annotated[
        str | None,
        Field(description='도시 이름')
    ] = None
    country: Annotated[
        str | None,
        Field(description='나라 이름')
    ] = None
    airports: Annotated[
        list[str] | None,
        Field(description='도시에 속한 공항 코드. 공항이면 키가 없다')
    ] = None
    domestic: Annotated[
        bool | None,
        Field(description='한국 국내 공항·도시인지')
    ] = None
    near: Annotated[
        str | None,
        Field(description='근처 공항이면 검색한 장소 이름 (예: 부산). 스카이스캐너 자동완성이 근처 공항으로 보여 준 후보만. 근처 공항인데 그 장소 이름을 모르면 null. 근처 공항이 아니면 키가 없다')
    ] = None
    distance_km: Annotated[
        float | None,
        Field(description='근처 공항이면 그 장소에서의 거리 (km, 소수 첫째 자리). 근처 공항인데 거리를 모르면 null')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        fields = {'airports'} if self.type == '공항' else set()
        if 'near' not in self.model_fields_set:
            fields |= {'near', 'distance_km'}
        return frozenset(fields)


class AirportSearchResult(PageFields):
    """`search airports` 결과 (두 소스 같은 모양)."""

    model_config = ConfigDict(
        extra='forbid',
    )

    query: Annotated[
        str,
        Field(description='검색어')
    ]
    items: Annotated[
        list[Airport],
        Field(description='공항·도시 후보 (소스가 준 순서. 네이버는 도시가 그 도시의 공항보다 먼저)')
    ]


# `search airports` 의 `--limit` 최대
AIRPORT_MAX_LIMIT: int = 10


def airport_result(query: str, candidates: list[Airport], limit: int, *, received: int, server_max: int) -> AirportSearchResult:
    """공항 찾기 결과. 소스가 준 후보 순서 앞 `limit` 개를 내고, 잘랐으면 [일부] 로 알린다.

    Args:
        received: 소스가 준 후보 수 (나라 후보처럼 baenggipyo 가 뺀 것도 센다).
        server_max: 소스가 한 번에 주는 최대 수. 다음 목록을 받는 방법이 없어, 이만큼 줬으면 찾는 곳이 빠졌을 수 있다. 그때 `total` 은
            모름(null), `has_more` 는 true 이고 더 자세히 다시 찾으라고 알린다. 덜 줬으면 받은 후보가 전부다.
    """
    server_full = received >= server_max
    cut = len(candidates) > limit
    notes = [note('일부', f'받은 후보 {len(candidates)}곳 중 앞 {limit}곳만 보여 줍니다{in_parens(limit_max_hint(limit, AIRPORT_MAX_LIMIT))}')] if cut else []
    if server_full:
        dropped = received - len(candidates)
        given = f'사이트가 후보를 한 번에 {server_max}개까지만 주고' + (f'(그중 {dropped}개는 나라처럼 검색에 쓸 수 없거나 겹쳐 뺐습니다)' if dropped > 0 else '')
        notes.append(note('일부', f'{given} 다음 목록은 없어, 찾는 곳이 이 안에 없을 수 있습니다. 없으면 더 자세한 이름(예: 산 → 부산)이나 공항 코드(예: PUS)로 다시 찾으세요'))
    return AirportSearchResult(
        query=query,
        total=None if server_full else len(candidates),
        limit=limit,
        has_more=cut or server_full,
        items=candidates[:limit],
        notes=notes,
    )


class SearchLeg(FlightModel):
    """검색한 구간 하나 (`search flights` 결과의 `search.legs[]`)."""

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    destination: Annotated[
        str,
        Field(description='도착 코드')
    ]
    date: Annotated[
        str,
        Field(description='출발 날짜')
    ]


class SearchSummary(BaseModel):
    """어떤 조건으로 찾았는지 (`search flights` 결과의 `search`). 소스에만 있는 필드는 서브클래스에 둔다."""

    model_config = ConfigDict(
        extra='forbid',
    )

    trip_type: Annotated[
        TripType,
        Field(description='편도·왕복·다구간')
    ]
    legs: Annotated[
        list[SearchLeg],
        Field(description='구간')
    ]
    cabin: Annotated[
        CabinClass | Literal['전체'],
        Field(description='좌석 등급. 전체는 좌석 등급을 거르지 않고 찾은 것이다 (네이버 국내선 기본, 웹과 같다)')
    ]
    adults: Annotated[
        int,
        Field(description='성인 수')
    ]
    children: Annotated[
        int,
        Field(description='소아 수')
    ]
    infants: Annotated[
        int,
        Field(description='유아 수')
    ]
    direct: Annotated[
        bool,
        Field(description='직항만 찾았는지')
    ]
    url: Annotated[
        str,
        Field(description='원 사이트 검색 결과 페이지')
    ]


class TechnicalStop(FlightModel):
    """비행기를 갈아타지 않고 중간 공항에 내렸다 다시 뜨는 경유 하나 (같은 편명으로 이어지는 구간 안의 경유)."""

    airport: Annotated[
        str | None,
        Field(description='내렸다 뜨는 공항 IATA 코드 (모르면 null)')
    ]
    duration_minutes: Annotated[
        int | None,
        Field(description='그 공항에 머무는 시간 (분, 모르면 null)')
    ] = None


class SegmentAmenities(FlightModel):
    """구간의 기내 정보. 소스가 준 문구 그대로다."""

    seat_layout: Annotated[
        str | None,
        Field(description='좌석 배열 (예: 좌석 레이아웃 3-3-3). 모르면 null')
    ]
    seat_pitch: Annotated[
        str | None,
        Field(description='앞뒤 좌석 간격 (예: 앞뒤 좌석간 거리 79cm). 모르면 null')
    ]
    meals: Annotated[
        str | None,
        Field(description='기내식 (예: 가벼운 식사(유료)). 소스가 유료·포함으로 알려 줄 때만 문구가 있고 그 밖에는 null (없는지 모르는지는 가리지 않는다)')
    ]
    wifi: Annotated[
        str | None,
        Field(description='와이파이. 소스가 유료·포함으로 알려 줄 때만 문구가 있고 그 밖에는 null')
    ]
    entertainment: Annotated[
        str | None,
        Field(description='기내 엔터테인먼트. 소스가 유료·포함으로 알려 줄 때만 문구가 있고 그 밖에는 null')
    ]
    power: Annotated[
        str | None,
        Field(description='좌석 전원. 소스가 유료·포함으로 알려 줄 때만 문구가 있고 그 밖에는 null')
    ]


class Segment(FlightModel):
    """비행 한 번."""

    airline_code: Annotated[
        str | None,
        Field(description='판매(표기) 항공사 IATA 코드 (모르면 null)')
    ]
    airline: Annotated[
        str | None,
        Field(description='판매(표기) 항공사 이름')
    ] = None
    flight_number: Annotated[
        str | None,
        Field(description='편명 (예: KE703). 항공사 코드나 편 번호를 모르면 null')
    ]
    operating_airline_code: Annotated[
        str | None,
        Field(description='실제 운항 항공사 코드. 공동운항(코드셰어)일 때만 키가 있다 (코드를 모르면 null)')
    ] = None
    operating_airline: Annotated[
        str | None,
        Field(description='실제 운항 항공사 이름. 공동운항일 때만 키가 있다')
    ] = None
    departure_airport: Annotated[
        str | None,
        Field(description='출발 공항 IATA 코드 (모르면 null)')
    ]
    arrival_airport: Annotated[
        str | None,
        Field(description='도착 공항 IATA 코드 (모르면 null)')
    ]
    departure_at: Annotated[
        str | None,
        Field(description='출발 시각 (출발 공항 현지 시각, YYYY-MM-DDTHH:MM)')
    ] = None
    arrival_at: Annotated[
        str | None,
        Field(description='도착 시각 (도착 공항 현지 시각, YYYY-MM-DDTHH:MM)')
    ] = None
    duration_minutes: Annotated[
        int | None,
        Field(description='비행 시간 (분)')
    ] = None
    aircraft: Annotated[
        str | None,
        Field(description='기종')
    ] = None
    amenities: Annotated[
        SegmentAmenities | None,
        Field(description='기내 정보 (좌석 배열·간격·기내식·와이파이·엔터테인먼트·전원). 소스가 줄 때만 키가 있다 (스카이스캐너 flight). 소스가 이 구간의 값을 주지 않으면 null')
    ] = None
    technical_stops: Annotated[
        list[TechnicalStop] | None,
        Field(description='이 구간 안에서 비행기를 갈아타지 않고 내렸다 뜨는 경유 (지나는 순서). 그런 경유가 있을 때만 키가 있다. 여정의 stops·stopover_airports 에도 들어간다')
    ] = None

    def not_applicable_fields(self) -> frozenset[str]:
        if self.operating_airline_code is not None:
            codeshare = self.operating_airline_code != self.airline_code
        else:
            # 운항 항공사 코드를 모르면(스카이스캐너) 이름으로 가린다. 빼면 이름까지 준 공동운항이 자사편처럼 보인다. 어느 이름이든 모르면
            # 공동운항인지 알 수 없어 뺀다 (판매 항공사 이름을 모를 때 운항 항공사를 달면 자사편이 공동운항처럼 보인다)
            codeshare = self.airline is not None and self.operating_airline is not None and self.operating_airline != self.airline
        omitted = set() if codeshare else {'operating_airline_code', 'operating_airline'}
        if not self.technical_stops:
            omitted.add('technical_stops')
        if 'amenities' not in self.model_fields_set:
            omitted.add('amenities')
        return frozenset(omitted)

    def brief_omitted_fields(self) -> frozenset[str]:
        # 편명·항공사(코드셰어면 운항 항공사)만 남긴다. 코드는 편명 앞에 있고, 공항·시각은 여정과 경유 공항에 있다 (직항이면 여정과 똑같다).
        # 공항을 옮겨 갈아타는 곳의 공항은 여정이 되돌린다 (`Journey.restore_brief`).
        # 편명을 모르면 판매 항공사 코드를, 운항 항공사 이름을 모르면 운항 항공사 코드를 남긴다 (빼면 요약에서 그 항공사를 알 수 없다)
        omitted = {'departure_airport', 'arrival_airport', 'departure_at', 'arrival_at', 'duration_minutes', 'aircraft', 'amenities'}
        if self.flight_number is not None:
            omitted.add('airline_code')
        if self.operating_airline is not None:
            omitted.add('operating_airline_code')
        return frozenset(omitted)


class Journey(FlightModel):
    """한 방향 여정 (편도 하나, 왕복의 가는 편·오는 편, 다구간의 한 구간)."""

    departure_airport: Annotated[
        str | None,
        Field(description='여정 출발 공항 IATA 코드 (모르면 null)')
    ]
    arrival_airport: Annotated[
        str | None,
        Field(description='여정 도착 공항 IATA 코드 (모르면 null)')
    ]
    departure_at: Annotated[
        str | None,
        Field(description='여정 출발 시각 (현지 시각)')
    ] = None
    arrival_at: Annotated[
        str | None,
        Field(description='여정 도착 시각 (현지 시각)')
    ] = None
    duration_minutes: Annotated[
        int | None,
        Field(description='경유 대기를 포함한 전체 소요 시간 (분)')
    ] = None
    stops: Annotated[
        int,
        Field(ge=0, description='경유 횟수 (0 = 직항). 네이버는 비행기를 갈아타지 않고 중간 공항에 내렸다 뜨는 경유(segments[].technical_stops)도 센다')
    ]
    stopover_airports: Annotated[
        list[str | None],
        Field(description='경유 공항 코드, 지나는 순서 (직항이면 [], 모르는 공항은 null). 네이버는 갈아타지 않고 내렸다 뜨는 공항도 넣는다')
    ]
    segments: Annotated[
        list[Segment],
        Field(description='비행 구간')
    ]

    def restore_brief(self, data: dict[str, Any]) -> None:
        # 공항을 옮겨 갈아타면(베이징 다싱 도착 → 수도공항 출발) stopover_airports 에는 내리는 공항만 있다. 요약이 뺀 구간 공항 중
        # 바뀌는 두 끝(앞 구간 도착, 뒤 구간 출발)만 남긴다 (2026-11-01 서울→뉴욕 50개 중 3개, 서울→런던 50개 중 4개)
        for index, (before, after) in enumerate(zip(self.segments, self.segments[1:])):
            if before.arrival_airport and after.departure_airport and before.arrival_airport != after.departure_airport:
                data['segments'][index]['arrival_airport'] = before.arrival_airport
                data['segments'][index + 1]['departure_airport'] = after.departure_airport


class Itinerary(FlightModel):
    """검색 결과 항공권 한 건 (`search flights`)."""

    source: Annotated[
        Source,
        Field(description='항공권을 가져온 소스')
    ]
    id: Annotated[
        str,
        Field(description='항공권 ID. 같은 소스의 flight 명령에 그대로 넣는다')
    ]
    url: Annotated[
        str,
        Field(description='원 사이트에서 이 항공권을 여는 링크')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도·왕복·다구간')
    ]
    cabin: Annotated[
        CabinClass,
        Field(description='좌석 등급')
    ]
    journeys: Annotated[
        list[Journey],
        Field(description='여정 (편도 1개, 왕복 2개, 다구간은 구간 수만큼)')
    ]
    total_price_krw: Annotated[
        int | None,
        Field(description='모든 승객 합계 (세금·유류할증료 포함, 원)')
    ] = None
    price_per_adult_krw: Annotated[
        int | None,
        Field(description='성인 1인 요금 (세금·유류할증료 포함, 원)')
    ] = None
    seller_count: Annotated[
        int | None,
        Field(description='판매처 수. 판매처 여러 곳에서 따로 예약하는 조합은 하나로 센다')
    ] = None
    cheapest_seller: Annotated[
        str | None,
        Field(description='대표 가격의 판매처')
    ] = None
    baggage_included: Annotated[
        bool | None,
        Field(description='대표 운임에 위탁 수하물이 포함되는지 (모르면 null)')
    ] = None

    def brief_omitted_fields(self) -> frozenset[str]:
        # 소스·여정 종류·좌석 등급은 결과의 search 에 있고, 항공권 링크는 flight <id> 나 search.url 로 연다
        return frozenset({'source', 'url', 'trip_type', 'cabin'})


class Offer(FlightModel):
    """판매처 하나의 가격 (`flight` 의 `offers[]`)."""

    seller: Annotated[
        str | None,
        Field(description='판매처 이름')
    ] = None
    seller_type: Annotated[
        SellerType | None,
        Field(description='항공사 직판 또는 여행사')
    ] = None
    total_price_krw: Annotated[
        int | None,
        Field(description='모든 승객 합계 (원)')
    ] = None
    price_per_adult_krw: Annotated[
        int | None,
        Field(description='성인 1인 요금 (원)')
    ] = None
    fare_name: Annotated[
        str | None,
        Field(description='운임 이름 (결제수단 조건 등)')
    ] = None
    baggage_included: Annotated[
        bool | None,
        Field(description='위탁 수하물 포함 여부 (모르면 null)')
    ] = None
    url: Annotated[
        str | None,
        Field(description='이 판매처의 예약 페이지로 가는 링크. --offer-urls 로 뺀 운임은 키가 없다')
    ] = None
    url_omitted: Annotated[
        bool,
        Field(exclude=True, description='--offer-urls 로 예약 링크를 뺀 운임인지 (출력하지 않음)')
    ] = False

    def not_applicable_fields(self) -> frozenset[str]:
        # 링크를 모르는 것(null)과 달리 빼 달라고 한 것이라 키째 뺀다
        return frozenset({'url'}) if self.url_omitted else frozenset()


def shown_offers(fares: list[list[OfferT]], limit: int, url_limit: int | None = None) -> list[OfferT]:
    """판매처 운임 묶음을 앞에서 `limit` 개만 `offers` 줄로 편다. `url_limit` 을 주면 그 뒤 운임은 예약 링크 키를 뺀다.

    판매처 여러 곳에서 따로 예약하는 조합은 운임 하나가 여러 줄이다. 개수와 링크를 모두 묶음으로 세어 한 조합의 줄을 가르지 않는다
    (링크가 일부 줄에만 남으면 나머지 구간을 어디서 사는지 모른다).
    """
    return [
        row if url_limit is None or index < url_limit else row.model_copy(update={'url_omitted': True})
        for index, rows in enumerate(fares[:limit])
        for row in rows
    ]


def url_omitted_notes(offers: list[OfferT], url_limit: int | None) -> list[str]:
    """`shown_offers` 가 예약 링크를 뺀 운임이 있으면 알린다. `--offer-urls 0` 은 링크를 모두 빼 달라고 한 것이라 알리지 않는다.

    뺀 링크는 키가 없어 출력 규약대로 읽으면 '해당 없음' 이다. `flight` 는 기본으로 링크를 앞 운임 하나에만 붙여, 알리지 않으면
    가이드를 읽지 않은 에이전트가 나머지 판매처엔 예약 링크가 없다고 여긴다.
    """
    if not url_limit or not any(offer.url_omitted for offer in offers):
        return []
    return [f'예약 링크(url)는 앞의 운임 {url_limit}개에만 붙였습니다. 다른 판매처는 맨 위 url(원 사이트)에서 고르거나 --offer-urls 를 늘려 다시 부르세요']


class CalendarDay(FlightModel):
    """날짜별 최저가 한 칸 (`calendar`)."""

    date: Annotated[
        str,
        Field(description='출발 날짜 (YYYY-MM-DD)')
    ]
    return_date: Annotated[
        str | None,
        Field(description='오는 날짜. 왕복일 때만 키가 있다')
    ] = None
    min_price_per_adult_krw: Annotated[
        int | None,
        Field(description='그날 성인 1명 최저가 (원, 추정가). 왕복이면 왕복 합계')
    ] = None
    airline_codes: Annotated[
        list[str] | None,
        Field(description='그날 최저가 항공편의 항공사 IATA 코드. 소스가 줄 때만 키가 있다 (네이버). 소스가 값을 비워 주면 null')
    ] = None
    stops: Annotated[
        int | None,
        Field(description='그날 최저가 항공편의 경유 횟수 (0 = 직항). 소스가 줄 때만 키가 있다 (네이버). 소스가 값을 비워 주면 null. 네이버는 요약 값이라 갈아타지 않고 내렸다 뜨는 경유를 세지 않아 search flights 의 stops 보다 적을 수 있다')
    ] = None
    price_level: Annotated[
        Literal['낮음', '보통', '높음'] | None,
        Field(description='그날 가격이 싼 편인지 비싼 편인지 (소스가 매긴 등급). 소스가 줄 때만 키가 있다 (스카이스캐너). 소스가 값을 비워 주거나 모르는 등급이면 null')
    ] = None
    round_trip: Annotated[
        bool,
        Field(exclude=True, description='왕복 달력인지 (출력하지 않음)')
    ] = False

    def not_applicable_fields(self) -> frozenset[str]:
        # 소스가 채우지 않은 필드(만들 때 인자로 넘기지 않은 것)는 해당 없음이라 키를 뺀다. None 을 명시해 넘기면 모름(null)이다
        omitted = {name for name in ('airline_codes', 'stops', 'price_level') if name not in self.model_fields_set}
        if not self.round_trip:
            omitted.add('return_date')
        return frozenset(omitted)


def cheapest_days(days: list[CalendarDay]) -> list[CalendarDay]:
    """달력 결과 맨 위에 올릴 싼 날 (`CHEAPEST_DAY_COUNT` 일, 같은 값이면 이른 날 먼저).

    인자 `days`(결과의 `items`)는 날짜 순이라 에이전트가 수십 개 값에서 최저가를 직접 골라야 한다. 고르다 틀리기 쉬워 싼 날을 따로 준다.
    """
    priced = [day for day in days if day.min_price_per_adult_krw is not None]
    return sorted(priced, key=lambda day: (day.min_price_per_adult_krw or 0, day.date))[:CHEAPEST_DAY_COUNT]


# 두 소스 달력 결과의 `cheapest_days` 필드. 설명의 날 수를 `CHEAPEST_DAY_COUNT` 에서 만든다
CheapestDays = Annotated[
    list[CalendarDay],
    Field(description=f'items 중 싼 순 앞의 {CHEAPEST_DAY_COUNT}일 (같은 값이면 이른 날 먼저)')
]


class Destination(FlightModel):
    """어디든지 결과의 목적지 하나 (`search destinations`)."""

    code: Annotated[
        str | None,
        Field(description='목적지 IATA 공항·도시 코드. 소스가 주지 않으면 null (스카이스캐너는 sky_code 만 준다)')
    ]
    city: Annotated[
        str | None,
        Field(description='도시 이름')
    ] = None
    country: Annotated[
        str | None,
        Field(description='나라 이름')
    ] = None
    country_code: Annotated[
        str | None,
        Field(description='나라 코드 (ISO 3166-1 alpha-2)')
    ] = None
    min_price_per_adult_krw: Annotated[
        int | None,
        Field(description='성인 1명 최저가 (원, 추정가). 왕복이면 왕복 합계. 가격을 모르면 null (스카이스캐너 search destinations 는 지표 가격이 없는 도시를 맨 뒤에 null 로 낸다)')
    ] = None
    direct: Annotated[
        bool | None,
        Field(description='최저가가 직항인지 (모르면 null)')
    ] = None
    stops: Annotated[
        int | None,
        Field(description='최저가 항공편의 경유 횟수 (0 = 직항). 소스가 줄 때만 키가 있다 (네이버). 소스가 값을 비워 주면 null. 네이버는 요약 값이라 갈아타지 않고 내렸다 뜨는 경유를 세지 않아 search flights 의 stops 보다 적을 수 있다')
    ] = None
    origin_airport: Annotated[
        str | None,
        Field(description='최저가 항공편이 떠나는 공항 IATA 코드 (출발지를 도시로 줬을 때 어느 공항인지). 소스가 줄 때만 키가 있다 (네이버)')
    ] = None
    airline_codes: Annotated[
        list[str] | None,
        Field(description='최저가 항공편의 항공사 IATA 코드. 소스가 줄 때만 키가 있다 (네이버)')
    ] = None
    duration_minutes: Annotated[
        int | None,
        Field(description='최저가 항공편의 한 방향 소요시간 (분). 왕복이어도 한 방향 값이다 (네이버 웹 어디든지 카드에 보이는 값). 소스가 줄 때만 키가 있다 (네이버)')
    ] = None
    departure_date: Annotated[
        str | None,
        Field(description='최저가의 출발 날짜 (YYYY-MM-DD)')
    ] = None
    return_date: Annotated[
        str | None,
        Field(description='최저가의 오는 날짜. 왕복일 때만 키가 있다')
    ] = None
    round_trip: Annotated[
        bool,
        Field(exclude=True, description='왕복 조회인지 (출력하지 않음)')
    ] = False

    def not_applicable_fields(self) -> frozenset[str]:
        # 소스가 채우지 않은 필드(만들 때 인자로 넘기지 않은 것)는 해당 없음이라 키를 뺀다. None 을 명시해 넘기면 모름(null)이다
        omitted = {name for name in ('stops', 'origin_airport', 'airline_codes', 'duration_minutes') if name not in self.model_fields_set}
        if not self.round_trip:
            omitted.add('return_date')
        return frozenset(omitted)
