import pytest

from baenggipyo.providers.naver.api.client import NaverClient
from baenggipyo.providers.naver.api.request.flight import (
    NaverFlightInternationalSearchFlightsRequestPayloadModel,
)
from baenggipyo.providers.naver.api.response.domestic import (
    NaverDomesticFareModel,
    NaverDomesticFlightModel,
)
from baenggipyo.providers.naver.api.response.flight import (
    NaverBookingOptionsResponseModel,
    NaverFareModel,
    NaverFlightInternationalSearchFlightsResponseModel,
)
from baenggipyo.providers.naver.service.common import (
    NaverFlightConditions,
    NaverLeg,
    NaverLocation,
)
from baenggipyo.providers.naver.service.domestic import (
    domestic_flight_id,
    fare_per_person,
    fare_total,
    parse_domestic_flight_id,
)
from baenggipyo.providers.naver.service.flight import (
    card_discount_fare,
    flight_id,
    general_fare,
    get_flight,
    parse_flight_id,
    search_flights,
)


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
    monkeypatch.setattr('baenggipyo.providers.naver.service.flight.partner_names', lambda client: {})
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    conditions = NaverFlightConditions(children=1)
    with NaverClient() as client:
        by_price = search_flights(client, legs, conditions=conditions, limit=2)
        by_total = search_flights(client, legs, conditions=conditions, sort='합계', limit=2)
    assert [itinerary.total_price_krw for itinerary in by_price.itineraries] == [300000, 240000]
    assert [itinerary.total_price_krw for itinerary in by_total.itineraries] == [240000, 300000]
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
    monkeypatch.setattr('baenggipyo.providers.naver.service.flight.partner_names', lambda client: {})
    legs = [NaverLeg(origin=NaverLocation(code='ICN', type='airport'), destination=NaverLocation(code='NRT', type='airport'), date='2026-11-15')]
    with NaverClient() as client:
        result = search_flights(client, legs, conditions=NaverFlightConditions(children=1), limit=2)
    discounted, plain = (itinerary.model_dump() for itinerary in result.itineraries)
    assert (discounted['price_per_adult_krw'], discounted['total_price_krw']) == (268600, 468600)
    assert (discounted['regular_price_per_adult_krw'], discounted['regular_total_price_krw']) == (288600, 488600)
    assert (plain['price_per_adult_krw'], plain['total_price_krw']) == (300000, 500000)
    assert 'regular_price_per_adult_krw' not in plain and 'regular_total_price_krw' not in plain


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
