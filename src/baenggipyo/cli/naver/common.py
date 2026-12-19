"""네이버 명령이 함께 쓰는 것: 출처 이름, `naver` Typer 앱, `--card` 옵션."""

import typer

from typing import Annotated


SOURCE: str = 'naver'

CardOption = Annotated[
    bool,
    typer.Option(
        '--card',
        help='카드·간편결제 할인 운임도 받는다 (네이버 웹의 카드혜택 켬. 웹 기본은 켬이고 baenggipyo 기본은 끔). 주면 가격순이 카드 할인가 기준이 되고 card_discount_* 와 결제수단 조건 판매처 운임이 나온다. '
        '국제선만, 국내선은 늘 카드 할인을 따로 낸다',
    ),
]

app = typer.Typer(
    help='네이버 항공권 (flight.naver.com) 국제선·국내선 조회. 금액은 원, 시각은 각 공항 현지 시각.',
    no_args_is_help=True,
)
