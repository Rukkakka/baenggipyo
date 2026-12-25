"""국제선 판매처별 운임 조건: 수하물·변경·환불 (`flight`)."""

import logging

from httpx import (
    HTTPStatusError,
    TransportError,
)

from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.notes import note
from baenggipyo.core.ratelimit import RateLimitedError
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.request.flight.fare_rules import (
    NaverPriceTransparencyRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.response.flight.common import (
    NaverFareModel,
)
from baenggipyo.providers.naver.api.models.response.flight.fare_rules import (
    NaverPriceTransparencyModel,
    NaverTransparencyBaggageModel,
    NaverTransparencyPolicyModel,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFareRules,
    NaverOffer,
)
from baenggipyo.providers.naver.service.flight.constants import (
    MAX_FARE_RULE_FAILURES_IN_A_ROW,
)


logger = logging.getLogger(__name__)


def _kg(baggage: NaverTransparencyBaggageModel | None, pieces: int | None) -> int | float | None:
    """수하물 무게 (kg). 개수를 모르면(None) null, 무게가 0 이하이거나 없으면 null, 정수 값이면 int, 소수면 그대로."""
    if pieces is None or baggage is None or baggage.weight is None or baggage.weight <= 0:
        return None
    weight = baggage.weight
    return int(weight) if float(weight).is_integer() else weight


def _pieces(baggage: NaverTransparencyBaggageModel | None) -> int | None:
    """무료 수하물 개수. 판매처가 확인하지 않았으면(`identified` 가 참이 아니거나 칸이 null) None, 확인했는데 없다고 했거나 개수가 없으면 0 (웹 "불포함")."""
    if baggage is None or baggage.identified is not True:
        return None
    if baggage.available is True and baggage.quantity is not None and baggage.quantity > 0:
        return baggage.quantity
    return 0


# 리뷰 오탐 (2026-12-01): 웹 상세 번들 detail.js 의 환불·일정변경 태그가 identified 가 참이면 available 이 거짓·null 일 때 "환불불가"·"일정변경불가" 로 그린다. 그래서 (False, None) 이 웹과 같다
def _permission(policy: NaverTransparencyPolicyModel | None) -> tuple[bool | None, bool | None]:
    """취소·변경의 (되는지, 수수료가 드는지). 확인하지 않았으면 (None, None), 안 되면 (False, None)."""
    if policy is None or policy.identified is not True:
        return None, None
    if policy.available is True:
        return True, policy.is_fee_needed
    return False, None


def fare_rules_of(transparency: NaverPriceTransparencyModel) -> NaverFareRules | None:
    """판매처 운임 조건 응답을 출력으로. 상세규정(`detail`)이 비었거나 없으면 None (웹이 태그를 그리지 않는다).

    웹은 `detail` 이 비면 `tag` 에 값이 와 있어도 보여 주지 않는다 (2026-12-01 BX265 ICN→NRT: 하나투어·롯데관광·트래블버킷·투어비스는 `detail: []` 인데
    `tag.cancel` 이 "환불 가능·수수료 없음" 으로 왔다). 그 값을 내면 웹에 없는 "환불가능" 을 말하게 된다.
    """
    if not transparency.detail:
        return None
    tag = transparency.tag
    checked = tag.checked if tag else None
    cabin = tag.cabin if tag else None
    checked_pieces = _pieces(checked)
    cabin_pieces = _pieces(cabin)
    refundable, refund_fee = _permission(tag.cancel if tag else None)
    changeable, change_fee = _permission(tag.change if tag else None)
    return NaverFareRules(
        checked_baggage_pieces=checked_pieces,
        checked_baggage_kg=_kg(checked, checked_pieces),
        cabin_baggage_pieces=cabin_pieces,
        cabin_baggage_kg=_kg(cabin, cabin_pieces),
        refundable=refundable,
        refund_fee_needed=refund_fee,
        changeable=changeable,
        change_fee_needed=change_fee,
        # 웹은 이 두 칸이 참일 때만 '마일리지 적립가능'·'사전좌석지정 무료' 태그를 그리고 거짓이면 아무것도 그리지 않는다 (detail.js).
        # 거짓은 판매처가 알리지 않은 것이다: 2026-12-01 BX265 판매처 7곳 중 6곳이 false 였는데 4곳은 detail 이 비었고 2곳은
        # detail.policy.mileage·additionalServices 가 null 이었다 (마일리지가 안 된다고 알린 판매처는 없었다). 그래서 참일 때만 낸다
        mileage_earnable=True if tag and tag.is_mileage_available is True else None,
        free_seat_selection=True if tag and tag.is_seat_selection_available is True else None,
    )


def _fetch_fare_rules(client: NaverClient, fare: NaverFareModel) -> NaverFareRules | None:
    """판매처 하나의 운임 조건 (`getPriceTransparency`). 상세규정이 없으면 None.

    Raises:
        ValueError: GraphQL 에러가 있거나 결과(`priceTransparency`)가 null 일 때. 응답 검증 실패(`ValidationError`)도 `ValueError` 다.
    """
    # 부르는 쪽(`with_fare_rules`)이 운임 조건 주소가 있는 운임만 넘긴다
    response = client.run_request_price_transparency(NaverPriceTransparencyRequestPayloadModel(
        ota_id=fare.partner_code,
        price_transparency_url=fare.price_transparency_url or '',
        price_transparency_url_sig=fare.price_transparency_url_sig,
    ))
    transparency = response.data.price_transparency if response.data else None
    if response.errors or transparency is None:
        raise ValueError('네이버 운임 조건 조회가 에러를 주었거나 결과가 비었습니다')
    return fare_rules_of(transparency)


def with_fare_rules(client: NaverClient, pairs: list[tuple[NaverOffer, NaverFareModel | None]]) -> tuple[list[NaverOffer], list[str]]:
    """출력에 나갈 판매처 운임마다 운임 조건(`fare_rules`)을 붙인다 (판매처마다 요청 1번, 같은 판매처·주소는 한 번만).

    웹 상세는 판매사 목록의 판매처마다 `getPriceTransparency` 를 물어 수하물·환불 태그를 보여 준다. 광고 운임과 운임 조건 주소(`priceTransparencyUrl`)가
    비어 있는 운임(웹도 묻지 않는다)은 묻지 않는다. 판매처 목록은 이미 받았으므로 조회가 실패해도 명령은 실패시키지 않고 그 운임을 `fare_rules` 없이 내고 알린다.
    응답 상태 오류·형식 오류·GraphQL 에러는 그 판매처만 건너뛰고 계속하되, 성공 없이 연달아 3번 나면 서버가 계속 거절하는 것이라 남은 조회를 멈춘다.
    요청 제한·전송 오류(연결·시간 초과)·브라우저 오류(`BaenggipyoError`, 재시도가 첫 화면을 다시 열다 나는 에러)는 같은 길로 더 보내도 같으므로 바로 멈춘다.
    멈추면 받은 것까지 내고 알린다. `fare_rules` 가 붙은 운임은 웹처럼 `baggage_included` 를 위탁 수하물 개수로 정한다.

    Returns:
        tuple[list[NaverOffer], list[str]]: 운임 조건을 붙인 판매처 운임(받은 순서 그대로)과 조회하지 못한 판매처를 알리는 안내.
    """
    targets: dict[tuple[str, str], NaverFareModel] = {}
    for offer, fare in pairs:
        if not offer.ad and fare is not None and fare.price_transparency_url:
            targets.setdefault((fare.partner_code, fare.price_transparency_url), fare)
    rules: dict[tuple[str, str], NaverFareRules | None] = {}
    skipped: set[tuple[str, str]] = set()
    stop_cause: str | None = None
    stop_tail = ''
    # 멈췄을 때 아직 묻지 않은 (판매처, 주소). 멈추게 한 요청이 답을 못 받았으면 그것도 든다
    not_asked: list[tuple[str, str]] = []
    failures_in_a_row = 0
    keys = list(targets)
    for index, key in enumerate(keys):
        try:
            rules[key] = _fetch_fare_rules(client, targets[key])
            failures_in_a_row = 0
        except RateLimitedError as exc:
            logger.warning('요청 제한에 닿아 운임 조건 조회를 멈춥니다: %s', exc.message)
            stop_cause = '요청 제한에 닿아'
            retry_after = exc.details.get('retry_after_seconds') if exc.details else None
            if isinstance(retry_after, int):
                stop_tail = f' ({retry_after}초 뒤 다시 부르면 받을 수 있습니다)'
            not_asked = keys[index:]
        except BaenggipyoError as exc:
            logger.warning('브라우저 오류로 운임 조건 조회를 멈춥니다: %s', exc.message)
            stop_cause = '브라우저 오류로'
            not_asked = keys[index:]
        except TransportError as exc:
            logger.warning('전송 오류로 운임 조건 조회를 멈춥니다: %s', exc)
            stop_cause = '연결 오류·시간 초과로'
            not_asked = keys[index:]
        except (HTTPStatusError, ValueError) as exc:
            logger.warning('판매처 %s 의 운임 조건을 받지 못해 건너뜁니다: %s', key[0], type(exc).__name__)
            skipped.add(key)
            failures_in_a_row += 1
            if failures_in_a_row >= MAX_FARE_RULE_FAILURES_IN_A_ROW:
                stop_cause = '조회가 연달아 실패해'
                not_asked = keys[index + 1:]
        if stop_cause:
            break
    notes: list[str] = []
    # 안내의 수는 출력하는 운임 줄로 센다. 한 판매처에 조회 주소가 둘이고 하나만 실패하면 다른 주소의 줄은 fare_rules 가 붙어 있다
    rows = [(fare.partner_code, fare.price_transparency_url) for offer, fare in pairs if not offer.ad and fare is not None and fare.price_transparency_url]
    skipped_rows = sum(key in skipped for key in rows)
    unasked_rows = sum(key in not_asked for key in rows)
    if skipped_rows:
        notes.append(note('실패', f'판매처 운임 {skipped_rows}개의 조건(수하물·환불)을 받지 못해 fare_rules 없이 냈습니다'))
    if stop_cause and unasked_rows:
        notes.append(note('실패', f'{stop_cause} 판매처 운임 {unasked_rows}개의 조건(수하물·환불)은 받지 못했습니다{stop_tail}'))
    shown: list[NaverOffer] = []
    for offer, fare in pairs:
        found = None if offer.ad or fare is None else rules.get((fare.partner_code, fare.price_transparency_url or ''))
        if found is None:
            shown.append(offer)
            continue
        pieces = found.checked_baggage_pieces
        shown.append(offer.model_copy(update={'fare_rules': found, 'baggage_included': None if pieces is None else pieces > 0}))
    return shown, notes
