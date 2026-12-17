"""네이버 service 공통 모델: 위치·여정 조건, 항공권·운임 조건·판매처 모델, 검색 결과 베이스 (`search flights`·`flight`·`calendar`·`explore`)."""

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from baenggipyo.core.flight import (
    FlightConditions,
    FlightModel,
    Itinerary,
    Offer,
    SearchSummary,
)
from baenggipyo.providers.naver.api.models.request.common import (
    NaverLocationType,
)

from typing import (
    Annotated,
    Generic,
    TypeVar,
)


ItineraryT = TypeVar('ItineraryT', bound='NaverItinerary')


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
