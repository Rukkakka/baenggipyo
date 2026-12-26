"""스카이스캐너 검색 폴링과 일찍 멈춘 안내 (`search flights`·`search destinations`)."""

import time

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.ratelimit import RateLimitedError
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.common import (
    SkyscannerRadarWebUnifiedSearchPollV2RequestParameterModel,
    SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel,
)
from baenggipyo.providers.skyscanner.api.models.response.common import (
    SkyscannerRadarWebUnifiedSearchV2ResponseModel,
)
from baenggipyo.providers.skyscanner.service.common.constants import (
    POLL_SECONDS,
    POLL_WAITS,
    STOP_PHRASE_BY_REASON,
)


def poll_wait_seconds(poll_count: int) -> float:
    """n 번째 폴링 전에 기다릴 초."""
    return POLL_WAITS[min(poll_count, len(POLL_WAITS) - 1)]


def run_search(
    client: SkyscannerClient,
    payload: SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel,
    poll_seconds: float = POLL_SECONDS,
) -> tuple[SkyscannerRadarWebUnifiedSearchV2ResponseModel, bool, BaenggipyoError | None, str | None]:
    """검색을 시작하고 `complete` 가 될 때까지 폴링한다 (요청 1회 + 폴링).

    완료는 응답의 `context.status` 로만 판정한다. 폴링 응답이 `sessionId` 를 빠뜨려도 같은 검색이라 처음 받은 값으로 계속 묻는다.
    세션 ID 를 한 번도 받지 못했거나(빈 문자열 포함), 진행 중(`incomplete`)도 완료(`complete`)도 아닌 응답(`context`·상태가 빠졌거나 모르는 값)이
    오면 더 묻지 못해 미완료로 끝낸다. 시간 상한에 닿은 것(잠시 뒤 다시 부르면 끝날 수 있다)과 가르도록 그 까닭을 `PARSE_ERROR` 로 함께
    돌려준다 (다시 불러도 같다).
    다음 폴링이 로컬 요청 제한(분당 상한, 쿨다운)에 걸리면 에러로 끝내지 않고 그때까지 받은 응답을 돌려준다. 이미 받은 결과와 쓴 요청을 버리지 않는다.
    폴링 요청의 슬롯을 기다리는 시간도 폴링 시간 상한에 넣어, 상한 안에 슬롯이 나지 않을 때도 같이 멈춘다. 다만 폴링 요청 자체가 실패하면
    (서버 오류 재시도가 요청 제한에 걸린 경우 포함) 앞 응답을 이미 놓아 에러로 끝난다.

    Returns:
        tuple[응답, 완료 여부, 멈춘 까닭, 세션 ID]: 시간 상한·요청 제한에 닿았거나 완료 표시를 받지 못하면 그때까지 받은 응답과 False.
            멈춘 까닭은 요청 제한에 걸렸을 때(`RateLimitedError`, 언제 풀리는지 알릴 때 쓴다)와 세션 ID 가 없거나 진행 상태를 알 수 없어
            더 묻지 못했을 때(`PARSE_ERROR`, reason 은 `STOP_PHRASE_BY_REASON` 의 키)만 있다. 시간 상한에 닿았거나 끝까지 받았으면 None 이다.
            세션 ID 는 지금까지 받은 마지막 값이다 (마지막 응답이 빠뜨려도 앞에서 받은 값, 한 번도 받지 못했으면 None). 마지막 응답의 `context`
            로는 알 수 없어 따로 돌려주며, 같은 검색의 후속 요청(sonar 판매처 가격 등)에 넘긴다.
    """
    response = client.run_request_radar_web_unified_search_v2(payload)
    # 폴링 시간은 첫 응답을 받은 뒤부터 잰다. 요청 제한 훅이 POST 앞에서 슬롯을 기다린 시간(최대 max_wait)이 폴링 시간을 깎지 않게 한다
    started = time.monotonic()
    session_id = response.context.session_id if response.context else None
    polls = 0
    while response.context is not None and response.context.status == 'incomplete':
        session_id = response.context.session_id or session_id
        if not session_id:
            return response, False, BaenggipyoError(
                code='PARSE_ERROR',
                message='스카이스캐너 검색 응답에 세션 ID 가 없어 남은 결과를 이어서 묻지 못했습니다',
                hint='비공식 API 응답 형식이 바뀌었을 수 있습니다. 다른 소스를 쓰세요',
                details={'reason': 'SESSION_ID_MISSING'},
            ), None
        wait = poll_wait_seconds(polls)
        if time.monotonic() - started + wait > poll_seconds:
            return response, False, None, session_id
        time.sleep(wait)
        # 세션 ID 는 검색 응답 값이라 검증 실패는 입력 오류(INVALID_ARGUMENT)가 아니다
        with built_from_response('스카이스캐너 검색 폴링'):
            parameter = SkyscannerRadarWebUnifiedSearchPollV2RequestParameterModel(session_id=session_id)
        # 큰 검색은 응답 한 벌이 수백 MB 다. 다음 응답을 받는 동안 앞 응답을 들고 있지 않게 먼저 놓는다. 놓으면 폴링이 실패할 때 받은 결과도
        # 잃으므로, 놓기 전에 폴링 요청의 슬롯을 예약해 둔다. 분당 상한(30회)이나 다른 프로세스가 쓴 요청 때문에 검색 도중에 닿을 수 있다.
        # 슬롯은 폴링 시간 상한 안의 것만 잡는다. 요청 제한 훅이 슬롯까지 기다리는 시간(최대 max_wait)이 상한 검사 뒤에 붙어 상한을 넘기지 않게 한다.
        # 예약한 뒤에 다른 프로세스가 쿨다운을 걸거나 서버가 막으면(봇 차단) 여전히 에러로 끝난다. 폴링이 서버 오류로 재시도하면 재시도는 슬롯을
        # 새로 잡으므로 그때 상한에 걸려도 에러로 끝난다 (재시도 슬롯까지 미리 잡으면 대개 쓰지 않을 슬롯이 분당 상한을 깎는다)
        try:
            client.rate_limiter.reserve_ahead(within=max(0.0, poll_seconds - (time.monotonic() - started)))
        except RateLimitedError as exc:
            return response, False, exc, session_id
        del response
        response = client.run_request_radar_web_unified_search_poll_v2(parameter, everywhere=bool(payload.target_geo_level))
        polls += 1
    # 루프 맨 위에서만 갱신하므로 마지막 폴링 응답의 세션 ID 는 여기서 받는다 (빈 글자는 없는 것으로 본다)
    session_id = (response.context.session_id if response.context else None) or session_id or None
    status = response.context.status if response.context else None
    if status == 'complete':
        return response, True, None, session_id
    # 진행 중이 아닌데 완료도 아니면 기다려도 바뀌지 않는다. 시간 상한에 멈췄다고 하면 flight 가 SEARCH_INCOMPLETE(잠시 뒤 다시)를 내고,
    # 매일 API 감시도 고장이 아닌 확인 못 함으로 보아 응답 형식이 바뀐 것을 놓친다
    return response, False, BaenggipyoError(
        code='PARSE_ERROR',
        message=f"스카이스캐너 검색 응답의 진행 상태를 알 수 없어(status: {status or '없음'}) 검색이 끝났는지 모릅니다",
        hint='비공식 API 응답 형식이 바뀌었을 수 있습니다. 다른 소스를 쓰세요',
        details={'reason': 'SEARCH_STATUS_UNKNOWN'},
    ), session_id


def stopped_early(stopped: BaenggipyoError | None) -> str:
    """검색 완료를 받기 전에 멈춘 까닭 (`notes` 문구 앞부분, `run_search` 의 멈춘 까닭). 요청 제한에 걸렸으면 언제 풀리는지 넣는다."""
    if stopped is None:
        return f'스카이스캐너가 검색 완료를 알리기 전에(시간 상한 {POLL_SECONDS:g}초) 멈춰'
    if isinstance(stopped, RateLimitedError):
        return f"스카이스캐너가 검색 완료를 알리기 전에 요청 제한에 걸려({stopped.details['retry_after_seconds']}초 뒤 풀림) 멈춰"
    # 그 밖의 까닭은 다시 불러도 같은 PARSE_ERROR 뿐이다 (run_search)
    return STOP_PHRASE_BY_REASON[stopped.details['reason']]
