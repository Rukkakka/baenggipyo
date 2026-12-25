"""공항·도시 이름과 IATA 코드 해석 (`search airports`, 다른 명령의 출발·도착지)."""



from baenggipyo.core.flight import (
    Airport,
    AirportSearchResult,
    airport_result,
)
from baenggipyo.core.place import (
    pick_place,
    resolve_inputs,
    resolve_route,
)
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.models.request.airport import (
    SkyscannerAutosuggestSearchSearchFlightV1RequestParameterModel,
)
from baenggipyo.providers.skyscanner.api.models.response.airport import (
    SkyscannerAutosuggestPlaceModel,
)
from baenggipyo.providers.skyscanner.service.common.models import (
    SkyscannerLeg,
    SkyscannerPlace,
)

from typing import (
    NamedTuple,
)


KOREA_COUNTRY_ID: str = 'KR'
# 자동완성이 한 번에 주는 후보 최대 수 (나라 후보 포함). 요청에 개수·페이지 칸이 없고(limit·maxResults·pageSize·page·offset 을 붙여도 무시) 서버가 정한다 (2026-12-19 실측: '산'·'스'·'런던' 모두 10개)
AUTOSUGGEST_MAX_RESULTS: int = 10


def _is_city(place: SkyscannerAutosuggestPlaceModel) -> bool:
    if place.city_id:
        return place.place_id == place.city_id
    # CityId 가 빈 도시 후보가 있다 (OSAA·BUCH). 도시는 GeoId 가 자기 컨테이너다
    return bool(place.geo_id) and place.geo_id == place.geo_container_id


def _is_country(place: SkyscannerAutosuggestPlaceModel) -> bool:
    return place.place_id == place.country_id


def _iata_code(place: SkyscannerAutosuggestPlaceModel) -> str | None:
    """IATA 코드. 도시는 스카이 ID 가 IATA 뒤에 A 를 붙인 값(SELA)이라 IataCode 를 쓰고, 그것이 없으면 None 이다. 공항은 스카이 ID 가 IATA 코드다.

    IataCode 없는 도시의 스카이 ID(4글자)를 `search airports` 의 `code` 로 내면 검색에 그대로 들어가 `check_place_inputs` 에 걸린다.
    """
    return (place.iata_code or None) if _is_city(place) else place.place_id


def _code(place: SkyscannerAutosuggestPlaceModel) -> str:
    # 검색 요약·달력의 출발·도착 표기. IataCode 없는 도시는 스카이 ID 로 대신한다 (스카이 ID 없는 후보는 _autosuggest 가 뺐다)
    return _iata_code(place) or place.place_id or ''


class _Candidate(NamedTuple):
    place: SkyscannerAutosuggestPlaceModel
    nearby: bool = False  # 근처 공항 후보인지
    near: str | None = None  # 근처 공항이면 검색한 장소 이름 (모르면 None)
    distance_km: float | None = None


def _nearby(outer: SkyscannerAutosuggestPlaceModel) -> _Candidate | None:
    """`GENERAL_SEARCH_V2` 항목의 근처 공항 후보. 웹도 이 항목을 안쪽 `AirportInformation` 으로 바꿔 보여 준다 (2026-11-27 실측).

    안쪽 빈 글자는 모름이다. 도시 이름은 null, 나라 이름은 바깥과 나라 코드가 같을 때만 바깥 값을 쓴다. 안쪽 엔티티 ID 가 없으면 뺀다. 웹은 바깥 장소 이름을 거리 문구에만 써서 이름이 비어도 안쪽 공항은 보이므로 남기고, 기준 장소 이름이 없으면 near 는 null 이다 (2026-11-28 웹 번들 확인).
    """
    inner = outer.airport_information
    if inner is None or not inner.geo_id:
        return None
    country_name = inner.country_name or None
    if country_name is None and inner.country_id and outer.country_id == inner.country_id:
        country_name = outer.country_name or None
    # 거리는 안쪽 AirportInformation.Distance 에 온다 ('부산' → 울산 61.966 km, 2026-11-27 실측). 바깥 항목에는 없다
    distance = inner.distance
    kilometres = round(distance.value, 1) if distance and distance.value is not None and distance.unit_code == 'kilometre' else None
    place = inner.model_copy(update={'city_name': inner.city_name or None, 'country_name': country_name})
    return _Candidate(place, True, outer.place_name or None, kilometres)


def _autosuggest(client: SkyscannerClient, query: str) -> tuple[list[_Candidate], int]:
    """쓸 수 있는 후보와, 서버가 준 후보 수 (뺀 것 포함)."""
    response = client.run_request_autosuggest_search_search_flight_v1(
        SkyscannerAutosuggestSearchSearchFlightV1RequestParameterModel(query=query)
    )
    # 나라 후보와 엔티티 ID 가 없는 후보는 검색에 쓸 수 없다. 같은 엔티티가 거듭 오면 처음 것만 둔다.
    # 근처 공항 후보가 같은 공항의 일반 후보를 지우면 그 이름으로 해석하지 못하므로(_resolve_place 는 근처 공항을 뺀다) 일반 후보와 근처 공항 후보를 따로 센다
    candidates: list[_Candidate] = []
    seen: set[tuple[str, bool]] = set()
    for place in response.root:
        if 'GENERAL_SEARCH_V2' in (place.tags or []):
            candidate = _nearby(place)
        elif _is_country(place) or not place.geo_id:
            continue
        else:
            candidate = _Candidate(place)
        # 스카이 ID 가 없으면 항공권 ID·링크를 만들 수 없어 엔티티 ID 가 없을 때와 같이 뺀다
        if candidate is None or not candidate.place.geo_id or not candidate.place.place_id:
            continue
        key = (candidate.place.geo_id, candidate.nearby)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(candidate)
    return candidates, len(response.root)


def _to_airport(candidate: SkyscannerAutosuggestPlaceModel | _Candidate) -> Airport:
    # 근처 공항 후보일 때만 near·distance_km 를 넘긴다 (안 넘기면 core 가 두 키를 뺀다: 해당 없음)
    place = candidate.place if isinstance(candidate, _Candidate) else candidate
    nearby = {'near': candidate.near, 'distance_km': candidate.distance_km} if isinstance(candidate, _Candidate) and candidate.nearby else {}
    return Airport(
        code=_iata_code(place),
        type='도시' if _is_city(place) else '공항',
        name=place.place_name,
        city=place.city_name,
        country=place.country_name,
        domestic=place.country_id == KOREA_COUNTRY_ID if place.country_id else None,
        **nearby,
    )


def _to_place(place: SkyscannerAutosuggestPlaceModel) -> SkyscannerPlace:
    return SkyscannerPlace(
        code=_code(place),
        type='city' if _is_city(place) else 'airport',
        sky_id=place.place_id or '',
        entity_id=place.geo_id or '',
        name=place.place_name,
        domestic=place.country_id == KOREA_COUNTRY_ID if place.country_id else None,
    )


def search_airports(client: SkyscannerClient, query: str, *, limit: int) -> AirportSearchResult:
    """이름이나 코드로 공항·도시 후보를 찾는다 (요청 1회). 도시의 `airports` 는 스카이스캐너가 주지 않아 null 이다."""
    candidates, received = _autosuggest(client, query)
    return airport_result(query, [_to_airport(candidate) for candidate in candidates], limit, received=received, server_max=AUTOSUGGEST_MAX_RESULTS)


def _resolve_place(client: SkyscannerClient, text: str) -> SkyscannerPlace:
    # 근처 공항 후보는 사용자가 말한 곳이 아니라 이름 해석에 넣지 않는다 ('부산' 에 울산을 고르면 안 된다)
    places = [candidate.place for candidate in _autosuggest(client, text.strip())[0] if not candidate.nearby]
    return _to_place(pick_place(text, places, _to_airport))


def resolve_places(client: SkyscannerClient, *texts: str) -> list[SkyscannerPlace]:
    """출발·도착지 입력들을 검색에 넣을 공항 또는 도시로 정한다 (입력마다 요청 1회, 같은 입력은 한 번).
    고르는 규칙은 `core.place.pick_place` (네이버와 같다).

    Raises:
        AirportNotFoundError: 후보가 없거나, IATA 가 아닌 4글자 코드일 때 (모든 입력을 요청 전에 거른다).
        AirportAmbiguousError: 이름에 맞는 후보가 여럿일 때.
    """
    return resolve_inputs(texts, lambda text: _resolve_place(client, text))


def resolve_legs(client: SkyscannerClient, raw_legs: list[tuple[str, str, str]]) -> list[SkyscannerLeg]:
    """(출발, 도착, YYYY-MM-DD) 구간들을 해석한다 (`resolve_places` 와 같은 규칙)."""
    return [
        SkyscannerLeg(origin=origin, destination=destination, date=date)
        for origin, destination, date in resolve_route(raw_legs, lambda text: _resolve_place(client, text))
    ]
