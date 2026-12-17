import json
import logging

import httpx
import pytest

from baenggipyo.core.errors import (
    BaenggipyoError,
    SearchIncompleteError,
)
from baenggipyo.core.ratelimit import (
    RateLimitedError,
    RateLimitPolicy,
)
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.airport import (
    SkyscannerAutosuggestSearchSearchFlightV1RequestParameterModel,
)
from baenggipyo.providers.skyscanner.api.models.request.common import (
    SkyscannerRadarWebUnifiedSearchPollV2RequestParameterModel,
)
from baenggipyo.providers.skyscanner.api.models.response.common import (
    SkyscannerItineraryModel,
)
from baenggipyo.providers.skyscanner.service.airport import (
    resolve_places,
    search_airports,
)
from baenggipyo.providers.skyscanner.service.common.models import (
    SkyscannerLeg,
    SkyscannerPlace,
)
from baenggipyo.providers.skyscanner.service.explore.explore import explore
from baenggipyo.providers.skyscanner.service.flight.common import (
    flight_id,
    results_url,
)
from baenggipyo.providers.skyscanner.service.flight.detail import (
    get_flight,
    parse_flight_id,
)
from baenggipyo.providers.skyscanner.service.flight.models.common import (
    SkyscannerFlightConditions,
)
from baenggipyo.providers.skyscanner.service.flight.search import (
    _matches,
    search_flights,
)


# --- 봇 차단 ---

def test_bot_block_sets_cooldown_and_next_call_never_reaches_server() -> None:
    # 실제 차단을 다시 받으면 안 되므로 가짜 응답으로 본다. 실제 차단 응답과 같은 모양이다
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(403, json={'reason': 'blocked', 'redirect_to': '/sttc/px/captcha-v2/index.html?url=Lw=='})

    client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0, cooldown=1800))
    real_client = client._client
    client.__dict__['_client'] = httpx.Client(base_url=real_client.base_url, transport=httpx.MockTransport(handler), event_hooks=real_client.event_hooks)
    real_client.close()
    parameter = SkyscannerAutosuggestSearchSearchFlightV1RequestParameterModel(query='ICN')
    with client:
        with pytest.raises(RateLimitedError) as exc:
            client.run_request_autosuggest_search_search_flight_v1(parameter)
        assert exc.value.reason == 'blocked' and exc.value.retry_after > 1700
        with pytest.raises(RateLimitedError):
            client.run_request_autosuggest_search_search_flight_v1(parameter)
    assert len(sent) == 1


# --- 필터·링크 ---

def test_alliance_filter_drops_itinerary_with_any_unaligned_seller_carrier() -> None:
    # 웹은 동맹 없는(allianceId 0) 판매 항공사가 한 비행이라도 섞이면 그 항공권을 뺀다
    def itinerary(*alliance_ids: int) -> SkyscannerItineraryModel:
        segments = [
            {'origin': {'displayCode': 'ICN'}, 'destination': {'displayCode': 'NRT'}, 'marketingCarrier': {'allianceId': alliance_id}}
            for alliance_id in alliance_ids
        ]
        return SkyscannerItineraryModel.model_validate({'id': 'x', 'legs': [{'stopCount': 0, 'segments': segments}]})

    conditions = SkyscannerFlightConditions(alliances=['스카이팀'])
    ids = frozenset({-31998})
    assert _matches(itinerary(-31998, -31998), conditions, multi_city=False, alliance_ids=ids)
    assert not _matches(itinerary(-31998, 0), conditions, multi_city=False, alliance_ids=ids)


def test_results_url_sort_and_prefer_directs() -> None:
    def place(code: str, entity_id: str) -> SkyscannerPlace:
        return SkyscannerPlace(code=code, type='airport', sky_id=code, entity_id=entity_id)

    icn, nrt = place('ICN', '1'), place('NRT', '2')
    common = {'adults': 1, 'children': 0, 'infants': 0, 'cabin': '일반석', 'ages': None, 'nearby_origin': False, 'nearby_destination': False}
    multi = [SkyscannerLeg(origin=icn, destination=nrt, date='2027-01-12'), SkyscannerLeg(origin=nrt, destination=icn, date='2027-01-15'),
             SkyscannerLeg(origin=icn, destination=nrt, date='2027-01-20')]
    assert 'sortby' not in results_url(multi, sort='출발시각', **common)
    round_trip = multi[:2]
    url = results_url(round_trip, sort='오는편출발시각', prefer_directs=True, **common)
    assert 'preferdirects=true' in url and url.endswith('sortby=departure_inbound_asc')


# --- 공항 해석 ---

def test_nearby_airport_candidates_are_shown_but_not_resolved() -> None:
    # GENERAL_SEARCH_V2 항목은 검색한 장소가 아니라 안쪽 AirportInformation 의 근처 공항이다 (2026-11-27 실측 원본에서 쓰는 필드만 남겼다).
    # 웹처럼 근처 공항으로 보여 주고(기준 장소·거리 붙임) 이름 해석에는 넣지 않는다. 안쪽 도시·나라 이름은 빈 글자로 온다
    def place(place_id: str, name: str, iata: str, city_id: str, geo_id: str, container_id: str) -> dict[str, object]:
        return {'PlaceId': place_id, 'PlaceName': name, 'IataCode': iata, 'CityId': city_id, 'CityName': name.split()[0], 'CountryId': 'KR',
                'GeoId': geo_id, 'GeoContainerId': container_id}

    def nearby(outer: dict[str, object], inner_id: str, inner_name: str, geo_id: str, distance: float) -> dict[str, object]:
        inner = {'PlaceId': inner_id, 'PlaceName': inner_name, 'CountryId': 'KR', 'CityId': '', 'IataCode': '', 'CountryName': '', 'CityName': '',
                 'GeoId': geo_id, 'GeoContainerId': '1', 'Distance': {'Value': distance, 'UnitCode': 'kilometre'}}
        return {**outer, 'Tags': ['GENERAL_SEARCH_V2'], 'CountryName': '대한민국', 'AirportInformation': inner}

    seoul = {**place('SELA', '서울', 'SEL', 'SELA', '27538638', '27538638'), 'CountryName': '대한민국'}
    busan_outer = place('PUSA', '부산', 'PUS', '', '27546072', '27546072')
    # 바깥 항목에 PlaceId 가 없는 근처 공항 항목 ('CIA' 의 Ciater, 2026-12-15 실측). 전에는 응답 전체가 PARSE_ERROR 였다
    village = {key: value for key, value in place('', 'Ciater', '', '', '45369489', '45369489').items() if key != 'PlaceId'}
    bodies = {
        '부산': [place('PUS', '부산 김해', '', 'PUSA', '128667080', '27546072'), nearby(busan_outer, 'USN', '울산', '128669101', 61.966)],
        '서울': [seoul, place('GMP', '서울 김포', '', 'SELA', '128668604', '27538638'), nearby(seoul, 'CJJ', '청주', '128668001', 90.0)],
        'CIA': [place('CIA', '로마 참피노', '', 'ROME', '95565076', '27539793'), nearby(village, 'CGK', '자카르타', '95673340', 129.9)],
    }
    client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0))
    client.__dict__['_client'] = httpx.Client(base_url=client.base_url, transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=bodies[request.url.path.rsplit('/', 1)[1]])
    ))
    with client:
        found = {
            query: [(airport.code, airport.type, airport.city, airport.near, airport.distance_km)
                    for airport in search_airports(client, query, limit=10).airports]
            for query in bodies
        }
        resolved = {query: resolve_places(client, query)[0] for query in bodies}
    assert found == {
        '부산': [('PUS', '공항', '부산', None, None), ('USN', '공항', None, '부산', 62.0)],
        '서울': [('SEL', '도시', '서울', None, None), ('GMP', '공항', '서울', None, None), ('CJJ', '공항', None, '서울', 90.0)],
        'CIA': [('CIA', '공항', '로마', None, None), ('CGK', '공항', None, 'Ciater', 129.9)],
    }
    assert [(place.type, place.sky_id) for place in resolved.values()] == [('airport', 'PUS'), ('city', 'SELA'), ('airport', 'CIA')]


# --- 항공권 ID ---

def test_flight_id_round_trips_round_trip_itinerary() -> None:
    # 왕복 항공권 ID 는 두 여정을 | 로 잇는다 (2026-10-11 실측). 따옴표 없이 셸에 넣어도 파이프가 되지 않게 baenggipyo ID 에는 | 가 없어야 한다.
    # 여정 하나의 판매 항공사가 여럿이면 항공사 코드를 , 로 잇는다 (ICN→LHR 202건 중 79건, 2026-10-11 실측)
    seoul = SkyscannerPlace(code='SEL', type='city', sky_id='SELA', entity_id='27538638')
    narita = SkyscannerPlace(code='NRT', type='airport', sky_id='NRT', entity_id='128668889')
    legs = [SkyscannerLeg(origin=seoul, destination=narita, date='2026-11-15'), SkyscannerLeg(origin=narita, destination=seoul, date='2026-11-20')]
    itinerary_id = '12409-2611150810--31158,-32514-1-14788-2611151025|14788-2611201130--31158-0-12409-2611201400'
    conditions = SkyscannerFlightConditions(adults=2, infants=1, cabin='비즈니스석')
    value = flight_id(legs, conditions, itinerary_id)
    assert '|' not in value
    parsed_legs, parsed_conditions, parsed_id = parse_flight_id(value)
    assert [(leg.origin.entity_id, leg.origin.sky_id, leg.destination.sky_id, leg.date) for leg in parsed_legs] == [
        ('27538638', 'SELA', 'NRT', '2026-11-15'),
        ('128668889', 'NRT', 'SELA', '2026-11-20'),
    ]
    assert (parsed_conditions.adults, parsed_conditions.infants, parsed_conditions.cabin) == (2, 1, '비즈니스석')
    assert parsed_id == itinerary_id


def test_flight_id_carries_child_ages_and_nearby_airports() -> None:
    # 나이·주변 공항은 ID 에 담겨야 flight 가 같은 검색을 다시 돌린다. 옛 ID(두 칸 없음)는 그대로 받고, 새 조건이 없으면 ID 가 옛 모양과 같다
    seoul = SkyscannerPlace(code='ICN', type='airport', sky_id='ICN', entity_id='95673659')
    narita = SkyscannerPlace(code='NRT', type='airport', sky_id='NRT', entity_id='128668889')
    legs = [SkyscannerLeg(origin=seoul, destination=narita, date='2027-01-12')]
    itinerary_id = '11876-2701120815--32184-0-12234-2701121020'
    conditions = SkyscannerFlightConditions(children=1, infants=1, adults=1, child_ages=[15, 1], nearby_origin=True, nearby_destination=True)
    value = flight_id(legs, conditions, itinerary_id)
    assert value == f'Y-111-a15.1-n11-95673659.ICN.128668889.NRT.20270112~{itinerary_id}'
    _, parsed, parsed_id = parse_flight_id(value)
    assert (parsed.child_ages, parsed.nearby_origin, parsed.nearby_destination, parsed_id) == ([15, 1], True, True, itinerary_id)
    _, only_origin, _ = parse_flight_id(f'Y-100-n10-95673659.ICN.128668889.NRT.20270112~{itinerary_id}')
    assert (only_origin.nearby_origin, only_origin.nearby_destination) == (True, False)
    plain = flight_id(legs, SkyscannerFlightConditions(), itinerary_id)
    assert plain == f'Y-100-95673659.ICN.128668889.NRT.20270112~{itinerary_id}'
    _, old, _ = parse_flight_id(plain)
    assert (old.child_ages, old.nearby_origin, old.nearby_destination) == (None, False, False)


# --- 검색 폴링 ---

def test_search_returns_received_results_when_next_poll_hits_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    # 요청 상한에 검색 도중 닿을 수 있다. 다음 폴링이 로컬 요청 제한에 걸리면 이미 받은 결과를 버리지 않고 notes 와 함께 돌려준다.
    # 실제 API 로 맞추려면 요청 예산을 일부러 써야 해서 가짜 응답으로 본다
    monkeypatch.setattr('baenggipyo.providers.skyscanner.service.common.polling.POLL_WAITS', (0.0,))
    sent: list[httpx.Request] = []
    body = {
        'context': {'status': 'incomplete', 'sessionId': 's'},
        'itineraries': {'results': [{
            'id': 'X',
            'price': {'raw': 175500.0, 'pricingOptionId': 'p'},
            'legs': [{'stopCount': 0, 'segments': [{'origin': {'displayCode': 'ICN'}, 'destination': {'displayCode': 'NRT'}}]}],
            'pricingOptions': [{'pricingOptionId': 'p', 'agentIds': ['a'], 'price': {'amount': 175500.0}}],
        }], 'agents': []},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json=body)

    # 분당 1회라 검색 POST 뒤 폴링은 60초를 기다려야 하고, 기다릴 수 있는 시간(max_wait)은 0초다
    client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0, max_per_minute=1, max_wait=0))
    client.__dict__['_client'] = httpx.Client(base_url=client.base_url, transport=httpx.MockTransport(handler), event_hooks=client.rate_limit_hooks())
    incheon = SkyscannerPlace(code='ICN', type='airport', sky_id='ICN', entity_id='95673659')
    narita = SkyscannerPlace(code='NRT', type='airport', sky_id='NRT', entity_id='128668889')
    with client:
        result = search_flights(client, [SkyscannerLeg(origin=incheon, destination=narita, date='2026-11-15')])
    assert len(sent) == 1
    assert [itinerary.total_price_krw for itinerary in result.itineraries] == [175500]
    assert any('요청 제한' in note for note in result.notes)


def test_poll_error_message_and_log_hide_session_id_in_path(caplog: pytest.LogCaptureFixture) -> None:
    # 폴링 주소 경로에 검색 세션 ID 가 들어간다. 서버 오류 메시지(에러 JSON 의 message)와 --verbose 요청 로그에는 자리표시자를 남긴
    # 엔드포인트만 싣는다. 서버 오류라 실제 API 로 재현할 수 없어 가짜 응답으로 본다 (404 는 재시도하지 않아 바로 끝난다)
    # CLI 의 configure_logging 처럼 httpx 자체 요청 로그는 끈다. set_level 은 캡처 핸들러 레벨도 바꾸므로 INFO 를 나중에 건다
    caplog.set_level(logging.WARNING, logger='httpx')
    caplog.set_level(logging.INFO)
    client = SkyscannerClient(rate_limit=RateLimitPolicy(enabled=False))
    client.__dict__['_client'] = httpx.Client(
        base_url=client.base_url, transport=httpx.MockTransport(lambda request: httpx.Response(404)), event_hooks=client.rate_limit_hooks(),
    )
    with client, pytest.raises(httpx.HTTPStatusError) as exc:
        client.run_request_radar_web_unified_search_poll_v2(SkyscannerRadarWebUnifiedSearchPollV2RequestParameterModel(session_id='secret-session'), everywhere=False)
    assert 'secret-session' not in str(exc.value) + caplog.text
    assert '/web-unified-search/{session_id}' in str(exc.value)
    assert '/web-unified-search/{session_id} -> 404' in caplog.text


# --- 판매 불가 운임 ---

def test_search_drops_itinerary_whose_offers_are_all_unpriced() -> None:
    # 판매처 운임이 모두 가격 없음(unpricedType, 0원)이면 살 수 있는 가격이 없어 목록에서 뺀다. 가격순 맨 앞에 0원으로 오면 안 된다.
    # 실측(ICN→BCN 203건, 2026-10-11)에는 없던 응답이라 가짜 응답으로 본다
    def itinerary(itinerary_id: str, amount: float, unpriced_type: str | None) -> dict[str, object]:
        return {
            'id': itinerary_id,
            'price': {'raw': amount, 'pricingOptionId': 'p'},
            'legs': [{'stopCount': 0, 'segments': [{'origin': {'displayCode': 'ICN'}, 'destination': {'displayCode': 'NRT'}}]}],
            'pricingOptions': [{'pricingOptionId': 'p', 'agentIds': ['a'], 'price': {'amount': amount}, 'unpricedType': unpriced_type}],
        }

    body = {
        'context': {'status': 'complete', 'sessionId': 's'},
        'itineraries': {'results': [itinerary('PRICED', 175500.0, None), itinerary('UNPRICED', 0.0, 'itinerary_not_returned')], 'agents': []},
    }
    client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0))
    client.__dict__['_client'] = httpx.Client(base_url=client.base_url, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)))
    incheon = SkyscannerPlace(code='ICN', type='airport', sky_id='ICN', entity_id='95673659')
    narita = SkyscannerPlace(code='NRT', type='airport', sky_id='NRT', entity_id='128668889')
    with client:
        result = search_flights(client, [SkyscannerLeg(origin=incheon, destination=narita, date='2026-11-15')])
    assert [itinerary.id.rsplit('~', 1)[1] for itinerary in result.itineraries] == ['PRICED']
    assert any('가격 없음' in note for note in result.notes)


# --- 판매처별 가격 ---

def _sonar_price(krw: int | str) -> dict[str, object]:
    # sonar 금액은 원의 100배 문자열 (UNIT_CENTI)
    return {'currencyCode': 'KRW', 'amount': krw if isinstance(krw, str) else str(krw * 100), 'unit': 'UNIT_CENTI'}


def _sonar_item(agent_id: str, price: dict[str, object], segment_ids: list[str]) -> dict[str, object]:
    return {'agent': {'id': agent_id, 'name': agent_id, 'carrier': False}, 'uri': f'https://www.skyscanner.net/transport_deeplink/{agent_id}', 'price': price, 'segmentIds': segment_ids}


def _flight_client_and_value(
    sonar_options: list[dict[str, object]],
    *,
    sonar_response: dict[str, object] | None = None,
    sonar_requests: list[httpx.Request] | None = None,
    sonar_responses: list[dict[str, object]] | None = None,
    radar_statuses: list[dict[str, object]] | None = None,
) -> tuple[SkyscannerClient, str]:
    """radar 검색은 항공권 X 의 여정만 주고(판매처 운임은 sonar 로 받는다), sonar 는 `sonar_options` 를 준다. 요청 경로로 둘을 가른다.

    `sonar_response` 를 주면 sonar 는 그 응답을 주고, `sonar_requests` 를 주면 sonar 요청을 거기에 쌓는다. `sonar_responses` 는 sonar 요청마다 차례로 주는
    응답이고(끝나면 마지막을 되풀이), `radar_statuses` 는 radar 요청마다 차례로 주는 `context` 다 (끝나면 마지막을 되풀이).
    """
    def segment(segment_id: str, origin: str, destination: str) -> dict[str, object]:
        return {'id': segment_id, 'origin': {'displayCode': origin}, 'destination': {'displayCode': destination}}

    radar = {
        'context': {'status': 'complete', 'sessionId': 's'},
        'itineraries': {
            'results': [{'id': 'X', 'legs': [
                {'stopCount': 0, 'segments': [segment('s1', 'PUS', 'FUK')]}, {'stopCount': 0, 'segments': [segment('s2', 'FUK', 'PUS')]},
            ]}],
            'agents': [],
        },
    }
    sonar = {'pollingCompleted': True, 'bookingSessionId': 'b', 'itinerary': {'id': 'X', 'pricingOptions': sonar_options}}

    sonar_queue = list(sonar_responses or [])
    radar_queue = list(radar_statuses or [])

    def handler(request: httpx.Request) -> httpx.Response:
        if '/sonar/' not in request.url.path:
            context = radar_queue.pop(0) if len(radar_queue) > 1 else radar_queue[0] if radar_queue else radar['context']
            return httpx.Response(200, json={**radar, 'context': context})
        if sonar_requests is not None:
            sonar_requests.append(request)
        if sonar_queue:
            return httpx.Response(200, json=sonar_queue.pop(0) if len(sonar_queue) > 1 else sonar_queue[0])
        return httpx.Response(200, json=sonar_response or sonar)

    busan = SkyscannerPlace(code='PUS', type='airport', sky_id='PUS', entity_id='1')
    fukuoka = SkyscannerPlace(code='FUK', type='airport', sky_id='FUK', entity_id='2')
    legs = [SkyscannerLeg(origin=busan, destination=fukuoka, date='2026-11-15'), SkyscannerLeg(origin=fukuoka, destination=busan, date='2026-11-18')]
    client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0))
    client.__dict__['_client'] = httpx.Client(base_url=client.base_url, transport=httpx.MockTransport(handler))
    return client, flight_id(legs, SkyscannerFlightConditions(), 'X')


def test_flight_limit_never_splits_multi_seller_combo() -> None:
    # 판매처 여러 곳에서 따로 예약하는 조합은 예약 단위마다 한 줄이라, --limit 이 줄을 세면 한 구간만 남아 나머지를 예약할 수 없다.
    # sonar 는 운임을 금액 순서로 주고 baenggipyo 는 그 순서를 지키므로(웹과 같다), 가장 싼 조합(대표 가격)이 맨 앞에 와서 --limit 에 잘리지 않아야 한다.
    # 조합과 그것을 가르는 limit 이 겹쳐야 나오는 드문 경우라 가짜 응답으로 본다 (실측은 2026-10-12 인천↔도쿄 왕복 응답으로 한 번 했다)
    whole = [
        {'id': agent_id, 'price': _sonar_price(amount), 'pricingItems': [_sonar_item(agent_id, _sonar_price(amount), ['s1', 's2'])]}
        for agent_id, amount in (('a', 200000), ('b', 210000))
    ]
    combo = {'id': 'c', 'mashup': True, 'price': _sonar_price(150000),
             'pricingItems': [_sonar_item('ze', _sonar_price(70000), ['s1']), _sonar_item('tw', _sonar_price(80000), ['s2'])]}
    sellers: dict[int, list[str | None]] = {}
    for limit in (1, 2):
        client, value = _flight_client_and_value([combo, *whole])
        with client:
            detail, _ = get_flight(client, value, offer_limit=limit)
        sellers[limit] = [offer.seller for offer in detail.offers]
    assert sellers == {1: ['ze', 'tw'], 2: ['ze', 'tw', 'a']}
    assert detail.cheapest_seller == 'ze + tw'
    assert detail.total_price_krw == 150000 and detail.seller_count == 3


def test_flight_seller_count_counts_sellers_not_fares() -> None:
    # 같은 판매처가 원래 운임과 연결 운임을 함께 주면 판매처는 둘이고 운임은 셋이다 (출력 계약: seller_count 는 판매처 수)
    def option(agent_id: str, amount: int, **extra: object) -> dict[str, object]:
        return {'id': f'{agent_id}{amount}', 'price': _sonar_price(amount), 'pricingItems': [_sonar_item(agent_id, _sonar_price(amount), ['s1', 's2'])], **extra}

    client, value = _flight_client_and_value([option('a', 300000), option('a', 150000, linkedItinerary=True), option('b', 310000)])
    with client:
        detail, notes = get_flight(client, value)
    assert detail.seller_count == 2
    assert [(offer.seller, offer.total_price_krw) for offer in detail.offers] == [('a', 300000), ('b', 310000), ('a', 150000)]
    assert any('판매처 2곳이 운임 3개' in note for note in notes)


def test_flight_drops_unreadable_sonar_fares_and_rounds_centi_up() -> None:
    # sonar 의 가격 없음 운임 모양은 실측하지 못했다 (78개 모두 가격 있음). 통화·단위가 다르거나 정수가 아닌 금액·0원은 환율·추측 없이 빼고(웹도 0원은 가격 없음), centi 는 올린다
    def option(option_id: str, price: dict[str, object], **extra: object) -> dict[str, object]:
        return {'id': option_id, 'price': price, 'pricingItems': [_sonar_item(option_id, price, ['s1', 's2'])], **extra}

    client, value = _flight_client_and_value([
        option('ceil', _sonar_price('20000050')),
        option('usd', {**_sonar_price(100), 'currencyCode': 'USD'}),
        option('unit', {**_sonar_price(100), 'unit': 'UNIT_WHOLE'}),
        option('text', _sonar_price('abc')),
        option('unpriced', _sonar_price(100), unpricedType='UNPRICED_TYPE_ITINERARY_NOT_RETURNED'),
        option('zero', _sonar_price(0)),
    ])
    with client:
        detail, notes = get_flight(client, value)
    assert [(offer.seller, offer.total_price_krw) for offer in detail.offers] == [('ceil', 200001)]
    assert detail.seller_count == 1
    assert any('가격을 읽을 수 없거나 가격 없음으로 온 판매처 운임 5개' in note for note in notes)


def test_flight_missing_sonar_itinerary_is_search_incomplete(monkeypatch: pytest.MonkeyPatch) -> None:
    # radar 에서 찾았는데 sonar 가 itinerary null 만 이어 주면 매진으로 단정하지 않고, 세 번에 끊어 SEARCH_INCOMPLETE 로 낸다 (2026-11-29 리뷰)
    monkeypatch.setattr('baenggipyo.providers.skyscanner.service.common.polling.POLL_WAITS', (0.0,))
    sent: list[httpx.Request] = []
    client, value = _flight_client_and_value(
        [], sonar_response={'pollingCompleted': False, 'bookingSessionId': 'b', 'itinerary': None}, sonar_requests=sent,
    )
    with client, pytest.raises(SearchIncompleteError) as raised:
        get_flight(client, value)
    assert raised.value.details['reason'] == 'SEARCH_INCOMPLETE'
    assert len(sent) == 3


def test_flight_only_unreadable_sonar_price_is_parse_error() -> None:
    # 가격 있음 판정인데 단위를 읽을 수 없는 운임뿐이면 매진이 아니라 형식 문제라 PARSE_ERROR 로 낸다 (감시가 고장으로 센다, 2026-11-29 리뷰)
    price = {**_sonar_price(100), 'unit': 'UNIT_WHOLE'}
    client, value = _flight_client_and_value([
        {'id': 'whole', 'price': price, 'pricingItems': [_sonar_item('whole', price, ['s1', 's2'])]},
    ])
    with client, pytest.raises(BaenggipyoError) as raised:
        get_flight(client, value)
    assert raised.value.code == 'PARSE_ERROR'
    assert raised.value.details['reason'] == 'PRICE_UNREADABLE'


def _sonar_poll(options: list[dict[str, object]] | None, *, completed: bool) -> dict[str, object]:
    itinerary = None if options is None else {'id': 'X', 'pricingOptions': options}
    return {'pollingCompleted': completed, 'bookingSessionId': 'b', 'itinerary': itinerary}


def _sonar_option(agent_id: str, amount: int) -> dict[str, object]:
    return {'id': agent_id, 'price': _sonar_price(amount), 'pricingItems': [_sonar_item(agent_id, _sonar_price(amount), ['s1', 's2'])]}


def test_flight_keeps_sonar_fares_when_later_polls_are_null(monkeypatch: pytest.MonkeyPatch) -> None:
    # 받은 운임 뒤에 itinerary null 이 이어져도 그 항공권이 없다고 보지 않고, 완료 표시까지 묻되 받은 운임을 낸다 (review-checklist correctness-1)
    monkeypatch.setattr('baenggipyo.providers.skyscanner.service.common.polling.POLL_WAITS', (0.0,))
    sent: list[httpx.Request] = []
    client, value = _flight_client_and_value(
        [], sonar_requests=sent,
        sonar_responses=[
            _sonar_poll([_sonar_option('a', 200000)], completed=False),
            _sonar_poll(None, completed=False), _sonar_poll(None, completed=False), _sonar_poll(None, completed=True),
        ],
    )
    with client:
        detail, _ = get_flight(client, value)
    assert [(offer.seller, offer.total_price_krw) for offer in detail.offers] == [('a', 200000)]
    assert len(sent) == 4


def test_flight_keeps_sonar_fares_when_last_poll_has_empty_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr('baenggipyo.providers.skyscanner.service.common.polling.POLL_WAITS', (0.0,))
    client, value = _flight_client_and_value(
        [], sonar_responses=[_sonar_poll([_sonar_option('a', 200000)], completed=False), _sonar_poll([], completed=True)],
    )
    with client:
        detail, _ = get_flight(client, value)
    assert [(offer.seller, offer.total_price_krw) for offer in detail.offers] == [('a', 200000)]


def test_flight_does_not_count_null_polls_after_itinerary_was_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    # 운임 목록이 비었어도 itinerary 를 받았으면 항공권은 있다. 뒤의 null 을 없는 항공권으로 세지 않고 가격 있는 운임이 올 때까지 묻는다
    monkeypatch.setattr('baenggipyo.providers.skyscanner.service.common.polling.POLL_WAITS', (0.0,))
    client, value = _flight_client_and_value(
        [],
        sonar_responses=[
            _sonar_poll([], completed=False),
            _sonar_poll(None, completed=False), _sonar_poll(None, completed=False), _sonar_poll(None, completed=False),
            _sonar_poll([_sonar_option('a', 200000)], completed=True),
        ],
    )
    with client:
        detail, _ = get_flight(client, value)
    assert [(offer.seller, offer.total_price_krw) for offer in detail.offers] == [('a', 200000)]


@pytest.mark.parametrize(('last_session_id', 'expected'), [(None, 's'), ('s2', 's2')])
def test_flight_sends_last_known_search_session_id_to_sonar(
    monkeypatch: pytest.MonkeyPatch, last_session_id: str | None, expected: str,
) -> None:
    # 마지막 검색 폴링 응답이 sessionId 를 빠뜨려도 앞에서 받은 값으로, 새 값을 주면 그 값으로 판매처 가격을 묻는다
    monkeypatch.setattr('baenggipyo.providers.skyscanner.service.common.polling.POLL_WAITS', (0.0,))
    sent: list[httpx.Request] = []
    last: dict[str, object] = {'status': 'complete'}
    if last_session_id:
        last['sessionId'] = last_session_id
    client, value = _flight_client_and_value(
        [_sonar_option('a', 200000)], sonar_requests=sent, radar_statuses=[{'status': 'incomplete', 'sessionId': 's'}, last],
    )
    with client:
        get_flight(client, value)
    assert json.loads(sent[0].content)['searchSessionId'] == expected


# --- 어디든지 ---

def test_explore_puts_unpriced_city_last_with_null_and_direct_drops_it() -> None:
    # 웹은 flightQuotes 가 없는 도시를 가격 없는 카드로 목록 맨 끝에 보여 준다 (2026-12-01 실측: 서울 2027-06 어디든지 마쓰야마).
    # 직항이면 웹이 직항 버킷만 써서 그 도시가 없다. 응답 모양이 드물어 가짜 응답으로 본다
    def city(sky_code: str, name: str, price: float | None) -> dict[str, object]:
        content: dict[str, object] = {'location': {'skyCode': sky_code, 'name': name, 'type': 'City'}, 'parentLocation': {'skyCode': 'JP', 'name': '일본'}}
        if price is not None:
            content['flightQuotes'] = {'cheapest': {'rawPrice': price, 'direct': True}, 'direct': {'rawPrice': price, 'direct': True}}
        return {'type': 'LOCATION', 'content': content}

    body = {
        'context': {'status': 'complete', 'sessionId': 's'},
        'everywhereDestination': {
            'context': {'status': 'complete'},
            'results': [city('MYJ', '마쓰야마', None), city('TYOA', '도쿄', 200000.0), city('OSAA', '오사카', 150000.0)],
        },
    }
    origin = SkyscannerPlace(code='SEL', type='city', sky_id='SEL', entity_id='27538638')
    results = {}
    for direct in (False, True):
        client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0))
        client.__dict__['_client'] = httpx.Client(base_url=client.base_url, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)))
        with client:
            results[direct] = explore(client, origin, direct=direct)
    assert [(d.city, d.min_price_per_adult_krw) for d in results[False].destinations] == [('오사카', 150000), ('도쿄', 200000), ('마쓰야마', None)]
    assert results[False].destinations[-1].direct is None
    assert any('웹처럼 맨 뒤에 두었습니다' in note for note in results[False].notes)
    assert [d.city for d in results[True].destinations] == ['오사카', '도쿄']
    assert any('직항 지표 가격이 없는 도시 1곳은 뺐습니다' in note for note in results[True].notes)


def test_explore_limit_cutting_unpriced_cities_says_so_instead_of_putting_them_last() -> None:
    # 가격 없는 도시는 맨 뒤라 --limit 에 모두 잘리면 출력에 null 줄이 없다. 그때 "맨 뒤에 두었습니다" 가 아니라 잘렸다고 알린다
    def city(sky_code: str, price: float | None) -> dict[str, object]:
        content: dict[str, object] = {'location': {'skyCode': sky_code, 'name': sky_code, 'type': 'City'}, 'parentLocation': {'skyCode': 'JP', 'name': '일본'}}
        if price is not None:
            content['flightQuotes'] = {'cheapest': {'rawPrice': price, 'direct': True}, 'direct': {'rawPrice': price, 'direct': True}}
        return {'type': 'LOCATION', 'content': content}

    body = {
        'context': {'status': 'complete', 'sessionId': 's'},
        'everywhereDestination': {'context': {'status': 'complete'}, 'results': [city('MYJ', None), city('TYOA', 200000.0), city('OSAA', 150000.0)]},
    }
    origin = SkyscannerPlace(code='SEL', type='city', sky_id='SEL', entity_id='27538638')
    client = SkyscannerClient(rate_limit=RateLimitPolicy(min_interval=0))
    client.__dict__['_client'] = httpx.Client(base_url=client.base_url, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)))
    with client:
        result = explore(client, origin, limit=2)
    assert [d.city for d in result.destinations] == ['OSAA', 'TYOA']
    assert any('맨 뒤라 --limit 에 잘렸습니다' in note for note in result.notes)
    assert not any('웹처럼 맨 뒤에 두었습니다' in note for note in result.notes)
