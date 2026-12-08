"""Compare a native choice fraction rule with its printed circled numeral."""

import re

import fitz

from choice_values import MARKERS, parse_value
from equation_style import group_closings, top_level
from statistics_spacing import TOKEN


PIXELS_PER_PT = 6
DARK = 150
FRACTION_COMP = re.compile(r'[a-z0-9]|sqrt|[{}()+.^_-]')


def simple_fraction(script):
    tokens = [match.group().lower() for match in TOKEN.finditer(script)
              if match.group() not in {'`', '~'}]
    if tokens.count('over') != 1:
        return False
    if parse_value(script, equation=True) is not None:
        return True
    while tokens and tokens[0] == '{' and group_closings(tokens).get(0) == len(tokens) - 1:
        tokens = tokens[1:-1]
    if tokens and tokens[0] in {'+', '-'}:
        tokens = tokens[1:]
    groups = group_closings(tokens)
    shape = [tokens[index] for index in top_level(groups, 0, len(tokens))]
    return shape == ['{', 'over', '{'] and all(
        token == 'over' or FRACTION_COMP.fullmatch(token) for token in tokens)


def glyphs(page):
    """Get the exact text glyph bbox, excluding the saved trailing word space."""
    raw = page.get_text('rawdict', flags=fitz.TEXTFLAGS_TEXT & ~fitz.TEXT_PRESERVE_IMAGES)
    for block in raw['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                for character in span['chars']:
                    if character['c'] in tuple(MARKERS):
                        yield character['c'], fitz.Rect(character['bbox'])


def dark_rows(page, clip):
    zoom = PIXELS_PER_PT
    image = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, colorspace=fitz.csGRAY)
    samples = image.samples
    rows = []
    for y in range(image.height):
        start = y * image.stride
        cols = [x for x, value in enumerate(samples[start:start + image.width]) if value < DARK]
        if cols:
            rows.append((y, cols))
    return image.y, rows


def marker_center(page, box):
    origin, rows = dark_rows(page, box)
    if not rows:
        return None
    return (origin + (rows[0][0] + rows[-1][0] + 1) / 2) / PIXELS_PER_PT


def longest_run(columns):
    start = previous = columns[0]
    longest = 1
    for x in columns[1:]:
        if x != previous + 1:
            longest = max(longest, previous - start + 1)
            start = x
        previous = x
    return max(longest, previous - start + 1)


def fraction_rule_center(page, box, *, outer_sign=False):
    origin, rows = dark_rows(page, box)
    if not rows:
        return None
    if outer_sign:
        columns = sorted({x for _, cols in rows for x in cols})
        right = next((after for before, after in zip(columns, columns[1:])
                      if after - before > PIXELS_PER_PT / 2), None)
        if right is None:
            return None
        # The leading sign occupies a separate horizontal band from the fraction.
        rows = [(y, right_cols) for y, cols in rows
                if (right_cols := [x for x in cols if x >= right])]
    top, bottom = rows[0][0], rows[-1][0]
    ink_width = max(cols[-1] for _, cols in rows) - min(cols[0] for _, cols in rows) + 1
    candidates = [(y, longest_run(cols)) for y, cols in rows
                  if top + 0.29 * (bottom - top) <= y <= top + 0.73 * (bottom - top)]
    if not candidates:
        return None
    peak = max(width for _, width in candidates)
    if peak < max(4 * PIXELS_PER_PT, 0.50 * ink_width):
        return None
    # The principal line is a thin band of near-maximal contiguous dark rows.
    # More than one separated band is ambiguous, such as a root vinculum.
    rule = [y for y, width in candidates if width >= 0.89 * peak]
    if rule[-1] - rule[0] + 1 != len(rule) or len(rule) > PIXELS_PER_PT * 2:
        return None
    return (origin + (rule[0] + rule[-1] + 1) / 2) / PIXELS_PER_PT


def audit_choice_fraction_alignment(document, equations, *, tolerance_pt=1.0):
    """Return measured offsets for verified native fraction choices only.

    Each mapping provides physical page (1-based), `bbox`, `script`, `marker`,
    `question`, `section`, `equation_id`, and optional `xref`. Missing choice
    markers, multiple possible printed numerals and uncertain line ink are skipped.
    The tolerance accounts for the precision of ink measured from a PDF image.
    """
    markers_by_page = {}
    findings = []
    for equation in equations:
        marker = equation.get('marker')
        if marker not in tuple(MARKERS) or not simple_fraction(equation['script']):
            continue
        number = equation['page']
        page = document[number - 1]
        if number not in markers_by_page:
            markers_by_page[number] = list(glyphs(page))
        box = fitz.Rect(equation['bbox'])
        if box.is_empty or box not in page.rect:
            continue
        matches = [glyph for printed, glyph in markers_by_page[number] if printed == marker
                   and -1 <= box.x0 - glyph.x1 <= 13
                   and box.y0 + 2 <= (glyph.y0 + glyph.y1) / 2 <= box.y1 - 2]
        if len(matches) != 1:
            continue
        glyph = matches[0]
        center = marker_center(page, glyph)
        bar = fraction_rule_center(page, box, outer_sign=equation['script'].lstrip().startswith(('+', '-', '−')))
        if center is None or bar is None or abs(bar - center) <= tolerance_pt:
            continue
        findings.append(dict(
            page=number, question=equation['question'], marker=marker, section=equation.get('section'),
            equation_id=equation['equation_id'], xref=equation.get('xref'),
            issue='choice_fraction_rule_alignment',
            message=f'{marker} 원문자 중심과 주 분수선 높이가 어긋남',
            marker_center_pt=round(center, 2), fraction_rule_pt=round(bar, 2),
            delta_pt=round(bar - center, 2), marker_bbox_pt=list(glyph), equation_bbox_pt=list(box),
        ))
    return findings
