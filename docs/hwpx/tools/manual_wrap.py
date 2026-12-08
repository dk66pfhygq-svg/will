"""Find an explicit prose break with room for both printed pieces on one line."""

from collections import defaultdict
import re
from statistics import median
from zipfile import BadZipFile, ZipFile

from package_structure import PAR, package_parts, read_xml
from print_line_flow import line_images, owner_for_line, printed_body
from proof_followup import EDGE_TOLERANCE_PT, vector_geometry
from view_alignment import labeled_lanes, view_frames


FIT_TOLERANCE_PT = 0.5
MAX_COMPARISON_TRACKING = 0.03


def folded(text):
    return re.sub(r"\s+", "", text)


def manual_breaks(section):
    """Identify native explicit breaks in the middle of continuing prose."""
    for paragraph in section.iter(PAR + "p"):
        pieces = [""]
        for item in paragraph.findall(f"./{PAR}run/{PAR}t"):
            pieces[-1] += item.text or ""
            for child in item:
                if child.tag == PAR + "lineBreak":
                    pieces.append("")
                pieces[-1] += child.tail or ""
        for first, second in zip(pieces, pieces[1:]):
            before, after = folded(first), folded(second)
            if before and len(after) >= 2 and re.search("[가-힣]$", before):
                yield paragraph.get("id"), before, after


def hwp_manual_breaks(hwpx):
    try:
        with ZipFile(hwpx) as archive:
            problems = []
            xml = read_xml(archive, problems)
            package = package_parts(set(archive.namelist()), xml, problems)
            if package is None:
                return []
            return [item for name in package[2] for item in manual_breaks(xml[name])]
    except (OSError, BadZipFile, RuntimeError, ValueError):
        return []


def positioned_width(line, images, axis):
    boxes = [line.bounds, *line_images(line, images, axis)]
    return min(box.x0 for box in boxes), max(box.x1 for box in boxes)


def right_limit(lines, first, second, frames, vertical, geometry):
    for title, frame in frames:
        if (first.column == title.column and title.baseline < first.baseline < second.baseline < frame.y1
                and frame.x0 <= first.bounds.x0 < frame.x1):
            candidates = [line for line in lines if line.column == title.column
                          and title.baseline < line.baseline < frame.y1 and frame.x0 <= line.bounds.x0 < frame.x1]
            lanes = labeled_lanes(candidates, frame)
            if len(lanes) == 1:
                return frame.x1 - (lanes[0][0][1] - frame.x0)
            return None
    # Title-less condition/proof frames can intentionally set a formula on its own row.
    for x0, top, bottom in vertical:
        if x0 >= first.bounds.x0 or not (top < first.baseline < second.baseline < bottom):
            continue
        if any(x1 > max(first.bounds.x1, second.bounds.x1)
               and max(abs(top - a), abs(bottom - b)) <= EDGE_TOLERANCE_PT
               for x1, a, b in vertical):
            return None
    if not (header := geometry.get("header")):
        return None
    if first.column == 1:
        return header["end"]
    if not (divider := geometry.get("divider")):
        return None
    right_starts = [line.bounds.x0 for line in lines if line.column == 1 and line.size >= 12.9
                    and re.match(r"\d{1,3}\.", line.text)]
    return 2 * divider["position"] - min(right_starts) if right_starts else None


def candidates_on_page(page, declared, geometry):
    lines, questions, images, axis = printed_body(page)
    frames = list(view_frames(page, lines))
    _, vertical, _ = vector_geometry(page.get_drawings())
    for first, second in zip(lines, lines[1:]):
        if not (first.column == second.column and 0 < second.baseline - first.baseline <= 3 * first.size):
            continue
        first_text, second_text = folded(first.text), folded(second.text)
        if second_text not in declared or len(first_text) < 3:
            continue
        matches = [item for item in declared[second_text] if item[1].endswith(first_text)]
        if len(matches) != 1:
            continue
        question = owner_for_line(questions, first)
        if question is None or question != owner_for_line(questions, second):
            continue
        maximum = right_limit(lines, first, second, frames, vertical, geometry)
        if maximum is None:
            continue
        left, end = positioned_width(first, images, axis)
        following_start, following_end = positioned_width(second, images, axis)
        glyphs = [(character, x1 - x0) for line in (first, second)
                  for character, (x0, x1) in zip(line.text, line.glyph_spans) if x1 > x0]
        spaces = [width for character, width in glyphs if character.isspace()]
        if not spaces:
            continue
        required = end - left + median(spaces) + following_end - following_start
        available = maximum - left
        if available <= 0 or end > maximum + FIT_TOLERANCE_PT:
            continue
        overflow = required - available
        # Formula and image widths cannot be reduced by tracking normal text.
        text_width = sum(width for character, width in glyphs if not character.isspace())
        if overflow > FIT_TOLERANCE_PT + text_width * MAX_COMPARISON_TRACKING:
            continue
        change = max(0.0, overflow) / text_width if text_width else 0.0
        yield dict(page=page.number + 1, question=question, paragraph_id=matches[0][0],
                   issue="early_manual_wrap", baseline_pt=round(first.baseline, 2), text=first.text,
                   following_text=second.text, required_width_pt=round(required, 2),
                   available_width_pt=round(available, 2), estimated_tracking_pct=round(change * 100, 2),
                   message="앞줄의 가용 폭에서 수동 줄바꿈 없이 이어지는지 한컴으로 확인하세요.")


def audit_manual_wrap(document, hwpx, page_layout):
    declared = defaultdict(list)
    for record in hwp_manual_breaks(hwpx):
        declared[record[2]].append(record)
    if not declared:
        return []
    evidence = defaultdict(list)
    for page, geometry in zip(document, page_layout, strict=True):
        for finding in candidates_on_page(page, declared, geometry):
            evidence[finding["paragraph_id"], finding["text"], finding["following_text"]].append(finding)
    return [matches[0] for matches in evidence.values() if len(matches) == 1]
