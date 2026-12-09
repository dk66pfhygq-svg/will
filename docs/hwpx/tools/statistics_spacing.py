"""Check the short Hancom equation space before a statistic's closing parenthesis."""

import argparse
from dataclasses import dataclass, field
from pathlib import Path
import re
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile


TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[A-Za-z]+|[^\s]', re.DOTALL)
TERMINAL_X = re.compile(r'[a-zA-Z]*X\Z')
SECTION = re.compile(r'Contents/section\d+\.xml\Z')
OPENERS = {')': '(', '}': '{', ']': '['}
DECORATORS = {'_', '^', 'bar', 'overline', 'hat', 'check', 'tilde', 'vec', 'under',
              'dot', 'ddot', 'sqrt', 'root', 'of', 'over', 'lsub', 'lsup', 'prime'}


@dataclass(frozen=True)
class Spacing:
    operator: str
    offset: int
    marks: str
    closing_offset: int = field(default=-1, compare=False)

    @property
    def conforms(self):
        return self.marks == '`'


def ending_x(tokens, upright, groups, start, end):
    """Return the X token and intervening spacing commands for a plain ending."""
    if end > start and tokens[end - 1].upper() == 'RIGHT':
        end -= 1
        # A single literal blank can restore the ink clearance lost when a
        # short fixed parenthesis is converted to a scalable parenthesis.
        if end - start >= 2 and tokens[end - 1] == '" "':
            end -= 1
    marks = []
    while end > start:
        last = tokens[end - 1]
        if last in {'`', '~'}:
            marks.append(last)
            end -= 1
        elif last == '}' and (opening := groups.get(end - 1, -1)) >= start:
            if opening > start and tokens[opening - 1].lower() in DECORATORS:
                return None
            end -= 1
            start = opening + 1
        else:
            break
    if end <= start or upright[end - 1] or not TERMINAL_X.fullmatch(tokens[end - 1]):
        return None
    previous = end - 2
    while previous >= start and tokens[previous].lower() in {'rm', 'it', '`', '~'}:
        previous -= 1
    if previous >= start and tokens[previous].lower() in DECORATORS:
        return None
    return end - 1, ''.join(reversed(marks))


def terminal_x_spacings(script):
    """Find closing-parenthesis spaces for E, V, P and sigma in Hancom syntax."""
    matches = list(TOKEN.finditer(script))
    tokens = [token.group() for token in matches]
    upright = []
    roman = False
    for token in tokens:
        upright.append(roman)
        if token.lower() in {'rm', 'it'}:
            roman = token.lower() == 'rm'

    stack = []
    groups = {}
    commas = set()
    for i, token in enumerate(tokens):
        if token in {'(', '{', '['}:
            stack.append(i)
        elif token == ',' and stack:
            commas.add(stack[-1])
        elif token in OPENERS and stack and tokens[stack[-1]] == OPENERS[token]:
            groups[i] = stack.pop()

    for closing, opening in groups.items():
        if tokens[closing] != ')':
            continue
        i = opening - 1
        while i >= 0 and tokens[i].lower() in {'left', 'it', 'rm', '`', '~'}:
            i -= 1
        if i < 0:
            continue
        operator = tokens[i]
        if operator.lower() not in {'sigma', 'σ'}:
            if not upright[i] or operator not in {'E', 'V', 'P'}:
                continue
            if operator == 'P' and opening in commas:
                continue  # P followed by the coordinates of a point
        result = ending_x(tokens, upright, groups, opening + 1, closing)
        if result:
            x, marks = result
            yield Spacing(operator, matches[x].end() - 1, marks, matches[closing].start())


def hwpx_sections(path):
    """Read the editable body sections of an HWPX."""
    with ZipFile(path) as book:
        for section in book.namelist():
            if SECTION.fullmatch(section):
                yield section, ElementTree.fromstring(book.read(section))


def hwpx_equations(path):
    """Read editable equation scripts, with their stored locations, from an HWPX."""
    for section, body in hwpx_sections(path):
        for equation in body.iterfind('.//{*}equation'):
            yield section, equation.get('id', ''), equation.findtext('./{*}script', '')


def audit_hwpx(path):
    """Return each applicable closing parenthesis, including conforming ones."""
    for section, object_id, script in hwpx_equations(path):
        for site in terminal_x_spacings(script):
            yield section, object_id, script, site


def require_statistics_spacing(path):
    errors = [(section, object_id, site) for section, object_id, _, site in audit_hwpx(path)
              if not site.conforms]
    if errors:
        locations = ', '.join(f'{section} #{object_id} {site.operator}'
                              for section, object_id, site in errors)
        raise ValueError(f'확률·통계 X 닫는 괄호 앞에 백틱 한 개 필요 ({len(errors)}곳): {locations}')


def main():
    parser = argparse.ArgumentParser(description='HWPX 확률·통계 수식의 X 뒤 공백을 검수합니다.')
    parser.add_argument('files', nargs='+', type=Path, metavar='HWPX')
    args = parser.parse_args()
    failed = False
    for path in args.files:
        try:
            sites = list(audit_hwpx(path))
        except (OSError, ValueError, BadZipFile, ElementTree.ParseError) as error:
            print(f'{path.name} — 검사 실패 ({error})')
            failed = True
            continue
        errors = [row for row in sites if not row[3].conforms]
        for section, object_id, script, site in errors:
            print(f'{path.name} {section} #{object_id} {site.operator} — 백틱 한 개 필요 '
                  f'(현재 {site.marks!r}) · {script}')
        failed |= bool(errors)
        print(f'{path.name} — 적용 {len(sites)}곳, 오류 {len(errors)}곳')
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
