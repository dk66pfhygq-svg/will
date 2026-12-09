"""Recognize geometric triangle prefixes before three vertex labels in editable HWPX."""

import re

from statistics_spacing import hwpx_sections


TRIANGLE_SYMBOL = '△'
TRIANGLE_RULE = '세 꼭짓점 앞의 삼각형은 폭이 넓은 속 빈 △(U+25B3)로 표기'
# Treat a quoted equation literal as a unit. Only a single geometric glyph can be edited.
DELTA_GLYPHS = '∆Δ𝚫𝛥𝜟𝝙𝞓'
OLD_GLYPHS = '▵▴▲' + DELTA_GLYPHS
MARK = re.compile(r'"(?:\\.|[^"\\])*"|(?<![A-Za-z])(?:(?i:triangle|bigtriangleup)|DELTA|Delta|LAPLACE)'
                  rf'(?![A-Za-z])|[{OLD_GLYPHS}]')
AMBIGUOUS = {'DELTA', 'Delta', 'LAPLACE', *DELTA_GLYPHS}
POINT = r"[A-Z](?:\s*_\s*(?:\{\s*[a-zA-Z0-9]+\s*\}|[a-z0-9])|['′]+|\s+(?i:prime)\b)*"
VERTICES = re.compile(rf'(?:\s|[{{`~]|(?i:rm|it)\b)*{POINT}\s*{POINT}\s*{POINT}(?![a-zA-Z0-9_′\'])')
GEOMETRY_BEFORE = re.compile(r'(?:삼각형|(?<![A-Za-z])(?:cong|sim)\b|[≅∽])(?:\s|[{}`~]|(?i:rm|it)\b)*$', re.I)
GEOMETRY_AFTER = re.compile(r'(?:\s|[}`~])*(?:(?:의\s*)?넓이|(?:[은는이가와과]\s*)?(?:합동|닮음)|'
                            r'(?:cong|sim)\b|[≅∽])', re.I)


def symbol_spans(value, *, before='', after='', equation=True):
    """Find legacy prefixes in value. Adjoining runs supply label and geometry context."""
    for mark in MARK.finditer(value):
        sign = mark[0]
        if equation and len(sign) == 3 and sign.startswith('"') and sign[1] in OLD_GLYPHS:
            sign = sign[1]
        elif sign.startswith('"') or (not equation and sign.isascii()):
            continue
        following = value[mark.end():] + after
        labels = VERTICES.match(following)
        if not labels:
            continue
        if sign in AMBIGUOUS and not (GEOMETRY_BEFORE.search(before + value[:mark.start()])
                                     or GEOMETRY_AFTER.match(following[labels.end():])):
            continue
        yield mark.span()


def normalize_triangle_symbol(script):
    """Replace only the triangle prefix, preserving vertices, styles and delimiters."""
    for start, stop in reversed(list(symbol_spans(script))):
        script = script[:start] + TRIANGLE_SYMBOL + script[stop:]
    return script


def inline_groups(paragraph):
    """Keep adjacent text and equations together, respecting controls inside text runs."""
    group = []
    for item in paragraph.iterfind('./{*}run/*'):
        kind = item.tag.rsplit('}', 1)[-1]
        if kind == 'equation':
            script = item.find('./{*}script')
            if script is not None and script.text:
                group.append((script, 'text', True))
                continue
        if kind == 't':
            if item.text:
                group.append((item, 'text', False))
            for control in item:
                if group:
                    yield group
                group = [(control, 'tail', False)] if control.tail else []
            continue
        if group:
            yield group
        group = []
    if group:
        yield group


def triangle_text_edits(paragraph):
    """Yield (node, XML text field, new value) for body and split-object notation."""
    for group in inline_groups(paragraph):
        if not any(MARK.search(getattr(node, field)) for node, field, _ in group):
            continue
        pieces = []
        offsets = []
        length = 0
        previous_equation = False
        for node, field, equation in group:
            if pieces and (previous_equation or equation):
                pieces.append(' ')  # Independently parsed objects have a token boundary.
                length += 1
            value = getattr(node, field)
            offsets.append(length)
            pieces.append(value)
            length += len(value)
            previous_equation = equation
        line = ''.join(pieces)
        for (node, field, equation), offset in zip(group, offsets):
            value = getattr(node, field)
            standalone = set(symbol_spans(value)) if equation else set()
            combined = symbol_spans(value, before=line[:offset], after=line[offset + len(value):], equation=equation)
            spans = [span for span in combined if span not in standalone]
            if spans:
                for start, stop in reversed(spans):
                    value = value[:start] + TRIANGLE_SYMBOL + value[stop:]
                yield node, field, value


def audit_triangle_text(path):
    for section, body in hwpx_sections(path):
        for paragraph in body.iterfind('.//{*}p'):
            for node, field, _ in triangle_text_edits(paragraph):
                yield section, paragraph.get('id', ''), TRIANGLE_RULE, getattr(node, field)
