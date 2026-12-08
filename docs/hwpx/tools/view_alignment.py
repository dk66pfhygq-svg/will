"""Measure hanging continuation starts inside recognizable printed 〈보기〉 boxes."""

from collections import defaultdict
import re

import fitz

from print_line_flow import line_images, owner_for_line, printed_body
from proof_followup import EDGE_TOLERANCE_PT, vector_geometry


VIEW_TITLE = re.compile(r"(?:〈보기〉|<보기>|\[보기\]|⟨보기⟩)")
ITEM = re.compile(r"([ㄱㄴㄷㄹㅁ])[.．]")
ALIGNMENT_PT = 2.0


def view_frames(page, lines):
    """Match a title above a closed-bottom box with identifiable side borders."""
    horizontal, vertical, _ = vector_geometry(page.get_drawings())
    for title in lines:
        if not VIEW_TITLE.fullmatch(re.sub(r"\s+", "", title.text)):
            continue
        side_y = title.bounds.y0 - 10, title.bounds.y1 + 2
        left = [(x, top, bottom) for x, top, bottom in vertical
                if x < title.bounds.x0 - 4 and side_y[0] <= top <= side_y[1] and bottom - top >= 25]
        right = [(x, top, bottom) for x, top, bottom in vertical
                 if x > title.bounds.x1 + 4 and side_y[0] <= top <= side_y[1] and bottom - top >= 25]
        frames = []
        for x0, y0, y1 in left:
            for x1, top, bottom in right:
                if max(abs(y0 - top), abs(y1 - bottom)) > EDGE_TOLERANCE_PT:
                    continue
                if any(max(abs(y1 - y), abs(x0 - a), abs(x1 - b)) <= EDGE_TOLERANCE_PT
                       for y, a, b in horizontal):
                    frames.append(fitz.Rect(x0, y0, x1, y1))
        if len(frames) == 1:
            yield title, frames[0]


def labeled_lanes(rows, frame):
    marks = []
    for line in rows:
        for match in ITEM.finditer(line.text):
            x0, _ = line.glyph_spans[match.start()]
            _, x1 = line.glyph_spans[match.end() - 1]
            if frame.x0 < x0 < x1 < frame.x1:
                marks.append((match[1], x0, x1, line))
    if not 2 <= len(marks) <= 5 or len({mark[0] for mark in marks}) != len(marks):
        return []
    minimum = min(mark[1] for mark in marks)
    if minimum - frame.x0 > 20:
        return []
    lanes = []
    for mark in sorted(marks, key=lambda mark: mark[1]):
        if not lanes or mark[1] - lanes[-1][0][1] > ALIGNMENT_PT:
            lanes.append([])
        lanes[-1].append(mark)
    if len(lanes) > 2 or (len(lanes) == 2 and lanes[1][0][1] - minimum < frame.width * 0.25):
        return []
    lanes = [sorted(lane, key=lambda mark: mark[3].baseline) for lane in lanes]
    if "".join(mark[0] for lane in lanes for mark in lane) != "ㄱㄴㄷㄹㅁ"[:len(marks)]:
        return []
    return lanes


def content_left(line, images, axis, x0, x1):
    text = (span[0] for character, span in zip(line.text, line.glyph_spans)
            if character.strip() and x0 <= span[0] < x1)
    formulas = (box.x0 for box in line_images(line, images, axis) if x0 <= box.x0 < x1)
    return min((*text, *formulas), default=None)


def equation_only_lines(equations, rows, frame, x0, x1):
    unmatched = []
    for eq in equations:
        if not (baseline := eq.get("base_line")) or not str(baseline).isdigit():
            continue
        box = fitz.Rect(eq["bbox"])
        if box not in frame or not x0 <= box.x0 < x1:
            continue
        baseline = box.y0 + box.height * int(baseline) / 100
        if not any(abs(baseline - line.baseline) <= ALIGNMENT_PT
                   and any(x0 <= span[0] < x1 for span in line.glyph_spans) for line in rows):
            unmatched.append((baseline, box.x0))
    row = None
    for y, x in sorted(unmatched):
        if row is None or y - row[0] > ALIGNMENT_PT:
            if row is not None:
                yield row
            row = y, x
        else:
            row = row[0], min(row[1], x)
    if row is not None:
        yield row


def review_view_page(page, equations=()):
    lines, questions, rendered_images, axis = printed_body(page)
    images = [fitz.Rect(eq["bbox"]) for eq in equations]
    findings = []
    for title, frame in view_frames(page, lines):
        if any(box in frame and box not in images for box in rendered_images):
            continue  # A missing formula correspondence can shift the apparent text start.
        owner = owner_for_line(questions, title)
        rows = [line for line in lines if line.column == title.column
                and title.baseline < line.baseline < frame.y1
                and line.bounds.x0 < frame.x1 and line.bounds.x1 > frame.x0]
        lanes = labeled_lanes(rows, frame)
        for lane_index, lane in enumerate(lanes):
            x0 = frame.x0 if lane_index == 0 else lane[0][1] - 1
            x1 = lanes[lane_index + 1][0][1] - 1 if lane_index + 1 < len(lanes) else frame.x1
            formulas = list(equation_only_lines(equations, rows, frame, x0, x1))
            reference = None
            for index, (marker, _, mark_right, leader) in enumerate(lane):
                next_y = lane[index + 1][3].baseline if index + 1 < len(lane) else frame.y1
                expected = content_left(leader, images, axis, mark_right + 0.15, x1)
                if expected is None:
                    continue
                if reference is None:
                    reference = (marker, expected)
                elif abs(expected - reference[1]) > ALIGNMENT_PT:
                    findings.append(dict(page=page.number + 1, question=owner, item=marker,
                                         issue="view_item_start_misaligned", reference_item=reference[0],
                                         expected_x_pt=round(reference[1], 2), actual_x_pt=round(expected, 2),
                                         baseline_pt=round(leader.baseline, 2), text=leader.text,
                                         message="〈보기〉의 같은 열 항목은 본문 첫 글줄의 시작선을 맞추세요."))
                following = [(line.baseline, content_left(line, images, axis, x0, x1), line.text)
                             for line in rows if leader.baseline < line.baseline < next_y]
                for y, x in formulas:
                    if leader.baseline < y < next_y and not any(abs(y - row_y) <= ALIGNMENT_PT and row_x is not None
                                                                for row_y, row_x, _ in following):
                        following.append((y, x, ""))
                for y, observed, text in following:
                    if observed is None or abs(observed - expected) <= ALIGNMENT_PT:
                        continue
                    findings.append(dict(page=page.number + 1, question=owner,
                                         issue="view_body_start_misaligned", item=marker,
                                         expected_x_pt=round(expected, 2), actual_x_pt=round(observed, 2),
                                         baseline_pt=round(y, 2), text=text,
                                         message="〈보기〉의 이어지는 줄을 해당 항목 본문의 시작선에 맞추세요."))
    return findings


def audit_view_alignment(document, equations=()):
    by_page = defaultdict(list)
    for equation in equations:
        by_page[equation["page"]].append(equation)
    return [finding for page in document for finding in review_view_page(page, by_page[page.number + 1])]
