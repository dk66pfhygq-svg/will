"""Measure visible space between a Hancom equation and its attached Korean particle."""

from collections import defaultdict
import re

import fitz


ATTACHED_WORDS = frozenset("""
가 이 은 는 을 를 의 에 에서 에서는 에서도 에만 에는 와 과 로 으로 로는 으로는
도 만 보다 부터 까지 만큼 처럼 마다 이다 이고 이며 이면 이라 이라고 이라는 이라면
이라서 이므로 일 인 인데 이어야 라 라고 라는
""".split())
WRAPPED_PARTICLES = frozenset("가 이 은 는 을 를 의 에 에서 와 과 로 으로 도 만 부터 까지".split())
INK_SCALE = 6
INK_MASK = bytes(int(value < 150) for value in range(256))
REVIEW_GAP_PT = 6.0
ROW_TOLERANCE_PT = 0.3
OBJECT_OVERHANG_PT = 0.8
MAX_ADJACENT_DISTANCE_PT = 9.0


def attachment(text, script):
    if not isinstance(text, str) or not (word := re.match(r"[가-힣]+", text)):
        return None
    if word[0] not in ATTACHED_WORDS:
        return None
    # A lone italic C or Z has an explicit fixed-width-space convention.
    if re.fullmatch(r"(?:it\s+)?[CZ]", script.strip().strip("{}").strip()):
        return None
    if re.search(r'"\s*"[\s`{}]*$', script):
        return None
    return word[0]


def glyph_rows(page):
    glyphs = [char for block in page.get_text("rawdict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]
              for line in block.get("lines", []) for span in line["spans"]
              for char in span["chars"] if char["c"].strip()]
    rows = []
    for glyph in sorted(glyphs, key=lambda char: char["origin"][1]):
        y = glyph["origin"][1]
        if not rows or y - rows[-1][0] > ROW_TOLERANCE_PT:
            rows.append((y, []))
        rows[-1][1].append(glyph)
    for _, row in rows:
        row.sort(key=lambda char: char["bbox"][0])
    return rows


def baseline_matches(y, box, ratio):
    if isinstance(ratio, str) and ratio.isdecimal():
        ratio = int(ratio)
    if isinstance(ratio, (int, float)) and 0 < ratio <= 100:
        expected_y = box.y0 + box.height * ratio / 100
        return abs(y - expected_y) <= max(0.9, box.height * 0.012)
    return box.y0 + box.height * 0.35 <= y <= box.y1 + 0.6


def adjacent_particle(rows, images, box, following, particle, ratio):
    expected = "".join(following.split())[:8]
    matches = []
    for y, row in rows:
        if not baseline_matches(y, box, ratio):
            continue
        # Hancom prints equations and embedded figures as images. Text beyond
        # an intervening image is not the text adjacent to this equation.
        next_image_x = min((image.x0 for image in images
                            if image.x0 >= box.x1 - OBJECT_OVERHANG_PT
                            and image.y0 <= y - 2.5 <= image.y1), default=float("inf"))
        nearby = [glyph for glyph in row
                  if box.x1 - OBJECT_OVERHANG_PT <= glyph["bbox"][0] < next_image_x]
        if not nearby or nearby[0]["bbox"][0] - box.x1 > MAX_ADJACENT_DISTANCE_PT:
            continue
        actual = ""
        prior_right = nearby[0]["bbox"][0]
        for glyph in nearby:
            if glyph["bbox"][0] - prior_right > MAX_ADJACENT_DISTANCE_PT:
                break
            actual += glyph["c"]
            prior_right = glyph["bbox"][2]
            if len(actual) >= len(expected):
                break
        if actual.startswith(particle) and expected.startswith(actual):
            matches.append((y, fitz.Rect(nearby[0]["bbox"])))
    return matches[0] if len(matches) == 1 else None


def ink_edge(page, box, *, right):
    pixmap = page.get_pixmap(matrix=fitz.Matrix(INK_SCALE, INK_SCALE), clip=box,
                             colorspace=fitz.csGRAY)
    pixels = pixmap.samples.translate(INK_MASK)
    rows = [pixels[offset:offset + pixmap.width]
            for offset in range(0, len(pixels), pixmap.stride)]
    indices = [row.rfind(b"\x01") if right else row.find(b"\x01") for row in rows]
    lit = [index for index in indices if index >= 0]
    if not lit:
        return None
    edge = max(lit) + 1 if right else min(lit)
    return (pixmap.x + edge) / INK_SCALE


def audit_equation_prose(document, equations):
    """Return review evidence for physically wide same-line particle gaps.

    Equations map verified printed image boxes to one-based pages and provide
    the exact HWPX text immediately after each equation in the same paragraph.
    Unmatched or ambiguous PDF text provides no measurement.
    """
    by_page = defaultdict(list)
    for equation in equations:
        script = equation.get("script") or ""
        following = equation.get("following_text")
        particle = attachment(following, script)
        page_number = equation.get("page")
        if particle and isinstance(page_number, int) and 1 <= page_number <= len(document):
            by_page[page_number].append((equation, following, particle))

    findings = []
    for page_number, entries in sorted(by_page.items()):
        page = document[page_number - 1]
        if page.rotation:
            continue
        rows = glyph_rows(page)
        images = [fitz.Rect(item["bbox"]) for item in page.get_image_info()]
        for equation, following, particle in entries:
            box = fitz.Rect(equation["bbox"])
            if box.is_empty or not page.rect.contains(box):
                continue
            match = adjacent_particle(rows, images, box, following, particle, equation.get("base_line"))
            if match is None:
                continue
            baseline, glyph = match
            equation_right = ink_edge(page, box, right=True)
            particle_left = ink_edge(page, glyph, right=False)
            if equation_right is None or particle_left is None:
                continue
            gap = round(particle_left - equation_right, 2)
            if gap > REVIEW_GAP_PT:
                findings.append(dict(
                    issue="equation_particle_gap", page=page_number, question=equation.get("question"),
                    section=equation.get("section"), equation_id=equation.get("equation_id"),
                    xref=equation.get("xref"), script=equation["script"], particle=particle,
                    following_text=following, baseline_pt=round(baseline, 2),
                    equation_bbox_pt=[round(point, 2) for point in box],
                    equation_right_ink_pt=round(equation_right, 2),
                    particle_left_ink_pt=round(particle_left, 2), gap_pt=gap,
                ))
    return findings


def audit_wrapped_particles(document, equations):
    """Find attached particles starting the next physical row after an equation."""
    from print_line_flow import adjacent_image, printed_body

    by_page = defaultdict(list)
    for equation in equations:
        following = equation.get("following_text")
        particle = attachment(following, equation["script"])
        baseline = equation.get("base_line")
        if (particle in WRAPPED_PARTICLES and re.fullmatch(r"[가-힣]+\s*", following)
                and isinstance(baseline, str) and baseline.isdecimal() and 0 < int(baseline) <= 100):
            by_page[equation["page"]].append((equation, particle))
    findings = []
    for number, entries in sorted(by_page.items()):
        lines, _, images, axis = printed_body(document[number - 1])
        for equation, particle in entries:
            box = fitz.Rect(equation["bbox"])
            column = int(axis is not None and box.x0 > axis)
            for prior, line in zip(lines, lines[1:]):
                if prior.column != column or line.column != column:
                    continue
                if not baseline_matches(prior.baseline, box, equation["base_line"]):
                    continue
                if (not 0 < line.baseline - prior.baseline <= line.size * 3
                        or prior.bounds.x1 > box.x0 + 0.8
                        or not re.match(rf"{particle}(?=\s|$)", line.text)
                        or adjacent_image(line, images, axis, before=True)):
                    continue
                if any(box.x1 <= image.x0 <= box.x1 + line.size * 1.5
                       and image.y0 <= prior.baseline - 2.5 <= image.y1 for image in images):
                    continue
                findings.append(dict(issue="equation_particle_wrapped", page=number, section=equation["section"],
                                     question=equation["question"], equation_id=equation["equation_id"],
                                     script=equation["script"], text=line.text, particle=particle,
                                     baseline_pt=round(line.baseline, 2)))
    return findings
