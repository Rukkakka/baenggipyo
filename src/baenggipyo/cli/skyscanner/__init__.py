"""`baenggipyo skyscanner` 하위 명령. 사용법은 docs/skyscanner.md, 구현 메모는 docs/development/providers/skyscanner.md.

명령 모듈은 import 할 때 데코레이터로 등록되고 그 순서가 `--help` 의 나열 순서다. 새 명령 파일을 만들면 아래 import 에 더한다.
"""

# 등록 순서를 지키려고 이 구간은 import 정렬을 끈다
# isort: off
from . import (
    flight,
    calendar,
    explore,
    deals,
    search,
)
# isort: on
from .common import app
from .search.common import search_app


app.add_typer(search_app, name='search')
