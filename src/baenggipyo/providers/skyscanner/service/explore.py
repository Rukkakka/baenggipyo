"""어디든지: 출발지만 정하고 목적지별 최저가를 찾는다 (`explore`)."""

import re

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from baenggipyo.core.flight import (
    Destination,
    TripType,
)
from baenggipyo.core.schema import built_from_response
from baenggipyo.providers.skyscanner.api.client import SkyscannerClient
from baenggipyo.providers.skyscanner.api.request.common import (
    SkyscannerDateModel,
    SkyscannerPlaceModel,
    SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel,
    SkyscannerSearchLegModel,
)
from baenggipyo.providers.skyscanner.service.common import (
    SkyscannerPlace,
    find_dates_phrase,
    run_search,
    stopped_early,
)

from typing import (
    Annotated,
    Literal,
)


EXPLORE_DEFAULT_LIMIT: int = 20
EXPLORE_MAX_LIMIT: int = 100
CITY_LOCATION_TYPE: str = 'City'
SkyscannerTheme = Literal['해변', '야외', '음식', '문화', '저평가', '나이트라이프']
EXPLORE_THEMES: tuple[SkyscannerTheme, ...] = ('해변', '야외', '음식', '문화', '저평가', '나이트라이프')
# dict 순서가 웹 테마 칩 순서다 (웹 CombinedExplorePlaces 청크, 2026-12-12)
THEME_BUCKET_IDS: dict[SkyscannerTheme, str] = {
    '해변': 'BEACH',
    '야외': 'OUTDOOR_ADVENTURES',
    '음식': 'GREAT_FOOD',
    '문화': 'ART_AND_CULTURE',
    '저평가': 'UNDERRATED_DESTINATIONS',
    '나이트라이프': 'NIGHTLIFE_AND_ENTERTAINMENT',
}
# 묶음 ID → --theme 옵션 낱말. 서버가 묶음 이름(label)을 비워 줄 때 출력 themes 에 대신 낸다
THEME_BY_BUCKET_ID: dict[str, SkyscannerTheme] = {bucket_id: theme for theme, bucket_id in THEME_BUCKET_IDS.items()}
VIBES_CATEGORY: str = 'VIBES'
SkyscannerContinent = Literal['아시아', '유럽', '북아메리카', '남아메리카', '오세아니아', '아프리카']
EXPLORE_CONTINENTS: tuple[SkyscannerContinent, ...] = ('아시아', '유럽', '북아메리카', '남아메리카', '오세아니아', '아프리카')
CONTINENT_CODES: dict[SkyscannerContinent, str] = {
    '아시아': 'AS',
    '유럽': 'EU',
    '북아메리카': 'NA',
    '남아메리카': 'SA',
    '오세아니아': 'OC',
    '아프리카': 'AF',
}
# 대륙 코드 → --continent 옵션 낱말. 서버가 대륙 이름을 비워 줄 때 출력 continent 에 대신 낸다
CONTINENT_BY_CODE: dict[str, SkyscannerContinent] = {code: continent for continent, code in CONTINENT_CODES.items()}
_LOCATION_RESULT_ID = re.compile(r'^location-(\d+)$')


class SkyscannerDestination(Destination):
    """스카이스캐너 목적지. IATA 코드를 주지 않아 `code` 는 null 이고, 스카이스캐너 도시 코드를 `sky_code` 로 따로 준다.

    도시 코드(CJUA·CYNT·JHSG)는 IATA 와 꼴이 비슷해 `code` 에 두면 IATA 로 읽혀 검색에 그대로 들어간다. 스카이스캐너 'CJUA'(제주)
    자동완성은 청주·청두를 돌려줘 엉뚱한 곳을 권하게 된다 (2026-10-20 실측). 규칙으로 IATA 를 만들지도 않는다 (CYNT 는 옌타이 YNT).
    """

    sky_code: Annotated[
        str | None,
        Field(description='스카이스캐너 도시 코드 (예: CJUA). IATA 가 아니라 검색에 쓸 수 없다. 모르면 null')
    ] = None
    continent: Annotated[
        str | None,
        Field(description='대륙 이름 (스카이스캐너가 준 그대로. 예: 아시아. 스카이스캐너가 이름을 비워 주면 --continent 옵션 낱말). 모르면 null')
    ] = None
    themes: Annotated[
        list[str] | None,
        Field(description='스카이스캐너가 이 도시에 붙인 테마 (웹 어디든지 화면의 테마 칩 이름 그대로. 예: 해변, 맛있는 음식. 스카이스캐너가 이름을 비워 주면 --theme 옵션 낱말이나 스카이스캐너 테마 ID). 없으면 [], 응답에 테마 묶음이 없으면(모름) null. --theme 으로 거른다')
    ] = None


class SkyscannerExploreResult(BaseModel):
    """`explore` 결과."""

    model_config = ConfigDict(
        extra='forbid',
    )

    origin: Annotated[
        str,
        Field(description='출발 코드')
    ]
    trip_type: Annotated[
        TripType,
        Field(description='편도 또는 왕복')
    ]
    month: Annotated[
        str | None,
        Field(description='출발 달 (YYYY-MM). 주지 않았으면 언제든')
    ] = None
    themes: Annotated[
        list[SkyscannerTheme],
        Field(description='고른 테마 (모두에 드는 도시만). 준 검색에만 키가 있다')
    ] = []
    continents: Annotated[
        list[SkyscannerContinent],
        Field(description='고른 대륙 (그 가운데 하나에 드는 도시). 준 검색에만 키가 있다')
    ] = []
    max_price_krw: Annotated[
        int | None,
        Field(description='고른 가격 상한 (원, 성인 1인 지표 가격. --round-trip 이면 왕복 합계, --direct 면 직항 지표 가격에 건다). 준 검색에만 키가 있다')
    ] = None
    returned: Annotated[
        int,
        Field(description='돌려준 목적지 수')
    ]
    destinations: Annotated[
        list[SkyscannerDestination],
        Field(description='목적지 (싼 순, 가격을 모르는 도시는 맨 뒤)')
    ]
    notes: Annotated[
        list[str],
        Field(exclude=True, description='결과 안내')
    ] = []

    @model_serializer(mode='wrap')
    def drop_unused(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        data: dict[str, object] = handler(self)
        if not self.themes:
            data.pop('themes', None)
        if not self.continents:
            data.pop('continents', None)
        if self.max_price_krw is None:
            data.pop('max_price_krw', None)
        return data


def _dates(month: str | None) -> SkyscannerDateModel:
    if month is None:
        return SkyscannerDateModel(type='anytime')
    return SkyscannerDateModel(type='month', year=month[:4], month=month[5:7])


def explore(
    client: SkyscannerClient,
    origin: SkyscannerPlace,
    *,
    month: str | None = None,
    round_trip: bool = False,
    direct: bool = False,
    themes: list[SkyscannerTheme] | None = None,
    continents: list[SkyscannerContinent] | None = None,
    max_price_krw: int | None = None,
    limit: int = EXPLORE_DEFAULT_LIMIT,
) -> SkyscannerExploreResult:
    """도시별 지표 최저가를 싼 순으로 (검색 1회, 바로 끝난다).

    목적지를 `everywhere` 로, 결과 단위를 도시(`targetGeoLevel: city`)로 묻는다. 왕복은 같은 달의 돌아오는 구간을 하나 더 넣는다.
    광고(`ADVERT`)와 나라 단위 항목은 뺀다. `direct` 면 직항 지표 가격(`flightQuotes.direct`)을 쓰고, 없는 도시는 뺀다.
    직항이 아니면 지표 가격이 없는 도시도 웹처럼 가격 null 로 맨 뒤에 둔다 (웹은 `flightPrice` 없는 카드를 목록 끝에 보여 준다).

    `themes`·`continents`·`max_price_krw` 는 웹 어디든지 화면의 테마·대륙·예산 필터와 같은 식으로 받은 도시를 거른다 (서버 요청은 같다.
    웹 CombinedExplorePlaces 청크, 2026-12-12 확인).
    - 테마: 고른 테마의 묶음 ID 가 모두 그 도시의 묶음 ID 에 있어야 한다 (`every`. 여러 개면 모두에 드는 도시만). 테마를 모르면(응답에
      VIBES 묶음이 없음) 판정할 수 없어 모든 도시를 뺀다. 위치 ID 가 없는 도시도 뺀다.
    - 대륙: 도시의 대륙 코드가 고른 코드 가운데 하나여야 한다 (`includes`). 대륙을 모르는 도시는 뺀다.
    - 가격 상한: 지표 가격의 올림하지 않은 원래 값이 상한 이하여야 한다 (`<=`). 지표 가격이 없는 도시는 웹처럼 남는다.
    """
    # 엔티티 ID 는 자동완성 응답 값이라 검증 실패는 입력 오류가 아니다 (달은 CLI 가 검사했다)
    with built_from_response('스카이스캐너 어디든지'):
        origin_place = SkyscannerPlaceModel(type='entity', entity_id=origin.entity_id)
        everywhere = SkyscannerPlaceModel(type='everywhere')
        legs = [SkyscannerSearchLegModel(leg_origin=origin_place, leg_destination=everywhere, dates=_dates(month))]
        if round_trip:
            legs.append(SkyscannerSearchLegModel(leg_origin=everywhere, leg_destination=origin_place, dates=_dates(month)))
        payload = SkyscannerRadarWebUnifiedSearchV2RequestPayloadModel(legs=legs, target_geo_level='city')
    response, completed, stopped, _ = run_search(client, payload)
    found = response.everywhere_destination
    # 어디든지 결과의 상태는 결과 안의 context 다 (바로 complete 로 온다, 2026-10-11 실측). 그것이 없을 때만 검색 전체 상태(run_search)로 판정한다
    found_status = found.context.status if found and found.context else None
    if found_status is not None:
        completed = found_status == 'complete'
    results = found.results if found else []
    # 위치 ID → 그 도시가 든 테마 묶음 [(묶음 ID, 이름)]. VIBES 묶음이 하나도 없으면 테마를 모른다 (None). 웹도 VIBES 묶음의
    # `location-<숫자>` 로 같은 표를 만든다 (Single-Store-Banana-Reducers 청크)
    vibes = [bucket for bucket in (found.buckets or []) if bucket.category == VIBES_CATEGORY] if found else []
    theme_table: dict[str, list[tuple[str, str | None]]] | None = None
    if vibes:
        theme_table = {}
        for bucket in vibes:
            for result_id in bucket.result_ids or []:
                matched = _LOCATION_RESULT_ID.match(result_id)
                if matched is not None and bucket.id is not None:
                    theme_table.setdefault(matched.group(1), []).append((bucket.id, bucket.label))
    wanted_buckets = [THEME_BUCKET_IDS[theme] for theme in themes or []]
    wanted_continents = [CONTINENT_CODES[continent] for continent in continents or []]
    bucket_order = list(THEME_BUCKET_IDS.values())
    cities = 0
    passed = 0
    theme_unknown_cities = 0
    continent_unknown_cities = 0
    over_price = 0
    destinations = []
    # 지표 가격이 없는 도시 수 (--direct 면 직항 지표 가격이 없어 뺀 수). 광고·나라 항목과 달리 목적지라 notes 로 알린다
    unpriced = 0
    for result in results:
        content = result.content
        if result.type != 'LOCATION' or content is None or content.location is None or content.location.type != CITY_LOCATION_TYPE:
            continue
        cities += 1
        location_id = content.location.id
        city_buckets = theme_table.get(location_id, []) if theme_table is not None and location_id is not None else None
        if city_buckets is not None:
            # 웹 테마 칩 순서로 세우고 표에 없는 새 묶음은 응답 순서대로 그 뒤 (안정 정렬)
            city_buckets = sorted(city_buckets, key=lambda item: bucket_order.index(item[0]) if item[0] in bucket_order else len(bucket_order))
        if wanted_buckets:
            if city_buckets is None:
                if theme_table is not None:
                    theme_unknown_cities += 1
                continue
            city_bucket_ids = [bucket_id for bucket_id, _ in city_buckets]
            if not all(bucket_id in city_bucket_ids for bucket_id in wanted_buckets):
                continue
        continent_info = content.location.continent
        if wanted_continents:
            if continent_info is None or continent_info.code is None:
                continent_unknown_cities += 1
                continue
            if continent_info.code not in wanted_continents:
                continue
        passed += 1
        quotes = content.flight_quotes
        quote = (quotes.direct if direct else quotes.cheapest) if quotes else None
        priced = quote is not None and quote.raw_price is not None
        if not priced:
            unpriced += 1
            # 리뷰 오탐 (2026-12-12): --max-price 는 지표 가격 없는 도시를 빼지 않는다 (help 문장 그대로). 여기서 빼는 것은 --max-price 가 아니라
            # --direct 이고, 이 갈래는 따로 "직항 지표 가격이 없는 도시 N곳은 뺐습니다" 를 낸다
            if direct:
                continue
        if max_price_krw is not None and quote is not None and quote.raw_price is not None and quote.raw_price > max_price_krw:
            over_price += 1
            continue
        # 나라는 location 밖(content.parentLocation)에 온다. location 안에 오던 때의 응답도 읽는다 (2026-10-20 실측: 도시 100곳 모두 location 안은 null)
        parent = content.parent_location or content.location.parent_location
        destinations.append(SkyscannerDestination(
            code=None,
            sky_code=content.location.sky_code or None,
            city=content.location.name,
            country=parent.name if parent else None,
            country_code=parent.sky_code if parent else None,
            min_price_per_adult_krw=round(quote.raw_price) if quote is not None and quote.raw_price is not None else None,
            direct=quote.direct if quote is not None and priced else None,
            round_trip=round_trip,
            # 대륙 이름이 비어 와도 거르기는 코드로 하므로 --continent 아시아 로 고른 도시가 모름(null)·빈 글자로 나가지 않게 옵션 낱말을 낸다
            # (리뷰 수정 2026-12-15, 테마와 같은 처리. 2026-12-15 서울 100곳은 모두 이름이 왔다)
            continent=(continent_info.name or CONTINENT_BY_CODE.get(continent_info.code or '')) if continent_info else None,
            # 묶음 이름이 비어 와도 그 테마를 빼지 않는다. 거르기는 묶음 ID 로 하므로 빼면 --theme 해변 으로 고른 도시의 themes 에 해변이 없다
            # (리뷰 수정 2026-12-12). 이름 대신 --theme 옵션 낱말을, 모르는 묶음이면 묶음 ID 를 낸다
            themes=[label or THEME_BY_BUCKET_ID.get(bucket_id, bucket_id) for bucket_id, label in city_buckets] if city_buckets is not None else None,
        ))
    # 가격 있는 도시는 싼 순, 가격 없는 도시(모름)는 응답 순서대로 그 뒤 (안정 정렬)
    destinations.sort(key=lambda destination: (destination.min_price_per_adult_krw is None, destination.min_price_per_adult_krw or 0))
    # 결과마다 붙는 안내라 하나로 짧게 둔다 (docs/development/output-contract.md '항공권 출력'). sky_code 를 검색에 넣으면 요청 없이
    # AIRPORT_NOT_FOUND 와 hint 가 가니 따로 알리지 않는다. 지표 가격은 그 달 어느 날의 최저가다. 인천→제주 26,928원은 11/9·11/23 같은 날의
    # 값이고 11/15 는 315,865원이었다 (2026-10-20 실측 달력). 스카이스캐너 calendar 는 편도만 되고 직항만 볼 수 없어 왕복·직항은 search flights 로
    # 확인하게 한다 (find_dates_phrase)
    find_dates = find_dates_phrase(round_trip=round_trip, direct=direct, month=month)
    notes = [f'이 가격은 실시간이 아닌 추정가이고, 날짜를 주지 않아 그 기간 어느 날의 최저가라 다른 날은 몇 배 비쌀 수 있습니다. {find_dates}']
    if not completed:
        notes.append(f'{stopped_early(stopped)} 받은 데까지만 보여 줍니다. 더 싼 목적지가 빠졌을 수 있습니다')
    shown = destinations[:limit]
    theme_judged = bool(wanted_buckets) and theme_table is not None
    labels = (['테마'] if theme_judged else []) + (['대륙'] if wanted_continents else [])
    # 테마를 판정하지 못하면 모든 도시가 테마 단계에서 빠져 대륙은 보지도 않았다. 그때 "대륙 조건은 … (0곳 남음)" 을 내면 0곳을 대륙 탓으로 돌린다
    # (리뷰 수정 2026-12-12). 아래 판정 못 함 안내만 낸다
    if labels and not (wanted_buckets and theme_table is None):
        notes.append(f"{'·'.join(labels)} 조건은 받은 도시 {cities}곳에서 걸렀습니다 ({passed}곳 남음)")
    if max_price_krw is not None and over_price:
        notes.append(f'가격 상한 {max_price_krw:,}원을 넘는 도시 {over_price}곳은 뺐습니다')
    if wanted_buckets and theme_table is None:
        notes.append('스카이스캐너 응답에 테마 정보가 없어 --theme 조건을 판정하지 못했습니다. --theme 을 빼고 다시 부르세요')
    if theme_unknown_cities:
        notes.append(f'테마를 알 수 없는 도시 {theme_unknown_cities}곳은 뺐습니다')
    if continent_unknown_cities:
        notes.append(f'대륙을 알 수 없는 도시 {continent_unknown_cities}곳은 뺐습니다')
    if unpriced and direct:
        notes.append(f'직항 지표 가격이 없는 도시 {unpriced}곳은 뺐습니다')
    elif unpriced:
        # 가격 없는 도시는 맨 뒤라 --limit 에 먼저 잘린다. 출력에 보이는 null 줄 수로 알린다
        shown_unpriced = sum(1 for destination in shown if destination.min_price_per_adult_krw is None)
        late = '' if completed else ' (검색이 덜 끝나 아직 못 받은 가격일 수 있습니다)'
        if shown_unpriced == 0:
            notes.append(f'지표 가격이 없는 도시 {unpriced}곳은 맨 뒤라 --limit 에 잘렸습니다{late}')
        else:
            cut = f' 나머지 {unpriced - shown_unpriced}곳은 --limit 에 잘렸습니다' if shown_unpriced < unpriced else ''
            if completed:
                notes.append(f'지표 가격이 없는 도시 {shown_unpriced}곳은 웹처럼 맨 뒤에 두었습니다 (min_price_per_adult_krw 가 null){cut}')
            else:
                notes.append(f'지표 가격이 없는 도시 {shown_unpriced}곳은 맨 뒤에 두었습니다 (min_price_per_adult_krw 가 null. 검색이 덜 끝나 아직 못 받은 가격일 수 있습니다){cut}')
    if len(destinations) > limit:
        notes.append(f'도시 {len(destinations)}곳 중 앞 {limit}곳만 보여 줍니다 (싼 순, 가격을 모르는 도시는 맨 뒤. --limit 최대 {EXPLORE_MAX_LIMIT})')
    return SkyscannerExploreResult(
        origin=origin.code,
        trip_type='왕복' if round_trip else '편도',
        month=month,
        themes=themes or [],
        continents=continents or [],
        max_price_krw=max_price_krw,
        returned=len(shown),
        destinations=shown,
        notes=notes,
    )
