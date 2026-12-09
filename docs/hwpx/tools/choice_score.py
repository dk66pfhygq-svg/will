"""Keep a question's first-row score separate from the choice markers and their values."""

import re

from answer_flow import PAR, paragraph_content
from choice_layout import MARKERS
from score_notation import SCORE
from table_layout import cell_content, choice_cells, para_alignment


END_SCORE = re.compile(r"[.?!。]\s*" + SCORE.pattern + r"\s*$")


def trailing_choice_score(rows):
    if not rows:
        return False
    first = [cell_content(cell) for cell in rows[0]]
    hits = [c for c, parts in enumerate(first) if parts and parts[-1][0] == 'text'
            and END_SCORE.search(parts[-1][1])]
    if not hits:
        return False
    choices = choice_cells([first, *([cell_content(cell) for cell in row] for row in rows[1:])])
    return any((0, c) in choices for c in hits)


def score_cell(cell):
    parts = cell_content(cell)
    return len(parts) == 1 and parts[0][0] == 'text' and SCORE.fullmatch(parts[0][1]) is not None


def score_slots(rows):
    """Recognize a named score cell or an unambiguous extra score after answer content."""
    found = []
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            if cell.get('name') == '문항 배점':
                found.append((r, c, cell))
            elif c == len(row) - 1 and c > 0 and score_cell(cell):
                previous = cell_content(row[c - 1])
                if previous and not any(previous == [('text', m)] for m in MARKERS) and any(
                        parts and parts[0][0] == 'text' and parts[0][1][:1] in tuple(MARKERS)
                        for parts in map(cell_content, row[:c])):
                    found.append((r, c, cell))
    return found


def answer_rows(rows, slots):
    """Preserve each marker and value when a separate score adds a cell to the first row."""
    excluded = {cell for _, _, cell in slots}
    return [[c for c in row if c not in excluded] for row in rows]


def slot_issues(rows, slots, place, para_styles, styles):
    for r, c, cell in slots:
        if r != 0 or c != len(rows[0]) - 1 or len(slots) != 1 or not score_cell(cell):
            yield ('choice-score-cell', place, '문항 배점 한 개를 첫 선지 행 맨 오른쪽에 별도 셀로 두세요.')
            continue
        paragraphs = [p for p in cell.findall(f'{PAR}subList/{PAR}p') if paragraph_content(p)]
        if len(paragraphs) != 1 or para_alignment(paragraphs[0], para_styles, styles) != 'RIGHT':
            yield ('choice-score-right', place, '첫 선지 행의 문항 배점 셀 문단을 오른쪽으로 정렬하세요.')
    for row in answer_rows(rows, slots):
        if any(SCORE.search(value) for cell in row for kind, value in cell_content(cell) if kind == 'text'):
            yield ('choice-score-in-value', place, '문항 배점이 선지 번호나 내용 셀에도 들어가 있습니다.')
            break


def duplicate_stem_scores(section, part, char_styles, score_tables):
    """Check the stem and score table only within the same numbered question and flow."""
    from choice_values import question_number

    numbered = {key for key, node in char_styles.items() if node.get('height') == '1300'
                and node.find('./{*}bold') is not None}
    for parent in (section, *section.iter(PAR + 'subList')):
        question = None
        scores = 0
        side_scores = 0
        for p in parent.findall(PAR + 'p'):
            if (number := question_number(p, numbered)) is not None:
                question, scores, side_scores = number, 0, 0
            if question is None:
                continue
            scores += sum(len(SCORE.findall(text)) for kind, text in paragraph_content(p) if kind == 'text')
            side_scores += sum(score_tables.get(table, 0) for table in p.findall(f'{PAR}run/{PAR}tbl'))
            if side_scores and scores + side_scores > 1:
                yield ('duplicate-choice-score', f'{part} {question}번 p#{p.get("id", "")}',
                       '같은 문항의 배점이 발문 또는 선지 옆 배점 셀에 중복되었습니다.')
                question = None
