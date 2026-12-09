"""Compare a solution HWPX's quick answer table and individual solutions with a source inventory."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import re
import unicodedata
from zipfile import ZipFile

from package_structure import PAR, location, package_parts, read_xml


@dataclass(frozen=True)
class SolutionQuestion:
    section: str
    number: int
    answer: str

    @property
    def key(self):
        return (self.section, self.number)


def normalize_answer(text):
    """Ignore typesetting differences while preserving markers, signs, bounds, and token boundaries."""
    text = unicodedata.normalize("NFC", text).replace("−", "-")
    text = re.sub(r'(?<![A-Za-z])(?:LEFT|RIGHT)\s*(?=[()[\]{}|])', '', text)
    text = re.sub(r'(?<![A-Za-z])(LEQ|GEQ)(?![A-Za-z])',
                  lambda m: {"LEQ": "≤", "GEQ": "≥"}[m[1].upper()], text, flags=re.IGNORECASE | re.ASCII)
    text = text.replace("<=", "≤").replace(">=", "≥")
    fraction = re.fullmatch(r'\s*([+-]?)\s*\{\s*([+-]?\d+)\s*\}\s*over\s*\{\s*([+-]?\d+)\s*\}\s*',
                            text, flags=re.IGNORECASE)
    if fraction:
        text = f'{fraction[1]}{fraction[2]}/{fraction[3]}'
    # Joining numeric tokens with a space preserves the distinction between "1 2" and "12".
    text = re.sub(r'[`\s]+', ' ', text).strip()
    return re.sub(r'(?<=[^\w]) | (?=[^\w])', '', text)


def load_solution_questions(expected):
    if not isinstance(expected, dict) or ('questions' in expected) == ('items' in expected):
        raise ValueError("해설 원본대장에 questions 또는 items 배열 하나를 지정합니다.")
    legacy = 'items' in expected
    rows = expected['items' if legacy else 'questions']
    if not isinstance(rows, list) or not rows:
        raise ValueError("해설 원본대장은 비어 있지 않은 순서 있는 배열이어야 합니다.")
    fields = ('group', 'number', 'official') if legacy else ('section', 'question', 'answer')
    result = []
    seen = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"해설 대장 {index}행은 객체여야 합니다.")
        section, number, answer = row.get(fields[0], ''), row.get(fields[1]), row.get(fields[2])
        if (not isinstance(section, str) or type(number) is not int or number < 1
                or not isinstance(answer, str) or not answer.strip()
                or ''.join(answer.split()) in {'해설참조', '판독불가', '미확인', '미확정'}):
            raise ValueError(f"해설 대장 {index}행의 구분, 양의 정수 번호, 전체 정답 문자열을 확인하세요.")
        record = SolutionQuestion(section.strip(), number, answer.strip())
        if record.key in seen:
            raise ValueError(f"해설 대장 {index}행의 구분과 문항 번호가 중복됩니다: {record.key}")
        seen.add(record.key)
        result.append(record)
    return result


def parse_solution_heading(text, sections=()):
    """Read a question heading; a bare number has the empty section name."""
    text = text.strip()
    if ANSWER_MARK.match(text):
        return None
    # Prefer the actual names so a course containing spaces or an embedded digit is preserved.
    names = [re.escape(s) for s in sorted(set(sections), key=len, reverse=True) if s]
    prefix = rf"(?:(?P<section>{'|'.join(names)})\s*)?" if names else ""
    end = r"(?:번(?=\s|$|[·:：\[])|[.)](?!\d))"
    match = re.match(prefix + r'(?P<number>[0-9]+)\s*' + end, text)
    if match:
        return match.groupdict().get('section') or '', int(match['number'])
    # An unfamiliar printed qualifier is evidence of a mismatch only with an explicit 번 marker.
    other = re.match(r'^([^\W\d_]+(?:[ \t]+[^\W\d_]+)?)\s*([0-9]+)\s*번(?=\s|$|[·:：\[])', text)
    return (other[1], int(other[2])) if other else None


def resolve_labels(labels, records):
    """Resolve bare numbers from unique source keys or other explicitly observed section labels."""
    source = defaultdict(set)
    for record in records:
        source[record.number].add(record.section)
    # A printed section label covers the increasing run that follows. An unmarked number
    # reset or an unambiguous move to another section ends that local evidence.
    scoped = []
    explicit = defaultdict(set)
    anchor = ''
    previous = None
    for section, number in labels:
        known = source[number]
        if section:
            anchor = section
        elif (previous is not None and number <= previous) or (known and anchor not in known):
            anchor = ''
        elif anchor and anchor in known:
            section = anchor
        if section:
            explicit[number].add(section)
        scoped.append((section, number))
        previous = number
    result = []
    for section, number in scoped:
        known = source[number]
        if section or not known or len(known) == 1:
            if known == {''} or (not section and known):
                section = next(iter(known))
            result.append((section, number))
            continue
        remaining = known - explicit[number]
        result.append((next(iter(remaining)), number) if len(remaining) == 1 else None)
    return result


def cell_rows(table):
    """Use native cell addresses, including when cells were serialized out of display order."""
    rows = []
    for i, row in enumerate(table.findall(PAR + 'tr')):
        indexed = []
        for j, cell in enumerate(row.findall(PAR + 'tc')):
            addr = cell.find(PAR + 'cellAddr')
            row_no, col_no = i, j
            if addr is not None:
                r, c = addr.get('rowAddr', ''), addr.get('colAddr', '')
                try:
                    row_no = int(r) if r.isascii() and r.isdecimal() else -1
                    col_no = int(c) if c.isascii() and c.isdecimal() else -1
                except ValueError:  # Python also rejects pathologically long integer strings.
                    row_no, col_no = -1, -1
            indexed.append((row_no, col_no, cell))
        rows.append(sorted(indexed, key=lambda entry: entry[:2]))
    return sorted(rows, key=lambda row: row[0][0] if row else -1)


OBJECT = '\ufffc'
INLINE_SPACE = {PAR + 'tab': '\t', PAR + 'lineBreak': '\n', PAR + 'nbSpace': ' ', PAR + 'fwSpace': ' '}


def paragraph_value(paragraph):
    parts = []
    for run in paragraph.findall(PAR + 'run'):
        for child in run:
            if child.tag == PAR + 't':
                parts.append(child.text or '')
                for inline in child:
                    parts.extend((INLINE_SPACE.get(inline.tag, OBJECT), inline.tail or ''))
            elif child.tag == PAR + 'equation':
                parts.append(child.findtext(PAR + 'script') or OBJECT)
            elif child.tag != PAR + 'tbl':
                parts.append(OBJECT)
    return ''.join(parts).strip()


def cell_paragraphs(cell):
    for p in cell.findall(f'{PAR}subList/{PAR}p'):
        yield p
        for nested in p.findall(f'{PAR}run/{PAR}tbl/{PAR}tr/{PAR}tc'):
            yield from cell_paragraphs(nested)


def table_reading_order(table, rows, sections):
    """A two-column page frame reads down each column; ordinary data tables read across rows."""
    if table.get('colCnt') != '2' or len(rows) < 2:
        return rows, False
    headings, marked = set(), set()
    for row in rows:
        for _, column, cell in row:
            for p in cell_paragraphs(cell):
                value = paragraph_value(p)
                if parse_solution_heading(value, sections):
                    headings.add(column)
                if ANSWER_MARK.search(value):
                    marked.add(column)
    if headings != {0, 1}:
        return rows, False
    rectangular = all([(r, c) for r, c, _ in row] == [(i, 0), (i, 1)]
                      for i, row in enumerate(rows))
    if rectangular and marked == {0, 1}:
        return zip(*rows), False
    return rows, True


def content_events(container, sections):
    """Traverse printable paragraphs and nested table cells, omitting controls and hidden notes."""
    for paragraph in container.findall(PAR + 'p'):
        value = paragraph_value(paragraph)
        if value:
            yield 'paragraph', paragraph, value
        for table in paragraph.findall(f"{PAR}run/{PAR}tbl"):
            yield 'table', table, None
            rows = cell_rows(table)
            if any(r < 0 or c < 0 for row in rows for r, c, _ in row):
                yield 'invalid-cell-address', table, None
            ordered, uncertain = table_reading_order(table, rows, sections)
            if uncertain:
                yield 'uncertain-order', table, None
            for row in ordered:
                for _, _, cell in row:
                    sublist = cell.find(PAR + 'subList')
                    if sublist is not None:
                        yield from content_events(sublist, sections)


@dataclass
class Observed:
    label: tuple
    where: str
    answers: list = field(default_factory=list)
    uncertain: bool = False


def read_grid(table, member, issues):
    observed = []
    ended = False
    for row_no, row in enumerate(cell_rows(table)):
        where = f"{location(member, table)} {row_no + 1}행"
        if (len(row) != 10 or [(r, c) for r, c, _ in row] != [(row_no, c) for c in range(10)]
                or any(span.get('colSpan', '1') != '1' or span.get('rowSpan', '1') != '1'
                       for _, _, cell in row for span in cell.findall(PAR + 'cellSpan'))):
            issues.append(dict(location=where, message="빠른 정답표의 각 행은 독립된 10개 셀이어야 합니다."))
            continue
        values = []
        for _, _, cell in row:
            paragraphs = cell.findall(f"{PAR}subList/{PAR}p")
            value = ' '.join(paragraph_value(p) for p in paragraphs).strip()
            if cell.find(f".//{PAR}tbl") is not None:
                value += OBJECT
            values.append(value)
        for col in range(0, 10, 2):
            number, answer = values[col:col+2]
            if not number and not answer:
                ended = True
                continue
            here = f"{where} {col + 1}열"
            match = re.fullmatch(r'(.*?)\s*(\d+)\s*(?:번)?[.)]?', number)
            if not match or ended:
                issues.append(dict(location=here, message="정답표 번호를 읽을 수 없거나 빈 칸 뒤에 문항이 있습니다."))
            if match:
                observed.append(Observed((match[1].strip(), int(match[2])), here, [answer]))
    return observed


ANSWER_MARK = re.compile(r'(?:\[\s*(?:정답|답)\s*\]|(?<!\w)(?:정답|답)(?=\s|[:：①-⑳+−±\d\-\ufffc]|$))'
                         r'\s*[:：]?\s*(.*)$', re.DOTALL)
REFERENCE = '해설참조'


def audit_solution_answers(hwpx, records):
    issues, reviews = [], []
    with ZipFile(hwpx) as book:
        findings = []
        xml = read_xml(book, findings)
        parts = package_parts(set(book.namelist()), xml, findings)
        if not parts:
            raise ValueError("HWPX의 문서 순서(spine)에서 본문 구역을 확인할 수 없습니다.")
    names = {r.section for r in records if r.section}
    grid, body = [], []
    quick_titles = 0
    tables = 0
    pending_table = False
    pending_answer = False
    section = ''
    active = None
    for member in parts[2]:
        # Skip the chosen grid's descendants by identity, so its number cells cannot become headings.
        skip = set()
        uncertain = set()
        for kind, node, text in content_events(xml[member], names):
            if node in skip:
                continue
            where = location(member, node)
            if kind == 'uncertain-order':
                uncertain.update(node.iter())
                reviews.append(dict(location=where, message="두 열에 문항이 있는 표의 단 읽기 순서를 확인하세요."))
                continue
            if kind == 'invalid-cell-address':
                issues.append(dict(location=where, message="표 셀의 행·열 주소가 올바른 정수가 아닙니다."))
                continue
            if kind == 'table':
                if pending_table:
                    pending_table = False
                    tables += 1
                    skip.update(node.iter())
                    if node.get('colCnt') != '10':
                        issues.append(dict(location=where, message="빠른 정답 아래 표가 10열이 아닙니다."))
                    grid.extend(read_grid(node, member, issues))
                continue
            if re.sub(r'\s+', '', text) == '빠른정답':
                quick_titles += 1
                pending_table = True
                continue
            if pending_table and text != OBJECT:
                pending_table = False
                issues.append(dict(location=where, message="빠른 정답 제목과 표 사이에 다른 본문이 있습니다."))
            if text in names:
                section, active, pending_answer = text, None, False
                continue
            answer = ANSWER_MARK.match(text)
            if answer:
                if active is None:
                    issues.append(dict(location=where, message="어느 문항에도 연결되지 않은 정답입니다."))
                else:
                    active.answers.append(answer[1])
                    active.uncertain |= node in uncertain
                    pending_answer = not answer[1]
                continue
            label = parse_solution_heading(text, names)
            if label:
                group, number = label
                if group and group != section:
                    section = ''  # A differently qualified question ends an earlier standalone section.
                active = Observed((group or section, number), where, uncertain=node in uncertain)
                body.append(active)
                # Some solution books put an explicitly marked answer in the heading itself.
                inline = ANSWER_MARK.search(text)
                if inline:
                    active.answers.append(inline[1])
                pending_answer = bool(inline and not inline[1])
                continue
            if pending_answer:
                active.answers[-1] = text
                pending_answer = False

    if quick_titles != 1 or tables != 1:
        issues.append(dict(location="빠른 정답", message="빠른 정답 제목 하나와 그에 연결된 표 하나가 필요합니다.",
                           titles=quick_titles, tables=tables))
    expected_keys = [r.key for r in records]
    by_key = {r.key: r for r in records}
    good = []
    references = set()
    for surface, entries in [('빠른 정답표', grid), ('문항별 해설', body)]:
        keys = resolve_labels([entry.label for entry in entries], records)
        if len(entries) != len(records) or any(k is not None and k != ref for k, ref in zip(keys, expected_keys)):
            uncertain_order = any(e.uncertain for e in entries) and Counter(keys) == Counter(expected_keys)
            findings = reviews if uncertain_order else issues
            findings.append(dict(location=surface, message="문항 번호·구분·순서가 원본 대장과 다릅니다.",
                                 expected=expected_keys, observed=keys))
        matched = set()
        for entry, key in zip(entries, keys):
            if key is None:
                reviews.append(dict(location=entry.where, message="번호가 여러 구분에서 반복되어 소속을 확정할 수 없습니다.",
                                    question=entry.label[1]))
                continue
            if key not in by_key:
                continue
            expected = by_key[key].answer
            if any(OBJECT in value for value in entry.answers):
                reviews.append(dict(location=entry.where, message=f"{surface} 정답에 판독하지 못한 개체가 있습니다.",
                                    section=key[0], question=key[1]))
                continue
            if surface == '빠른 정답표' and len(entry.answers) == 1 and ''.join(entry.answers[0].split()) == REFERENCE:
                references.add(key)
            elif [normalize_answer(value) for value in entry.answers] == [normalize_answer(expected)]:
                matched.add(key)
            else:
                findings = reviews if entry.uncertain else issues
                findings.append(dict(location=entry.where, message=f"{surface}의 정답이 원본 대장과 다릅니다.",
                                     section=key[0], question=key[1], expected=expected, observed=entry.answers))
        good.append(matched)
    quick, answers = good
    return dict(status='fail' if issues else 'review' if reviews else 'pass', issues=issues, reviews=reviews,
                coverage=dict(expected=len(records), quick=len(grid), body=len(body), explicit_quick=len(quick),
                              references=len(references), matched=len((quick | references) & answers)))
