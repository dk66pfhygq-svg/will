"""Measure printed solution answers against the right edge of their own text column."""

from collections import defaultdict
import re
from statistics import median

import fitz

from native_layout import EDGE_PT, page_report
from print_line_flow import printed_body
from solution_answers import parse_solution_heading
from solution_pdf_answers import page_ink, physical_rows


# A Korean heading and its right-hand cell may have no intervening space in
# the PDF character stream, even if a tab or a cell produces a substantial gap.
LABEL = re.compile(r'\[?정\s*답\]?\s*[:：]?\s*')
KNOWN_SECTIONS = ('선택형', '서답형', '서술형', '객관식', '주관식', '단답형')


def answer_marker(line):
    for match in LABEL.finditer(line.text):
        first, end = match.span()
        if first and line.text[first - 1].isalnum():
            gap = line.glyph_spans[first][0] - line.glyph_spans[first - 1][1]
            if gap < 0.3 * line.size:
                continue
        if end < len(line.text) and '가' <= line.text[end] <= '힣' and not line.text[end - 1].isspace():
            # 정답률, 정답은, etc. are running prose, not an answer label.
            continue
        return match
    return None


def page_frame(geometry):
    header, footer = geometry.get('header'), geometry.get('footer')
    if not header and not footer:
        return None
    if header and footer and any(abs(header[key] - footer[key]) > EDGE_PT for key in ('start', 'end')):
        return None
    rule = header or footer
    if geometry['layout'] == 'full_width' and not geometry.get('divider'):
        return rule['start'], None, rule['end']
    divider = geometry.get('divider')
    if geometry['layout'] == 'two_columns' and divider and rule['start'] < divider['position'] < rule['end']:
        return rule['start'], divider['position'], rule['end']
    return None


def frame_key(frame):
    return tuple(None if x is None else round(x) for x in frame)


def printed_rows(document, page_layout, sections, reviews):
    """Collect headings and observed column starts before assessing either column."""
    pages = []
    insets = defaultdict(list)
    for page in document:
        number = page.number + 1
        geometry = (page_layout[page.number] if page_layout is not None
                    else page_report(page, number, 'solution', False)[0])
        frame = page_frame(geometry)
        if page.rotation or frame is None:
            reviews.append(dict(code='solution_heading_frame_unconfirmed', page=number))
            pages.append(None)
            continue
        raw, _, images, _ = printed_body(page, geometry=geometry)
        if frame[1] is None:
            # Full-width pages have no separator to trim the header, quick
            # answers or folio. Apply the confirmed page rules explicitly.
            top = geometry['header']['position'] if geometry.get('header') else 0
            bottom = geometry['footer']['position'] if geometry.get('footer') else page.rect.height
            raw = [row for row in raw if top < row.baseline < bottom]
        rows = []
        hidden, vectors = page_ink(page, geometry)
        for line, _ in physical_rows(raw, {}):
            marker = answer_marker(line)
            prefix = line.text[:marker.start()].rstrip() if marker else line.text
            heading = parse_solution_heading(prefix, sections)
            if heading:
                start = frame[0] if line.column == 0 else frame[1]
                inset = line.bounds.x0 - start
                # A heading deep inside a column is not a usable measure of its left inset.
                if -EDGE_PT <= inset <= 0.12 * (frame[2] - frame[0]) / 2:
                    insets[frame_key(frame), line.column].append(max(0.0, inset))
            rows.append((line, marker, heading))
        if not rows:
            reviews.append(dict(code='solution_heading_page_unreadable', page=number))
        pages.append((frame, rows, images, hidden, vectors))
    return pages, insets


def right_edge(frame, column, insets):
    # The opposite column's number start measures the symmetric inside/outside
    # inset. Never use the answer positions under test to define their target.
    start, divider, end = frame
    reference_column = 0 if divider is None else 1 - column
    other = insets.get((frame_key(frame), reference_column), [])
    boundary = end if divider is None or column else divider
    if not other:
        return boundary, False
    inset = median(other)
    if max(other) - min(other) > 3:
        return boundary, False
    return boundary - inset, True


def has_topic(prefix, heading):
    section, number = heading
    rest = prefix.strip().removeprefix(section).lstrip()
    suffix = re.sub(rf'^{number}\s*(?:번|[.)])', '', rest, count=1).strip()
    return any(char.isalnum() for char in suffix)


def answer_geometry(line, marker, rows, images, hidden, vectors, target):
    if any(line.bounds.intersects(box) for box in hidden):
        return 'solution_heading_visibility_unconfirmed', None
    start = marker.start()
    label_end = len(line.text[:marker.end()].rstrip())
    x = line.glyph_spans[label_end - 1][1]
    area = fitz.Rect(x - EDGE_PT, line.bounds.y0, max(x + 1, target + EDGE_PT), line.bounds.y1)
    # A fraction/radical image or a vector operator can extend past the readable
    # glyphs. Do not certify the alignment of the partial extracted answer.
    if any(area.intersects(box) for box in images) or any(
        area.intersects(box + (-EDGE_PT, -EDGE_PT, EDGE_PT, EDGE_PT)) and area not in box
        for box in vectors
    ):
        return 'solution_heading_graphic_answer_unconfirmed', None
    value = [(left, right) for c, (left, right) in zip(line.text[marker.end():],
             line.glyph_spans[marker.end():], strict=True) if not c.isspace()]
    if any(other is not line and other.column == line.column
           and 0 < abs(other.baseline - line.baseline) < max(other.size, line.size)
           and other.bounds.x1 > x and other.bounds.y0 < line.bounds.y1
           and other.bounds.y1 > line.bounds.y0 for other, _, _ in rows):
        return 'solution_heading_offset_answer_unconfirmed', None
    if not value:
        return 'solution_heading_answer_value_missing', None
    if value[0][0] - x > 1.25 * line.size:
        return 'solution_heading_answer_label_detached', max(right for _, right in value)
    if any(b[0] - a[1] > 1.5 * line.size for a, b in zip(value, value[1:])):
        return 'solution_heading_answer_fragments_detached', None
    previous = [right for c, (_, right) in zip(line.text[:start], line.glyph_spans[:start], strict=True)
                if not c.isspace()]
    if previous and max(previous) > line.glyph_spans[start][0] + EDGE_PT:
        return 'solution_heading_label_overlap', max(right for _, right in value)
    return None, max(right for _, right in value)


def audit_solution_heading_alignment(document, *, page_layout=None, records=()):
    """Check the physical first line independently of an answer ledger or tab implementation."""
    issues, reviews, measurements = [], [], []
    sections = set(KNOWN_SECTIONS)
    sections.update(q.section for q in records or () if q.section)
    pages, insets = printed_rows(document, page_layout, sections, reviews)
    active = None
    for number, page in enumerate(pages, 1):
        if page is None:
            active = None
            continue
        frame, rows, images, hidden, vectors = page
        for line, marker, heading in rows:
            if heading is None:
                if line.text.strip() in sections:
                    active = None
                elif marker and marker.start() == 0 and active is not None:
                    if active['same_line']:
                        issues.append(dict(code='solution_answer_repeated_below_heading', page=number,
                                           column=line.column + 1, question=active['question']))
                    else:
                        active['separate_answer_page'] = number
                        active['separate_answer_column'] = line.column + 1
                        active['separate_answer_baseline_pt'] = round(line.baseline, 2)
                continue
            section, question = heading
            active = dict(page=number, column=line.column + 1, section=section, question=question,
                          heading_baseline_pt=round(line.baseline, 2), same_line=marker is not None)
            measurements.append(active)
            if any(line.bounds.intersects(box) for box in hidden):
                active['status'] = 'review'
                reviews.append(dict(code='solution_heading_visibility_unconfirmed', **active))
                continue
            if not has_topic(line.text[:marker.start()] if marker else line.text, heading):
                active['missing_topic'] = True
                issues.append(dict(code='solution_heading_topic_missing', **active))
            if marker is None:
                active['status'] = 'fail'
                continue
            target, confirmed = right_edge(frame, line.column, insets)
            reason, end = answer_geometry(line, marker, rows, images, hidden, vectors, target)
            if end is not None:
                active.update(answer_end_x_pt=round(end, 2), target_x_pt=round(target, 2),
                              offset_pt=round(end - target, 2))
            if reason == 'solution_heading_answer_value_missing':
                active['status'] = 'fail'
                issues.append(dict(code=reason, **active))
                continue
            if reason and end is None:
                active['status'] = 'review'
                reviews.append(dict(code=reason, **active))
                continue
            # Native text glyph boxes and mathematical italics have small side
            # bearings. Compare the printed end at the scale of the actual font.
            tolerance = max(2.0, min(4.5, line.size * 0.32))
            if not reason and not confirmed:
                # The rule is an outer bound. Even an endpoint on the divider
                # doesn't establish alignment to the unknown inner text edge.
                plausible_inset = max(2 * line.size, 0.06 * (frame[2] - frame[0]))
                if -tolerance <= target - end <= plausible_inset:
                    active['status'] = 'review'
                    reviews.append(dict(code='solution_heading_column_inset_unconfirmed', **active))
                    continue
            if reason or abs(end - target) > tolerance:
                active['status'] = 'fail'
                issues.append(dict(code=reason or 'solution_answer_not_right_aligned', **active))
            else:
                active['status'] = 'fail' if active.get('missing_topic') else 'pass'
    for entry in measurements:
        if not entry['same_line'] and entry['status'] == 'fail':
            code = ('solution_answer_on_separate_line' if 'separate_answer_page' in entry
                    else 'solution_heading_answer_missing')
            issues.append(dict(code=code, **entry))
    if records and len(measurements) != len(records):
        reviews.append(dict(code='solution_heading_count_unconfirmed', expected=len(records),
                            measured=len(measurements)))
    if not measurements and not reviews:
        reviews.append(dict(code='solution_headings_unconfirmed'))
    passed = sum(row['status'] == 'pass' for row in measurements)
    return dict(status='fail' if issues else 'review' if reviews else 'pass', issues=issues, reviews=reviews,
                measurements=measurements, coverage=dict(headings=len(measurements), aligned=passed))
