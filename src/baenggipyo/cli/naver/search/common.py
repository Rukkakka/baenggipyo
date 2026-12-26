"""네이버 `search` 그룹 Typer 앱."""

import typer


search_app = typer.Typer(help='공항·도시 코드, 목적지별 최저가, 항공권을 찾는다', no_args_is_help=True)
