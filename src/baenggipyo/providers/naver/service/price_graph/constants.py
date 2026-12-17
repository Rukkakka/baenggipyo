"""네이버 가격 변동 안내 문구 (`price-history`)."""



PRICE_HISTORY_NOTE: str = (
    '날짜마다 그날 네이버에서 이 일정을 검색했을 때의 최저가입니다 (성인 1인, 왕복이면 왕복 합계). '
    '지금 살 수 있는 가격은 search flights 로 확인하세요'
)


NO_HISTORY_NOTE: str = (
    '네이버에 이 일정의 가격이 기록된 날이 없습니다. 최근에 이 일정을 검색한 사람이 적으면 비어 있을 수 있습니다'
)


# 직항 비행편이 없는 노선도 직항 조건이면 빈다 (2026-12-11 인천→말레·레이캬비크·끄라비 1-15: 조건 없이는 5·7·10일, --direct 0일, search flights --direct 0건)
NO_DIRECT_HISTORY_NOTE: str = (
    '직항이 없는 노선이어도 비어 있습니다. --direct 를 빼고 다시 보거나 search flights --direct 로 직항이 있는지 확인하세요'
)
