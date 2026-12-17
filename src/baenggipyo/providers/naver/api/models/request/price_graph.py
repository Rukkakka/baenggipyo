from pydantic import Field

from baenggipyo.core.schema import RequestModel
from baenggipyo.providers.naver.api.models.request.common import NaverLocationType

from typing import Annotated


# 웹 국제선 결과 번들의 GET_PRICE_GRAPH 그대로 (2026-12-05)
PRICE_GRAPH_QUERY: str = """
query GET_PRICE_GRAPH($searchKey: String!, $includeEventFare: Boolean!, $nonstop: Boolean!, $period: Int!, $departureLocationType: LocationType, $arrivalLocationType: LocationType) {
  priceGraph(searchKey: $searchKey, includeEventFare: $includeEventFare, nonstop: $nonstop, period: $period, departureLocationType: $departureLocationType, arrivalLocationType: $arrivalLocationType) {
    averageLowestFare
    fares {
      lowestFare
      searchDate
    }
  }
}
"""


class NaverPriceGraphRequestPayloadModel(RequestModel):
    """GraphQL `GET_PRICE_GRAPH`(`priceGraph`) 변수.

    `searchKey` 는 좌석 코드 한 글자(`Y`·`P`·`C`·`F`) 뒤에 구간마다 `<출발일 YYYYMMDD><출발 코드><도착 코드>` 를 이어 붙인다
    (왕복 인천↔나리타 일반석: `Y20261217ICNNRT20261221NRTICN`, 편도: `Y20261217ICNNRT`).
    """

    search_key: Annotated[
        str,
        Field(pattern=r'^[YPCF](\d{8}[A-Z]{3}[A-Z]{3})+$', description='좌석 코드 + 구간마다 출발일·출발 코드·도착 코드', alias='searchKey')
    ]
    include_event_fare: Annotated[
        bool,
        Field(description='이벤트 할인 반영 가격으로 받을지. 웹 기본 켬', alias='includeEventFare')
    ] = True
    nonstop: Annotated[
        bool,
        Field(description='직항만')
    ] = False
    period: Annotated[
        int,
        Field(ge=1, description='지난 며칠. 웹은 늘 60')
    ] = 60
    departure_location_type: Annotated[
        NaverLocationType,
        Field(description='첫 구간 출발지 종류', alias='departureLocationType')
    ]
    arrival_location_type: Annotated[
        NaverLocationType,
        Field(description='첫 구간 도착지 종류', alias='arrivalLocationType')
    ]
