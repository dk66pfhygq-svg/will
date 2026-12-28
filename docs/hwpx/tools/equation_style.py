"""Check recurring HancomEQN typography rules in the manuscript and final HWPX."""

import argparse
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from equation_boundaries import boundaries
from equation_parentheses import PHANTOM, parenthesis_edits, parenthesis_issues
from statistics_spacing import DECORATORS, TOKEN, hwpx_equations, hwpx_sections, terminal_x_spacings
from triangle_notation import TRIANGLE_RULE, audit_triangle_text, symbol_spans


TILDE_OR_QUOTE = re.compile(r'"(?:\\.|[^"\\])*"|~+', re.DOTALL)
ARROW = re.compile(r'->|→|\brarrow\b')
RAISED_SIGN = re.compile(r'(?:\^\s*(?:\{\s*[+\-−]\s*\}|[+\-−])|[⁺⁻])\s*$')
SPACING = {'`', '~'}
STYLE = {'rm', 'it'}
OPENERS = {')': '(', '}': '{', ']': '[', '|': '|'}
SET_OPERATORS = {'cap', 'cup', '∩', '∪', 'subset', 'supset', 'in', 'notin', '∈', '∉', '∅'}
RELATION = {'=', '<', '>', '≤', '≥', '≠', 'leq', 'geq', 'neq', 'in', 'notin', '∈', '∉'}
HANGUL = re.compile('[가-힣]')
SIMPLE_ITEM = re.compile(r'[A-Za-z]|[-+]?\d+(?:\.\d+)?')
DENSITY_LEAD = re.compile(r'확률\s*밀도\s*함수(?:가|는|를)?(?:\s*다음과\s*같다\.?)?[\s:：]*$')
ROMAN_SEGMENT_SCALAR = re.compile(
    r'(?P<segment>\s*(?i:bar)\s*\{\s*(?i:rm)\s+[A-Z]{2}\s*\})\s*(?P<right>=\s*[a-z]\s*)\Z',
)
SLANTED_PARALLEL = '⫽'
VERTICAL_PARALLEL = {'parallel', '∥'}
PARALLEL_STYLE_RULE = '평행 관계에는 오른쪽으로 기울어진 한글 수식 기호 사용'
POINT_LABEL = r'[A-Z](?:\s*_\s*(?:\d+|\{\s*\d+\s*\}))?'
SEGMENT_LABEL = rf'{POINT_LABEL}\s*{POINT_LABEL}'
BARRED_SEGMENT = re.compile(rf'\s*(?:(?i:rm|it)\s+)*(?i:bar|overline)\s*'
                           rf'(?:\{{\s*(?:(?i:rm|it)\s+)*{SEGMENT_LABEL}\s*\}}|{SEGMENT_LABEL})\s*\Z')


def group_closings(tokens):
    """Match script groups and displayed delimiters without treating a lone bar as a pair."""
    stack = []
    ends = {}
    for index, token in enumerate(tokens):
        previous = tokens[index - 1].lower() if index else ''
        if token in {'(', '{', '['} or (token == '|' and previous == 'left'):
            stack.append(index)
        elif (token in OPENERS and stack and tokens[stack[-1]] == OPENERS[token]
              and (token != '|' or previous == 'right')):
            ends[stack.pop()] = index
    return ends


def top_level(ends, start, stop):
    """Yield indexes at one level, representing a nested group by its opening."""
    while start < stop:
        yield start
        start = ends.get(start, start) + 1


def italic_tokens(tokens):
    styles = [True]
    for raw in tokens:
        token = raw.lower()
        if token == '{':
            styles.append(styles[-1])
        elif token == '}' and len(styles) > 1:
            styles.pop()
        elif token in STYLE:
            styles[-1] = token == 'it'
        yield styles[-1]


def next_nonspace(tokens, start):
    while start < len(tokens) and tokens[start] in SPACING:
        start += 1
    return start


def gap_is(script, matches, start, stop, expected):
    """Check consecutive spacing commands, ignoring syntax blanks around the run."""
    if start == stop:
        return not expected
    return script[matches[start].start():matches[stop - 1].end()] == expected


def parenthesis_operator(tokens, opening):
    operator = opening - 1
    if operator >= 0 and tokens[operator].lower() == 'left':
        operator -= 1
    while operator >= 0 and tokens[operator].lower() in SPACING | STYLE:
        operator -= 1
    return operator


def terminal_by_edits(script, matches, tokens, ends, italic):
    """Find the spacing after a visible italic B or Y before a round RIGHT )."""
    hidden = [(start, stop) for start, stop in ends.items()
              if start and tokens[start - 1].lower() in PHANTOM]
    for opening, closing in ends.items():
        if (not opening or tokens[opening] != '(' or tokens[closing] != ')'
                or tokens[opening - 1].lower() != 'left' or tokens[closing - 1].lower() != 'right'
                or any(start < opening < stop for start, stop in hidden)):
            continue
        right = closing - 1
        letter = right - 1
        while letter > opening and is_script_spacing(tokens[letter]):
            letter -= 1
        if letter <= opening or tokens[letter] not in {'B', 'Y'} or not italic[letter]:
            continue
        before = letter - 1
        while before > opening and tokens[before].lower() in STYLE | SPACING:
            before -= 1
        if tokens[before].lower() in DECORATORS:
            continue
        if not gap_is(script, matches, letter + 1, right, '`'):
            yield matches[letter].end(), matches[right].start(), tokens[letter]


def normalize_terminal_by_spacing(script):
    """Use one Hancom short space before the closing parenthesis after italic B or Y."""
    matches = list(TOKEN.finditer(script))
    tokens = [match[0] for match in matches]
    edits = terminal_by_edits(script, matches, tokens, group_closings(tokens), list(italic_tokens(tokens)))
    for start, stop, _ in sorted(edits, reverse=True):
        script = script[:start] + ' ` ' + script[stop:]
    return script


def normalize_segment_scalar_style(script):
    """Restore italic for a lone variable equated to an upright segment length."""
    return ROMAN_SEGMENT_SCALAR.sub(r'\g<segment> it \g<right>', script)


def conditional_probability_edits(script, matches, tokens, ends, italic):
    """Locate incorrect gaps at an unambiguous conditioning bar in upright P(...)."""
    for opening, closing in ends.items():
        if tokens[opening] != '(':
            continue
        operator = parenthesis_operator(tokens, opening)
        if operator < 0 or tokens[operator] != 'P' or italic[operator]:
            continue
        start = opening + 1
        stop = closing - (tokens[closing - 1].lower() == 'right')
        # Braces used solely to group the argument are invisible. Printed braces are not.
        while tokens[start] == '{' and ends.get(start) == stop - 1:
            start += 1
            stop -= 1
        direct = list(top_level(ends, start, stop))
        bars = [index for index in direct if tokens[index].lower() in {'vert', '|'} and index not in ends]
        if len(bars) != 1:
            continue  # Pairs of absolute-value bars and ambiguous ungrouped mixtures.
        separator = bars[0]
        before = separator
        while before > start and tokens[before - 1] in SPACING:
            before -= 1
        after = next_nonspace(tokens, separator + 1)
        if before == start or after >= stop:
            continue
        if (gap_is(script, matches, before, separator, '`')
                and gap_is(script, matches, separator + 1, after, '`')):
            continue
        yield matches[before - 1].end(), matches[after].start(), f' ` {tokens[separator]} ` '


def fix_conditional_probability_spacing(script):
    """Fix only the recognized script gaps; callers must remeasure the equation width."""
    matches = list(TOKEN.finditer(script))
    tokens = [match[0] for match in matches]
    edits = conditional_probability_edits(script, matches, tokens, group_closings(tokens), list(italic_tokens(tokens)))
    for start, stop, replacement in sorted(edits, reverse=True):
        script = script[:start] + replacement + script[stop:]
    return script


def mean_and_complement_issues(script, matches, tokens, ends, italic):
    means = set()
    complements = {}
    for index, token in enumerate(tokens):
        lower = token.lower()
        if lower in {'bar', 'overline'} and index + 1 < len(tokens):
            argument = index + 1
            grouped = tokens[argument] == '{'
            closing = ends.get(argument, argument + 1)
            start = argument + grouped
            letter = next_nonspace(tokens, start)
            if letter < closing and tokens[letter] in {'X', 'x'} and italic[letter]:
                if not grouped or next_nonspace(tokens, letter + 1) == closing:
                    means.add(index)
                    if (lower != 'bar' or start != letter or not grouped
                            or not gap_is(script, matches, letter + 1, closing, '``')):
                        yield '표본평균은 bar 안의 X 또는 x 뒤에 백틱 두 개 필요'
        if token != '^' or not index or not italic[index - 1]:
            continue
        base = tokens[index - 1]
        if not re.fullmatch('[A-Z]', base) or index + 1 == len(tokens):
            continue
        argument = index + 1
        grouped = tokens[argument] == '{'
        closing = ends.get(argument, argument + 1)
        start = argument + grouped
        superscript = next_nonspace(tokens, start)
        if superscript == closing - 1 and tokens[superscript] == 'C':
            complements[closing + grouped - 1] = (index - 1, gap_is(script, matches, start, superscript, '`'))

    event_complements = set()
    for opening, closing in ends.items():
        if tokens[opening] != '(' or not opening:
            continue
        scalable_start = tokens[opening - 1].lower() == 'left'
        operator = parenthesis_operator(tokens, opening)
        if operator < 0:
            continue
        name = tokens[operator]
        has_scalable_end = tokens[closing - 1].lower() == 'right'
        content_end = closing - has_scalable_end
        is_probability = name == 'P' and not italic[operator]
        is_mean_operator = (name == 'E' and not italic[operator]) or name.lower() in {'sigma', 'σ'}
        if (is_probability or is_mean_operator) and any(opening < mean < content_end for mean in means):
            if not scalable_start or not has_scalable_end:
                yield '표본평균이 들어간 기댓값·표준편차·확률 괄호는 LEFT (와 RIGHT ) 필요'
        if not is_probability and name != 'n':
            continue
        event_complements.update(end for end in complements if opening < end < content_end)
        ending = content_end - 1
        while ending > opening and tokens[ending] in SPACING:
            ending -= 1
        if ending in complements and (not scalable_start or not has_scalable_end
                                      or not gap_is(script, matches, ending + 1, content_end, '`')):
            yield '여사건으로 끝나는 확률·원소 수는 LEFT (와 RIGHT ) 및 닫기 전 백틱 한 개 필요'

    set_expression = any(token.lower() in SET_OPERATORS for token in tokens)
    for end, (base, spaced) in complements.items():
        if tokens[base] == 'B' and not spaced and (set_expression or end in event_complements):
            yield '이탤릭 B의 여사건·여집합은 위첨자 C 앞에 백틱 한 개 필요'


ABSOLUTE_RULE = '스칼라 절댓값은 안쪽에 추가 공백 명령 없이 LEFT | 식 RIGHT | 형식으로 입력'
BAR_TOKENS = {'vert', 'lvert', 'rvert', '|', '∣', '｜'}
NONSCALAR = {'vec', 'matrix', 'pmatrix', 'dmatrix', 'bmatrix', 'vmatrix'}


def double_bar(matches, index):
    return (index + 1 < len(matches) and matches[index][0] == matches[index + 1][0] == '|'
            and matches[index].end() == matches[index + 1].start())


def plain_bar_pairs(matches, tokens, bars, start, stop):
    """Pair legacy bars at one depth. Never pair across a condition, cell or row."""
    if not bars:
        return
    # An odd bar may separate events or introduce a set condition. Strip only
    # an unambiguous infix separator, leaving both sides to be parsed separately.
    if len(bars) % 2:
        if len(bars) == 1:
            i = bars[0]
            if (i == start or i == stop - 1) and tokens[i + 1:i + 2] != ['_']:
                yield i, None
            return
        candidates = [i for i in bars[::2] if start < i < stop - 1
                      and tokens[i - 1:i + 2:2] == ['`', '`']]
        if len(candidates) != 1:
            yield bars[0], None
            return
        cut = bars.index(candidates[0])
        yield from plain_bar_pairs(matches, tokens, bars[:cut], start, bars[cut])
        yield from plain_bar_pairs(matches, tokens, bars[cut + 1:], bars[cut] + 1, stop)
        return

    # An opening next to another opening (or after a sign) starts a nested
    # pair. A bar following a closing can instead start the next factor.
    stack, pairs = [], []
    for i in bars:
        prev = i - 1
        while prev >= start and is_script_spacing(tokens[prev]):
            prev -= 1
        if (not stack or prev == stack[-1] or tokens[prev].lower() in
                {'+', '-', '−', 'times', 'div', 'cdot', '×', '÷', 'over'}):
            stack.append(i)
        else:
            pairs.append((stack.pop(), i))
    if stack:
        yield bars[0], None
        return
    # Keep double bars for norms, including ||v|| in a larger expression.
    norms = {(left, right) for left, right in pairs
             if double_bar(matches, left) and double_bar(matches, right - 1)
             and (left + 1, right - 1) in pairs}
    for left, right in pairs:
        if (left, right) not in norms and (left - 1, right + 1) not in norms:
            yield left, right


def absolute_ranges(matches, tokens, ends):
    """Yield inclusive delimiters and the inner token slice for each possible scalar pair."""
    # LEFT || and RIGHT || each use two tokens. Keep the second bar out of
    # both the enclosed and the enclosing ordinary-bar scans.
    double = set()
    for opening, closing in ends.items():
        if tokens[opening] == '|':
            if double_bar(matches, opening) and double_bar(matches, closing):
                double.update((opening + 1, closing + 1))
            else:
                yield opening - 1, opening + 1, closing - 1, closing
    for i, token in enumerate(tokens):
        if token.lower() != 'abs' or (token == 'ABS' and i and tokens[i - 1].lower() == 'rm'):
            continue  # An upright point label such as rm ABS is not a function.
        opening = i + 1
        if opening < len(tokens) and tokens[opening].lower() == 'left':
            opening += 1
        if opening in ends and tokens[opening] in {'(', '{'}:
            close = ends[opening]
            yield i, opening + 1, close - (tokens[close - 1].lower() == 'right'), close
        else:
            yield i, None, None, None

    for opening, closing in [(None, len(tokens)), *ends.items()]:
        start = 0 if opening is None else opening + 1
        stop = closing - (closing > start and tokens[closing - 1].lower() == 'right')
        bars = []
        for i in top_level(ends, start, stop + 1):
            if i == stop or tokens[i] in {'#', '&', ','} or tokens[i].lower() in RELATION:
                for left, right in plain_bar_pairs(matches, tokens, bars, start, i):
                    yield left, left + 1, right, right
                start, bars = i + 1, []
            elif tokens[i] == '|' and i not in ends and i not in double:
                if i and tokens[i - 1].lower() in {'left', 'right'}:
                    # A single right bar with an invisible left is evaluation.
                    if tokens[i - 1].lower() == 'left' or tokens[i + 1:i + 2] != ['_']:
                        yield i, None, None, None
                else:
                    bars.append(i)


def absolute_value_sites(script, matches):
    """Yield the source offset and edits. Empty edits mean valid, None means ambiguous."""
    tokens = ['|' if m[0].lower() in BAR_TOKENS else m[0] for m in matches]
    if '|' not in tokens and not any(t.lower() == 'abs' for t in tokens):
        return
    ends = group_closings(tokens)
    ranges = list(absolute_ranges(matches, tokens, ends))
    closings = {right for _, _, _, right in ranges if right is not None}
    for left, start, stop, right in ranges:
        offset = matches[left].start()
        if right is None:
            yield offset, None
            continue
        if any(t.lower() in NONSCALAR for t in tokens[start:stop]):
            continue
        while start < stop and is_script_spacing(tokens[start]):
            start += 1
        while stop > start and is_script_spacing(tokens[stop - 1]):
            stop -= 1
        if start == stop:
            yield offset, None
            continue
        # Separate a numeric coefficient or the previous factor's closing bar.
        gap = offset and (script[offset - 1].isalnum() or (
            left and tokens[left - 1] == '|' and left - 1 in closings
            and matches[left - 1].end() == offset))
        prefix = ' LEFT | ' if gap else 'LEFT | '
        edits = ((offset, matches[start].start(), prefix),
                 (matches[stop - 1].end(), matches[right].end(), ' RIGHT |'))
        yield offset, tuple((a, b, value) for a, b, value in edits if script[a:b] != value)


def normalize_absolute_values(script):
    """Rewrite only paired scalar bars. Leave ambiguous scopes for manual review."""
    sites = list(absolute_value_sites(script, list(TOKEN.finditer(script))))
    if any(edits is None for _, edits in sites):
        return script
    for start, stop, text in sorted((e for _, edits in sites for e in edits), reverse=True):
        script = script[:start] + text + script[stop:]
    return script


def simple_items(script, matches, tokens, commas, start, stop):
    firsts = [start, *(next_nonspace(tokens, comma + 1) for comma in commas)]
    values = []
    for first, end in zip(firsts, [*commas, stop]):
        if first < end and tokens[first].lower() in STYLE:
            first += 1
        if first >= end:
            return []
        value = script[matches[first].start():matches[end - 1].end()]
        if not SIMPLE_ITEM.fullmatch(value):
            return []
        values.append(value)
    return values


def coordinate_condition_issues(script, matches, tokens, ends, closing, items):
    after = next_nonspace(tokens, closing + 1)
    scalable = after < len(tokens) and tokens[after].lower() == 'left'
    opening = after + scalable
    if opening not in ends or tokens[opening] != '(':
        return
    condition = {tokens[index].lower() for index in top_level(ends, opening + 1, ends[opening])}
    if condition.intersection(item.lower() for item in items) and condition & RELATION:
        if (not gap_is(script, matches, closing + 1, after, '``')
                or matches[after - 1].end() == matches[after].start()):
            yield '좌표·순서쌍과 이어지는 괄호 조건 사이에 백틱 두 개와 구분 공백 필요'


def fraction_issues(tokens, ends):
    openings = {end: start for start, end in ends.items()}
    for operator, token in enumerate(tokens):
        if token.lower() != 'over':
            continue
        left = openings.get(operator - 1, operator - 1)
        right = ends.get(operator + 1, operator + 1)
        if (not 0 <= left < operator - 1 or tokens[left] != '{'
                or next_nonspace(tokens, left + 1) >= operator - 1
                or right <= operator + 1 or tokens[operator + 1] != '{'
                or next_nonspace(tokens, operator + 2) >= right):
            yield '세로 분수의 분자와 분모는 각각 비어 있지 않은 중괄호 묶음 필요'


def is_set_definition(tokens, ends, opening):
    closing = ends.get(opening)
    return (opening >= 3 and closing is not None and tokens[opening] == '{'
            and tokens[opening - 1].lower() == 'left' and tokens[closing - 1].lower() == 'right'
            and tokens[opening - 2] == '=' and re.fullmatch('[A-Za-z]', tokens[opening - 3]))


def set_definition_issues(script, matches, tokens, ends, opening, closing):
    if tokens[closing + 1:closing + 2] != [','] or not is_set_definition(tokens, ends, opening):
        return
    gap_start = closing + 2
    next_definition = next_nonspace(tokens, gap_start)
    if (is_set_definition(tokens, ends, next_definition + 3) and '~' not in tokens[gap_start:next_definition]
            and not gap_is(script, matches, gap_start, next_definition, '``')):
        yield '두 집합 정의식을 가르는 쉼표 뒤에 백틱 두 개 필요'


def delimiter_issues(script, matches, tokens, ends, parenthesis_openings):
    regions = [(None, len(tokens)), *ends.items()]
    for opening, closing in regions:
        start = 0 if opening is None else opening + 1
        scalable = opening is not None and opening > 0 and tokens[opening - 1].lower() == 'left'
        has_scalable_end = closing > start and tokens[closing - 1].lower() == 'right'
        stop = closing - has_scalable_end
        direct = list(top_level(ends, start, stop))
        bars = [index for index in direct if tokens[index].lower() in {'vert', '|'} and index not in ends]
        commas = [index for index in direct if tokens[index] == ',']

        if scalable and tokens[opening] == '{':
            yield from set_definition_issues(script, matches, tokens, ends, opening, closing)
        if (opening is not None and tokens[opening] == '(' and 'over' in tokens[start:stop]
                and matches[opening].start() not in parenthesis_openings):
            if not scalable or not has_scalable_end:
                yield '세로 분수의 범위를 감싸는 소괄호는 LEFT (와 RIGHT ) 필요'

        if scalable and tokens[opening] == '{' and len(bars) == 1:
            separator = bars[0]
            before_mark = separator
            while before_mark > start and tokens[before_mark - 1] in SPACING:
                before_mark -= 1
            if (not gap_is(script, matches, before_mark, separator, '`')
                    or not gap_is(script, matches, separator + 1, next_nonspace(tokens, separator + 1), '`')):
                yield '조건제시법의 조건 구분 막대 양쪽에 백틱 한 개씩 필요'
            separators = [comma for comma in commas if separator < comma]
            for comma, end in zip(separators, [*separators[1:], stop]):
                if any(token.startswith('"') and HANGUL.search(token) for token in tokens[comma + 1:end]):
                    if (matches[comma].start() != matches[comma - 1].end() or not gap_is(
                            script, matches, comma + 1, next_nonspace(tokens, comma + 1), '``')):
                        yield '조건제시법에서 한글 조건을 잇는 쉼표는 앞에 붙이고 뒤에 백틱 두 개 필요'

        is_list_region = opening is None or tokens[opening] in {'(', '['} or (scalable and tokens[opening] == '{')
        if not commas or not is_list_region or bars:
            continue
        parenthesized = opening is not None and tokens[opening] in {'(', '['}
        items = simple_items(script, matches, tokens, commas, start, stop)
        # A parenthesized list can contain grouped forms like a vertical fraction.
        # Relations at the separator's depth indicate conditions or distinct statements.
        has_relations = any(tokens[index].lower() in RELATION or tokens[index].startswith('"') for index in direct)
        if not items and (not parenthesized or has_relations):
            continue
        for comma in commas:
            after = next_nonspace(tokens, comma + 1)
            if comma == start or after == stop:
                continue
            if (matches[comma].start() != matches[comma - 1].end()
                    or not gap_is(script, matches, comma + 1, after, '`')):
                yield '좌표·순서쌍·단순 나열의 쉼표는 앞에 붙이고 뒤에 백틱 한 개 필요'
        if opening is not None and tokens[opening] == '(':
            yield from coordinate_condition_issues(script, matches, tokens, ends, closing, items)


def skip_styles(tokens, index):
    while index < len(tokens) and tokens[index].lower() in STYLE:
        index += 1
    return index


def skip_log_spacing(tokens, index):
    while index < len(tokens) and tokens[index].lower() in SPACING | STYLE:
        index += 1
    return index


def logarithm_edits(script, matches, tokens, ends):
    """Find typography edits at actual logarithm names and their argument boundaries."""
    openings = {close: start for start, close in ends.items() if tokens[start] == '{'}
    stops = {'}', ')', ']', '#', '&', ',', '=', 'right', '^', '_', 'over'} | RELATION
    for index, name in enumerate(tokens):
        if name.lower() not in {'log', 'ln'}:
            continue
        head_end = skip_styles(tokens, index + 1)
        opening = openings.get(head_end)
        if opening is not None and all(t.lower() in STYLE for t in tokens[opening + 1:index]):
            head_end += 1  # A group containing only the styled name, e.g. {ln}.

        tail = head_end
        misplaced = []
        mark = skip_log_spacing(tokens, tail)
        while mark < len(tokens) and tokens[mark] in {'_', '^'}:
            modifier = skip_log_spacing(tokens, mark + 1)
            if (modifier == len(tokens) or tokens[modifier].lower() in stops
                    or (tokens[modifier] == '{' and modifier not in ends)):
                break
            for start, stop in ((tail, mark), (mark + 1, modifier)):
                if any(t in SPACING for t in tokens[start:stop]):
                    modes = [t for t in tokens[start:stop] if t.lower() in STYLE]
                    replacement = ' ' + ' '.join(modes) + ' ' if modes else ' '
                    misplaced.append((matches[start - 1].end(), matches[stop].start(), replacement))
            if tokens[modifier] == '{':
                close = ends[modifier]
                left = next_nonspace(tokens, modifier + 1)
                if left < close:
                    right = close
                    while right > left and tokens[right - 1] in SPACING:
                        right -= 1
                    for start, stop in ((modifier + 1, left), (right, close)):
                        if start < stop:
                            misplaced.append((matches[start].start(), matches[stop - 1].end(), ''))
            tail = ends.get(modifier, modifier) + 1
            while (tail < len(tokens) and tokens[tail].isdigit() and tokens[tail - 1].isdigit()
                   and matches[tail - 1].end() == matches[tail].start()):
                tail += 1
            mark = skip_log_spacing(tokens, tail)

        argument = skip_log_spacing(tokens, tail)
        if argument == len(tokens) or tokens[argument].lower() in stops or tokens[argument].startswith('"'):
            continue
        preceding_rm = index > 0 and tokens[index - 1].lower() == 'rm'
        following_it = index + 1 < len(tokens) and tokens[index + 1].lower() == 'it'
        if not (preceding_rm and following_it and name.islower()):
            name_with_style = ('' if preceding_rm else 'rm ') + name.lower() + ('' if following_it else ' it')
            end = matches[index].end()
            if not following_it and script[end:end + 1] in {'_', '^'}:
                name_with_style += ' '
            yield (matches[index].start(), end, name_with_style,
                   '로그 함수 이름은 rm log it 또는 rm ln it 필요')

        for start, stop, replacement in misplaced:
            yield start, stop, replacement, '로그의 밑·위첨자 앞이나 묶음 가장자리의 수식 공백 제거 필요'

        modes = [token for token in tokens[tail:argument] if token.lower() in STYLE]
        gap = [token for token in tokens[tail:argument] if token in SPACING]
        gap_issues = gap != ['`'] or modes != tokens[tail:argument - 1]
        moved_reset = (not following_it and bool(modes) and modes[0].lower() == 'it'
                       and not any(t.lower() == 'rm' for t in tokens[head_end:tail]))
        if gap_issues or moved_reset:
            if moved_reset:
                modes.pop(0)
            replacement = ' ' + ' '.join([*modes, '`']) + ' '
            yield (matches[tail - 1].end(), matches[argument].start(), replacement,
                   '로그의 밑 전체 또는 이름 뒤와 진수 앞에 백틱 한 개 필요' if gap_issues else None)


def normalize_logarithms(script):
    """Explicitly set upright Hancom log/ln and place one short space before each argument."""
    matches = list(TOKEN.finditer(script))
    tokens = [match[0] for match in matches]
    edits = logarithm_edits(script, matches, tokens, group_closings(tokens))
    for start, stop, replacement, _ in sorted(edits, reverse=True):
        script = script[:start] + replacement + script[stop:]
    return script


def function_issues(script, matches, tokens, ends, italic):
    for _, _, _, message in logarithm_edits(script, matches, tokens, ends):
        if message is not None:
            yield message
    for index, token in enumerate(tokens):
        argument = index + 1
        if token == 'F' and italic[index]:
            after = next_nonspace(tokens, argument)
            opening = after + (after < len(tokens) and tokens[after].lower() == 'left')
            if opening in ends and tokens[opening] == '(':
                body = list(top_level(ends, opening + 1, ends[opening]))
                if not any(tokens[position] == ',' for position in body):
                    if not gap_is(script, matches, argument, after, '`'):
                        yield '이탤릭 대문자 함수 F와 인수 괄호 사이에 백틱 한 개 필요'


def case_cell(tokens, ends, start, stop):
    """Return a cell's displayed start and count trailing blank eqalign rows."""
    if (tokens[start].lower() != 'eqalign' or tokens[start + 1] != '{'
            or ends.get(start + 1) != stop - 1):
        return start, 0
    direct = list(top_level(ends, start + 2, stop - 1))
    blank_rows = 0
    for index in reversed(direct):
        if tokens[index] != '#':
            break
        blank_rows += 1
    return start + 2, blank_rows


def case_rows(tokens, ends):
    """Read case rows without counting row and column separators inside nested cells."""
    for opening, closing in ends.items():
        if not opening or tokens[opening] != '{' or tokens[opening - 1].lower() != 'cases':
            continue
        direct = list(top_level(ends, opening + 1, closing))
        separators = [index for index in direct if tokens[index] == '#']
        columns = [index for index in direct if tokens[index] == '&']
        rows = list(zip([opening + 1, *(end + 1 for end in separators)], columns, [*separators, closing]))
        if len(rows) != len(separators) + 1 or len(columns) != len(rows):
            continue
        if not all(start < column < stop for start, column, stop in rows):
            continue
        yield rows


def cases_issues(script, matches, tokens, ends):
    for rows in case_rows(tokens, ends):
        single_column = all(column + 1 == stop for _, column, stop in rows)
        if not single_column and any(column + 1 == stop for _, column, stop in rows):
            continue
        for ordinal, (start, column, stop) in enumerate(rows):
            final = ordinal == len(rows) - 1
            value, value_padding = case_cell(tokens, ends, start, column)
            if single_column:
                if value_padding != (0 if final else 1):
                    yield '한 열 연립식은 이웃한 식 사이에만 eqalign 빈 보조 행 한 개 필요'
                continue
            condition, condition_padding = case_cell(tokens, ends, column + 1, stop)
            for cell in (value, condition):
                if not gap_is(script, matches, cell, next_nonspace(tokens, cell), '``'):
                    yield '경우식의 각 행에서 값과 조건 앞에 백틱 두 개씩 필요'
            if final and (value_padding or condition_padding):
                yield '경우식의 마지막 행에 eqalign 빈 보조 행 생략'
            elif not final and (value_padding != condition_padding or value_padding > 1
                                or (len(rows) >= 3 and value_padding != 1)):
                yield '경우식의 마지막 전 행은 값·조건 양쪽에 eqalign 빈 보조 행을 맞추어 배치'


def missing_density_case_padding(script):
    """Find an unpadded two-branch probability density cases expression."""
    tokens = TOKEN.findall(script)
    ends = group_closings(tokens)
    for rows in case_rows(tokens, ends):
        if len(rows) != 2 or any(column + 1 == stop for _, column, stop in rows):
            continue
        start, column, stop = rows[0]
        _, value_rows = case_cell(tokens, ends, start, column)
        _, condition_rows = case_cell(tokens, ends, column + 1, stop)
        if not (value_rows or condition_rows):
            return True
    return False


def audit_density_case_spacing(path):
    """Check explicitly introduced density formulas in a paragraph or its direct successor."""
    for section, body in hwpx_sections(path):
        for parent in (body, *body.iterfind('.//{*}subList')):
            lead_in = False
            for paragraph in parent.iterfind('./{*}p'):
                prose = ''
                has_equation = False
                for item in paragraph.iterfind('./{*}run/*'):
                    kind = item.tag.rsplit('}', 1)[-1]
                    if kind == 't':
                        prose += ''.join(item.itertext())
                    elif kind == 'equation':
                        if DENSITY_LEAD.search(prose) or (lead_in and not has_equation and not prose.strip()):
                            script = item.findtext('./{*}script', '')
                            if missing_density_case_padding(script):
                                yield (section, item.get('id', ''),
                                       '두 분기 확률밀도함수의 첫 값과 조건에 eqalign 빈 보조 행을 한 개씩 배치',
                                       script)
                        has_equation = True
                lead_in = bool(DENSITY_LEAD.search(prose))


def is_script_spacing(token):
    return token in SPACING or (token.startswith('"') and token[1:-1].isspace())


def infix_neighbors(tokens, index):
    left, right = index - 1, index + 1
    while left >= 0 and (tokens[left].lower() in STYLE or is_script_spacing(tokens[left])):
        left -= 1
    while right < len(tokens) and (tokens[right].lower() in STYLE or is_script_spacing(tokens[right])):
        right += 1
    return left, right


def infix_compositions(tokens):
    """Locate genuine composition operators and their neighboring operands."""
    operators = {'circ', '∘'}
    for index, token in enumerate(tokens):
        if token.lower() not in operators:
            continue
        left, right = infix_neighbors(tokens, index)
        if left < 0 or right == len(tokens):
            continue
        before, after = tokens[left], tokens[right]
        if before.lower() in operators | {'left', 'right'} or after.lower() in operators | {'right'}:
            continue
        indexed_function = left > 0 and before.isdigit() and tokens[left - 1] in {'_', '^'}
        if not (before.isalpha() or before in {')', ']', '}'} or indexed_function):
            continue
        if not (after.isalpha() or after in {'(', '[', '{'}):
            continue
        yield left, index, right


def composition_spacing_issues(tokens):
    for left, _, right in infix_compositions(tokens):
        if any(is_script_spacing(token) for token in tokens[left + 1:right]):
            yield '합성기호 양옆의 백틱·물결표·따옴표 속 빈칸을 지우고 CIRC 기본 간격 사용'


def normalize_composition(script):
    """Use the CIRC operator's built-in spacing and preserve the operands."""
    matches = list(TOKEN.finditer(script))
    tokens = [match[0] for match in matches]
    for left, index, right in reversed(list(infix_compositions(tokens))):
        before = [token for token in tokens[left + 1:index] if token.lower() in STYLE]
        after = [token for token in tokens[index + 1:right] if token.lower() in STYLE]
        replacement = ' ' + ' '.join([*before, 'CIRC', *after]) + ' '
        start, stop = matches[left].end(), matches[right].start()
        script = script[:start] + replacement + script[stop:]
    return script


def vertical_parallel_sites(tokens):
    """Find explicit parallel operators and unambiguous infix vertical signs."""
    if len(tokens) == 1 and tokens[0].lower() == 'parallel':
        yield 0
        return
    bare_bars = []
    for index, token in enumerate(tokens):
        if token.lower() not in VERTICAL_PARALLEL:
            continue
        left, right = infix_neighbors(tokens, index)
        before = tokens[left] if left >= 0 else ''
        after = tokens[right] if right < len(tokens) else ''
        if before.lower() in {'left', 'right'}:
            continue
        indexed_line = left > 0 and before.isdigit() and tokens[left - 1] in {'_', '^'}
        starts_left = before.isalpha() or before in {')', ']', '}'} or indexed_line
        starts_right = after.isalpha() or after in {'(', '[', '{'}
        has_operands = (starts_left and starts_right and before.lower() not in VERTICAL_PARALLEL
                        and after.lower() not in VERTICAL_PARALLEL | {'right'})
        if token == '∥':
            bare_bars.append(index if has_operands else None)
        elif has_operands:
            yield index
    # Two bare U+2225 signs can delimit a norm adjoining other expressions.
    if len(bare_bars) == 1 and bare_bars[0] is not None:
        yield bare_bars[0]


def parallel_relation_spans(script, matches, tokens):
    for index in vertical_parallel_sites(tokens):
        yield matches[index].span()
    for index, token in enumerate(tokens[:-1]):
        if token != '/' or tokens[index + 1] != '/' or matches[index].end() != matches[index + 1].start():
            continue
        start, stop = matches[index].start(), matches[index + 1].end()
        if all(BARRED_SEGMENT.fullmatch(operand.strip(' `~\t\r\n'))
               for operand in (script[:start], script[stop:])):
            yield start, stop


def normalize_parallel_relation(script):
    """Use the slanted sign for existing parallel relations, preserving operands."""
    matches = list(TOKEN.finditer(script))
    spans = parallel_relation_spans(script, matches, [match[0] for match in matches])
    for start, stop in sorted(spans, reverse=True):
        script = script[:start] + SLANTED_PARALLEL + script[stop:]
    return script


def parallel_text_edits(paragraph):
    """Return unambiguous text edits between two explicit overbar segment equations."""
    items = [item for item in paragraph.iterfind('./{*}run/*')
             if not item.tag.endswith('}t') or len(item) or (item.text or '').strip()]
    for before, item, after in zip(items, items[1:], items[2:]):
        if (item.tag.endswith('}t') and not len(item) and item.text
                and item.text.strip().lower() in VERTICAL_PARALLEL | {'//'}
                and all(node.tag.endswith('}equation') and BARRED_SEGMENT.fullmatch(node.findtext('./{*}script', ''))
                        for node in (before, after))):
            yield item, item.text.replace(item.text.strip(), SLANTED_PARALLEL, 1)


def audit_parallel_text(path):
    for section, body in hwpx_sections(path):
        for paragraph in body.iterfind('.//{*}p'):
            for item, _ in parallel_text_edits(paragraph):
                yield section, paragraph.get('id', ''), PARALLEL_STYLE_RULE, item.text


def equation_issues(script):
    """Yield rule names for each occurrence that requires review."""
    for finding in equation_findings(script):
        yield finding['message']


def equation_findings(script, *, absolute_counts=None):
    """Check the stored script as-is, with offsets for ambiguous input tokens."""
    matches = list(TOKEN.finditer(script))
    for site in boundaries(matches):
        yield {'code': site.code, 'position': site.start + 1,
               'message': f'{site.message} · 스크립트 문자 {site.start + 1}'}
    for offset, edits in sorted(absolute_value_sites(script, matches), key=lambda site: site[0]):
        if absolute_counts is not None:
            state = 'ambiguous' if edits is None else 'nonconforming' if edits else 'canonical'
            absolute_counts[state] += 1
        if edits == ():
            continue
        message = ABSOLUTE_RULE if edits else '절댓값 막대의 짝과 범위를 원문에서 확인'
        yield {'code': 'absolute-value' if edits else 'ambiguous-absolute-value',
               'position': offset + 1, 'message': f'{message} · 스크립트 문자 {offset + 1}'}
    for rule in style_issues(script, matches):
        yield {'message': rule}


def style_issues(script, matches):
    for site in terminal_x_spacings(script):
        if not site.conforms:
            yield '확률·통계 X 닫는 괄호 앞에 백틱 한 개 필요'
    for match in TILDE_OR_QUOTE.finditer(script):
        if match[0].startswith('~'):
            yield '수식 공백에는 물결표 대신 백틱 사용'

    tokens = [match[0] for match in matches]
    ends = group_closings(tokens)
    italic = list(italic_tokens(tokens))
    parentheses = tuple(parenthesis_edits(script, matches=matches))
    yield from parenthesis_issues(script, parentheses)
    yield from composition_spacing_issues(tokens)
    for _ in symbol_spans(script):
        yield TRIANGLE_RULE
    for _ in parallel_relation_spans(script, matches, tokens):
        yield PARALLEL_STYLE_RULE
    yield from mean_and_complement_issues(script, matches, tokens, ends, italic)
    for _, _, letter in terminal_by_edits(script, matches, tokens, ends, italic):
        yield f'이탤릭 {letter} 바로 뒤와 닫는 소괄호 앞에 백틱 한 개 필요'
    if ROMAN_SEGMENT_SCALAR.fullmatch(script):
        yield '바로선 선분 이름 뒤의 스칼라 변수는 it로 이탤릭 복원'
    for _ in conditional_probability_edits(script, matches, tokens, ends, italic):
        yield '조건부확률의 조건 구분 막대 양쪽에 백틱 한 개씩 필요'
    yield from fraction_issues(tokens, ends)
    yield from delimiter_issues(script, matches, tokens, ends, {pair.opening for pair in parentheses})
    yield from function_issues(script, matches, tokens, ends, italic)
    yield from cases_issues(script, matches, tokens, ends)
    roman = False
    for index, token in enumerate(tokens):
        if token.lower() in {'rm', 'it'}:
            roman = token.lower() == 'rm'
        if token.lower() == 'lim' and tokens[index + 1:index + 3] == ['_', '{']:
            closing = ends.get(index + 2)
            if closing is not None:
                approach = script[matches[index + 2].end():matches[closing].start()]
                if ARROW.search(approach) and RAISED_SIGN.search(approach):
                    yield '좌·우극한 방향 부호는 접근값과 같은 줄에 배치'
        if token == 'S' and not roman:
            next_index = index + 1
            while next_index < len(tokens) and tokens[next_index] in {'`', '~'}:
                next_index += 1
            following = tokens[next_index:next_index + 1]
            if following and following[0].lower() in {'prime', "'", '′'}:
                gap = script[matches[index].end():matches[next_index].start()].strip()
                if gap != '``' or following[0].lower() != 'prime':
                    yield '이탤릭 S와 prime 사이에 백틱 두 개 필요'
            elif tokens[next_index:next_index + 4] == ['^', '{', 'prime', '}']:
                yield '이탤릭 S와 prime 사이에 백틱 두 개 필요'


def audit_equation_style(path):
    for section, object_id, script in hwpx_equations(path):
        for rule in equation_issues(script):
            yield section, object_id, rule, script
    yield from audit_density_case_spacing(path)
    yield from audit_parallel_text(path)
    yield from audit_triangle_text(path)


def require_equation_style(path):
    issues = list(audit_equation_style(path))
    if issues:
        locations = '\n'.join(f'{section} #{object_id} · {rule} · {script}'
                              for section, object_id, rule, script in issues)
        raise ValueError(f'HWPX 수식 조판 검사 오류 {len(issues)}곳\n{locations}')


def main():
    parser = argparse.ArgumentParser(description='최종 HWPX의 한글 수식 스크립트를 검수합니다.')
    parser.add_argument('files', nargs='+', type=Path, metavar='HWPX')
    args = parser.parse_args()
    failed = False
    for path in args.files:
        try:
            issues = list(audit_equation_style(path))
        except (OSError, ValueError, BadZipFile, ParseError) as error:
            print(f'{path.name} — 검사 실패 ({error})')
            failed = True
            continue
        for section, object_id, rule, script in issues:
            print(f'{path.name} {section} #{object_id} · {rule} · {script}')
        failed |= bool(issues)
        print(f'{path.name} — 오류 {len(issues)}곳')
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
