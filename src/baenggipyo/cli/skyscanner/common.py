"""스카이스캐너 명령이 함께 쓰는 소스 이름과 `skyscanner` Typer 앱."""

import typer


SOURCE: str = 'skyscanner'


app = typer.Typer(
    help='스카이스캐너 (skyscanner.co.kr) 항공권 조회 (국내선 포함). 금액은 원, 시각은 각 공항 현지 시각.',
    no_args_is_help=True,
)
