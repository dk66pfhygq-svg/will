#!/usr/bin/env python3
"""Compare a Hancom problem-sheet PDF with an independently checked inventory.

Supply JSON with a questions array or ordered mapping. Each entry has section,
question, score (null for unscored), and options (circled markers in order).
For questions kept in one column, single_column records the source page,
source column and the locally approved line_spacing. See single_column.py.
Optional section_order specifies a required order of whole sections. Optional
page_layout overrides use physical page numbers as keys. Each override can
specify section and/or regions (PDF point rectangles in reading order).
"""

import argparse
from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import groupby
import json
from math import isfinite
from pathlib import Path
import re

import fitz

from choice_layout import MARKERS, is_compact_choice_grid
from proof_followup import vector_geometry
from score_notation import SCORE, score_value
from single_column import column_plan


QUESTION = re.compile(r"^\s*([0-9]+)\.(?![0-9])")
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
OPTION = re.compile(f"[{CIRCLED}]")
MIN_HEADING_SIZE = 12.0
BASELINE_TOLERANCE = 2.0


@dataclass(frozen=True)
class Line:
    text: str
    box: fitz.Rect
    baseline: float
    size: float

    def heading(self):
        match = QUESTION.match(self.text)
        if match and self.size >= MIN_HEADING_SIZE:
            return int(match[1])
        return None


def read_lines(page):
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    result = []
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            spans = line["spans"]
            text = "".join(span["text"] for span in spans)
            if text.strip():
                result.append(Line(text, fitz.Rect(line["bbox"]), spans[0]["origin"][1], spans[0]["size"]))
    return result


def expected_records(expected):
    raw = expected.get("questions")
    if isinstance(raw, dict):
        raw = list(raw.values())
    if not isinstance(raw, list) or not raw:
        raise ValueError("questions must be a nonempty array or ordered mapping")
    result = []
    for index, row in enumerate(raw, 1):
        required = {"section", "question", "score", "options"}
        if not isinstance(row, dict) or not required <= row.keys():
            raise ValueError(f"questions entry {index} requires {sorted(required)}")
        section, number, score, options = (row[k] for k in ("section", "question", "score", "options"))
        if (not isinstance(section, str) or type(number) is not int or number < 1
                or (score is not None and (type(score) not in (int, float) or not isfinite(score) or score < 0))
                or not isinstance(options, str) or any(c not in CIRCLED for c in options)):
            raise ValueError(f"invalid question, section, score or circled options in entry {index}")
        record = dict(section=section, question=number, score=score, options=options)
        if "single_column" in row:
            record["single_column"] = column_plan(row)
        result.append(record)
    return result


def automatic_regions(page, lines):
    horizontal, vertical, _ = vector_geometry(page.get_drawings())
    width, height = page.rect.width, page.rect.height
    bars = sorted(line for line in horizontal if line[2] - line[1] >= width * 0.75)
    top = [bar for bar in bars if page.rect.y0 <= bar[0] <= height * 0.2]
    bottom = [bar for bar in bars if height * 0.65 <= bar[0] <= page.rect.y1]
    if not top or not bottom:
        return [], "unknown"
    top_y, left, right = top[-1]
    bottom_y, _, _ = bottom[-1]
    axes = [x for x, y0, y1 in vertical
            if abs(x - page.rect.x0 - width / 2) <= width * 0.08
            and y0 <= top_y + height * 0.12 and abs(y1 - bottom_y) <= 1.0]
    if axes:
        axis = min(axes, key=lambda x: abs(x - page.rect.x0 - width / 2))
        return [fitz.Rect(left - 1, top_y, axis, bottom_y),
                fitz.Rect(axis, top_y, right + 1, bottom_y)], "divider"
    single = fitz.Rect(left - 1, top_y, right + 1, bottom_y)
    starts = [line.box.x0 for line in lines
              if line.heading() is not None and line_origin(line) in single]
    if starts and max(starts) - min(starts) > 16:
        return [], "unknown"
    return [single], "full_width"


def explicit_regions(page, configured):
    if not isinstance(configured, list) or not configured:
        raise ValueError(f"page {page.number + 1}: regions must be a nonempty array")
    regions = []
    for coordinates in configured:
        if (not isinstance(coordinates, list) or len(coordinates) != 4
                or any(type(value) not in (int, float) or not isfinite(value) for value in coordinates)):
            raise ValueError(f"page {page.number + 1}: expected four coordinates per region")
        region = fitz.Rect(*coordinates)
        if region.is_empty or region.is_infinite or region not in page.rect:
            raise ValueError(f"page {page.number + 1}: region lies outside the PDF page or is empty")
        if any(region.intersects(other) for other in regions):
            raise ValueError(f"page {page.number + 1}: reading regions overlap")
        regions.append(region)
    return regions


def line_origin(line):
    return fitz.Point(line.box.x0, line.baseline)


def visual_lines(lines):
    """Group small baseline variations before sorting one visual row by x."""
    row = []
    for line in sorted(lines, key=lambda item: (item.baseline, item.box.x0)):
        if row and line.baseline - row[0].baseline > BASELINE_TOLERANCE:
            yield from sorted(row, key=lambda item: item.box.x0)
            row = []
        row.append(line)
    yield from sorted(row, key=lambda item: item.box.x0)


def page_section(lines, regions, sections):
    if len(sections) == 1:
        return sections[0]
    start = min(zone.y0 for zone in regions)
    headers = [line.text.strip() for line in lines if line.box.y1 < start]
    found = [section for section in sections if section and any(
        text == section or re.search(rf"[·・|]\s*{re.escape(section)}$", text) for text in headers)]
    return found[0] if len(found) == 1 else None


def report_location(page, region, line):
    return dict(page=page, region=region, bbox_pt=[round(value, 2) for value in line.box])


def matches_compact_options(wanted, observed):
    if wanted != MARKERS or sorted(observed["options"]) != list(MARKERS):
        return False
    locations = observed["option_locations"]
    if len({(where["page"], where["region"]) for where in locations}) != 1:
        return False
    boxes = (where["bbox_pt"] for where in locations)
    points = [(marker, box[0], (box[1] + box[3]) / 2)
              for marker, box in zip(observed["options"], boxes, strict=True)]
    return is_compact_choice_grid(points)


def read_observed(document, sections, page_layout, issues, *, single_columns=()):
    observed, page_reports = [], []
    active = None
    for page in document:
        page_no = page.number + 1
        configured = page_layout.get(str(page_no), {})
        lines = read_lines(page)
        if "regions" in configured:
            regions, basis = explicit_regions(page, configured["regions"]), "explicit"
        else:
            regions, basis = automatic_regions(page, lines)
        section = configured.get("section")
        if section is None and regions:
            section = page_section(lines, regions, sections)
        page_reports.append(dict(page=page_no, section=section, reading_basis=basis,
                                 question_count=0))
        body = [line for line in lines if any(line_origin(line) in region for region in regions)]
        if not lines or not regions or not body or section is None:
            issue = ("text_unavailable" if not lines or (regions and not body) else
                     "reading_order_unconfirmed" if not regions else "section_unconfirmed")
            issues.append(dict(issue=issue, severity="review", page=page_no))
            active = None
            continue
        if active is not None and active["section"] != section:
            active = None
        for region_no, region in enumerate(regions, 1):
            region_lines = list(visual_lines([line for line in body if line_origin(line) in region]))
            if (active is not None and (active["section"], active["question"]) in single_columns
                    and "continuation" not in active):
                # Formula-only or diagram-only tails may have no PDF text.
                next_top = next((line.box.y0 for line in region_lines if line.heading() is not None), region.y1)
                for image in page.get_image_info():
                    rect = fitz.Rect(image["bbox"])
                    if rect in region and rect.y1 < next_top:
                        active["continuation"] = dict(page=page_no, region=region_no,
                                                      bbox_pt=list(rect), kind="image")
                        break
            for line in region_lines:
                where = report_location(page_no, region_no, line)
                number = line.heading()
                if number is not None:
                    active = dict(section=section, question=number, scores=[], options="",
                                  score_locations=[], option_locations=[], **where)
                    observed.append(active)
                    page_reports[-1]["question_count"] += 1
                if (active is not None and (active["section"], active["question"]) in single_columns
                        and (active["page"], active["region"]) != (page_no, region_no)):
                    active.setdefault("continuation", where)
                scores = [score_value(score) for score in SCORE.findall(line.text)]
                options = "".join(OPTION.findall(line.text)) if OPTION.match(line.text.lstrip()) else ""
                if not scores and not options:
                    continue
                if active is None:
                    issues.append(dict(issue="unassigned_markers", severity="review",
                                       scores=scores, options=options, **where))
                    continue
                active["scores"].extend(scores)
                active["options"] += options
                active["score_locations"].extend([where] * len(scores))
                active["option_locations"].extend([where] * len(options))
    return observed, page_reports


def compare(document, expected):
    """Audit numbering, scores, and option markers, preserving observed locations."""
    if not isinstance(expected, dict):
        raise ValueError("expected inventory must be a JSON object")
    records = expected_records(expected)
    sections = list(dict.fromkeys(row["section"] for row in records))
    section_order = expected.get("section_order")
    if section_order is not None and (not isinstance(section_order, list)
            or any(not isinstance(item, str) for item in section_order)
            or sorted(section_order) != sorted(sections)):
        raise ValueError("section_order must list every expected section exactly once")
    page_layout = expected.get("page_layout", {})
    if not isinstance(page_layout, dict) or any(
        not isinstance(key, str) or not key.isdigit() or key != str(int(key))
        or not 1 <= int(key) <= len(document) or not isinstance(value, dict)
        or ("section" in value and value["section"] not in sections)
        for key, value in page_layout.items()
    ):
        raise ValueError("page_layout must use valid physical page numbers and expected section names")
    issues = []
    single_columns = {(r["section"], r["question"]) for r in records if "single_column" in r}
    observed, pages = read_observed(document, sections, page_layout, issues, single_columns=single_columns)

    for section in sections:
        wanted = [r["question"] for r in records if r["section"] == section]
        found = [r["question"] for r in observed if r["section"] == section]
        if wanted != found:
            issues.append(dict(issue="question_order", severity="fail", section=section,
                               expected=wanted, observed=found))
    found_sections = [name for name, _ in groupby(row["section"] for row in observed)]
    if section_order is not None and found_sections != section_order:
        issues.append(dict(issue="section_order", severity="fail",
                           expected=section_order, observed=found_sections))

    pending = defaultdict(deque)
    for record in observed:
        pending[(record["section"], record["question"])].append(record)
    for record in records:
        section, number = record["section"], record["question"]
        match = pending[(section, number)]
        if not match:
            issues.append(dict(issue="missing_question", severity="fail",
                               section=section, question=number))
            continue
        actual = match.popleft()
        location = {key: actual[key] for key in ("section", "question", "page", "region", "bbox_pt")}
        if "single_column" in record:
            actual["single_column"] = record["single_column"]
            if "continuation" in actual:
                issues.append(dict(issue="single_column_split", severity="fail", **location,
                                   continuation=actual["continuation"],
                                   message="한 단에 놓을 문항의 일부가 다음 단이나 쪽으로 넘어갔습니다."))
            if pages[actual["page"] - 1]["reading_basis"] == "full_width":
                issues.append(dict(issue="single_column_unconfirmed", severity="review", **location,
                                   message="문항과 중앙 구분선의 위치를 확인하세요."))
        score = [] if record["score"] is None else [record["score"]]
        if actual["scores"] != score:
            issues.append(dict(issue="score", severity="fail", expected=score,
                               observed=actual["scores"], **location))
        if actual["options"] != record["options"] and not matches_compact_options(record["options"], actual):
            issues.append(dict(issue="option_markers", severity="fail", expected=record["options"],
                               observed=actual["options"], **location))
    for remaining in pending.values():
        for row in remaining:
            issues.append(dict(issue="unexpected_question", severity="fail", **row))

    severity = {issue["severity"] for issue in issues}
    status = "review" if "review" in severity else "fail" if severity else "pass"
    return dict(status=status, issues=issues, observed=observed, pages=pages,
                counts=dict(expected=len(records), observed=len(observed)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, help="problem sheet exported as PDF by Hancom")
    parser.add_argument("--expected", type=Path, required=True, help="independently checked question inventory")
    args = parser.parse_args()
    try:
        expected = json.loads(args.expected.read_text(encoding="utf-8-sig"))
        with fitz.open(args.pdf) as document:
            if not document.is_pdf or document.needs_pass:
                raise ValueError("expected a readable PDF")
            report = compare(document, expected)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    report["file"] = str(args.pdf)
    report["expected_file"] = str(args.expected)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["status"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
