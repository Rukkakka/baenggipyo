"""판매처 도우미: 판매처 없음 에러, 광고 판매처·판매처 종류 판별, 판매처 이름표, 결제당일 무료취소 표시 (`search flights`·`flight`)."""

import json
import logging
import time

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.flight import (
    SellerType,
)
from baenggipyo.core.state import (
    state_dir,
    write_json_atomic,
)
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.request.common import (
    NaverBookingPartnersRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.response.common import (
    NaverOtaModel,
)
from baenggipyo.providers.naver.service.common.constants import (
    AIRLINE_OTA_TYPES,
    PARTNER_NAMES_FILE,
    PARTNER_NAMES_TTL_SECONDS,
)
from baenggipyo.providers.naver.service.common.response import unwrap_graphql


logger = logging.getLogger(__name__)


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


def is_ad_ota(ota: NaverOtaModel) -> bool:
    # 실시간 가격이 아닌 판매처. 웹은 판매사 목록 맨 위 광고 칸에 보여 준다 (국제선·국내선 같은 규칙)
    return ota.active is not None and ota.active.realtime is False


def seller_type_of(ota_type: str | None) -> SellerType | None:
    """판매처 조회의 판매처 유형(`otaType`)을 항공사·여행사로. 유형이 없으면 None."""
    if not ota_type:
        return None
    return '항공사' if ota_type in AIRLINE_OTA_TYPES else '여행사'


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


def same_day_free_cancel(ota: NaverOtaModel, *, eligible: bool) -> bool | None:
    """웹이 "결제당일 무료취소" 태그를 보여 주는 운임이면 True, 아니면 None (키 없음).

    웹은 판매처의 `refundPolicy.isFreeSameDayRefundable` 과 운임·좌석 쪽 조건(`eligible`)이 모두 참일 때만 태그를 단다.
    `eligible` 은 국제선이면 그 운임의 `isFreeSameDayRefundable`, 국내선이면 고른 편의 좌석이 환불불가(NR)가 아니라는 것이다.
    """
    refundable = ota.refund_policy is not None and ota.refund_policy.is_free_same_day_refundable is True
    return True if refundable and eligible else None
