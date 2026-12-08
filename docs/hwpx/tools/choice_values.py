"""Compare independently transcribed integer and fraction choices with an HWPX."""

from collections import Counter, defaultdict
import re
from xml.etree import ElementTree
from zipfile import ZipFile

from choice_layout import MARKERS, is_compact_choice_grid
from statistics_spacing import SECTION


NUMBER = re.compile(r'([1-9][0-9]*)\.')
SIGNED_INTEGER = r'[+-]?\s*[0-9]+'
HANCOM_OPERAND = rf'(?:\{{\s*{SIGNED_INTEGER}\s*\}}|{SIGNED_INTEGER})'
HANCOM_FRACTION = re.compile(
    rf'([+-]?)(\s*{HANCOM_OPERAND})\s*\bover\b\s*({HANCOM_OPERAND})', re.I,
)


def parse_value(value, *, equation=False):
    """Retain distinct numerator and denominator values, including unreduced fractions."""
    if type(value) is int:
        return (value,)
    if not isinstance(value, str):
        return None
    value = value.strip().replace('−', '-')
    if re.fullmatch(SIGNED_INTEGER, value):
        return (int(re.sub(r'\s+', '', value)),)
    if match := re.fullmatch(rf'({SIGNED_INTEGER})\s*/\s*({SIGNED_INTEGER})', value):
        num, den = match.groups()
        sign = ''
    elif equation and (match := HANCOM_FRACTION.fullmatch(value)):
        sign, num, den = match.groups()
    else:
        return None
    num, den = (re.sub(r'[\s{}]+', '', operand) for operand in (num, den))
    if sign and num.startswith(('+', '-')):
        return None
    return (int(sign + num), int(den)) if int(den) else None


def question_number(paragraph, number_styles):
    for run in paragraph.findall('./{*}run'):
        if run.get('charPrIDRef') in number_styles:
            text = ''.join(t.text or '' for t in run.findall('./{*}t')).strip()
            if match := NUMBER.fullmatch(text):
                return int(match[1])
    return None


def cell_contents(cell):
    """Read one plain value or one equation, leaving mixed or unknown controls unparsed."""
    lines = []
    for paragraph in cell.findall('./{*}subList/{*}p'):
        components = []
        for item in paragraph.findall('./{*}run/*'):
            tag = item.tag.rsplit('}', 1)[-1]
            if tag == 't':
                if any(child.tag.rsplit('}', 1)[-1] not in {'nbSpace', 'fwSpace', 'tab'} for child in item):
                    return None
                text = (item.text or '') + ''.join(' ' + (child.tail or '') for child in item)
                if text.strip():
                    components.append((text, False))
            elif tag == 'equation':
                components.append((item.findtext('./{*}script', ''), True))
            else:
                return None
        if len(components) == 1:
            lines.append(components[0])
        elif any(equation for _, equation in components):
            return None
        elif components:
            lines.append((''.join(text for text, _ in components), False))
    return lines[0] if len(lines) == 1 else None


def choices_in_grid(table):
    """Recognize the five ordered marker cells and their immediately adjacent value cells."""
    cells = {}
    for cell in table.findall('./{*}tr/{*}tc'):
        address = cell.find('./{*}cellAddr')
        if address is None:
            return None
        row, col = (address.get(key, '') for key in ('rowAddr', 'colAddr'))
        if not (row.isascii() and row.isdecimal() and col.isascii() and col.isdecimal()):
            return None
        position = (int(row), int(col))
        if position in cells:
            return None
        cells[position] = cell_contents(cell)
    markers = [(row, col, text) for (row, col), content in sorted(cells.items())
               if content is not None and not content[1] and (text := content[0].strip()) in tuple(MARKERS)]
    if (''.join(marker for _, _, marker in markers) != MARKERS
            and not is_compact_choice_grid([(marker, col, row) for row, col, marker in markers],
                                           row_tolerance=0, col_tolerance=0)):
        return None
    if any((row, col + 1) not in cells for row, col, _ in markers):
        return None
    return {marker: cells[row, col + 1] for row, col, marker in markers}


def read_choice_grids(path):
    questions = defaultdict(list)
    with ZipFile(path) as package:
        header = ElementTree.fromstring(package.read('Contents/header.xml'))
        number_styles = {style.get('id') for style in header.findall('.//{*}charPr')
                         if style.get('height') == '1300' and style.find('./{*}bold') is not None}
        for name in package.namelist():
            if not SECTION.fullmatch(name):
                continue
            section = ElementTree.fromstring(package.read(name))
            for scope in (section, *section.iterfind('.//{*}subList')):
                grids = None
                for paragraph in scope.findall('./{*}p'):
                    if number := question_number(paragraph, number_styles):
                        grids = []
                        questions[number].append(grids)
                    if grids is not None:
                        for table in paragraph.findall('./{*}run/{*}tbl'):
                            if grid := choices_in_grid(table):
                                grids.append(grid)
    return questions


def compare_choice_values(path, expectations):
    """Compare a list of {question, marker, value} records from an independent source."""
    if not isinstance(expectations, list):
        raise ValueError('선지 기대값은 문항 번호·선지 번호·값을 담은 목록이어야 합니다.')
    rows = []
    for row in expectations:
        if not isinstance(row, dict) or not {'question', 'marker', 'value'} <= row.keys():
            raise ValueError('선지 기대값에는 question, marker, value가 필요합니다.')
        number, marker = row['question'], row['marker']
        if type(marker) is int and 1 <= marker <= len(MARKERS):
            marker = MARKERS[marker - 1]
        if type(number) is not int or number < 1 or marker not in tuple(MARKERS):
            raise ValueError('양의 문항 번호와 ①~⑤ 또는 1~5의 선지 번호가 필요합니다.')
        rows.append(((number, marker), row['value']))

    result = {'status': 'not_applicable', 'issues': [], 'reviews': [], 'checked': 0, 'expected': len(rows)}
    if not rows:
        return result
    duplicates = Counter(key for key, _ in rows)
    questions = read_choice_grids(path)
    for (number, marker), expected in rows:
        entry = {'question': number, 'marker': marker, 'expected': expected}
        value = parse_value(expected)
        matches = questions[number]
        if duplicates[number, marker] > 1:
            message = '같은 문항·선지의 기대값이 여러 번 지정됨'
        elif value is None:
            message = '정수 또는 단순 분수 기대값이 아님'
        elif len(matches) != 1:
            message = 'HWPX 문항 번호를 한 곳으로 특정할 수 없음'
        elif len(matches[0]) != 1:
            message = 'HWPX 선지 표를 한 곳으로 특정할 수 없음'
        else:
            content = matches[0][0][marker]
            actual = parse_value(content[0], equation=content[1]) if content is not None else None
            if actual is not None:
                result['checked'] += 1
                if value != actual:
                    result['issues'].append({**entry, 'actual': content[0], 'message': '원문 선지 값과 다름'})
                continue
            message = 'HWPX 선지에서 정수 또는 단순 분수를 읽을 수 없음'
        result['reviews'].append({**entry, 'message': message})
    result['status'] = 'fail' if result['issues'] else 'review' if result['reviews'] else 'pass'
    return result
