#!/usr/bin/env python3
"""Review split fill-in proof questions in a two-column Hancom output PDF."""

import argparse
import json
from pathlib import Path
import re

import fitz

from score_notation import SCORE


BOX_LABEL = re.compile(r"\(([가-힣])\)")
FOLLOWUP = re.compile(r"위(?:의)?\(([가-힣])\).{0,40}?알맞")
QUESTION = re.compile(r"^(\d{1,2})\.(?!\d)")
EDGE_TOLERANCE_PT = 0.75
BODY_LINE_PT = 11 * 1.8
KEEP_TWO_COLUMNS = "keep_two_columns"


def vector_geometry(drawings):
    horizontal, vertical, rectangles = set(), set(), []
    for drawing in drawings:
        if drawing["type"] == "f":
            continue
        for item in drawing["items"]:
            if item[0] == "l":
                segments = [(item[1], item[2])]
            elif item[0] in ("re", "qu"):
                rect = item[1] if item[0] == "re" else item[1].rect
                if item[0] == "qu" and {tuple(p) for p in item[1]} != {
                    tuple(p) for p in (rect.tl, rect.tr, rect.bl, rect.br)
                }:
                    continue
                if 12 <= rect.width <= 55 and 10 <= rect.height <= 30:
                    rectangles.append(rect)
                segments = [(rect.tl, rect.tr), (rect.bl, rect.br),
                            (rect.tl, rect.bl), (rect.tr, rect.br)]
            else:
                continue
            for start, end in segments:
                if abs(start.y - end.y) <= 0.1 and abs(start.x - end.x) > 1:
                    horizontal.add((start.y, *sorted((start.x, end.x))))
                if abs(start.x - end.x) <= 0.1 and abs(start.y - end.y) > 1:
                    vertical.add((start.x, *sorted((start.y, end.y))))
    return horizontal, vertical, rectangles


def proof_frames(horizontal, vertical, zone):
    edges = sorted((y, x0, x1) for y, x0, x1 in horizontal
                   if zone.y0 <= y <= zone.y1 and zone.x0 <= x0 < x1 <= zone.x1
                   and x1 - x0 >= zone.width * 0.7)
    for y0, x0, x1 in edges:
        for y1, bottom_x0, bottom_x1 in edges:
            if (y1 - y0 < 36 or abs(x0 - bottom_x0) > EDGE_TOLERANCE_PT
                    or abs(x1 - bottom_x1) > EDGE_TOLERANCE_PT):
                continue
            if all(any(abs(x - side) <= EDGE_TOLERANCE_PT
                       and abs(top - y0) <= EDGE_TOLERANCE_PT
                       and abs(bottom - y1) <= EDGE_TOLERANCE_PT
                       for x, top, bottom in vertical) for side in (x0, x1)):
                yield fitz.Rect(x0, y0, x1, y1)


def printed_lines(page):
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    lines = [(fitz.Rect(line["bbox"]), line["spans"])
             for block in page.get_text("dict", flags=flags)["blocks"]
             for line in block["lines"]]
    # Sort the text fragments on each baseline left to right around inline math.
    return sorted(lines, key=lambda line: (round(line[1][0]["origin"][1], 1), line[0].x0))


def question_number(spans):
    first = spans[0]
    if first["size"] >= 12 and (match := QUESTION.match(first["text"].strip())):
        return int(match[1])
    return None


def review_page(page, *, images=None, native_proofs=None):
    """Return the measured disposition of a recognizable split proof, if any."""
    drawings = page.get_drawings()
    horizontal, vertical, rectangles = vector_geometry(drawings)
    width, height = page.rect.width, page.rect.height
    axes = [(x, y0, y1) for x, y0, y1 in vertical
            if abs(x - width / 2) <= width * 0.04 and y1 - y0 >= height * 0.6]
    if not axes or not (rectangles or native_proofs):
        return None
    axis, top, axis_bottom = max(axes, key=lambda line: line[2] - line[1])
    footers = [(y, x0, x1) for y, x0, x1 in horizontal
               if abs(y - axis_bottom) <= EDGE_TOLERANCE_PT and x1 - x0 >= width * 0.8]
    if not footers:
        return None
    end, left_edge, right_edge = max(footers, key=lambda line: line[2] - line[1])
    left = fitz.Rect(left_edge - EDGE_TOLERANCE_PT, top, axis, end)
    right = fitz.Rect(axis, top, right_edge + EDGE_TOLERANCE_PT, end)
    lines = printed_lines(page)
    right_lines = [(rect, spans) for rect, spans in lines if right.contains(rect)]
    if not right_lines:
        return None
    next_question = next((rect.y0 for rect, spans in right_lines
                          if question_number(spans) is not None), end)
    tail = [(rect, spans) for rect, spans in right_lines if rect.y0 < next_question]
    text = re.sub(r"\s+", "", "".join(span["text"] for _, spans in tail for span in spans))
    followup = FOLLOWUP.match(text)
    if not followup or not SCORE.search(text):
        return None
    referenced = set(BOX_LABEL.findall(text[:followup.end()]))

    # Raster equations and vector objects can extend beyond the text line bounds.
    if images is None:
        images = page.get_image_info()
    graphics = [fitz.Rect(image["bbox"]) for image in images]
    for drawing in drawings:
        rect = fitz.Rect(drawing["rect"])
        if rect.is_empty:
            half_stroke = (drawing.get("width") or 0.1) / 2
            rect += (-half_stroke, -half_stroke, half_stroke, half_stroke)
        graphics.append(rect)
    graphics = [rect for rect in graphics if rect.x0 > left.x0 and rect.x1 < right.x1
                and rect.y0 > top and rect.y1 < end]
    tail_bounds = fitz.Rect(tail[0][0])
    for rect, _ in tail:
        tail_bounds |= rect
    for rect in graphics:
        if rect.intersects(right) and rect.y0 < next_question:
            tail_bounds |= rect

    for frame in sorted(proof_frames(horizontal, vertical, left), key=lambda rect: -rect.y1):
        left_headings = [(rect.y0, question_number(spans)) for rect, spans in lines
                         if left.contains(rect) and rect.y0 < frame.y0]
        question = next((n for _, n in reversed(left_headings) if n is not None), None)
        if question is None:
            continue
        labels = set()
        for rect in rectangles:
            if frame.contains(rect):
                label = BOX_LABEL.fullmatch(re.sub(r"\s+", "", page.get_text(clip=rect)))
                if label:
                    labels.add(label[1])
        evidence = "vector_frames"
        if len(labels) < 2 or followup[1] not in labels:
            # Hancom can render BOX as part of an equation image, with no separate vector frame.
            package_labels = (native_proofs or {}).get(question, set())
            if len(referenced & package_labels) < 2 or followup[1] not in package_labels:
                continue
            evidence = "native_equations"
        occupied = [*(rect for rect, _ in lines), *graphics]
        if any(left.contains(rect) and rect.y1 > frame.y1 + EDGE_TOLERANCE_PT for rect in occupied):
            return None

        available = end - frame.y1
        remaining = available - tail_bounds.height
        right_start = tail[0][0].x0
        left_column_width = axis - (right_start - axis) - frame.x0
        same_width = (tail_bounds.x0 >= right_start - EDGE_TOLERANCE_PT
                      and tail_bounds.x1 - right_start <= left_column_width + EDGE_TOLERANCE_PT)
        if tail_bounds.y1 > next_question + EDGE_TOLERANCE_PT:
            status = "check_in_hancom"
        elif remaining < -EDGE_TOLERANCE_PT:
            status = KEEP_TWO_COLUMNS
        elif remaining >= BODY_LINE_PT and same_width:
            status = "review_same_column"
        else:
            status = "check_in_hancom"
        return dict(page=page.number + 1, question=question, status=status, blank_evidence=evidence,
                    available_pt=round(available, 2), followup_pt=round(tail_bounds.height, 2),
                    remaining_before_spacing_pt=round(remaining, 2))
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, nargs="+", help="PDF exported by Hancom")
    args = parser.parse_args()
    reports = []
    for path in args.pdf:
        try:
            with fitz.open(path) as document:
                if not document.is_pdf or document.needs_pass:
                    parser.error(f"{path}: expected a readable PDF")
                reviews = [review for page in document if (review := review_page(page)) is not None]
        except (OSError, RuntimeError, ValueError) as error:
            parser.error(f"{path}: {error}")
        reports.append(dict(file=str(path), reviews=reviews))
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return int(any(review["status"] != KEEP_TWO_COLUMNS
                   for report in reports for review in report["reviews"]))


if __name__ == "__main__":
    raise SystemExit(main())
