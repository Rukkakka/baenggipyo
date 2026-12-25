"""결과 notes 의 종류 태그. 모든 소스의 service 와 CLI 출력이 쓴다."""

from typing import (
    Literal,
    get_args,
)


# 결과 notes 의 종류. 안내 앞에 '[일부] ' 처럼 붙여 LLM 이 문장을 다 읽지 않고도 무엇을 알리는지 가른다 (docs/common.md '결과 틀').
# 일부: 같은 조건으로 더 있을 수 있다 / 범위: 찾은 범위가 요청과 다르다(주변 공항, 다른 공항으로 돌아옴) / 제외: 받은 것 중 뺀 항공권·도시·운임이 있다 /
# 모호: 같은 이름이 여러 곳이라 하나를 골랐다 / 실패: 덤 조회가 실패했다 / 참고: 그 밖에 읽을 때 알 것
NoteKind = Literal['일부', '범위', '제외', '모호', '실패', '참고']
NOTE_KINDS: tuple[NoteKind, ...] = get_args(NoteKind)


def note(kind: NoteKind, text: str) -> str:
    """종류 태그를 붙인 안내 (`'[일부] 조건에 맞는 항공권이 ...'`). 태그 없이 둔 안내는 출력할 때 [참고] 가 붙는다 (`tagged_notes`)."""
    return f'[{kind}] {text}'


def note_kind(text: str) -> NoteKind | None:
    """안내에 붙은 종류 태그. 없으면 None."""
    for kind in NOTE_KINDS:
        if text.startswith(f'[{kind}] '):
            return kind
    return None


def prefixed(prefix: str, text: str) -> str:
    """안내 앞에 말머리(`'가는 편: '`)를 붙인다. 태그가 있으면 태그 뒤에 붙여 태그가 늘 맨 앞에 있게 한다 (`'[일부] 가는 편: ...'`)."""
    kind = note_kind(text)
    if kind is None:
        return f'{prefix}{text}'
    tag = f'[{kind}] '
    return f'{tag}{prefix}{text[len(tag):]}'


def limit_max_hint(limit: int, maximum: int) -> str:
    """`--limit` 을 더 올릴 수 있을 때만 `'--limit 최대 N'`. 이미 최대면 빈 글자다 (더 올리라는 뜻으로 읽히지 않게, 리뷰 수정 2026-12-20)."""
    return f'--limit 최대 {maximum}' if limit < maximum else ''


def in_parens(*parts: str) -> str:
    """빈 글자를 뺀 조각을 ', ' 로 이어 앞에 공백을 둔 괄호로 싼다 (`' (처음 검색 뒤 약 15분 안, --limit 최대 200)'`). 모두 비면 빈 글자."""
    kept = [part for part in parts if part]
    return f" ({', '.join(kept)})" if kept else ''


def tagged_notes(notes: list[str]) -> list[str]:
    """출력할 안내마다 종류 태그를 붙인다. 이미 붙었으면 그대로, 없으면 [참고]. 같은 안내는 처음 것 하나만 남긴다 (순서 유지)."""
    tagged = [text if note_kind(text) else note('참고', text) for text in notes]
    return list(dict.fromkeys(tagged))
