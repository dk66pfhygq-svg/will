"""Keep neighboring operands from turning into HancomEQN operators."""

from dataclasses import dataclass

from statistics_spacing import TOKEN


# The two-letter commands below render as relations even directly before ^.
# Never split arbitrary words (pi, mu, sin, ...), style commands or quoted text.
PRODUCTS = {'ne', 'le', 'ge', 'in', 'ni'}
OPERATORS = PRODUCTS | {'neq', 'leq', 'geq', '≠', '≤', '≥', '∈', '∋', 'to'}
TERM_STARTS = {'{', '(', '[', 'left', 'sqrt', 'root', 'pi', 'inf', '∞', '√'}


@dataclass(frozen=True)
class Boundary:
    start: int
    stop: int
    code: str
    message: str
    replacement: str | None = None


def exponent_boundary(matches, index):
    word = matches[index][0]
    # A grouped operator can stand for a missing base or a power of a group.
    # Do not guess the scope or reconstruct operands from an operator glyph.
    grouped = index > 0 and matches[index - 1][0] == '{' and matches[index + 1][0] == '}'
    power = index + 1 + int(grouped)
    while power < len(matches) and matches[power][0] in {'`', '~'}:
        power += 1
    if power == len(matches) or matches[power][0] != '^':
        return
    replacement = None
    if word in PRODUCTS and power == index + 1 and power + 1 < len(matches):
        replacement = f'{word[0]}"{word[1]}" '
        detail = f'곱이면 {replacement}^로 입력'
    else:
        detail = '원문에서 계수와 밑, 지수의 범위 확인'
    yield Boundary(matches[index].start(), matches[power].start(), 'exponent-command',
                   f'지수 앞의 {word}가 연산 기호나 명령으로 해석됨 · {detail}', replacement)


def inequality_boundary(matches, index, *, canonicalize, in_limit):
    """Distinguish a strict upper bound from arrows and scalable angle brackets."""
    if not index or index + 2 >= len(matches) or matches[index + 1][0] != '-':
        return
    left, right = matches[index - 1][0], matches[index + 2][0]
    if left.lower() in {'left', 'right'} or right in {'>', '-', '=', '}', ')', ']', '#', '&'}:
        return
    # Hancom recognizes the arrow only when the two ASCII characters touch.
    # A spaced comparison can still be canonicalized on input.
    joined = matches[index].end() == matches[index + 1].start()
    if not joined and not canonicalize:
        return
    term = right.isdigit() or right.lower() in TERM_STARTS
    if not term and not right.isalpha():
        return
    if joined and (not term or in_limit):
        # A<-B could denote an actual mapping. Block an ambiguous release, but
        # never silently exchange the arrow for an inequality or vice versa.
        yield Boundary(matches[index].start(), matches[index + 1].end(), 'ambiguous-left-arrow',
                       '원문 대조 필요 · 음수와의 비교는 "<"-로, 왼쪽 화살표는 larrow로 입력')
    else:
        yield Boundary(matches[index].start(), matches[index].end(), 'negative-bound',
                       '음수 앞의 부등호를 큰따옴표로 분리 · a"<"-3처럼 입력', '"<"')


def boundaries(matches, *, canonicalize=False):
    """Read whole tokens, retaining the original offsets for edits and reports."""
    if any(match[0] == '"' for match in matches):
        return  # Unclosed quote. There is no reliable boundary after it.
    groups = []
    for index, match in enumerate(matches[:-1]):
        if match[0] == '{':
            is_limit = (index >= 2 and matches[index - 2][0].lower() == 'lim'
                        and matches[index - 1][0] == '_')
            groups.append(is_limit or bool(groups and groups[-1]))
        elif match[0] == '}' and groups:
            groups.pop()
        elif match[0].lower() in OPERATORS:
            yield from exponent_boundary(matches, index)
        elif match[0] == '<':
            yield from inequality_boundary(matches, index, canonicalize=canonicalize,
                                           in_limit=bool(groups and groups[-1]))


def normalize_boundaries(script):
    sites = list(boundaries(list(TOKEN.finditer(script)), canonicalize=True))
    for site in reversed(sites):
        if site.replacement is not None:
            script = script[:site.start] + site.replacement + script[site.stop:]
    return script
