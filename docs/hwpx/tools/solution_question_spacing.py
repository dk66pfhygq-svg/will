"""Measure one blank body line between adjacent solutions in native printed columns."""

from bisect import bisect_left
from dataclasses import dataclass
from statistics import median
import re

import fitz

from native_layout import page_report
from solution_heading_alignment import KNOWN_SECTIONS, printed_rows


SCALE = 3
DARK = bytes(int(value < 196) for value in range(256))
PROSE = re.compile('[가-힣A-Za-z]')
MESSAGES = {
    'solution_spacing_frame_unconfirmed': '해설 본문의 단 경계를 판독할 수 없습니다.',
    'solution_spacing_headings_unconfirmed': '출력에서 해설 제목 전체를 확인하지 못했습니다.',
    'solution_spacing_pitch_unconfirmed': '이어지는 본문 글줄에서 기준 줄 간격을 확인하지 못했습니다.',
    'solution_spacing_ink_unconfirmed': '앞 해설의 마지막 획과 다음 제목의 첫 획을 분리해 확인하기 어렵습니다.',
    'solution_spacing_too_small': '두 해설 사이의 지면이 본문 한 줄을 비운 간격보다 좁습니다.',
    'solution_spacing_too_large': '두 해설 사이의 지면이 본문 한 줄을 비운 간격보다 넓습니다.',
    'solution_spacing_uncertain': '한 줄을 비운 간격인지 출력 지면을 확인하세요.',
    'solution_spacing_leading_blank': '단 첫 제목 위에 본문 한 줄 이상의 빈 공간이 있습니다.',
}


@dataclass
class Column:
    page: int
    number: int
    top: float
    divided: bool
    rows: list
    ink: list
    graphics: list
    hidden: list

    def whitespace(self, line):
        """Measure actual white space above this print line, including any preceding graphic ink."""
        index = bisect_left(self.ink, line.bounds.y0 - 0.3)
        if index >= len(self.ink) or self.ink[index] > line.baseline + 1:
            return None
        # Find the start of the ink band, including glyphs reaching slightly
        # above their font bbox. Positions use integer raster row indices / SCALE.
        while index and self.ink[index] - self.ink[index - 1] < 1.1 / SCALE:
            index -= 1
        top = self.ink[index]
        bottom = self.ink[index - 1] + 1 / SCALE if index else self.top
        return top, bottom, max(0.0, top - bottom)


def printed_ink(page, box):
    """Rasterize only the inside of the column. Exclude the printed page rules."""
    pix = page.get_pixmap(matrix=fitz.Matrix(SCALE, SCALE), clip=box,
                          colorspace=fitz.csGRAY, alpha=False, annots=False)
    data = pix.samples
    return [(pix.y + y) / SCALE for y in range(pix.height)
            if data[y * pix.stride:y * pix.stride + pix.width].translate(DARK).count(1) >= 2]


def calibration(column, sections):
    """Use observed consecutive body baselines and their visible clearance, never a point-size preset."""
    samples = []
    previous = None
    for line, marker, heading in column.rows:
        if heading or marker or line.text.strip() in sections:
            previous = None
            continue
        if not PROSE.search(line.text):
            continue  # Subscripts and fraction bars do not constitute separate body lines.
        if previous is not None:
            pitch = line.baseline - previous.baseline
            if (abs(line.size - previous.size) <= 0.2 * line.size
                    and 1.05 * line.size < pitch < 2.7 * line.size):
                gap = column.whitespace(line)
                if gap and previous.baseline - previous.size < gap[1] <= previous.bounds.y1 + 2:
                    samples.append((pitch, gap[2]))
        previous = line
    return samples


def reference(samples):
    if len(samples) < 2:
        return None
    pitch = median(x for x, _ in samples)
    typical = [(x, gap) for x, gap in samples if abs(x - pitch) <= 0.18 * pitch]
    if len(typical) < 2 or len(typical) < 0.6 * len(samples):
        return None
    return median(x for x, _ in typical), median(gap for _, gap in typical), len(typical)


def read_columns(document, layouts, sections):
    discovery_reviews = []
    pages, _ = printed_rows(document, layouts, sections, discovery_reviews)
    columns = []
    for number, page_rows in enumerate(pages, 1):
        if page_rows is None:
            columns.append(None)
            continue
        page = document[number - 1]
        layout = layouts[number - 1]
        frame, rows, images, hidden, vectors = page_rows
        left, axis, right = frame
        top = (layout['divider']['start'] if axis is not None
               else (layout.get('header') or {}).get('position', 0))
        bottom = (layout.get('footer') or {}).get('position', page.rect.height)
        for col, (x0, x1) in enumerate([(left, right)] if axis is None else [(left, axis), (axis, right)]):
            # Clip away the center and both outer frame edges, including thin painted borders.
            box = fitz.Rect(x0 + 1.5, top + 0.6, x1 - 1.5, bottom - 0.6)
            cell_rows = [(line, marker, heading) for line, marker, heading in rows if line.column == col]
            graphics = [rect for rect in images + vectors if rect.x1 > box.x0 and rect.x0 < box.x1
                        and rect.y1 > box.y0 and rect.y0 < box.y1]
            columns.append(Column(number, col + 1, top, axis is not None, cell_rows,
                                  printed_ink(page, box), graphics, hidden))
    return columns, discovery_reviews


def record_finding(target, code, measure):
    target.append(dict(code=code, message=MESSAGES[code], **measure))


def audit_solution_question_spacing(document, *, page_layout=None, records=None):
    """Compare measured extra whitespace with one observed body-line pitch inside each column."""
    layouts = page_layout if page_layout is not None else [
        page_report(page, page.number + 1, 'solution', False)[0] for page in document]
    sections = set(KNOWN_SECTIONS) | {q.section for q in records or () if q.section}
    columns, discovery = read_columns(document, layouts, sections)
    issues, reviews, measurements = [], [], []
    for note in discovery:
        record_finding(reviews, 'solution_spacing_frame_unconfirmed', {'page': note['page']})
    local = {}
    pooled = []
    for column in columns:
        if column is not None:
            samples = calibration(column, sections)
            local[column.page, column.number] = samples
            pooled.extend(samples)

    headings = pairs = starts = 0
    active = None
    for col in columns:
        if col is None:
            active = None
            continue
        # Never subtract a coordinate on another page or in the other column.
        # A preceding continuation counts only if its content actually occupies this column.
        first = True
        content_start = col.top
        body = []
        quick = False
        for line, marker, heading in col.rows:
            if not heading:
                if re.sub(r'\s+', '', line.text) == '빠른정답':
                    quick = True
                elif line.text.strip() in sections:
                    active = None
                    content_start = max(content_start, line.bounds.y1)
                    body.clear()
                else:
                    body.append(line)
                continue
            headings += 1
            evidence = dict(page=col.page, column=col.number, section=heading[0], question=heading[1])
            prior = active
            active = heading
            graphic_before = [r for r in col.graphics if content_start + 1 < r.y1 <= line.bounds.y0 + 1]
            content_start = line.bounds.y1
            continuation = first and prior is not None and not quick and bool(body or graphic_before)
            at_start = first and not continuation
            first = False
            if at_start and (quick or not col.divided or body or graphic_before):
                # A full-width header, answer table or unowned content is not a baseline.
                body.clear()
                quick = False
                continue
            evidence['boundary'] = 'column_start' if at_start else (
                'continuation' if continuation else 'same_column')
            if at_start:
                starts += 1
            else:
                pairs += 1
                if prior:
                    evidence.update(previous_section=prior[0], previous_question=prior[1])
            has_body = bool(body or graphic_before)
            body.clear()
            quick = False
            model = reference(local[col.page, col.number]) or reference(pooled)
            readings = col.whitespace(line)
            if model is None:
                evidence['status'] = 'review'
                record_finding(reviews, 'solution_spacing_pitch_unconfirmed', evidence)
            elif (not readings or (not at_start and not has_body)
                  or any(line.bounds.intersects(rect) for rect in col.hidden)):
                evidence['status'] = 'review'
                record_finding(reviews, 'solution_spacing_ink_unconfirmed', evidence)
            else:
                pitch, ordinary_gap, n = model
                ink_top, ink_bottom, gap = readings
                evidence.update(body_pitch_pt=round(pitch, 2), normal_white_pt=round(ordinary_gap, 2),
                                pitch_sample_count=n, heading_ink_top_pt=round(ink_top, 2))
                if at_start:
                    evidence.update(column_top_pt=round(col.top, 2),
                                    leading_white_pt=round(ink_top - col.top, 2))
                    extra = (ink_top - col.top) / pitch
                    if extra >= 1.0:
                        evidence['status'] = 'fail'
                        record_finding(issues, 'solution_spacing_leading_blank', evidence)
                    elif extra > 0.7:
                        evidence['status'] = 'review'
                        record_finding(reviews, 'solution_spacing_uncertain', evidence)
                    else:
                        evidence['status'] = 'pass'
                else:
                    extra = (gap - ordinary_gap) / pitch
                    evidence.update(previous_ink_bottom_pt=round(ink_bottom, 2), white_gap_pt=round(gap, 2),
                                    extra_body_lines=round(extra, 2))
                    if extra < 0.45 or extra > 1.55:
                        evidence['status'] = 'fail'
                        code = 'solution_spacing_too_small' if extra < 0.45 else 'solution_spacing_too_large'
                        record_finding(issues, code, evidence)
                    elif extra < 0.60 or extra > 1.40:
                        evidence['status'] = 'review'
                        record_finding(reviews, 'solution_spacing_uncertain', evidence)
                    else:
                        evidence['status'] = 'pass'
            measurements.append(evidence)
    if not headings or (records and headings != len(records)):
        record_finding(reviews, 'solution_spacing_headings_unconfirmed', dict(observed=headings))
    return dict(status='fail' if issues else 'review' if reviews else 'pass' if measurements else 'not_applicable',
                issues=issues, reviews=reviews, measurements=measurements,
                coverage=dict(headings=headings, same_column_pairs=pairs, column_starts=starts))
