"""출발·도착지 입력 해석: 입력을 요청 전에 거르고(`check_place_inputs`), 소스의 공항 해석으로 장소로 바꾸고(`resolve_inputs`·`resolve_route`),
자동완성 후보 중 하나를 고른다(`pick_place`). 두 소스가 같은 규칙을 쓴다.
"""

import re
from collections.abc import (
    Callable,
    Sequence,
)

from baenggipyo.core.errors import (
    AirportAmbiguousError,
    AirportNotFoundError,
)
from baenggipyo.core.flight import Airport

from typing import TypeVar


PlaceT = TypeVar('PlaceT')
CandidateT = TypeVar('CandidateT')

IATA_CODE_PATTERN: re.Pattern[str] = re.compile(r'^[A-Za-z]{3}$')
# IATA 가 아닌 4글자 코드 (스카이스캐너 도시 코드 CJUA·CYNT, ICAO 공항 코드 RKSI). 대문자로 준 것만 코드로 본다 (Jeju·Rome 같은 이름은 이름이다)
OTHER_CODE_PATTERN: re.Pattern[str] = re.compile(r'^[A-Z][A-Z0-9]{3}$')
# 모호한 공항 에러에 싣는 후보 수
MAX_CANDIDATES: int = 5


def check_place_inputs(*texts: str) -> None:
    """출발·도착지 입력에 IATA 가 아닌 대문자 4글자 코드(`OTHER_CODE_PATTERN`)가 있으면 요청을 보내기 전에 거른다.

    입력만 보고 알 수 있어 자동완성 요청을 쓰지 않는다. 비슷한 후보도 알리지 않는다
    (스카이스캐너 'CJUA'(제주) → 후보 9곳이 청주·청두라 첫 후보 CJJ 를 권하게 된다, 2026-10-20 실측).
    대문자로만 쓴 이름(JEJU·DOHA)도 걸리지만 전에도 찾지 못했다. 자동완성이 이름을 한글로 줘 이름이 똑같은 후보가 없고 후보는 도시·공항
    여럿이라 `AIRPORT_AMBIGUOUS` 였다 (네이버 'JEJU' → 제주 도시·공항, 스카이스캐너 'JEJU' → 제주 공항·도시·휴훼, 2026-10-20 실측.
    네이버 DOHA·OSLO·ROME·MALE 후보 3곳, BALI·LIMA 4곳, NICE 2곳, RKSI 0곳, 2026-10-21 실측).
    소문자(`cjua`)는 이름(Jeju·Rome)과 가릴 수 없어 거르지 않는다. 이름으로 자동완성에 넘기고, 이름이 똑같은 후보가 없으니 후보가 하나일 때만 고른다.

    Raises:
        AirportNotFoundError: IATA 가 아닌 4글자 코드일 때.
    """
    for text in texts:
        text = text.strip()
        if OTHER_CODE_PATTERN.fullmatch(text):
            raise AirportNotFoundError(
                text,
                hint='대문자 4글자(스카이스캐너 sky_code, ICAO 공항 코드, 대문자로만 쓴 이름)는 IATA 코드가 아니라 찾지 않습니다. '
                     '한글 도시 이름(예: 제주)이나 search airports 로 찾은 3글자 IATA 코드로 다시 주세요',
            )


def resolve_inputs(texts: Sequence[str], resolve: Callable[[str], PlaceT]) -> list[PlaceT]:
    """출발·도착지 입력들을 `resolve`(소스의 공항 해석, 요청 1회)로 장소로 바꾼다. 두 소스의 모든 명령이 입력을 이것으로 푼다.

    쓸 수 없는 입력(`check_place_inputs`)이 하나라도 있으면 앞 입력의 요청도 보내기 전에 거른다.
    같은 입력(앞뒤 공백·대소문자 무시)은 한 번만 묻는다. 그래서 왕복 `ICN NRT` 는 해석 요청이 2회다.
    """
    check_place_inputs(*texts)
    resolved: dict[str, PlaceT] = {}
    for text in texts:
        key = text.strip().upper()
        if key not in resolved:
            resolved[key] = resolve(text)
    return [resolved[text.strip().upper()] for text in texts]


def resolve_route(raw_legs: list[tuple[str, str, str]], resolve: Callable[[str], PlaceT]) -> list[tuple[PlaceT, PlaceT, str]]:
    """(출발, 도착, YYYY-MM-DD) 구간마다 출발·도착 입력을 장소로 바꾼다 (`resolve_inputs`)."""
    places = resolve_inputs([text for origin, destination, _ in raw_legs for text in (origin, destination)], resolve)
    return [(places[2 * index], places[2 * index + 1], date) for index, (_, _, date) in enumerate(raw_legs)]


def candidate_label(airport: Airport) -> str:
    """모호한 공항 에러의 후보 표기 (`NRT 나리타 (공항, 일본)`). 코드가 맨 앞이고, 소스가 주지 않은 이름·나라는 뺀다."""
    detail = ', '.join(part for part in (airport.type, airport.country) if part)
    return ' '.join(part for part in (airport.code, airport.name) if part) + f' ({detail})'


def _only_airport(city: tuple[CandidateT, Airport], airports: list[tuple[CandidateT, Airport]]) -> CandidateT | None:
    """도시의 공항이 하나뿐이고 그 공항이 후보에 있으면 그 공항 후보. 아니면 None.

    네이버 '인천' 은 공항이 인천 하나뿐인 도시(`ICN`, airports [ICN])인데, 도시로 찾으면 서버가 김포 출발까지 준다 (2026-10-23 실측: 인천→오사카
    왕복 20건 중 김포 출발 피치항공 MM738·MM744 4건, 공항 ICN 으로 찾으면 0건). '인천 출발' 을 찾는데 김포 편이 섞인다. '김포' 는 거꾸로
    인천 출발이 섞인다 (2026-10-24 김포→오사카 편도 50건 중 34건, 공항 GMP 로는 0건). 공항이 하나뿐인 도시는
    그 공항과 뜻이 같아 공항으로 찾는다. 공항 목록을 주지 않는 소스(스카이스캐너)는 바뀌지 않는다.
    """
    codes = city[1].airports or []
    if len(codes) != 1:
        return None
    return next((candidate for candidate, airport in airports if airport.type == '공항' and airport.code == codes[0]), None)


def _same_airport(airports: list[tuple[CandidateT, Airport]]) -> CandidateT | None:
    """후보가 모두 같은 공항 하나를 가리키면 그 공항 후보. 공항이 하나뿐인 도시는 그 공항으로 본다. 아니면 None.

    네이버 '김해' 는 도시 부산(`PUS`, airports [PUS])과 김해국제공항(`PUS`)을 준다. 이름이 똑같은 후보가 없어 모호하다고 했는데 둘은 같은 곳이다
    (2026-11-01 실사용 검증: 에이전트가 AIRPORT_AMBIGUOUS 를 받고 PUS 로 다시 불렀다). 공항 목록을 주지 않는 소스(스카이스캐너)는 바뀌지 않는다.
    """
    places = {
        airport.code if airport.type == '공항' else (airport.airports[0] if airport.airports and len(airport.airports) == 1 else None)
        for _, airport in airports
    }
    if len(places) != 1 or None in places:
        return None
    code = places.pop()
    return next((candidate for candidate, airport in airports if airport.type == '공항' and airport.code == code), None)


def pick_place(text: str, candidates: list[CandidateT], to_airport: Callable[[CandidateT], Airport]) -> CandidateT:
    """출발·도착지 입력에 맞는 자동완성 후보 하나를 고른다. 두 소스가 같은 규칙을 쓴다.

    - 3글자 코드면 같은 코드의 공항을 먼저 고르고(ICN, BKK), 공항이 없으면 도시(SEL, TYO)를 고른다.
    - 이름이면 이름이 똑같은 도시, 없으면 이름이 똑같은 공항, 없으면 도시 이름이 입력과 같은 공항이 하나뿐일 때 그 공항을 고른다
      (스카이스캐너 '부산' → 부산 김해). 그래도 정하지 못하면 후보가 하나일 때만 그것을 쓴다.
    - 고른 도시의 공항이 하나뿐이면 그 공항으로 찾는다 (`_only_airport`, 네이버 '인천' → 인천국제공항).
    - 이름이 똑같은 후보가 없어도 후보가 모두 같은 공항 하나를 가리키면 그 공항을 고른다 (`_same_airport`, 네이버 '김해' → 김해국제공항).
    - 이름이 똑같은 후보가 여럿이면 고르지 않는다 (네이버 '포틀랜드' → 도시 PDX·PWM 이 이름까지 같다, 2026-10-12 실측).
    - 3글자 입력이 어느 후보의 코드·이름과도 맞지 않으면 후보가 하나여도 쓰지 않는다. 코드로 준 것이라 다른 곳이다
      (네이버 'SEO' → 서울 SEL 하나뿐이라 서울로 찾았다, 2026-10-11 실측).
    - 대문자 4글자 코드는 여기 오기 전에 `resolve_inputs` 가 거른다 (자동완성 요청 전에, `check_place_inputs`).

    Args:
        text: 사용자 입력.
        candidates: 소스 자동완성 후보 (검색에 쓸 수 없는 후보는 미리 뺀 것).
        to_airport: 후보를 `Airport` 로 바꾸는 소스 함수. 코드·종류·이름(도시는 `city`, 공항은 `name`)으로 고른다.

    Raises:
        AirportNotFoundError: 후보가 없거나, 3글자 코드에 맞는 후보가 없을 때 (hint 에 비슷한 후보).
        AirportAmbiguousError: 이름에 맞는 후보가 여럿이거나, 이름이 똑같은 도시(없으면 공항)가 여럿일 때.
    """
    text = text.strip()
    airports = [(candidate, to_airport(candidate)) for candidate in candidates]
    is_code = IATA_CODE_PATTERN.fullmatch(text) is not None
    if is_code:
        code = text.upper()
        for kind in ('공항', '도시'):
            for candidate, airport in airports:
                if airport.type == kind and airport.code == code:
                    return candidate
    for kind in ('도시', '공항'):
        exact = [
            (candidate, airport) for candidate, airport in airports
            if airport.type == kind and (airport.city if kind == '도시' else airport.name) == text
        ]
        if len(exact) == 1:
            return _only_airport(exact[0], airports) or exact[0][0]
        if exact:
            raise AirportAmbiguousError(text, [candidate_label(airport) for _, airport in exact[:MAX_CANDIDATES]], len(exact))
    if not is_code:
        # 이름이 똑같은 도시·공항이 없어도 도시 이름이 입력과 같은 공항이 하나뿐이면 그 공항이다 (스카이스캐너 '부산' → 부산 김해 PUS.
        # 자동완성에 부산 도시 후보가 없고 김해 공항과 근처 공항 울산만 온다, 2026-11-27 웹 대조)
        in_city = [candidate for candidate, airport in airports if airport.type == '공항' and airport.city == text]
        if len(in_city) == 1:
            return in_city[0]
    if not candidates:
        raise AirportNotFoundError(text)
    labels = [candidate_label(airport) for _, airport in airports[:MAX_CANDIDATES]]
    if is_code:
        raise AirportNotFoundError(
            text,
            hint=f"'{text.upper()}' 코드의 공항·도시가 없습니다. 비슷한 후보: {', '.join(labels)}. 맞는 곳이 있으면 그 코드로 다시 주세요",
        )
    if len(candidates) == 1:
        return candidates[0]
    same = _same_airport(airports)
    if same is not None:
        return same
    raise AirportAmbiguousError(text, labels, len(candidates))
