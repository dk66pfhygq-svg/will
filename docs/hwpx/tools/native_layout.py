#!/usr/bin/env python3
"""Measure page rules, body bounds and outside folios in a Hancom print PDF."""

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from statistics import median

import fitz

from proof_followup import printed_lines, vector_geometry


# These tolerances cover vector export rounding and thin printed rules.
EDGE_PT = 0.5
AXIS_PT = 0.15


@dataclass(frozen=True)
class Rule:
    position: float
    start: float
    end: float
    stroke: float
    gaps: tuple[float, ...] = ()

    @property
    def length(self):
        return self.end - self.start


def visible_color(color, limit):
    return color is not None and max(color) <= limit


def printed_strokes(drawings):
    """Return dark horizontal and vertical strokes, including thin fill bands."""
    horizontal, vertical = [], []
    for drawing in drawings:
        if visible_color(drawing.get("color"), 0.35):
            stroke = drawing.get("width") or 0
            across, down, _ = vector_geometry([drawing])
            horizontal.extend(Rule(*segment, stroke) for segment in across)
            vertical.extend(Rule(*segment, stroke) for segment in down)
        if drawing["type"] != "f" or not visible_color(drawing.get("fill"), 0.35):
            continue
        for tag, *parts in drawing["items"]:
            if tag != "re":
                continue
            rect = parts[0]
            if rect.width > 5 and 0 < rect.height <= 1.5:
                horizontal.append(Rule((rect.y0 + rect.y1) / 2, rect.x0, rect.x1, rect.height))
            if rect.height > 5 and 0 < rect.width <= 1.5:
                vertical.append(Rule((rect.x0 + rect.x1) / 2, rect.y0, rect.y1, rect.width))
    return horizontal, vertical


def joined_strokes(strokes):
    """Join collinear export fragments and retain any measurable discontinuity."""
    rows = []
    for item in sorted(strokes, key=lambda rule: rule.position):
        if not rows or item.position - rows[-1][0].position > AXIS_PT:
            rows.append([])
        rows[-1].append(item)
    joined = []
    for row in rows:
        # A thick border and a nearby thin rule can occupy the same axis. Use
        # the median stroke of distinct segments instead of counting duplicates.
        parts = sorted(set(row), key=lambda rule: (rule.start, rule.end, rule.stroke))
        first = parts[0]
        end = first.end
        gaps = []
        for part in parts[1:]:
            if part.start - end > EDGE_PT:
                gaps.append(part.start - end)
            end = max(end, part.end)
        stroke_weights = sorted(rule.stroke for rule in parts)
        joined.append(Rule(first.position, first.start, end,
                           stroke_weights[len(stroke_weights) // 2], tuple(gaps)))
    return joined


def page_rules(drawings, width, height, quick_answer_y=None):
    horizontal, vertical = printed_strokes(drawings)
    # Use broad search bands to discover the repeated page rules. Short cell
    # borders and figure axes should not be assigned a page-level role.
    wide = [rule for rule in joined_strokes(horizontal) if rule.length >= width * 0.65]
    header = min((rule for rule in wide if height * 0.025 <= rule.position <= height * 0.14),
                 key=lambda rule: rule.position, default=None)
    footer = max((rule for rule in wide if height * 0.79 <= rule.position <= height * 0.98),
                 key=lambda rule: rule.position, default=None)
    middle = (header.start + header.end) / 2 if header else width / 2
    center_strokes = [rule for rule in vertical if abs(rule.position - middle) <= width * 0.04]
    if quick_answer_y is not None:
        first_body_rule = min((rule.start for rule in center_strokes
                               if rule.length >= height * 0.22 and rule.start > quick_answer_y),
                              default=None)
        if first_body_rule is not None:
            table_end = max((rule.position for rule in wide
                             if quick_answer_y <= rule.position < first_body_rule), default=quick_answer_y)
            center_strokes = [rule for rule in center_strokes if rule.end > table_end + EDGE_PT]
    center = max((rule for rule in joined_strokes(center_strokes)
                  if rule.length >= height * 0.22
                  and rule.start >= (header.position - EDGE_PT if header else 0)),
                 key=lambda rule: rule.length, default=None)
    return header, center, footer


def number_line(text):
    value = "".join(text.split())
    return int(value) if re.fullmatch(r"[0-9]+", value) else None


def box_values(box):
    return [round(value, 3) for value in box]


def line_text(spans):
    return "".join(span["text"] for span in spans).strip()


def crosses(box, axis):
    return box.x0 < axis - EDGE_PT and box.x1 > axis + EDGE_PT


def vector_boxes(drawings, page_rect, axis, footer, header):
    for drawing in drawings:
        if not any(visible_color(drawing.get(key), 0.92) for key in ("color", "fill")):
            continue
        box = fitz.Rect(drawing["rect"])
        if box.width > page_rect.width * 0.96 and box.height > page_rect.height * 0.96:
            continue
        # Exclude the actual page frame, while retaining a figure, table or
        # visible stroke that extends into the body margins.
        if box.height <= AXIS_PT and any(
            abs(box.y0 - rule.position) <= AXIS_PT and
            box.x0 >= rule.start - EDGE_PT and box.x1 <= rule.end + EDGE_PT
            for rule in (header, footer) if rule
        ):
            continue
        if axis and box.width <= AXIS_PT and abs(box.x0 - axis.position) <= AXIS_PT:
            if box.y0 >= axis.start - EDGE_PT and box.y1 <= axis.end + EDGE_PT:
                continue
        yield box


def body_graphics(page, drawings, header, center, footer):
    return [
        *(("image", fitz.Rect(data["bbox"])) for data in page.get_image_info()),
        *(("vector", box) for box in vector_boxes(drawings, page.rect, center, footer, header)),
    ]


def page_report(page, folio, kind, explicit_full_width):
    problems, reviews = [], []

    def issue(code, **evidence):
        problems.append({"page": page.number + 1, "code": code, **evidence})

    def review(code, **evidence):
        reviews.append({"page": page.number + 1, "code": code, **evidence})

    if kind == "exam" and explicit_full_width:
        issue("exam_full_width_forbidden", declared_full_width=True)

    if page.rotation:
        review("rotated_page", rotation=page.rotation)
        return {"page": page.number + 1, "layout": "unclassified"}, problems, reviews

    width, height = page.rect.width, page.rect.height
    drawings = page.get_drawings()
    lines = [(box, line_text(spans)) for box, spans in printed_lines(page)]
    quick_answer_y = None
    if page.number == 0 and kind == "solution":
        quick_answer_y = next((box.y1 for box, text in lines if box.y1 < height * 0.25
                               and "".join(text.split()) == "빠른정답"), None)
    header, center, footer = page_rules(drawings, width, height, quick_answer_y)
    if header is None:
        issue("header_rule_missing")
    if footer is None and kind == "exam":
        issue("footer_rule_missing")
    for label, rule in (("header", header), ("center", center), ("footer", footer)):
        if rule and rule.gaps:
            issue("page_rule_gap", rule=label, gaps_pt=[round(gap, 3) for gap in rule.gaps])

    if header and footer:
        if max(abs(header.start - footer.start), abs(header.end - footer.end)) > EDGE_PT:
            issue("header_footer_extent", header_x_pt=[header.start, header.end],
                  footer_x_pt=[footer.start, footer.end])
        if abs(header.stroke - footer.stroke) > AXIS_PT:
            issue("header_footer_stroke", header_width_pt=header.stroke, footer_width_pt=footer.stroke)
    if center and footer and abs(center.end - footer.position) > EDGE_PT:
        issue("center_footer_join", separation_pt=round(footer.position - center.end, 3))
    middle = (header.start + header.end) / 2 if header else width / 2
    if center and header and abs(center.position - middle) > EDGE_PT:
        issue("center_rule_misaligned", offset_pt=round(center.position - middle, 3))
    if center and kind == "solution" and explicit_full_width:
        issue("divider_on_declared_full_width_page")

    top = header.position if header else height * 0.08
    end = footer.position if footer else height * 0.94
    # Read a number from the footer band. Prioritize lines actually below the
    # footer, so a body calculation ending in a bare number cannot become one.
    numeric = [(box, value) for box, text in lines if box.y0 >= height * 0.87
               if (value := number_line(text)) is not None]
    if footer:
        numeric = ([(box, value) for box, value in numeric if box.y0 >= end - EDGE_PT]
                   or [(box, value) for box, value in numeric if value == folio
                       and abs((box.x0 + box.x1) / 2 - middle) > width * 0.23])
    margins = None
    if len(numeric) != 1:
        issue("folio_count", expected=folio, observed=[value for _, value in numeric])
    else:
        box, value = numeric[0]
        if value != folio:
            issue("folio_value", expected=folio, observed=value, bbox_pt=box_values(box))
        side = "right" if box.x0 > middle else "left" if box.x1 < middle else "center"
        expected = "right" if folio % 2 else "left"
        if side != expected:
            issue("folio_side", expected=expected, observed=side, value=value, bbox_pt=box_values(box))
        elif value == folio:
            margins = [round(width - box.x1 if side == "right" else box.x0, 3),
                       round(height - box.y1, 3)]
        if footer and box.y0 < end - EDGE_PT:
            issue("folio_above_footer", value=value, bbox_pt=box_values(box), footer_y_pt=end)

    folio_rects = {tuple(box) for box, _ in numeric}
    body_text = [("text", box) for box, text in lines if text and box.y1 > top + EDGE_PT
                 and tuple(box) not in folio_rects]
    graphics = body_graphics(page, drawings, header, center, footer)
    body = body_text + [(tag, box) for tag, box in graphics if box.y1 > top + EDGE_PT]
    if not any(box.y0 < end - EDGE_PT for _, box in body):
        issue("empty_body")
    width_evidence = body if kind == "exam" else body_text
    spans_midpoint = any(crosses(box, middle) and box.y0 < end for _, box in width_evidence)
    if center:
        layout = "two_columns"
    elif kind == "exam":
        layout = "observed_full_width" if spans_midpoint else "unclassified"
        if not explicit_full_width:
            issue("exam_full_width_forbidden" if spans_midpoint else "center_rule_missing")
    elif explicit_full_width:
        layout = "full_width"
    elif spans_midpoint:
        layout = "observed_full_width"
    else:
        layout = "unclassified"
        review("column_layout_not_measurable")

    for tag, box in body:
        if footer and box.y1 > end + EDGE_PT:
            issue("body_below_footer", object=tag, bbox_pt=box_values(box), footer_y_pt=end)
        # A solution's quick answer table can legitimately span the two
        # columns above the start of the actual divider.
        if center and box.y0 < center.end - EDGE_PT and (
            kind == "exam" or box.y1 > center.start + EDGE_PT
        ):
            if crosses(box, center.position):
                issue("body_crosses_divider", object=tag, bbox_pt=box_values(box),
                      divider_x_pt=center.position)

    measured = {
        "page": page.number + 1, "layout": layout,
        "page_size_pt": [round(width, 3), round(height, 3)],
        "header": asdict(header) if header else None,
        "footer": asdict(footer) if footer else None,
        "divider": asdict(center) if center else None,
        "folio": {"expected": folio, "outside_and_lower_margin_pt": margins, "observed": [
            {"value": value, "bbox_pt": box_values(box)} for box, value in numeric
        ]},
    }
    return measured, problems, reviews


def compare_folio_margins(previous, current):
    """Compare mirrored folio placement on consecutive pages in one page format."""
    first_header, second_header = previous.get("header"), current.get("header")
    if not first_header or not second_header or previous["page_size_pt"] != current["page_size_pt"]:
        return None
    if any(abs(first_header[key] - second_header[key]) > EDGE_PT for key in ("position", "start", "end")):
        return None
    first = previous["folio"]["outside_and_lower_margin_pt"]
    second = current["folio"]["outside_and_lower_margin_pt"]
    if first and second and max(abs(a - b) for a, b in zip(first, second)) > EDGE_PT:
        return {"page": current["page"], "other_page": previous["page"], "code": "folio_margin_asymmetry",
                "outside_and_lower_margin_pt": second, "other_margins_pt": first}
    return None


def matching_two_column_template(first, second):
    """Match the paper and horizontal frame without using folios or body height."""
    dimensions = zip(first["page_size_pt"], second["page_size_pt"], strict=True)
    first_header, second_header = first["header"], second["header"]
    return (all(abs(a - b) <= EDGE_PT for a, b in dimensions)
            and all(abs(first_header[key] - second_header[key]) <= EDGE_PT
                    for key in ("start", "end", "position"))
            and abs(first_header["stroke"] - second_header["stroke"]) <= AXIS_PT
            and abs(first["divider"]["position"] - second["divider"]["position"]) <= EDGE_PT)


def repeated_rule_heights(pages):
    """Check that the lower rules repeat at one height on like two-column pages."""
    groups = []
    for page in pages:
        if page["layout"] != "two_columns" or not page["header"]:
            continue
        for group in groups:
            if matching_two_column_template(group[0], page):
                group.append(page)
                break
        else:
            groups.append([page])

    issues, reviews = [], []
    for group in groups:
        measurements = []
        for page in group:
            footer_y = round(page["footer"]["position"], 3) if page["footer"] else None
            divider_y = round(page["divider"]["end"], 3)
            measurements.append({"page": page["page"], "footer_y_pt": footer_y,
                                 "divider_end_y_pt": divider_y,
                                 "boundary_y_pt": divider_y if footer_y is None else footer_y})
        ordered = sorted(measurements, key=lambda item: item["boundary_y_pt"])
        if ordered[-1]["boundary_y_pt"] - ordered[0]["boundary_y_pt"] <= EDGE_PT:
            continue
        # Find the most frequently repeated height within print tolerance.
        # A majority gives a reference without assuming the first page is correct.
        left = 0
        reference = []
        for right, item in enumerate(ordered):
            while item["boundary_y_pt"] - ordered[left]["boundary_y_pt"] > EDGE_PT:
                left += 1
            if right + 1 - left > len(reference):
                reference = ordered[left:right + 1]
        if len(reference) * 2 <= len(measurements):
            reviews.append({"page": measurements[0]["page"], "code": "repeated_rule_height_ambiguous",
                            "measurements": measurements})
            continue
        reference_y = median(item["boundary_y_pt"] for item in reference)
        reference_pages = sorted(item["page"] for item in reference)
        for item in measurements:
            drift = item["boundary_y_pt"] - reference_y
            if abs(drift) > EDGE_PT:
                issues.append({**item, "code": "repeated_rule_height_drift",
                               "reference_y_pt": round(reference_y, 3), "reference_pages": reference_pages,
                               "drift_pt": round(drift, 3)})
    return issues, reviews


def audit_document(document, *, kind="exam", first_folio=1, full_width_pages=()):
    """Inspect final PDF geometry without inferring editability or source fidelity."""
    if kind not in {"exam", "solution"}:
        raise ValueError("kind must be exam or solution")
    if not document.is_pdf or document.needs_pass or not len(document):
        raise ValueError("expected a readable, non-empty PDF")
    if first_folio < 1:
        raise ValueError("first folio must be positive")
    full_width_pages = set(full_width_pages)
    if any(not 1 <= page <= len(document) for page in full_width_pages):
        raise ValueError("full-width page number is outside the PDF")
    reports, issues, reviews = [], [], []
    for page in document:
        report, failures, observations = page_report(
            page, first_folio + page.number, kind, page.number + 1 in full_width_pages
        )
        if reports and (mismatch := compare_folio_margins(reports[-1], report)):
            issues.append(mismatch)
        reports.append(report)
        issues.extend(failures)
        reviews.extend(observations)
    drift_issues, ambiguous_heights = repeated_rule_heights(reports)
    issues.extend(drift_issues)
    reviews.extend(ambiguous_heights)
    return {"kind": kind, "page_count": len(document), "first_folio": first_folio,
            "pages": reports, "issues": issues, "reviews": reviews}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, nargs="+", help="final PDF exported by Hancom")
    parser.add_argument("--kind", choices=("exam", "solution"), default="exam")
    parser.add_argument("--first-folio", type=int, default=1)
    parser.add_argument("--full-width-page", type=int, default=[], action="append",
                        help="record an approved full-width physical page of a solution (repeatable)")
    args = parser.parse_args()
    reports = []
    for path in args.pdf:
        try:
            with fitz.open(path) as document:
                reports.append({"file": str(path), **audit_document(
                    document, kind=args.kind, first_folio=args.first_folio,
                    full_width_pages=args.full_width_page
                )})
        except (OSError, RuntimeError, ValueError) as error:
            parser.error(f"{path}: {error}")
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return int(any(report["issues"] or report["reviews"] for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
