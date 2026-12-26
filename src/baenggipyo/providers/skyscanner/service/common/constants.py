"""스카이스캐너 두 기능 이상이 쓰는 상수: 검색 폴링 간격·제한 시간, 검색이 일찍 멈춘 까닭별 안내 문구 (`search flights`·`search destinations`)."""



# 폴링 응답마다 그때까지의 결과 전체가 온다 (김포↔제주 왕복은 8,359건 104MB, 2026-10-11 실측). 사이트 간격(1초씩)을 따르면 큰 검색에서
# 같은 데이터를 여러 번 받으므로 간격을 늘려 받는 횟수를 줄인다. 첫 응답 뒤 60초가 지나면 사이트처럼 멈춘다
POLL_WAITS: tuple[float, ...] = (2.0, 3.0, 5.0, 8.0, 12.0)


POLL_SECONDS: float = 60.0


# run_search 가 검색 완료를 받기 전에 멈춘 까닭 중 다시 불러도 같은 것 (`PARSE_ERROR` 의 reason) → `notes` 문구 앞부분 (`stopped_early`)
STOP_PHRASE_BY_REASON: dict[str, str] = {
    'SESSION_ID_MISSING': '스카이스캐너 검색 응답에 세션 ID 가 없어 남은 결과를 묻지 못하고 멈춰',
    'SEARCH_STATUS_UNKNOWN': '스카이스캐너 검색 응답의 진행 상태를 알 수 없어 멈춰',
}
