import json
from functools import cached_property

from httpx import (
    AsyncClient,
    Client,
    HTTPStatusError,
)
from pydantic import BaseModel
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
)

from baenggipyo.core.browser import STREAM_SECONDS_EXTENSION
from baenggipyo.core.http.client import (
    BaseHTTPClient,
    create_base_url,
)
from baenggipyo.core.http.errors import raise_for_status
from baenggipyo.core.http.retry import (
    RETRYABLE_TRANSPORT_ERRORS,
    log_retry_before_sleep,
    wait_retry_after,
)
from baenggipyo.providers.naver.api.models.request.airport import (
    AUTOCOMPLETE_LOCATIONS_QUERY,
    NaverAutocompleteLocationsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.calendar import (
    MIN_PRICES_BY_DATE_QUERY,
    NaverMinPricesByDateRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.common import (
    BOOKING_PARTNERS_QUERY,
    NaverBookingPartnersRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.domestic.common import (
    NaverFlightDomesticSearchFlightsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.domestic.detail import (
    BOOKING_OPTIONS_DOMESTIC_QUERY,
    NaverBookingOptionsDomesticRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.explore import (
    MIN_PRICES_BY_DESTINATION_QUERY,
    NaverMinPricesByDestinationRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.flight.common import (
    NaverFlightInternationalSearchFlightsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.flight.detail import (
    BOOKING_OPTIONS_QUERY,
    NaverBookingOptionsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.flight.fare_rules import (
    PRICE_TRANSPARENCY_QUERY,
    NaverPriceTransparencyRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.price_graph import (
    PRICE_GRAPH_QUERY,
    NaverPriceGraphRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.response.airport import (
    NaverAutocompleteLocationsResponseModel,
)
from baenggipyo.providers.naver.api.models.response.calendar import (
    NaverMinPricesByDateResponseModel,
)
from baenggipyo.providers.naver.api.models.response.common import (
    NaverBookingPartnersResponseModel,
)
from baenggipyo.providers.naver.api.models.response.domestic.common import (
    NaverFlightDomesticSearchFlightsResponseModel,
)
from baenggipyo.providers.naver.api.models.response.domestic.detail import (
    NaverBookingOptionsDomesticResponseModel,
)
from baenggipyo.providers.naver.api.models.response.explore import (
    NaverMinPricesByDestinationResponseModel,
)
from baenggipyo.providers.naver.api.models.response.flight.common import (
    NaverFlightInternationalSearchFlightsResponseModel,
)
from baenggipyo.providers.naver.api.models.response.flight.detail import (
    NaverBookingOptionsResponseModel,
)
from baenggipyo.providers.naver.api.models.response.flight.fare_rules import (
    NaverPriceTransparencyResponseModel,
)
from baenggipyo.providers.naver.api.models.response.price_graph import (
    NaverPriceGraphResponseModel,
)
from baenggipyo.providers.naver.api.stream import (
    alast_event,
    last_event,
)

from typing import (
    ClassVar,
    Literal,
    TypeVar,
)


_R = TypeVar('_R', bound=BaseModel)

# 판매처 20곳을 서버가 부르는 동안 SSE 를 받는다 (편도 9초, 왕복 17초 실측). 이보다 길면 받은 데까지 쓴다
SEARCH_STREAM_SECONDS: float = 60.0


def should_retry_naver(exc: BaseException) -> bool:
    """5xx 와 다시 보내면 나을 수 있는 전송 오류(`RETRYABLE_TRANSPORT_ERRORS`)만 재시도한다.

    다시 보내도 같은 브라우저 오류(CORS·프록시·인증서, 첫 화면의 차단·다른 출처·시간 초과인 `EntryPageError`)는 재시도하지 않는다.
    첫 화면 문서의 5xx(`EntryStatusError`)와 첫 화면 연결 실패(`EntryConnectError`)는 API 의 5xx·연결 실패처럼 재시도한다. 429 는 봇 차단이라 짧게 다시 보내면 차단을 늘릴 뿐이다 (요청 제한이 켜져 있으면 쿨다운으로 끝난다).
    """
    if isinstance(exc, HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, RETRYABLE_TRANSPORT_ERRORS)


naver_retry = retry(
    retry=retry_if_exception(should_retry_naver),
    stop=stop_after_attempt(2),
    wait=wait_retry_after,
    reraise=True,
    before_sleep=log_retry_before_sleep,
)
"""조회 전용 공통 재시도: 실패하면 1초 뒤 한 번만 더 보낸다 (모두 2번), 5xx 와 다시 보내면 나을 수 있는 전송 오류(`RETRYABLE_TRANSPORT_ERRORS`: 시간 초과·연결 실패·응답 중 끊김)만. 검색 한 번이 판매처 20곳을 부르므로 한 번만 더 한다."""


def _search_event(event: str | None) -> dict[str, object]:
    """SSE 마지막 이벤트 본문을 JSON 으로. 이벤트가 없거나 검색 결과 이벤트가 아니면 `ValueError` (`PARSE_ERROR`).

    검색 결과 이벤트는 새 검색·캐시 조회·만료된 캐시 조회 모두 `status` 나 `isExpired` 를 준다 (2026-10-17 실측: 국제선 새 검색·캐시 조회·
    없는 version 의 만료 응답, 국내선 검색). 둘 다 없는 이벤트(에러 본문 등)를 모든 필드가 선택인 응답 모델로 검증하면 결과 0건인 정상 검색이 된다.
    """
    if event is None:
        raise ValueError('네이버 항공권 검색 응답에 이벤트가 없습니다')
    # dict 로 읽어 키를 본 뒤 응답 모델이 한 번 더 훑는다. model_validate_json 한 번보다 30ms 느릴 뿐이다 (2026-10-23 ICN→NRT 가격순 150묶음,
    # 마지막 이벤트 2.6MB: 55ms·25ms). 검색 10초 남짓에 비해 작아 키 이름을 그대로 보이는 쪽을 둔다
    loaded = json.loads(event)
    if not isinstance(loaded, dict) or not {'status', 'isExpired'} & loaded.keys():
        # 값에는 추적 ID 같은 것이 섞일 수 있어 키 이름만 싣는다
        shape = f"키: {', '.join(sorted(map(str, loaded))[:10])}" if isinstance(loaded, dict) else f'JSON {type(loaded).__name__}'
        raise ValueError(f'네이버 항공권 검색 응답의 마지막 이벤트가 검색 결과가 아닙니다 ({shape})')
    return loaded


class NaverClient(BaseHTTPClient):
    """네이버 항공권 (flight.naver.com) 비공식 API 클라이언트.

    API 는 `flight-api.naver.com` 하나다. 항공권 검색만 REST(SSE) `POST /flight/international/searchFlights`·
    `/flight/domestic/searchFlights` 이고, 공항
    자동완성·판매처·달력·어디든지·가격 변동은 `POST /graphql` 이다. GraphQL 인트로스펙션이 막혀 있어 쿼리 문자열은 사이트 번들의 것을
    필요한 필드만 남겨 쓴다 (`api/models/request/`). GraphQL 실패는 HTTP 200 의 `errors` 로 오며 여기서 판정하지 않는다.

    action id 는 GraphQL 루트 필드 이름을 snake_case 로 쓴다 (`autocompleteLocations` → `autocomplete_locations`,
    사이트 오퍼레이션 이름이 `getOtaList` 인 `bookingOptions` → `booking_options`, `getPriceTransparency` 인 `priceTransparency` → `price_transparency`). REST 는 경로 세그먼트를 잇는다.

    가격 변동 그래프는 `priceGraph`(웹 오퍼레이션 이름 `GET_PRICE_GRAPH`)이고 로그인 없이 호출된다 (2026-12-05). 변수는 `searchKey`
    (좌석 코드 한 글자 + 구간마다 `<출발일 YYYYMMDD><출발 코드><도착 코드>`, 예 `Y20261217ICNNRT20261221NRTICN`)·`includeEventFare`(웹 기본 true)·
    `nonstop`·`period`(웹은 60)·`departureLocationType`·`arrivalLocationType`(첫 구간, 소문자 `airport`·`city`)이다.
    응답 `averageLowestFare` 는 소수로 올 수 있고, `fares[].lowestFare` 는 값이 없는 날 null 이다 (비즈니스석). 같은 일정의 지난 60일
    날짜별 검색 최저가이지 지금 살 수 있는 가격이 아니다.

    브라우저 `User-Agent` 와 `Accept-Language` 가 둘 다 없으면 모든 요청이 본문 없는 500 이다 (2026-10-11 실측). 브라우저가 늘 붙인다.

    요청은 `https://flight.naver.com/` 을 연 브라우저에서 보내므로 `url_schema` 를 `http` 로 바꾸면 브라우저가 막는다 (CLI 는 이 값을 바꾸지 않는다).
    API 호스트는 첫 화면과 다른 출처라 `credentials: 'include'` 로 쿠키를 싣는다 (웹과 같다).

    Args:
        host: 호스트 (스킴 제외). Defaults to 'flight-api.naver.com'.
        rate_limit: 요청 제한 정책. Defaults to 1초 간격·분당 30회·429 후 15분 쿨다운 (한계를 재지 않은 임시값).

    Attributes:
        base_url: `url_schema` 와 `host` 로 만든 베이스 URL.

    Example:
        >>> with NaverClient() as client:
        ...     client.run_request_autocomplete_locations(
        ...         NaverAutocompleteLocationsRequestPayloadModel(query='도쿄')
        ...     )
    """

    graphql_endpoint: ClassVar[str] = '/graphql'
    flight_international_search_flights_endpoint: ClassVar[str] = '/flight/international/searchFlights'
    flight_domestic_search_flights_endpoint: ClassVar[str] = '/flight/domestic/searchFlights'

    source_name: ClassVar[str] = 'naver'
    default_rate_limit: ClassVar[dict[str, object]] = {
        'min_interval': 1.0,
        'max_per_minute': 30,
        'cooldown': 900,
    }

    browser_entry_url: ClassVar[str] = 'https://flight.naver.com/'
    # 네이버 브라우저 식별 쿠키. 첫 화면이 열리면 1초 안에 생긴다 (2026-11-24 로컬 실측)
    browser_ready_cookie: ClassVar[str | None] = 'NNB'
    # 웹은 `credentials: 'include'` 로 보낸다 (API 는 첫 화면과 다른 출처)
    browser_fetch_credentials: ClassVar[Literal['same-origin', 'include']] = 'include'

    host: str = 'flight-api.naver.com'

    @property
    def browser_api_hosts(self) -> frozenset[str]:
        return frozenset({self.host})

    @property
    def base_url(self) -> str:
        return create_base_url(
            schema=self.url_schema,
            host=self.host
        )

    @property
    def base_header(self) -> dict[str, str]:
        # 브라우저가 연 첫 화면에서 보내므로 UA·Origin·Referer·쿠키·언어는 브라우저가 붙인다 (`core/browser/fetch.py` 의 `BROWSER_OWNED_HEADERS`). 웹이 GraphQL 에 붙이는 Accept 만 둔다
        return {
            'Accept': '*/*',
        }

    @cached_property
    def _client(self) -> Client:
        # 프록시·인증서 검증은 브라우저가 맡는다. httpx 에 프록시를 넘기면 그 mount 가 transport 를 건너뛴다
        return Client(
            base_url=self.base_url,
            headers=self.base_header,
            event_hooks=self.rate_limit_hooks(),
            timeout=self.timeout,
            transport=self.browser_transport()
        )

    @cached_property
    def _async_client(self) -> AsyncClient:
        return AsyncClient(
            base_url=self.base_url,
            headers=self.base_header,
            event_hooks=self.async_rate_limit_hooks(),
            timeout=self.timeout,
            transport=self.async_browser_transport()
        )

    @staticmethod
    def _graphql_body(operation: str, query: str, payload: BaseModel) -> dict[str, object]:
        return {
            'operationName': operation,
            'query': query,
            'variables': payload.model_dump(by_alias=True, exclude_none=True),
        }

    def _graphql(self, operation: str, query: str, payload: BaseModel, model: type[_R]) -> _R:
        response = self._client.post(
            url=self.graphql_endpoint,
            json=self._graphql_body(operation, query, payload)
        )
        raise_for_status(response=response)
        return model.model_validate(response.json())

    async def _agraphql(self, operation: str, query: str, payload: BaseModel, model: type[_R]) -> _R:
        response = await self._async_client.post(
            url=self.graphql_endpoint,
            json=self._graphql_body(operation, query, payload)
        )
        raise_for_status(response=response)
        return model.model_validate(response.json())

    def _stream_last_event(self, endpoint: str, payload: BaseModel, stream_seconds: float) -> dict[str, object]:
        """SSE 를 끝까지(또는 스트림이 열린 뒤 `stream_seconds` 까지) 읽어 마지막 이벤트를 JSON 으로 돌려준다.

        스트림은 브라우저 안에서 읽고 마지막 이벤트 줄만 파이썬으로 넘어온다 (`STREAM_SECONDS_EXTENSION` 이 브라우저가 헤더를 받은 때부터 재는 마감이라 요청 제한 슬롯 대기가 스트림 시간을 깎지 않는다).

        이벤트가 없거나 검색 결과가 아닌 응답은 `BaenggipyoError` 가 아니라 `ValueError` 로 던진다. client 는 응답 검증만 하고 에러 코드를 정하지
        않으며(service 가 정한다), 형식이 어긋난 응답은 `handle_errors` 가 `ValueError` 를 `PARSE_ERROR`(차단 페이지·구조 변경 힌트)로
        낸다 (output-contract.md '에러'). JSON 이 아닌 응답의 `JSONDecodeError` 와 같은 경로다.

        Raises:
            ValueError: 이벤트가 하나도 없거나 마지막 이벤트가 검색 결과가 아닐 때 (`PARSE_ERROR`, `_search_event`).
        """
        with self._client.stream(
            'POST',
            url=endpoint,
            json=payload.model_dump(by_alias=True, exclude_none=True),
            headers={'Accept': 'text/event-stream'},
            extensions={STREAM_SECONDS_EXTENSION: stream_seconds}
        ) as response:
            if response.is_error:
                response.read()
                raise_for_status(response=response)
            event = last_event(response.iter_lines())
        return _search_event(event)

    async def _astream_last_event(self, endpoint: str, payload: BaseModel, stream_seconds: float) -> dict[str, object]:
        """Async variant of `_stream_last_event`."""
        async with self._async_client.stream(
            'POST',
            url=endpoint,
            json=payload.model_dump(by_alias=True, exclude_none=True),
            headers={'Accept': 'text/event-stream'},
            extensions={STREAM_SECONDS_EXTENSION: stream_seconds}
        ) as response:
            if response.is_error:
                await response.aread()
                raise_for_status(response=response)
            event = await alast_event(response.aiter_lines())
        return _search_event(event)

    @naver_retry
    def run_request_flight_international_search_flights(
        self,
        payload: NaverFlightInternationalSearchFlightsRequestPayloadModel,
        stream_seconds: float = SEARCH_STREAM_SECONDS,
    ) -> NaverFlightInternationalSearchFlightsResponseModel:
        """Search international flights via `POST /flight/international/searchFlights` (SSE).

        Retries once (2 attempts in all) on 5xx and retryable transport errors (`RETRYABLE_TRANSPORT_ERRORS`). 요청 제한이 켜져 있으면 429 는 재시도 없이
        `RateLimitedError` 로 끝난다.

        응답은 판매처 하나가 끝날 때마다 결과 전체를 다시 보내는 SSE 다. 스트림을 끝까지 읽고 마지막 이벤트만 검증한다
        (중간에 끊으면 서버가 검색을 버린다). `stream_seconds` 가 지나거나 다음 이벤트가 읽기 시간 상한(`timeout`) 안에 오지
        않으면 그때까지 받은 마지막 이벤트를 돌려주며, 그 경우 `status.is_completed` 가 False 다. 캐시 조회(`initial_request=False`)는
        이벤트 하나가 바로 온다.

        Args:
            payload: 여정·승객·좌석·직항·서버 필터(`flight_filter`)와 새 검색/캐시 조회 구분.
            stream_seconds: 스트림이 열린 뒤 받을 최대 시간 (초). 요청 제한 대기는 넣지 않는다.

        Returns:
            NaverFlightInternationalSearchFlightsResponseModel: 마지막 이벤트 (여정·운임·진행 상태·코드표).

        Raises:
            ValueError: 이벤트가 하나도 없거나 마지막 이벤트가 검색 결과가 아닐 때 (`PARSE_ERROR`).
        """
        event = self._stream_last_event(self.flight_international_search_flights_endpoint, payload, stream_seconds)
        return NaverFlightInternationalSearchFlightsResponseModel.model_validate(event)

    @naver_retry
    async def arun_request_flight_international_search_flights(
        self,
        payload: NaverFlightInternationalSearchFlightsRequestPayloadModel,
        stream_seconds: float = SEARCH_STREAM_SECONDS,
    ) -> NaverFlightInternationalSearchFlightsResponseModel:
        """Async variant of `run_request_flight_international_search_flights`."""
        event = await self._astream_last_event(self.flight_international_search_flights_endpoint, payload, stream_seconds)
        return NaverFlightInternationalSearchFlightsResponseModel.model_validate(event)

    @naver_retry
    def run_request_flight_domestic_search_flights(
        self,
        payload: NaverFlightDomesticSearchFlightsRequestPayloadModel,
        stream_seconds: float = SEARCH_STREAM_SECONDS,
    ) -> NaverFlightDomesticSearchFlightsResponseModel:
        """Search domestic flights via `POST /flight/domestic/searchFlights` (SSE).

        Same retry behaviour as `run_request_flight_international_search_flights`. 국제선과 같은 SSE 이고 완료 표시는
        `status.isComplete` 다. 편 목록은 `flight_filter.filter.type` 의 방향(가는 편·오는 편)만 온다. 결과가 작다 (편도 30KB,
        2026-10-11 실측).

        Args:
            payload: 구간(공항 코드)·승객·편도/왕복·서버 필터와 새 검색/캐시 조회 구분.
            stream_seconds: 스트림이 열린 뒤 받을 최대 시간 (초). 요청 제한 대기는 넣지 않는다.

        Returns:
            NaverFlightDomesticSearchFlightsResponseModel: 마지막 이벤트 (편·판매처별 운임·진행 상태).

        Raises:
            ValueError: 이벤트가 하나도 없거나 마지막 이벤트가 검색 결과가 아닐 때 (`PARSE_ERROR`).
        """
        event = self._stream_last_event(self.flight_domestic_search_flights_endpoint, payload, stream_seconds)
        return NaverFlightDomesticSearchFlightsResponseModel.model_validate(event)

    @naver_retry
    async def arun_request_flight_domestic_search_flights(
        self,
        payload: NaverFlightDomesticSearchFlightsRequestPayloadModel,
        stream_seconds: float = SEARCH_STREAM_SECONDS,
    ) -> NaverFlightDomesticSearchFlightsResponseModel:
        """Async variant of `run_request_flight_domestic_search_flights`."""
        event = await self._astream_last_event(self.flight_domestic_search_flights_endpoint, payload, stream_seconds)
        return NaverFlightDomesticSearchFlightsResponseModel.model_validate(event)

    @naver_retry
    def run_request_booking_options_domestic(
        self,
        payload: NaverBookingOptionsDomesticRequestPayloadModel
    ) -> NaverBookingOptionsDomesticResponseModel:
        """List booking partners of domestic flights via `POST /graphql` (`bookingOptions`, searchType DOMESTIC).

        Same retry behaviour as `run_request_flight_international_search_flights`. 국제선 `booking_options` 와 루트 필드가
        같아 action id 를 `booking_options_domestic` 으로 구분한다.

        Args:
            payload: 검색 조건, 판매처마다 고른 편 전부의 운임(`bookingParams`), 편 ID.

        Returns:
            NaverBookingOptionsDomesticResponseModel: 한 판매처 운임(`otaList`)과 판매처가 다른 왕복 조합(`combined`) 또는 `errors`.
        """
        return self._graphql('bookingOptions', BOOKING_OPTIONS_DOMESTIC_QUERY, payload, NaverBookingOptionsDomesticResponseModel)

    @naver_retry
    async def arun_request_booking_options_domestic(
        self,
        payload: NaverBookingOptionsDomesticRequestPayloadModel
    ) -> NaverBookingOptionsDomesticResponseModel:
        """Async variant of `run_request_booking_options_domestic`."""
        return await self._agraphql('bookingOptions', BOOKING_OPTIONS_DOMESTIC_QUERY, payload, NaverBookingOptionsDomesticResponseModel)

    @naver_retry
    def run_request_autocomplete_locations(
        self,
        payload: NaverAutocompleteLocationsRequestPayloadModel
    ) -> NaverAutocompleteLocationsResponseModel:
        """Search airports and cities via `POST /graphql` (`autocompleteLocations`).

        Same retry behaviour as `run_request_flight_international_search_flights`.

        Args:
            payload: 검색어 (이름 또는 코드)와 공항만 찾을지.

        Returns:
            NaverAutocompleteLocationsResponseModel: 도시·공항·나라 후보 또는 `errors`.
        """
        return self._graphql('autocompleteLocations', AUTOCOMPLETE_LOCATIONS_QUERY, payload, NaverAutocompleteLocationsResponseModel)

    @naver_retry
    async def arun_request_autocomplete_locations(
        self,
        payload: NaverAutocompleteLocationsRequestPayloadModel
    ) -> NaverAutocompleteLocationsResponseModel:
        """Async variant of `run_request_autocomplete_locations`."""
        return await self._agraphql('autocompleteLocations', AUTOCOMPLETE_LOCATIONS_QUERY, payload, NaverAutocompleteLocationsResponseModel)

    @naver_retry
    def run_request_booking_options(
        self,
        payload: NaverBookingOptionsRequestPayloadModel
    ) -> NaverBookingOptionsResponseModel:
        """List booking partners of one itinerary via `POST /graphql` (`getOtaList` → `bookingOptions`).

        Same retry behaviour as `run_request_flight_international_search_flights`. 운임의 `bookingUrl` 이 비었거나
        `bookingUrlSig` 가 빠지면 에러 없이 빈 목록이 온다 (검색 캐시 조회로 채운 reservationUrl·reservationUrlSig 를 넘긴다).

        Args:
            payload: 검색 조건, 항공권의 판매처별 운임, 여정 ID.

        Returns:
            NaverBookingOptionsResponseModel: 판매처 이름·순위·예약 링크 또는 `errors`.
        """
        return self._graphql('getOtaList', BOOKING_OPTIONS_QUERY, payload, NaverBookingOptionsResponseModel)

    @naver_retry
    async def arun_request_booking_options(
        self,
        payload: NaverBookingOptionsRequestPayloadModel
    ) -> NaverBookingOptionsResponseModel:
        """Async variant of `run_request_booking_options`."""
        return await self._agraphql('getOtaList', BOOKING_OPTIONS_QUERY, payload, NaverBookingOptionsResponseModel)

    @naver_retry
    def run_request_price_transparency(
        self,
        payload: NaverPriceTransparencyRequestPayloadModel
    ) -> NaverPriceTransparencyResponseModel:
        """Get the fare conditions (baggage, refund, change) of one seller via `POST /graphql` (`getPriceTransparency` → `priceTransparency`).

        Same retry behaviour as `run_request_flight_international_search_flights`. 판매처 하나마다 한 번 묻는다. 운임의 `priceTransparencyUrl` 이
        비어 있으면(새 검색 응답) 웹도 묻지 않으니 부르지 않는다. GraphQL 실패는 HTTP 200 의 `errors` 로 오며 여기서 판정하지 않는다.

        Args:
            payload: 판매처 코드와 검색 캐시 조회 운임의 운임 조건 주소·서명.

        Returns:
            NaverPriceTransparencyResponseModel: 운임 조건 요약(`tag`)과 상세규정(`detail`) 또는 `errors`.
        """
        return self._graphql('getPriceTransparency', PRICE_TRANSPARENCY_QUERY, payload, NaverPriceTransparencyResponseModel)

    @naver_retry
    async def arun_request_price_transparency(
        self,
        payload: NaverPriceTransparencyRequestPayloadModel
    ) -> NaverPriceTransparencyResponseModel:
        """Async variant of `run_request_price_transparency`."""
        return await self._agraphql('getPriceTransparency', PRICE_TRANSPARENCY_QUERY, payload, NaverPriceTransparencyResponseModel)

    @naver_retry
    def run_request_booking_partners(
        self,
        payload: NaverBookingPartnersRequestPayloadModel
    ) -> NaverBookingPartnersResponseModel:
        """List partner names via `POST /graphql` (`bookingPartners`).

        Same retry behaviour as `run_request_flight_international_search_flights`. 판매처 코드 중 항공사 직판 일부는
        목록에 없다 (검색 판매처 31곳 중 26곳, 2026-10-11 실측).

        Args:
            payload: 변수 없음.

        Returns:
            NaverBookingPartnersResponseModel: 판매처 코드 → 이름 또는 `errors`.
        """
        return self._graphql('bookingPartners', BOOKING_PARTNERS_QUERY, payload, NaverBookingPartnersResponseModel)

    @naver_retry
    async def arun_request_booking_partners(
        self,
        payload: NaverBookingPartnersRequestPayloadModel
    ) -> NaverBookingPartnersResponseModel:
        """Async variant of `run_request_booking_partners`."""
        return await self._agraphql('bookingPartners', BOOKING_PARTNERS_QUERY, payload, NaverBookingPartnersResponseModel)

    @naver_retry
    def run_request_min_prices_by_date(
        self,
        payload: NaverMinPricesByDateRequestPayloadModel
    ) -> NaverMinPricesByDateResponseModel:
        """Get lowest prices per date via `POST /graphql` (`minPricesByDate`).

        Same retry behaviour as `run_request_flight_international_search_flights`. 실시간 가격이 아니라 최근 검색에서
        모은 값이다.

        Args:
            payload: 출발·도착 코드와 종류, 편도·왕복, 왕복 묶음 방식·여행 일수, 직항.

        Returns:
            NaverMinPricesByDateResponseModel: 날짜별 최저가 또는 `errors`.
        """
        return self._graphql('minPricesByDate', MIN_PRICES_BY_DATE_QUERY, payload, NaverMinPricesByDateResponseModel)

    @naver_retry
    async def arun_request_min_prices_by_date(
        self,
        payload: NaverMinPricesByDateRequestPayloadModel
    ) -> NaverMinPricesByDateResponseModel:
        """Async variant of `run_request_min_prices_by_date`."""
        return await self._agraphql('minPricesByDate', MIN_PRICES_BY_DATE_QUERY, payload, NaverMinPricesByDateResponseModel)

    @naver_retry
    def run_request_price_graph(
        self,
        payload: NaverPriceGraphRequestPayloadModel
    ) -> NaverPriceGraphResponseModel:
        """Get the price history graph via `POST /graphql` (`GET_PRICE_GRAPH`, `priceGraph`).

        Same retry behaviour as `run_request_flight_international_search_flights`. 지금 살 수 있는 가격이 아니라 지난 검색에서
        모은 날짜별 최저가다.

        Args:
            payload: 검색 키(좌석 코드·구간별 날짜와 코드), 직항, 기간(일), 첫 구간의 출발·도착 종류.

        Returns:
            NaverPriceGraphResponseModel: 평균과 날짜별 최저가 또는 `errors`.
        """
        return self._graphql('GET_PRICE_GRAPH', PRICE_GRAPH_QUERY, payload, NaverPriceGraphResponseModel)

    @naver_retry
    async def arun_request_price_graph(
        self,
        payload: NaverPriceGraphRequestPayloadModel
    ) -> NaverPriceGraphResponseModel:
        """Async variant of `run_request_price_graph`."""
        return await self._agraphql('GET_PRICE_GRAPH', PRICE_GRAPH_QUERY, payload, NaverPriceGraphResponseModel)

    @naver_retry
    def run_request_min_prices_by_destination(
        self,
        payload: NaverMinPricesByDestinationRequestPayloadModel
    ) -> NaverMinPricesByDestinationResponseModel:
        """Get lowest prices per destination (everywhere) via `POST /graphql` (`minPricesByDestination`).

        Same retry behaviour as `run_request_flight_international_search_flights`. 결과는 인기순이고 가격은 최근 검색에서
        모은 값이다.

        Args:
            payload: 출발 코드, 편도·왕복, 출발 달, 여행 일수, 직항, 국내·국제, 목적지 나라, 소요시간 범위(시간), 가격 범위(원),
                지도에 놓을 수 있는 곳만, 목적지 수 (서비스는 보내지 않는다).

        Returns:
            NaverMinPricesByDestinationResponseModel: 목적지별 최저가 또는 `errors`.
        """
        return self._graphql('minPricesByDestination', MIN_PRICES_BY_DESTINATION_QUERY, payload, NaverMinPricesByDestinationResponseModel)

    @naver_retry
    async def arun_request_min_prices_by_destination(
        self,
        payload: NaverMinPricesByDestinationRequestPayloadModel
    ) -> NaverMinPricesByDestinationResponseModel:
        """Async variant of `run_request_min_prices_by_destination`."""
        return await self._agraphql('minPricesByDestination', MIN_PRICES_BY_DESTINATION_QUERY, payload, NaverMinPricesByDestinationResponseModel)
