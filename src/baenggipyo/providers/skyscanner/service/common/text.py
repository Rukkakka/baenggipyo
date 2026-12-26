"""날짜 없는 지표 가격 뒤에 날짜와 실제 가격을 확인할 명령을 알리는 `notes` 문구 (`search destinations`·`deals`)."""



def find_dates_phrase(*, round_trip: bool, direct: bool, month: str | None) -> str:
    """날짜 없는 지표 가격(`search destinations`·`deals`)을 본 뒤 날짜와 실제 가격을 확인할 명령 (`notes` 문구).

    스카이스캐너 `calendar` 는 편도만 되고 직항만 볼 수 없어, 왕복이나 직항이면 그 기간 날짜로 `search flights` 하게 하고 직항이면 `--direct`
    도 알린다. 편도일 때만 `calendar` 를 권하고, 달을 정해 본 가격이면 `calendar` 에 그 달을 함께 알린다 (주지 않으면 이번 달을 본다).
    조사를 고르지 않게 옵션은 "옵션으로" 뒤에 둔다.
    """
    if round_trip or direct:
        period = '그 달' if month is not None else '그 기간'
        search = 'search flights 에 --direct 를 줘서' if direct else 'search flights 로'
        why = 'calendar 는 편도만 됩니다' if round_trip else 'calendar 는 직항만 볼 수 없습니다'
        return f'{period} 날짜로 {search} 실제 가격을 확인하세요 ({why})'
    calendar = f'calendar 를 --month {month} 옵션으로 불러' if month is not None else 'calendar 로'
    return f'{calendar} 그 가격의 날짜를 찾은 뒤 search flights 로 실제 가격을 확인하세요'
