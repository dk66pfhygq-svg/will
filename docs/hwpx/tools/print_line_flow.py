#!/usr/bin/env python3
"""Find visible line breaks that separate problem scores and prose in Hancom PDFs."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re

import fitz

from proof_followup import EDGE_TOLERANCE_PT, vector_geometry
from score_notation import SCORE, SCORE_HEAD, SCORE_TAIL


CONDITION = re.compile(r"\(\s*단\s*,\s*$")
ENDING = re.compile(r"(?:다|라|은|는|이|가|을|를|시오)[.?!。]\)?(?:\s*" + SCORE.pattern + r")?")
SINGLE_SYLLABLE_ENDING = re.compile(r"[가-힣][.。]")
QUESTION_ENDING_WITH_CONDITION = re.compile(r"(?:은|는)\?\s*\(\s*단\s*,.*\)\s*" + SCORE.pattern)
IMPERATIVE_ENDING = re.compile(r"오[.。]\s*" + SCORE.pattern)
CONNECTIVE = re.compile(r"고[,，]")
CONNECTIVE_FORMULA = re.compile(r"(고[,，](?:\s+숫자)?)\s*(?=\S)")
QUESTION = re.compile(r"(\d{1,3})\.")
BASELINE_TOLERANCE_PT = 0.28


@dataclass
class PrintLine:
    column: int
    baseline: float
    bounds: fitz.Rect
    text: str
    size: float
    glyph_spans: tuple[tuple[float, float], ...]


def printed_body(page, *, geometry=None):
    """Group PDF glyphs on each physical baseline, split by the actual column rule."""
    horizontal, vertical, _ = vector_geometry(page.get_drawings())
    width, height = page.rect.width, page.rect.height
    footers = [y for y, x0, x1 in horizontal
               if 0.8 * height <= y <= height and x1 - x0 >= width * 0.8]
    axes = [(x, y0, y1) for x, y0, y1 in vertical
            if abs(x - width / 2) <= width * 0.04 and y1 - y0 >= height * 0.6
            and any(abs(y1 - end) <= EDGE_TOLERANCE_PT for end in footers)]
    axis, top, bottom = max(axes, key=lambda v: v[2] - v[1], default=(None, 0, max(footers, default=height)))

    if axis is None and geometry and (divider := geometry.get("divider")):
        axis = divider["position"]
        top = divider.get("start", top)
        bottom = divider.get("end", bottom)

    columns = {0: [], 1: []}
    questions = {0: [], 1: []}
    for block in page.get_text("rawdict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
        for source_line in block.get("lines", []):
            for span in source_line["spans"]:
                chars = span["chars"]
                label = "".join(ch["c"] for ch in chars).strip()
                x, y = span["origin"]
                if abs(span["size"] - 13) < 0.1 and (m := QUESTION.fullmatch(label)):
                    questions[int(axis is not None and x > axis)].append((y, int(m[1])))
                for ch in chars:
                    x, y = ch["origin"]
                    if top - BASELINE_TOLERANCE_PT <= y < bottom:
                        col = int(axis is not None and x > axis)
                        columns[col].append((y, x, ch, span["size"]))

    lines = []
    for column, glyphs in columns.items():
        row = []
        baseline = None
        for entry in sorted(glyphs, key=lambda g: (g[0], g[1])):
            if baseline is None or entry[0] - baseline > BASELINE_TOLERANCE_PT:
                if row:
                    lines.append(make_line(column, baseline, row))
                row = []
                baseline = entry[0]
            row.append(entry)
        if row:
            lines.append(make_line(column, baseline, row))
        questions[column].sort()

    images = [fitz.Rect(image["bbox"]) for image in page.get_image_info()]
    return [line for line in lines if line.text], questions, images, axis


def make_line(column, baseline, row):
    chars = sorted(row, key=lambda glyph: glyph[1])
    bounds = fitz.Rect()
    for _, _, ch, _ in chars:
        if ch["c"].strip():
            bounds |= fitz.Rect(ch["bbox"])
    text = "".join(ch["c"] for _, _, ch, _ in chars)
    start, stop = len(text) - len(text.lstrip()), len(text.rstrip())
    spans = tuple((ch["bbox"][0], ch["bbox"][2]) for _, _, ch, _ in chars for _ in ch["c"])
    return PrintLine(column, baseline, bounds, text[start:stop], max(g[3] for g in chars), spans[start:stop])


def line_images(line, images, axis):
    math_axis = line.baseline - 0.23 * line.size
    for image in images:
        column = int(axis is not None and (image.x0 + image.x1) / 2 > axis)
        if column == line.column and image.y0 - 0.5 <= math_axis <= image.y1 + 0.5:
            yield image


def adjacent_image(line, images, axis, *, before):
    """An inline formula can complete a row even when PDF text extraction omits it."""
    for image in line_images(line, images, axis):
        gap = line.bounds.x0 - image.x1 if before else image.x0 - line.bounds.x1
        if -0.75 <= gap <= line.size * 1.5:
            return True
    return False


def connective_introduces_formula(line, images, axis):
    """Recognize a formula directly after 고, or its numeric label 숫자."""
    match = CONNECTIVE_FORMULA.match(line.text)
    if not match:
        return False
    left = line.glyph_spans[match.end(1) - 1][1]
    right = line.glyph_spans[match.end()][0]
    return any(left - 0.75 <= image.x0 < image.x1 <= right + 0.75
               for image in line_images(line, images, axis))


def short_ending(line, previous, images, axis):
    if previous is None:
        return False
    if previous.column != line.column or previous.baseline >= line.baseline:
        return False
    if line.baseline - previous.baseline > 3 * line.size:
        return False
    if not re.search(r"[가-힣]\s*$", previous.text):
        return False
    if (ENDING.fullmatch(line.text) or SINGLE_SYLLABLE_ENDING.fullmatch(line.text)
            or QUESTION_ENDING_WITH_CONDITION.fullmatch(line.text)):
        return True
    if IMPERATIVE_ENDING.fullmatch(line.text):
        return previous.text.endswith("시")
    return bool(CONNECTIVE.match(line.text)) and not connective_introduces_formula(line, images, axis)


def owner_for_line(questions, line):
    owners = [n for y, n in questions[line.column] if y <= line.baseline + BASELINE_TOLERANCE_PT]
    if owners:
        return owners[-1]
    if line.column == 1 and questions[0]:
        # The first right-column paragraph may be an unnumbered continuation.
        return questions[0][-1][1]
    return None


def review_page(page):
    """Report only visible patterns, with a physical page and snapped text baseline."""
    lines, questions, images, axis = printed_body(page)
    findings = []
    for index, line in enumerate(lines):
        prior = lines[index - 1] if index else None
        following = lines[index + 1] if index + 1 < len(lines) else None
        ending = SCORE_HEAD.search(line.text)
        start = SCORE_TAIL.match(following.text) if following and following.column == line.column else None
        if ending and start and SCORE.fullmatch(ending[0] + start[0]):
            issue = "split_score"
        elif SCORE.fullmatch(line.text) and not adjacent_image(line, images, axis, before=True):
            # A separate score cell can print a fraction of a point above or below ①.
            if any(other and other.column == line.column and other.text.startswith("①")
                   and abs(other.baseline - line.baseline) <= 2 and other.bounds.x0 < line.bounds.x0
                   for other in (prior, following)):
                continue
            issue = "isolated_score"
        elif CONDITION.search(line.text) and not adjacent_image(line, images, axis, before=False):
            issue = "orphan_condition_opener"
        elif short_ending(line, prior, images, axis) and not adjacent_image(line, images, axis, before=True):
            issue = "short_ending"
        else:
            continue
        finding = dict(page=page.number + 1, question=owner_for_line(questions, line), issue=issue,
                       baseline_pt=round(line.baseline, 2), text=line.text)
        if issue == "split_score":
            finding["following_text"] = following.text
        findings.append(finding)
    return findings


def audit_line_flow(document):
    return [finding for page in document for finding in review_page(page)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", nargs="+", type=Path, help="PDF exported by Hancom")
    reports = []
    for path in parser.parse_args().pdf:
        try:
            with fitz.open(path) as document:
                if not document.is_pdf or document.needs_pass:
                    parser.error(f"{path}: expected a readable PDF")
                reports.append(dict(file=str(path), findings=audit_line_flow(document)))
        except (OSError, RuntimeError, ValueError) as error:
            parser.error(f"{path}: {error}")
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return int(any(report["findings"] for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
