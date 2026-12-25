from collections.abc import Callable

import httpx
import pytest

from baenggipyo.core.errors import BaenggipyoError
from baenggipyo.core.ratelimit import RateLimitedError
from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.models.request.flight.common import (
    NaverFlightInternationalSearchFlightsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.request.flight.fare_rules import (
    NaverPriceTransparencyRequestPayloadModel,
)
from baenggipyo.providers.naver.api.models.response.domestic.common import (
    NaverDomesticFareModel,
    NaverDomesticFlightModel,
)
from baenggipyo.providers.naver.api.models.response.flight.common import (
    NaverFareModel,
    NaverFlightInternationalSearchFlightsResponseModel,
    NaverItineraryModel,
)
from baenggipyo.providers.naver.api.models.response.flight.detail import (
    NaverBookingOptionsResponseModel,
)
from baenggipyo.providers.naver.api.models.response.flight.fare_rules import (
    NaverPriceTransparencyResponseModel,
)
from baenggipyo.providers.naver.service.common.models import (
    NaverFlightConditions,
    NaverLeg,
    NaverLocation,
)
from baenggipyo.providers.naver.service.common.search import (
    check_next_shape,
    next_token,
    read_next,
)
from baenggipyo.providers.naver.service.domestic.common import (
    domestic_flight_id,
    fare_per_person,
    fare_total,
)
from baenggipyo.providers.naver.service.domestic.detail import parse_domestic_flight_id
from baenggipyo.providers.naver.service.flight.common import (
    _journey,
    card_discount_fare,
    flight_id,
    general_fare,
)
from baenggipyo.providers.naver.service.flight.detail import (
    get_flight,
    parse_flight_id,
)
from baenggipyo.providers.naver.service.flight.models import NaverItineraryDetail
from baenggipyo.providers.naver.service.flight.search import search_flights


def fare(partner: str, fare_type: str, adult: int) -> NaverFareModel:
    return NaverFareModel.model_validate({'partnerCode': partner, 'fareType': fare_type, 'adult': {'totalFare': adult}})


# --- 대표 가격 ---

def test_card_discount_is_never_the_representative_price() -> None:
    # 카드 실적 할인가가 더 싸도 대표 가격은 모든 결제수단(A01) 최저가다 (2026-10-11 결정)
    fares = [fare('P1', 'A01/B80', 100), fare('P2', 'A01', 130), fare('P3', 'A01', 120), fare('P4', 'A07', 90)]
    general = general_fare(fares)
    assert general is not None and general.partner_code == 'P3'
    discount = card_discount_fare(fares, general)
    assert discount is not None and discount.fare_type == 'A01/B80'
    # 대표 가격보다 싸지 않은 할인은 따로 내지 않는다
    assert card_discount_fare([fare('P1', 'A01/B80', 125), fare('P3', 'A01', 120)], general) is None


def test_flight_price_comes_from_listed_sellers_and_cut_search_is_noted(monkeypatch: pytest.MonkeyPatch) -> None:
    # 실시간이 아닌 판매처(P2, 웹은 광고 칸에 보여 준다)는 ad 를 달아 네이버 순서대로 내고, 가장 싸도 대표 가격·가장 싼 운임·링크는 실시간 판매처로 정한다.
    # 캐시 조회가 시간 상한에 끊긴 채 항공권을 찾으면 일부 판매처만 반영됐다고 알린다. 끊긴 캐시 조회는 실제 API 로 재현할 수 없어 가짜 응답으로 본다
    itinerary_id = '20261115ICNNRTZE0605'
    point = {'airportCode': 'ICN', 'dateTime': '202611150800'}
    event = NaverFlightInternationalSearchFlightsResponseModel.model_validate({
        'status': {'isCompleted': False, 'completedPartnerCount': 3, 'requestedPartnerCount': 20},
        'itineraries': [{'itineraryId': itinerary_id, 'segments': [
            {'departure': point, 'arrival': point | {'airportCode': 'NRT'}, 'marketingCarrier': {'airlineCode': 'ZE', 'flightNumber': '0605'}},
        ]}],
        'fareMappings': [{'itineraryIds': itinerary_id, 'fares': [
            {'partnerCode': 'P1', 'fareType': 'A01', 'adult': {'totalFare': 100000}, 'reservationUrl': 'https://p1'},
            {'partnerCode': 'P2', 'fareType': 'A01', 'adult': {'totalFare': 90000}, 'reservationUrl': 'https://p2'},
        ]}],
    })
    options = NaverBookingOptionsResponseModel.model_validate({'data': {'bookingOptions': {'otaList': [
        {'otaId': 'P1', 'expName': '판매처1', 'fareType': 'A01', 'fare': 100000, 'active': {'realtime': True}, 'bookingUrl': 'https://t/1'},
        {'otaId': 'P2', 'expName': '판매처2', 'fareType': 'A01', 'fare': 90000, 'active': {'realtime': False}, 'bookingUrl': 'https://t/2'},
    ]}}})
    monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: event)
    monkeypatch.setattr(NaverClient, 'run_request_booking_options', lambda self, payload: options)
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    with NaverClient() as client:
        detail, notes = get_flight(client, flight_id(legs, NaverFlightConditions(), itinerary_id))
    assert [(offer.seller, offer.ad) for offer in detail.offers] == [('판매처2', True), ('판매처1', None)]
    assert (detail.price_per_adult_krw, detail.cheapest_seller, detail.seller_count) == (100000, '판매처1', 2)
    assert any('ad: true' in note for note in notes)
    with NaverClient() as client:
        detail, _ = get_flight(client, flight_id(legs, NaverFlightConditions(), itinerary_id), offer_limit=1, url_limit=1)
    assert [(offer.seller, offer.url_omitted) for offer in detail.offers] == [('판매처1', False)]
    assert any('3/20곳' in note and '시간 상한' in note for note in notes)


def test_flight_keeps_representative_fare_when_limit_cuts(monkeypatch: pytest.MonkeyPatch) -> None:
    # 소아가 있으면 대표 운임(성인 1인 최저 P1)과 합계 최저 운임(P2)이 다른 판매처일 수 있다. --limit 에 잘려도 둘 다 넣어 대표 가격·cheapest_seller 의
    # 운임이 offers 에 있게 한다. 둘이 갈리는 응답은 실제 API 로 골라 재현할 수 없어 가짜 응답으로 본다
    itinerary_id = '20261115ICNNRTZE0605'
    point = {'airportCode': 'ICN', 'dateTime': '202611150800'}

    def row(partner: str, adult: int, child: int) -> dict[str, object]:
        return {'partnerCode': partner, 'fareType': 'A01', 'adult': {'totalFare': adult}, 'child': {'totalFare': child}, 'reservationUrl': f'https://{partner}'}

    event = NaverFlightInternationalSearchFlightsResponseModel.model_validate({
        'itineraries': [{'itineraryId': itinerary_id, 'segments': [
            {'departure': point, 'arrival': point | {'airportCode': 'NRT'}, 'marketingCarrier': {'airlineCode': 'ZE', 'flightNumber': '0605'}},
        ]}],
        'fareMappings': [{'itineraryIds': itinerary_id, 'fares': [row('P1', 100000, 200000), row('P2', 110000, 120000), row('P3', 250000, 250000)]}],
    })
    options = NaverBookingOptionsResponseModel.model_validate({'data': {'bookingOptions': {'otaList': [
        {'otaId': partner, 'expName': f'판매처{partner[1]}', 'fareType': 'A01', 'fare': fare_total, 'active': {'realtime': True}, 'bookingUrl': f'https://t/{partner}'}
        for partner, fare_total in (('P3', 500000), ('P2', 230000), ('P1', 300000))
    ]}}})
    monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: event)
    monkeypatch.setattr(NaverClient, 'run_request_booking_options', lambda self, payload: options)
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    with NaverClient() as client:
        detail, _ = get_flight(client, flight_id(legs, NaverFlightConditions(adults=1, children=1), itinerary_id), offer_limit=2)
    assert (detail.cheapest_seller, detail.total_price_krw) == ('판매처1', 300000)
    assert [offer.seller for offer in detail.offers] == ['판매처2', '판매처1']


def test_fare_rules_follow_web_tags_and_a_failed_lookup_only_drops_its_seller(monkeypatch: pytest.MonkeyPatch) -> None:
    # 웹은 상세규정(detail)이 비면 tag 에 값이 와 있어도 보여 주지 않는다 (P1: 환불 가능으로 왔지만 키가 없어야 한다). P2 는 위탁 수하물 1개 15kg·환불은 판매처가
    # 확인하지 않음(null). 조회가 HTTP 500 인 P3 는 그 판매처만 fare_rules 없이 내고 알린다 (판매처 목록은 이미 받았다). 실제 API 로 이 셋을 한 번에 만들 수 없어 가짜 응답으로 본다
    itinerary_id = '20261115ICNNRTZE0605'
    point = {'airportCode': 'ICN', 'dateTime': '202611150800'}
    event = NaverFlightInternationalSearchFlightsResponseModel.model_validate({
        'itineraries': [{'itineraryId': itinerary_id, 'segments': [
            {'departure': point, 'arrival': point | {'airportCode': 'NRT'}, 'marketingCarrier': {'airlineCode': 'ZE', 'flightNumber': '0605'}},
        ]}],
        'fareMappings': [{'itineraryIds': itinerary_id, 'fares': [
            {'partnerCode': code, 'fareType': 'A01', 'adult': {'totalFare': 100000 + number}, 'reservationUrl': f'https://{code}',
             'priceTransparencyUrl': f'https://pt/{code}', 'priceTransparencyUrlSig': 'sig', 'isFreeSameDayRefundable': code == 'P1'}
            for number, code in enumerate(('P1', 'P2', 'P3'))
        ]}],
    })
    options = NaverBookingOptionsResponseModel.model_validate({'data': {'bookingOptions': {'otaList': [
        {'otaId': code, 'expName': f'판매처{code[1]}', 'fareType': 'A01', 'fare': 100000 + number, 'active': {'realtime': True}, 'bookingUrl': f'https://t/{code}',
         'refundPolicy': {'isFreeSameDayRefundable': True}}
        for number, code in enumerate(('P1', 'P2', 'P3'))
    ]}}})
    checked = {'available': True, 'identified': True, 'weight': 15, 'quantity': 1}
    transparency = {
        'P1': {'tag': {'cancel': {'available': True, 'identified': True, 'isFeeNeeded': False}}, 'detail': []},
        'P2': {'tag': {'checked': checked, 'cancel': {'identified': False}}, 'detail': [{'id': '1'}]},
    }

    def lookup(self: NaverClient, payload: NaverPriceTransparencyRequestPayloadModel) -> NaverPriceTransparencyResponseModel:
        if payload.ota_id not in transparency:
            raise httpx.HTTPStatusError('500', request=httpx.Request('POST', 'https://x'), response=httpx.Response(500))
        return NaverPriceTransparencyResponseModel.model_validate({'data': {'priceTransparency': transparency[payload.ota_id]}})

    monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: event)
    monkeypatch.setattr(NaverClient, 'run_request_booking_options', lambda self, payload: options)
    monkeypatch.setattr(NaverClient, 'run_request_price_transparency', lookup)
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    with NaverClient() as client:
        detail, notes = get_flight(client, flight_id(legs, NaverFlightConditions(), itinerary_id))
    rows = {offer.seller: offer.model_dump() for offer in detail.offers}
    assert 'fare_rules' not in rows['판매처1'] and 'fare_rules' not in rows['판매처3']
    assert rows['판매처2']['fare_rules'] == {
        'checked_baggage_pieces': 1, 'checked_baggage_kg': 15, 'cabin_baggage_pieces': None, 'cabin_baggage_kg': None, 'refundable': None, 'refund_fee_needed': None,
        'changeable': None, 'change_fee_needed': None,
    }
    assert rows['판매처2']['baggage_included'] is True
    # 결제당일 무료취소는 판매처와 운임 둘 다 참일 때만 (P2·P3 운임은 플래그가 없다)
    assert [row.get('same_day_free_cancel') for row in rows.values()] == [True, None, None]
    assert any('판매처 운임 1개의 조건' in note and 'fare_rules 없이' in note for note in notes)


def _fare_rules_event(codes: list[str], urls_per_code: int = 1) -> NaverFlightInternationalSearchFlightsResponseModel:
    itinerary_id = '20261115ICNNRTZE0605'
    point = {'airportCode': 'ICN', 'dateTime': '202611150800'}
    return NaverFlightInternationalSearchFlightsResponseModel.model_validate({
        'itineraries': [{'itineraryId': itinerary_id, 'segments': [
            {'departure': point, 'arrival': point | {'airportCode': 'NRT'}, 'marketingCarrier': {'airlineCode': 'ZE', 'flightNumber': '0605'}},
        ]}],
        'fareMappings': [{'itineraryIds': itinerary_id, 'fares': [
            {'partnerCode': code, 'fareType': f'A0{url}', 'adult': {'totalFare': 100000 + number}, 'reservationUrl': f'https://{code}',
             'priceTransparencyUrl': f'https://pt/{code}/{url}', 'priceTransparencyUrlSig': 'sig'}
            for number, code in enumerate(codes)
            for url in range(urls_per_code)
        ]}],
    })


def test_fare_rules_lookup_stops_after_three_failures_in_a_row_and_never_says_zero_sellers(monkeypatch: pytest.MonkeyPatch) -> None:
    # 서버가 계속 500 을 주면 판매처 수만큼 묻지 않고 연달아 3번에서 멈춘다. 한 판매처의 주소 둘 중 첫째가 400·둘째가 요청 제한이면 묻지 못한 둘째가 남아 "0곳" 이 아니다.
    # 실제 API 로 만들 수 없는 서버 상태라 가짜 응답으로 본다
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]

    def run(codes: list[str], urls_per_code: int, raising: Callable[[NaverPriceTransparencyRequestPayloadModel], Exception]) -> tuple[list[str], list[str]]:
        asked: list[str] = []
        options = NaverBookingOptionsResponseModel.model_validate({'data': {'bookingOptions': {'otaList': [
            {'otaId': code, 'expName': code, 'fareType': f'A0{url}', 'fare': 100000 + number, 'active': {'realtime': True}, 'bookingUrl': f'https://t/{code}'}
            for number, code in enumerate(codes)
            for url in range(urls_per_code)
        ]}}})

        def lookup(self: NaverClient, payload: NaverPriceTransparencyRequestPayloadModel) -> NaverPriceTransparencyResponseModel:
            asked.append(payload.price_transparency_url)
            raise raising(payload)

        monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: _fare_rules_event(codes, urls_per_code))
        monkeypatch.setattr(NaverClient, 'run_request_booking_options', lambda self, payload: options)
        monkeypatch.setattr(NaverClient, 'run_request_price_transparency', lookup)
        with NaverClient() as client:
            _, notes = get_flight(client, flight_id(legs, NaverFlightConditions(), '20261115ICNNRTZE0605'))
        return asked, notes

    def server_error(payload: NaverPriceTransparencyRequestPayloadModel) -> Exception:
        return httpx.HTTPStatusError('500', request=httpx.Request('POST', 'https://x'), response=httpx.Response(500))

    asked, notes = run(['P1', 'P2', 'P3', 'P4'], 1, server_error)
    assert len(asked) == 3
    assert any('조회가 연달아 실패해 판매처 운임 1개의 조건' in note for note in notes)

    def first_400_then_limited(payload: NaverPriceTransparencyRequestPayloadModel) -> Exception:
        if payload.price_transparency_url.endswith('/0'):
            return httpx.HTTPStatusError('400', request=httpx.Request('POST', 'https://x'), response=httpx.Response(400))
        return RateLimitedError('naver', 60, 'cooldown')

    asked, notes = run(['P1'], 2, first_400_then_limited)
    assert len(asked) == 2
    assert not any('운임 0개' in note for note in notes)
    assert any('요청 제한에 닿아 판매처 운임 1개의 조건' in note and '60초 뒤 다시 부르면' in note for note in notes)


def test_refund_policy_field_error_alone_keeps_the_seller_list(monkeypatch: pytest.MonkeyPatch) -> None:
    # GraphQL 부분 에러: 결제당일 무료취소 표시(refundPolicy) 칸만 에러면 판매처 목록은 그대로 내고 알린다. 다른 칸 에러나 path 없는 에러는 여전히 UPSTREAM_ERROR.
    # 서버가 보낼 수 있는 정상 모양이지만 실제 API 로 만들 수 없어 가짜 응답으로 본다
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    ota = {'otaId': 'P1', 'expName': 'P1', 'fareType': 'A00', 'fare': 100000, 'active': {'realtime': True}, 'bookingUrl': 'https://t/P1', 'refundPolicy': None}

    def run(errors: list[dict[str, object]]) -> tuple[NaverItineraryDetail, list[str]]:
        options = NaverBookingOptionsResponseModel.model_validate({'data': {'bookingOptions': {'otaList': [ota]}}, 'errors': errors})
        monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: _fare_rules_event(['P1']))
        monkeypatch.setattr(NaverClient, 'run_request_booking_options', lambda self, payload: options)
        monkeypatch.setattr(NaverClient, 'run_request_price_transparency', lambda self, payload: NaverPriceTransparencyResponseModel.model_validate(
            {'data': {'priceTransparency': {'tag': {}, 'detail': []}}}))
        with NaverClient() as client:
            return get_flight(client, flight_id(legs, NaverFlightConditions(), '20261115ICNNRTZE0605'))

    detail, notes = run([{'message': 'x', 'path': ['bookingOptions', 'otaList', 0, 'refundPolicy']}])
    assert any('same_day_free_cancel 없이' in note for note in notes)
    assert 'same_day_free_cancel' not in detail.offers[0].model_dump()
    for errors in ([{'message': 'x', 'path': ['bookingOptions', 'otaList', 0, 'fare']}], [{'message': 'x'}]):
        with pytest.raises(BaenggipyoError) as raised:
            run(errors)
        assert raised.value.code == 'UPSTREAM_ERROR'


def test_search_notes_round_trips_that_return_to_another_airport(monkeypatch: pytest.MonkeyPatch) -> None:
    # 도시 왕복(SEL↔TYO)에서 서버는 갈 때 내린 공항(HND)과 다른 공항(NRT)에서 돌아오는 항공권도 준다 (isSameDepArrAirport 를 보내지 않는다). 웹은 기본으로 빼므로 알린다
    def journey(itinerary_id: str, origin: str, destination: str) -> dict[str, object]:
        return {'itineraryId': itinerary_id, 'segments': [{
            'departure': {'airportCode': origin, 'dateTime': '202612170800'}, 'arrival': {'airportCode': destination, 'dateTime': '202612171000'},
            'marketingCarrier': {'airlineCode': 'MM', 'flightNumber': '0808'},
        }]}

    event = NaverFlightInternationalSearchFlightsResponseModel.model_validate({
        'itineraries': [journey('OUT1', 'ICN', 'HND'), journey('BACK1', 'HND', 'ICN'), journey('BACK2', 'NRT', 'ICN')],
        'fareMappings': [
            {'itineraryIds': 'OUT1-BACK1', 'fares': [{'partnerCode': 'P1', 'fareType': 'A01', 'adult': {'totalFare': 100000}}]},
            {'itineraryIds': 'OUT1-BACK2', 'fares': [{'partnerCode': 'P1', 'fareType': 'A01', 'adult': {'totalFare': 110000}}]},
        ],
    })
    monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: event)
    monkeypatch.setattr('baenggipyo.providers.naver.service.flight.search.partner_names', lambda client: {})
    legs = [
        NaverLeg(origin=NaverLocation(code='SEL', type='city'), destination=NaverLocation(code='TYO', type='city'), date='2026-12-17'),
        NaverLeg(origin=NaverLocation(code='TYO', type='city'), destination=NaverLocation(code='SEL', type='city'), date='2026-12-21'),
    ]
    with NaverClient() as client:
        result = search_flights(client, legs, limit=10)
    assert [note for note in result.notes if '다른 공항' in note] == [
        '[범위] 갈 때 내린 공항과 다른 공항에서 돌아오거나 다른 공항으로 돌아오는 항공권 1개가 섞여 있습니다 (네이버 웹은 기본으로 빼고 보여 줍니다). journeys 의 공항 코드를 확인하세요'
    ]


def _search_event(prices: dict[str, tuple[dict[str, int], ...]]) -> NaverFlightInternationalSearchFlightsResponseModel:
    """항공권(편명) → 운임 목록(승객 유형별 1인 운임, 성인은 `adult`) 으로 만든 가짜 검색 응답."""
    point = {'airportCode': 'ICN', 'dateTime': '202611150800'}
    return NaverFlightInternationalSearchFlightsResponseModel.model_validate({
        'itineraries': [
            {'itineraryId': f'20261115ICNNRT{number}', 'segments': [
                {'departure': point, 'arrival': point | {'airportCode': 'NRT'}, 'marketingCarrier': {'airlineCode': 'ZE', 'flightNumber': number[2:]}},
            ]}
            for number in prices
        ],
        'fareMappings': [
            {'itineraryIds': f'20261115ICNNRT{number}', 'fares': [
                {'partnerCode': 'P1', 'fareType': 'A01', **fare_by_passenger} for fare_by_passenger in fares
            ]}
            for number, fares in prices.items()
        ],
    })


def test_price_sort_keeps_server_order_and_total_sort_reorders(monkeypatch: pytest.MonkeyPatch) -> None:
    # 가격순은 서버가 준 순서 그대로다 (웹은 hasCardBenefit false 로 받은 순서를 그대로 보여 준다). 소아가 있어도 다시 세우지 않고, 합계 순(sort='합계')만
    # 더 받아 모든 승객 합계로 다시 세운다. 소아 운임이 갈리는 응답은 실제 API 로 골라 재현할 수 없어 가짜 응답으로 본다
    event = _search_event({
        'ZE0605': ({'adult': {'totalFare': 100000}, 'child': {'totalFare': 200000}},),
        'ZE0607': ({'adult': {'totalFare': 120000}, 'child': {'totalFare': 120000}},),
    })
    sent: list[NaverFlightInternationalSearchFlightsRequestPayloadModel] = []

    def search(
        self: NaverClient,
        payload: NaverFlightInternationalSearchFlightsRequestPayloadModel,
    ) -> NaverFlightInternationalSearchFlightsResponseModel:
        sent.append(payload)
        return event

    monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', search)
    monkeypatch.setattr('baenggipyo.providers.naver.service.flight.search.partner_names', lambda client: {})
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    conditions = NaverFlightConditions(children=1)
    with NaverClient() as client:
        by_price = search_flights(client, legs, conditions=conditions, limit=2)
        by_total = search_flights(client, legs, conditions=conditions, sort='합계', limit=2)
    assert [itinerary.total_price_krw for itinerary in by_price.items] == [300000, 240000]
    assert [itinerary.total_price_krw for itinerary in by_total.items] == [240000, 300000]
    assert [payload.flight_filter.limit for payload in sent] == [2, 6]
    assert all(payload.flight_filter.filter['hasCardBenefit'] is False for payload in sent)


def test_event_discount_is_the_price_and_regular_fare_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    # 웹은 이벤트 할인 뒤 운임(promotionTotalFare)이 0 보다 크면 그 값을 보여 준다. 소아는 0 으로 오는 일이 많아 totalFare 를 쓴다.
    # 정가는 regular_* 로, 할인이 없는 운임은 그 키가 없다 (2026-11-27 ICN↔NRT 응답 꼴)
    event = _search_event({
        'ZE0605': ({'adult': {'totalFare': 288600, 'promotionTotalFare': 268600}, 'child': {'totalFare': 200000, 'promotionTotalFare': 0}},),
        'ZE0607': ({'adult': {'totalFare': 300000, 'promotionTotalFare': 0}, 'child': {'totalFare': 200000}},),
    })
    monkeypatch.setattr(NaverClient, 'run_request_flight_international_search_flights', lambda self, payload: event)
    monkeypatch.setattr('baenggipyo.providers.naver.service.flight.search.partner_names', lambda client: {})
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    with NaverClient() as client:
        result = search_flights(client, legs, conditions=NaverFlightConditions(children=1), limit=2)
    discounted, plain = (itinerary.model_dump() for itinerary in result.items)
    assert (discounted['price_per_adult_krw'], discounted['total_price_krw']) == (268600, 468600)
    assert (discounted['regular_price_per_adult_krw'], discounted['regular_total_price_krw']) == (288600, 488600)
    assert (plain['price_per_adult_krw'], plain['total_price_krw']) == (300000, 500000)
    assert 'regular_price_per_adult_krw' not in plain and 'regular_total_price_krw' not in plain


# --- 경유 ---

def test_hidden_stop_counts_as_a_stop_in_the_order_flown() -> None:
    # 웹은 한 구간 안에서 내렸다 뜨는 경유(hiddenStops)도 경유 횟수에 센다 (2026-12-05 인천→아디스아바바 CZ338+CZ8095: 웹 '경유 2'). 값은 모두 가상이다
    def point(airport: str, date_time: str) -> dict[str, str]:
        return {'airportCode': airport, 'dateTime': date_time}

    itinerary = NaverItineraryModel.model_validate({'itineraryId': '20270110ICNADDXX0001+20270110KULADDXX0002', 'duration': 1200, 'segments': [
        {'departure': point('ICN', '202701100800'), 'arrival': point('KUL', '202701101400'), 'marketingCarrier': {'airlineCode': 'XX', 'flightNumber': '0001'},
         'hiddenStops': []},
        {'departure': point('KUL', '202701101700'), 'arrival': point('ADD', '202701102300'), 'marketingCarrier': {'airlineCode': 'XX', 'flightNumber': '0002'},
         'hiddenStops': [{'airportCode': 'SIN', 'duration': 5700}]},
    ]})
    journey = _journey(itinerary, {})
    assert (journey.stops, journey.stopover_airports) == (2, ['KUL', 'SIN'])
    assert journey.segments[0].technical_stops is None
    assert journey.segments[1].technical_stops is not None
    assert [(stop.airport, stop.duration_minutes) for stop in journey.segments[1].technical_stops] == [('SIN', 95)]


# --- 항공권 ID ---

def test_flight_id_round_trips_search_conditions() -> None:
    legs = [
        NaverLeg(origin=NaverLocation(code='SEL', type='city'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15'),
        NaverLeg(origin=NaverLocation(code='NRT', type='airport'), destination=NaverLocation(code='SEL', type='city'), date='2026-11-20'),
    ]
    conditions = NaverFlightConditions(adults=2, children=1, infants=0, cabin='비즈니스석', direct=True)
    itinerary_ids = '20261115ICNNRTKE0703+20261115NRTHNDKE0001-20261120NRTICNKE0704'
    parsed_legs, parsed_conditions, parsed_ids = parse_flight_id(flight_id(legs, conditions, itinerary_ids))
    assert [(leg.origin.code, leg.origin.type, leg.destination.code, leg.destination.type, leg.date) for leg in parsed_legs] == [
        ('SEL', 'city', 'NRT', 'airport', '2026-11-15'),
        ('NRT', 'airport', 'SEL', 'city', '2026-11-20'),
    ]
    assert parsed_conditions.model_dump() == conditions.model_dump(exclude={'airlines'}) | {'airlines': []}
    assert parsed_ids == itinerary_ids


# --- 이어 받기 ---

def test_naver_next_token_round_trips_and_rejects_other_conditions() -> None:
    def route(date: str) -> list[NaverLeg]:
        return [NaverLeg(origin=NaverLocation(code='GMP', type='airport'), destination=NaverLocation(code='CJU', type='airport'), date=date)]

    conditions = NaverFlightConditions(adults=2)
    token = next_token('d', 3, 50, route('2026-11-15'), conditions, None, False, arrival_after='07:45')
    page = read_next(token, 'd', route('2026-11-15'), conditions, None, False)
    assert (page.version, page.skip, page.arrival_after, page.only) == (3, 50, '07:45', None)
    # 방향 표시는 왕복 값에만 붙는다 (편도에 붙은 값은 모양 오류)
    round_trip = route('2026-11-15') + route('2026-11-15')
    only_token = next_token('d', 3, 50, round_trip, conditions, None, False, arrival_after='07:45', only='g')
    only_page = read_next(only_token, 'd', round_trip, conditions, None, False)
    assert (only_page.only, only_page.arrival_after) == ('g', '07:45')
    # 처음 검색이 가는 편 전체의 가장 이른 도착을 확인하지 못했다는 `u` 표시는 기준 시각 바로 뒤에 붙고 방향 표시와 함께 쓸 수 있다
    unconfirmed_token = next_token('d', 3, 50, round_trip, conditions, None, False, arrival_after='07:45', only='o', arrival_unconfirmed=True)
    assert unconfirmed_token.endswith('-0745u-o')
    unconfirmed_page = read_next(unconfirmed_token, 'd', round_trip, conditions, None, False)
    assert (unconfirmed_page.arrival_unconfirmed, unconfirmed_page.arrival_after, unconfirmed_page.only) == (True, '07:45', 'o')
    assert page.arrival_unconfirmed is False
    # 기준 시각 없이 `u` 만 붙은 값은 모양 오류다
    table = token.split('-')[2]
    with pytest.raises(BaenggipyoError) as bare_u:
        read_next(f'd3-50-{table}u', 'd', route('2026-11-15'), conditions, None, False)
    assert bare_u.value.code == 'INVALID_ARGUMENT'
    for other in (
        lambda: read_next(token, 'd', route('2026-11-16'), conditions, None, False),
        lambda: read_next(token, 'd', route('2026-11-15'), NaverFlightConditions(adults=3), None, False),
        lambda: read_next(token, 'i', route('2026-11-15'), conditions, None, False),
    ):
        with pytest.raises(BaenggipyoError) as mismatch:
            other()
        assert (mismatch.value.code, mismatch.value.details['reason']) == ('INVALID_ARGUMENT', 'NEXT_MISMATCH')
    # 순서만 다른 항공사와 국내선이 무시하는 --card 는 같은 조건이고, 항공사 집합이나 국제선 --card 가 다르면 다른 조건이다
    ke_oz = next_token('i', 3, 50, route('2026-11-15'), NaverFlightConditions(airlines=['KE', 'OZ']), None, False)
    assert read_next(ke_oz, 'i', route('2026-11-15'), NaverFlightConditions(airlines=['OZ', 'KE']), None, False).skip == 50
    card = next_token('d', 3, 50, route('2026-11-15'), NaverFlightConditions(card_benefit=True), None, False)
    assert read_next(card, 'd', route('2026-11-15'), NaverFlightConditions(card_benefit=False), None, False).skip == 50
    # 국내선이 무시하는 --direct 와, 편도·가는 편만(-g)에서 서버 정렬이 같은 --sort 없음·출발시각 도 같은 조건이다
    direct = next_token('d', 3, 50, route('2026-11-15'), conditions, None, False)
    assert read_next(direct, 'd', route('2026-11-15'), NaverFlightConditions(adults=2, direct=True), '출발시각', False).skip == 50
    assert read_next(only_token, 'd', round_trip, conditions, '출발시각', False).only == 'g'
    # 두 방향을 다 받는 왕복은 오는 편 기본이 늦은 순이라 --sort 출발시각 과 다른 조건이다
    both = next_token('d', 3, 50, round_trip, conditions, None, False)
    with pytest.raises(BaenggipyoError) as round_sort:
        read_next(both, 'd', round_trip, conditions, '출발시각', False)
    assert round_sort.value.details['reason'] == 'NEXT_MISMATCH'
    for kind, made, read in (
        ('i', NaverFlightConditions(card_benefit=True), NaverFlightConditions(card_benefit=False)),
        ('i', NaverFlightConditions(airlines=['KE']), NaverFlightConditions(airlines=['KE', 'OZ'])),
    ):
        with pytest.raises(BaenggipyoError) as differ:
            read_next(next_token(kind, 3, 50, route('2026-11-15'), made, None, False), kind, route('2026-11-15'), read, None, False)
        assert differ.value.details['reason'] == 'NEXT_MISMATCH'
    with pytest.raises(BaenggipyoError) as malformed:
        read_next('d3-50', 'd', route('2026-11-15'), conditions, None, False)
    assert malformed.value.code == 'INVALID_ARGUMENT'
    with pytest.raises(BaenggipyoError) as bad_shape:
        check_next_shape('abc')
    assert bad_shape.value.code == 'INVALID_ARGUMENT'
    with pytest.raises(BaenggipyoError) as one_way_only:
        read_next(only_token, 'd', route('2026-11-15'), conditions, None, False)
    assert one_way_only.value.code == 'INVALID_ARGUMENT'


# --- 국내선 ---

def test_domestic_fare_follows_site_formula_and_round_trips_id() -> None:
    # 1인 총액 = 운임 + 유류할증료 + 세금 + 발권 수수료 (사이트 번들의 계산식). 유아 운임은 사이트도 넣지 않아 합계를 모른다
    fare = NaverDomesticFareModel.model_validate({
        'agtCode': 'P1', 'adultFare': 15000, 'childFare': 15000, 'aFuel': 22000, 'cFuel': 22000,
        'aTax': 4000, 'cTax': 2000, 'publishFee': 1000, 'bookingClass': 'WEH3',
    })
    assert fare_per_person(fare) == (42000, 40000)
    assert fare_total(fare, NaverFlightConditions(adults=2, children=1)) == 124000
    assert fare_total(fare, NaverFlightConditions(adults=1, infants=1)) is None

    legs = [
        NaverLeg(origin=NaverLocation(code='GMP', type='airport'), destination=NaverLocation(code='CJU', type='airport'), date='2026-11-15'),
        NaverLeg(origin=NaverLocation(code='CJU', type='airport'), destination=NaverLocation(code='GMP', type='airport'), date='2026-11-17'),
    ]
    flight = NaverDomesticFlightModel.model_validate({
        'itineraryId': '202611172120CJUGMP7C142', 'type': 'arrival', 'seatClass': 'NB',
        'segment': {'airlineCode': '7C', 'flightNumber': '142', 'departure': {'airportCode': 'CJU'}, 'arrival': {'airportCode': 'GMP'}},
    })
    conditions = NaverFlightConditions(adults=2, cabin='비즈니스석')
    parsed_legs, parsed_conditions, direction, itinerary_id, seat_class = parse_domestic_flight_id(
        domestic_flight_id(legs, conditions, flight, 'arrival')
    )
    assert [(leg.origin.code, leg.destination.code, leg.date) for leg in parsed_legs] == [('GMP', 'CJU', '2026-11-15'), ('CJU', 'GMP', '2026-11-17')]
    assert (parsed_conditions.adults, parsed_conditions.cabin, direction, itinerary_id, seat_class) == (2, '비즈니스석', 'arrival', '202611172120CJUGMP7C142', 'NB')
