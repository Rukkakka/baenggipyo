"""스카이스캐너 항공권 검색·상세가 같이 쓰는 모델: 검색 조건, 항공권, 판매처 가격 (`search flights`·`flight`)."""

from pydantic import (
    Field,
    field_validator,
    model_validator,
)

from baenggipyo.core.flight import (
    FlightConditions,
    Itinerary,
    Offer,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    SELF_TRANSFER_WARNING,
    STOP_COUNT_VALUES,
    SkyscannerAlliance,
)

from typing import (
    Annotated,
)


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
