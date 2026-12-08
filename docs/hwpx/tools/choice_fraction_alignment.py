"""Compare a native choice fraction rule with its printed circled numeral."""

import re

import fitz

from choice_values import MARKERS, parse_value
from equation_style import group_closings, top_level
from statistics_spacing import TOKEN


PIXELS_PER_PT = 6
DARK = 150
FRACTION_COMP = re.compile(r'[a-z0-9π]|pi|sqrt|[{}()+.^_-]')
FRACTION_SHAPE = ['{', 'over', '{']


def fraction_scope(script):
    """Locate one fraction in the verified native choice forms."""
    tokens = [match.group().lower() for match in TOKEN.finditer(script)
              if match.group() not in {'`', '~'}]
    if tokens.count('over') != 1:
        return None
    if parse_value(script, equation=True) is not None:
        return 'whole'
    while tokens and tokens[0] == '{' and group_closings(tokens).get(0) == len(tokens) - 1:
        tokens = tokens[1:-1]
    signed = bool(tokens and tokens[0] in {'+', '-'})
    if signed:
        tokens = tokens[1:]
    groups = group_closings(tokens)
    if any(token in {'{', '('} and index not in groups for index, token in enumerate(tokens)):
        return None
    heads = list(top_level(groups, 0, len(tokens)))
    shape = [tokens[index] for index in heads]
    if shape == FRACTION_SHAPE and fraction_components(tokens):
        return 'whole'
    if signed:
        return None
    # In a product such as (1/3) ln 2, the rule belongs to the left factor.
    if shape[:3] == FRACTION_SHAPE and len(heads) > 3:
        tail = heads[3]
        logarithm = ['rm', 'ln', 'it'] if tokens[tail] == 'rm' else ['ln']
        stop = tail + len(logarithm)
        digits = ''.join(tokens[stop:])
        if (tokens[tail:stop] == logarithm and re.fullmatch(r'[0-9]+', digits)
                and fraction_components(tokens[:tail])):
            return 'left'
    # For e raised to an integer minus a fraction, the rule belongs to the final term.
    if shape[-3:] == FRACTION_SHAPE:
        start = heads[-3]
        if re.fullmatch(r'e\^\{[0-9]+\}-', ''.join(tokens[:start])) and fraction_components(tokens[start:]):
            return 'right'
    return None


def fraction_components(tokens):
    return all(token == 'over' or FRACTION_COMP.fullmatch(token) for token in tokens)


def simple_fraction(script):
    """Recognize a choice whose entire value is a vertical fraction."""
    return fraction_scope(script) == 'whole'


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


def nearby_marker(glyphs, marker, box):
    """Return a unique adjacent printed marker, using the same PDF geometry for choices."""
    matches = [glyph for printed, glyph in glyphs if printed == marker
               and -1 <= box.x0 - glyph.x1 <= 13
               and box.y0 + 2 <= (glyph.y0 + glyph.y1) / 2 <= box.y1 - 2]
    return matches[0] if len(matches) == 1 else None


def longest_run(columns):
    start = previous = columns[0]
    longest = 1
    for x in columns[1:]:
        if x != previous + 1:
            longest = max(longest, previous - start + 1)
            start = x
        previous = x
    return max(longest, previous - start + 1)


def fraction_rule_center(page, box, *, outer_sign=False, scope='whole'):
    origin, rows = dark_rows(page, box)
    if not rows:
        return None
    if scope != 'whole' or outer_sign:
        # A separately printed term must have a gap in the horizontal ink projection.
        rows = isolated_fraction_rows(rows, scope)
        if not rows:
            return None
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
    if scope != 'whole' and min(rule[0] - top, bottom - rule[-1]) < 3 * PIXELS_PER_PT:
        return None
    return (origin + (rule[0] + rule[-1] + 1) / 2) / PIXELS_PER_PT


def isolated_fraction_rows(rows, scope):
    columns = sorted({x for _, cols in rows for x in cols})
    gaps = [(before, after) for before, after in zip(columns, columns[1:])
            if after - before > PIXELS_PER_PT / 2]
    if not gaps:
        return []
    if scope == 'left':
        left, right = columns[0], gaps[0][0]
    else:
        # The rightmost band is the final fraction. For a signed whole fraction,
        # remove the first band occupied by the separate leading sign.
        left, right = gaps[-1 if scope == 'right' else 0][1], columns[-1]
    return [(y, kept) for y, cols in rows if (kept := [x for x in cols if left <= x <= right])]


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
        script = equation['script']
        if marker not in tuple(MARKERS) or not (scope := fraction_scope(script)):
            continue
        number = equation['page']
        page = document[number - 1]
        if number not in markers_by_page:
            markers_by_page[number] = list(glyphs(page))
        box = fitz.Rect(equation['bbox'])
        if box.is_empty or box not in page.rect:
            continue
        glyph = nearby_marker(markers_by_page[number], marker, box)
        if glyph is None:
            continue
        center = marker_center(page, glyph)
        bar = fraction_rule_center(page, box, scope=scope, outer_sign=script.lstrip().startswith(('+', '-', '−')))
        if center is None or bar is None or abs(bar - center) <= tolerance_pt:
            continue
        findings.append(dict(
            page=number, question=equation['question'], marker=marker, section=equation.get('section'),
            equation_id=equation['equation_id'], xref=equation.get('xref'),
            issue='choice_fraction_rule_alignment',
            message=f'{marker} 원문자 중심과 주 분수선 높이가 어긋남',
            marker_center_pt=round(center, 2), fraction_rule_pt=round(bar, 2),
            delta_pt=round(bar - center, 2), marker_bbox_pt=list(glyph), equation_bbox_pt=list(box),
            fraction_scope=scope,
        ))
    return findings
