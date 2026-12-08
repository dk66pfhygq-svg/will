"""Find and normalize visibly paired ordinary parentheses in Hancom equations."""

from dataclasses import dataclass
import re

from statistics_spacing import TOKEN


PAIR = {'(': ')', '[': ']', '{': '}'}
DYNAMIC_DELIMITERS = frozenset('()[]{}.|<>') | {
    'vert', 'lbrace', 'rbrace', 'lparen', 'rparen', 'lbrack', 'rbrack',
    'langle', 'rangle', 'lfloor', 'rfloor', 'lceil', 'rceil', 'lvert', 'rvert',
}
PHANTOM = {'phantom', 'hphantom', 'vphantom'}
EMPTY_TOKENS = {'`', '~', '{', '}'}
PROOF_LABEL = re.compile(r'[가나다라마바사아자차카타파하]')


@dataclass(frozen=True)
class ParenthesisEdit:
    """Zero-based character offsets and replacements for the two original glyphs."""

    opening: int
    closing: int
    opening_text: str
    closing_text: str


@dataclass
class Group:
    index: int
    opening: str
    kind: str
    opaque: bool
    commas: int = 0
    crosses_cell: bool = False


def ordinary_pairs(matches):
    """Pair delimiters without letting a special group absorb a following token."""
    tokens = [match.group() for match in matches]
    groups = []
    completed = []
    index = 0
    while index < len(tokens):
        raw = tokens[index]
        token = raw.lower()
        previous = tokens[index - 1].lower() if index else ''
        next_token = tokens[index + 1] if index + 1 < len(tokens) else ''
        opaque = previous in PHANTOM or bool(groups and groups[-1].opaque)
        if token == '"':
            return []  # The shared lexer did not find a closing quote.
        if token in {'left', 'right'}:
            if next_token.lower() not in DYNAMIC_DELIMITERS:
                return []
            if token == 'left':
                groups.append(Group(index + 1, next_token, 'dynamic', opaque))
            elif groups and groups[-1].kind == 'dynamic':
                groups.pop()
            else:
                return []
            index += 2
            continue
        escaped = (token == '\\' and next_token in '()[]{}' and bool(next_token)
                   and matches[index].end() == matches[index + 1].start())
        if escaped:
            index += 1
            token = next_token
        if token in PAIR:
            groups.append(Group(index, token, 'escaped' if escaped else 'plain', opaque or escaped))
        elif token in PAIR.values():
            if not groups or groups[-1].kind != ('escaped' if escaped else 'plain'):
                return []
            group = groups.pop()
            if token != PAIR[group.opening]:
                if group.opening == '{' or token == '}' or group.commas != 1 or group.crosses_cell:
                    return []
                # A mixed round/square interval keeps its original open endpoint.
            elif group.opening == '(' and not (group.opaque or group.crosses_cell):
                words = [word for word in tokens[group.index + 1:index] if word not in EMPTY_TOKENS]
                if words and not (len(words) == 1 and PROOF_LABEL.fullmatch(words[0])):
                    completed.append((group.index, index))
        elif groups:
            if token == ',':
                groups[-1].commas += 1
            elif token in {'#', '&'}:
                groups[-1].crosses_cell = True
        index += 1
    return [] if groups else sorted(completed)


def parenthesis_edits(script, *, matches=None):
    """Locate safe conversions in the original script, with no layout changes."""
    matches = list(TOKEN.finditer(script)) if matches is None else matches
    pairs = [(matches[first].start(), matches[last].start()) for first, last in ordinary_pairs(matches)]
    openings = {opening for opening, _ in pairs}
    for opening, closing in pairs:
        before = ' ' if opening and not script[opening - 1].isspace() and opening - 1 not in openings else ''
        after = '' if script[opening + 1].isspace() else ' '
        close_before = '' if script[closing - 1].isspace() else ' '
        close_after = ' ' if script[closing + 1:closing + 2] in {'^', '_'} else ''
        yield ParenthesisEdit(opening, closing, before + 'LEFT (' + after, close_before + 'RIGHT )' + close_after)


def normalize_parentheses(script):
    """Convert paired glyphs to LEFT/RIGHT without changing any other token.

    Callers must remeasure HWPX equations and their surrounding layout.
    """
    changes = []
    for pair in parenthesis_edits(script):
        changes.extend(((pair.opening, pair.opening_text), (pair.closing, pair.closing_text)))
    for position, replacement in sorted(changes, reverse=True):
        script = script[:position] + replacement + script[position + 1:]
    return script


def parenthesis_issues(script, edits=None):
    for edit in parenthesis_edits(script) if edits is None else edits:
        inner = TOKEN.finditer(script, edit.opening + 1, edit.closing)
        scope = '세로 분수의 범위를 감싸는 소괄호' if any(t.group().lower() == 'over' for t in inner) else '일반 수식 소괄호'
        yield f'{scope}는 LEFT (와 RIGHT ) 필요 (스크립트 문자 {edit.opening + 1}, {edit.closing + 1})'
