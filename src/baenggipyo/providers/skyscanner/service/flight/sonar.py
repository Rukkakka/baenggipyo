"""스카이스캐너 판매처별 가격 조회(sonar): 요청·폴링, 구간별 기내 정보, 판매처 가격 만들기 (`flight`)."""

import time
from decimal import (
    Decimal,
    InvalidOperation,
)

import httpx

from baenggipyo.core.errors import (
    BaenggipyoError,
    SearchIncompleteError,
)
from baenggipyo.core.flight import (
    SegmentAmenities,
)
from baenggipyo.core.notes import note
from baenggipyo.core.ratelimit import RateLimitedError
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.flight.sonar import (
    SkyscannerSonarDateModel,
    SkyscannerSonarItineraryDetailsPollV3RequestPayloadModel,
    SkyscannerSonarItineraryDetailsV3RequestPayloadModel,
    SkyscannerSonarLegModel,
    SkyscannerSonarSearchRequestDetailsModel,
)
from baenggipyo.providers.skyscanner.api.models.response.common import (
    SkyscannerItineraryModel,
    SkyscannerSegmentPlaceModel,
)
from baenggipyo.providers.skyscanner.api.models.response.flight.sonar import (
    SkyscannerSonarItineraryDetailsV3ResponseModel,
    SkyscannerSonarPriceModel,
    SkyscannerSonarPricingItemModel,
)
from baenggipyo.providers.skyscanner.service.common.models import (
    SkyscannerLeg,
)
from baenggipyo.providers.skyscanner.service.common.polling import (
    poll_wait_seconds,
)
from baenggipyo.providers.skyscanner.service.flight.common import (
    passenger_ages,
    per_adult,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    CABIN_CLASS_BY_LABEL,
    SITE_URL,
    SONAR_AMENITY_SHOWN,
    SONAR_CURRENCY,
    SONAR_MISSING_RESPONSES,
    SONAR_MISSING_WHY,
    SONAR_PENDING,
    SONAR_PLANE,
    SONAR_POLL_SECONDS,
    SONAR_PRICE_UNIT,
    SONAR_PRICED,
    SONAR_STAGE,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
    SkyscannerOffer,
)


def sonar_segment_details(sonar: SkyscannerSonarItineraryDetailsV3ResponseModel | None) -> dict[str, tuple[str | None, SegmentAmenities | None]]:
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


def sonar_stopped_note(stopped: BaenggipyoError | httpx.HTTPError | None) -> str:
    """판매처 가격 갱신(폴링)이 끝나기 전에 멈춘 까닭 (`notes` 문구). 요청 제한에 걸렸으면 언제 풀리는지 넣는다."""
    # 리뷰 오탐 (2026-12-19): 같은 "판매처가 더 있을 수 있음" 이 [일부]·[실패] 로 갈린다는 지적. 일부러 나눴다: [일부] 는 시간 상한·요청 제한이라
    # 기다렸다 다시 부르면 되고, [실패] 는 요청 실패·세션 ID 없음이다. 태그 정의는 docs/common.md 안내 태그 표 (그 [실패] 칸이 이 갱신 요청을 적었다)
    # 리뷰 오탐 (2026-12-20): 네이버 flight 운임 조건(fare_rules)은 요청 제한으로 멈춰도 [실패] 라 소스끼리 엇갈린다는 지적.
    # 네이버 운임 조건은 운임 줄은 다 내고 덤 정보(수하물·환불 조건)만 빠지는 덤 조회라 멈춘 까닭과 상관없이 [실패] 다
    # (docs/common.md 안내 태그 표의 [실패] 칸이 그 조회를 적었다). 여기는 판매처 가격 갱신이라 위 주석대로
    # 시간 상한·요청 제한은 [일부], 요청 실패·세션 ID 없음은 [실패] 다
    if stopped is None:
        return note('일부', f'스카이스캐너 판매처 가격 갱신이 끝나기 전에(시간 상한 {SONAR_POLL_SECONDS:g}초) 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다')
    # RateLimitedError 가 BaenggipyoError 의 하위라 먼저 본다
    if isinstance(stopped, RateLimitedError):
        return note('일부', f"스카이스캐너 판매처 가격 갱신이 끝나기 전에 요청 제한에 걸려({stopped.details['retry_after_seconds']}초 뒤 풀림) 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다")
    if isinstance(stopped, BaenggipyoError):
        return note('실패', '스카이스캐너 판매처 가격 응답에 세션 ID 가 없어 갱신을 이어서 묻지 못하고 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다')
    return note('실패', '스카이스캐너 판매처 가격 갱신 요청이 실패해 멈춰, 판매처가 더 있거나 가격이 바뀔 수 있습니다')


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
    """응답이 판매처 운임 목록을 비지 않게 담고 있는지 (가격이 있는지는 `sonar_offers` 가 가른다)."""
    return sonar.itinerary is not None and bool(sonar.itinerary.pricing_options)


def _has_sonar_legs(sonar: SkyscannerSonarItineraryDetailsV3ResponseModel) -> bool:
    """응답이 구간 정보(`itinerary.legs`)를 비지 않게 담고 있는지."""
    return sonar.itinerary is not None and bool(sonar.itinerary.legs)


def run_sonar(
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
    # 운임 목록이 비지 않은 새 응답은 그 운임이 모두 가격 없음이어도 이긴다 (같은 판매처 목록에 대한 서버의 새 판단으로 본다. 가격 있음 판정은 `sonar_offers` 한 곳에만 둔다)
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


def sonar_offers(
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
            price_per_adult_krw=per_adult(total, conditions),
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
