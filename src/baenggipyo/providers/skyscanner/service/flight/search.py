"""스카이스캐너 항공권 검색: 폴링으로 받은 결과를 거르고 줄 세워 공통 항공권 모델로 만든다 (`search flights`)."""

import math
import re

from baenggipyo.core.dates import (
    in_hours,
)
from baenggipyo.core.errors import (
    BaenggipyoError,
)
from baenggipyo.core.flight import (
    SearchLeg,
)
from baenggipyo.core.korean import particle
from baenggipyo.core.notes import in_parens, limit_max_hint, note
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.response.common import (
    SkyscannerAgentModel,
    SkyscannerAllianceModel,
    SkyscannerFilterStatsModel,
    SkyscannerItineraryModel,
    SkyscannerSegmentModel,
)
from baenggipyo.providers.skyscanner.service.common.models import (
    SkyscannerLeg,
)
from baenggipyo.providers.skyscanner.service.common.polling import (
    run_search,
    stopped_early,
)
from baenggipyo.providers.skyscanner.service.flight.common import (
    cheapest_option,
    has_route,
    leg_trip_type,
    local_minute,
    price_fields,
    priced_options,
    reject_nearby_multi_city,
    route_fields,
    search_payload,
    search_url,
    shared_fields,
)
from baenggipyo.providers.skyscanner.service.flight.constants import (
    ALLIANCE_NAME_KEYS,
    DEFAULT_LIMIT,
    MAX_LIMIT,
    SELF_TRANSFER_WARNING,
    SkyscannerAlliance,
    SkyscannerFlightSort,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
    SkyscannerItinerary,
)
from baenggipyo.providers.skyscanner.service.flight.models.search import (
    SkyscannerFlightSearchResult,
    SkyscannerSearchSummary,
    SkyscannerStopPrice,
)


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
    cheapest = cheapest_option(result)
    # 따로 예약하는 조합이면 판매처가 여럿이다
    sellers = [agents[agent_id].name for agent_id in cheapest.agent_ids if agent_id in agents] if cheapest else []
    return {
        **route_fields(result, legs=legs, conditions=conditions, shared=shared),
        **price_fields(
            total,
            conditions,
            # 한 판매처 운임은 판매처마다 하나라 가격을 준 운임 수가 판매처 수다 (ICN→BCN 203건 모두 같았다, 2026-10-11).
            # 판매처 여러 곳에서 따로 예약하는 조합은 운임 하나로 센다
            seller_count=len(priced_options(result)),
            cheapest_seller=' + '.join(name for name in sellers if name) or None,
        ),
    }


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
    if any(in_hours(local_minute(leg.departure), leg_hours) is None for leg, leg_hours in zip(result.legs, hours)):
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
    if not all(in_hours(local_minute(leg.departure), leg_hours) for leg, leg_hours in zip(result.legs, hours)):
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
    departure = local_minute(result.legs[0].departure) if result.legs else None
    price_key = (price is None, price if price is not None else 0.0)
    duration_key = (duration is None, duration or 0)
    departure_key = (departure is None, departure or '')
    if sort == '추천':
        score_key = (result.score is None, -(result.score or 0.0))
        return score_key, price_key, duration_key, departure_key
    if sort == '오는편출발시각':
        returning = local_minute(result.legs[-1].departure) if result.legs else None
        return (returning is None, returning or ''), price_key, duration_key
    if sort == '출발시각':
        return departure_key, price_key, duration_key
    if sort == '소요시간':
        return duration_key, price_key, departure_key
    return price_key, duration_key, departure_key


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
    reject_nearby_multi_city(legs, conditions, '--nearby-origin·--nearby-destination 을 빼거나 편도·왕복으로 찾으세요')
    if sort == '오는편출발시각' and leg_trip_type(legs) != '왕복':
        raise BaenggipyoError(code='INVALID_ARGUMENT', message='오는 편 정렬은 왕복에만 씁니다', hint='--sort 를 바꾸거나 --return 으로 왕복을 찾으세요')
    # 엔티티 ID 는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (flight 는 ID 에서 만들어 입력 오류가 맞으니 감싸지 않는다)
    with built_from_response('스카이스캐너 항공권 검색'):
        payload = search_payload(legs, conditions)
    response, completed, stopped, _ = run_search(client, payload)
    found = response.itineraries.results if response.itineraries else []
    agents = {agent.id: agent for agent in response.itineraries.agents} if response.itineraries else {}
    routed = [result for result in found if has_route(result)]
    # 판매처 운임이 모두 가격 없음(unpricedType, 0원)이면 살 수 있는 가격이 없다. 가격순 맨 앞에 0원으로 오지 않게 뺀다
    # (ICN→BCN 203건 중 0건, 2026-10-11. 일부 운임만 가격 없음인 항공권은 36건)
    priced = [result for result in routed if priced_options(result)]
    multi_city = leg_trip_type(legs) == '다구간'
    alliance_ids, missing_alliances = _alliance_ids(response.itineraries.alliances if response.itineraries else None, conditions.alliances)
    verifiable = [result for result in priced if _verifiable(result, conditions)]
    matched = sorted(
        (result for result in verifiable if _matches(result, conditions, multi_city=multi_city, alliance_ids=alliance_ids)),
        key=lambda result: _sort_key(sort, result),
    )
    notes = []
    if not completed:
        notes.append(note('일부', f'{stopped_early(stopped)} 받은 데까지만 보여 줍니다. 더 싼 항공권이 빠졌을 수 있습니다'))
    if len(routed) < len(found):
        notes.append(note('제외', f'여정 정보가 응답에 없는 항공권 {len(found) - len(routed)}개는 뺐습니다'))
    if len(priced) < len(routed):
        notes.append(note('제외', f'판매처 운임이 모두 가격 없음으로 온 항공권 {len(routed) - len(priced)}개는 뺐습니다'))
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
    # [제외] 는 실제로 뺀 것이 있을 때만이다. 아무것도 빠지지 않았으면 걸렀다는 사실만 [참고] 로 알린다 (리뷰 수정 2026-12-19)
    # 리뷰 수정 (2026-12-25): 가격 있는 항공권이 있는데 판정할 값이 있는 항공권이 하나도 없으면 0개 확정이 아니라 판정 못 함이다
    unjudged = bool(priced) and not verifiable
    if filters and not unjudged:
        dropped = len(matched) < len(found)
        notes.append(note('제외' if dropped else '참고', f"{'·'.join(filters)} 조건은 스카이스캐너가 받지 않아 받은 {len(found)}개에서 걸렀습니다 ({len(matched)}개 남음)"))
    # 조건이 없으면 `_verifiable` 이 늘 참이라 여기 오면 filters 가 있다. 일부만 못 판정했으면 바로 위 "걸렀습니다" 안내가 먼저 붙고,
    # 모두 못 판정했으면(unjudged) 그 안내 없이 아래 안내 하나만 나간다
    if unjudged:
        notes.append(note('제외', f"{'·'.join(filters)} 여부를 판정할 값(경유 수·소요시간·판매 항공사·동맹·출발 시각·경유 공항)이 응답에 없어 받은 항공권 {len(priced)}개를 모두 뺐습니다. 조건에 맞는 항공권이 없다는 뜻이 아닙니다"))
    elif len(verifiable) < len(priced):
        notes.append(note('제외', f"{'·'.join(filters)} 여부를 판정할 값(경유 수·소요시간·판매 항공사·동맹·출발 시각·경유 공항)이 응답에 없는 항공권 {len(priced) - len(verifiable)}개도 뺐습니다"))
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
        notes.append(note('일부', f'조건에 맞는 항공권 {len(matched)}개 중 앞의 {limit}개만 보여 줍니다{in_parens(limit_max_hint(limit, MAX_LIMIT))}'))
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
        url=search_url(legs, conditions, sort),
    )
    shared = shared_fields(legs, conditions, sort)
    shown = [
        SkyscannerItinerary.model_validate(_itinerary_fields(result, agents, legs=legs, conditions=conditions, shared=shared))
        for result in matched[:limit]
    ]
    if conditions.nearby_origin or conditions.nearby_destination:
        different = sum(1 for itinerary in shown if _differs_from_search(itinerary, legs))
        check_airports = 'journeys 의 공항 코드를 확인하세요'
        if different:
            notes.append(note('범위', f'주변 공항 포함으로 찾아 출발·도착 공항이 검색한 공항과 다른 항공권 {different}개가 섞여 있습니다. {check_airports}'))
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
            notes.append(note('범위', f"{'·'.join(city_sides)}를 도시로 검색해 주변 공항 항공권이 섞였는지 가리지 못합니다 (그 도시 밖의 공항이 올 수 있습니다){tail}"))
    self_transfers = sum(1 for itinerary in shown if itinerary.self_transfer)
    if self_transfers:
        notes.append(f'self_transfer 가 true 인 항공권 {self_transfers}개는 {SELF_TRANSFER_WARNING}')
    return SkyscannerFlightSearchResult(
        search=summary,
        total=None if not completed or unjudged else len(matched),
        limit=limit,
        has_more=True if not completed or len(matched) > limit else (None if unjudged else False),
        items=shown,
        notes=notes,
    )
