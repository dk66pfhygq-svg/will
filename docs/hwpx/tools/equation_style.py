"""Check recurring HancomEQN typography rules in the manuscript and final HWPX."""

import argparse
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from statistics_spacing import TOKEN, hwpx_equations, terminal_x_spacings


TILDE_OR_QUOTE = re.compile(r'"(?:\\.|[^"\\])*"|~+', re.DOTALL)
QUOTED = re.compile(r'"(?:\\.|[^"\\])*"', re.DOTALL)
ARROW = re.compile(r'->|→|\brarrow\b')
RAISED_SIGN = re.compile(r'(?:\^\s*(?:\{\s*[+\-−]\s*\}|[+\-−])|[⁺⁻])\s*$')
SET_DEFINITIONS = re.compile(
    r'\b[A-Za-z]\s*=\s*LEFT\s*\{[^{}]*?RIGHT\s*\}\s*,([\s`~]*)(?=[A-Za-z]\s*=\s*LEFT\s*\{)'
)


def brace_closings(tokens):
    stack = []
    ends = {}
    for index, token in enumerate(tokens):
        if token == '{':
            stack.append(index)
        elif token == '}' and stack:
            ends[stack.pop()] = index
    return ends


def equation_issues(script):
    """Yield rule names for each occurrence that requires review."""
    for site in terminal_x_spacings(script):
        if not site.conforms:
            yield '확률·통계 X 닫는 괄호 앞에 백틱 한 개 필요'
    for match in TILDE_OR_QUOTE.finditer(script):
        if match[0].startswith('~'):
            yield '수식 공백에는 물결표 대신 백틱 사용'
    for match in SET_DEFINITIONS.finditer(QUOTED.sub('""', script)):
        gap = match[1]
        if '~' not in gap and gap.strip() != '``':
            yield '두 집합 정의식을 가르는 쉼표 뒤에 백틱 두 개 필요'

    matches = list(TOKEN.finditer(script))
    tokens = [match[0] for match in matches]
    ends = brace_closings(tokens)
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
