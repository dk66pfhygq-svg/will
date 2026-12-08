"""Check how actual printed equation choices fit within one exam column."""

from collections import defaultdict


MARKERS = "①②③④⑤"
MARKER_SET = frozenset(MARKERS)
ONE_ROW = (MARKERS,)
THREE_COLUMNS = ("①②③", "④⑤")
TWO_COLUMNS = ("①③", "②④", "⑤")
VERTICAL = tuple(MARKERS)
ROW_TOLERANCE_PT = 2.0
GUTTER_PT = 6.0  # Conservative visible separation for the fit test, not a layout template.
FIT_SLACK_PT = 2.0
MARKER_OVERLAP_PT = 0.75


def marker_rows(points, *, tolerance=ROW_TOLERANCE_PT):
    """Return visible rows from exact (marker, x, y) coordinates."""
    rows = []
    for point in sorted(points, key=lambda item: (item[2], item[1])):
        if not rows or point[2] - rows[-1][0][2] > tolerance:
            rows.append([])
        rows[-1].append(point)
    return tuple("".join(m for m, _, _ in sorted(row, key=lambda item: item[1])) for row in rows)


def is_compact_choice_grid(points, *, row_tolerance=ROW_TOLERANCE_PT, col_tolerance=2.0):
    """Accept the exact two-column pattern and its two aligned marker starts."""
    if marker_rows(points, tolerance=row_tolerance) != TWO_COLUMNS:
        return False
    by_marker = {marker: x for marker, x, _ in points}
    left = [by_marker[marker] for marker in "①②⑤"]
    right = [by_marker[marker] for marker in "③④"]
    return (max(left) - min(left) <= col_tolerance and max(right) - min(right) <= col_tolerance
            and min(right) - max(left) > col_tolerance)


def packed_width(rows, widths):
    column_count = max(map(len, rows))
    return (sum(max(widths[row[col]] for row in rows if col < len(row)) for col in range(column_count))
            + (column_count - 1) * GUTTER_PT)


def measured_choices(page, entries, printed_markers):
    import fitz

    from choice_fraction_alignment import nearby_marker
    from equation_print import ink_bitmap

    result = {}
    for entry in entries:
        marker = entry["marker"]
        box = fitz.Rect(entry["bbox"])
        glyph = nearby_marker(printed_markers, marker, box)
        if glyph is None or not entry.get("xref") or box not in page.rect:
            return None
        ink = ink_bitmap(page.parent, entry["xref"])
        rightmost = max((row.rfind(b"\x01") for row in ink), default=-1)
        if rightmost < 0 or rightmost >= len(ink[0]) - 1:
            return None  # A possible clipped value is covered by the ink check.
        right = box.x0 + (rightmost + 1) * box.width / len(ink[0])
        result[marker] = (glyph, box, right)
    return result


def left_column_fit_end(page, divider):
    """Mirror the neighboring heading's body inset to obtain usable left-column width."""
    from proof_followup import printed_lines, question_number

    starts = [box.x0 for box, spans in printed_lines(page)
              if divider + 0.5 < box.x0 <= divider + 0.08 * page.rect.width
              and question_number(spans) is not None]
    return 2 * divider - min(starts) if starts else divider


def audit_choice_layout(document, equations, page_layout):
    """Report measurable oversized choices and needlessly tall rows conservatively."""
    from choice_fraction_alignment import glyphs

    groups = defaultdict(list)
    for entry in equations:
        if entry.get("question") is not None and entry.get("marker") in MARKER_SET:
            groups[entry["section"], entry["question"], entry["page"]].append(entry)

    issues, measurements = [], []
    printed_by_page = {}
    left_fit_ends = {}
    for (section, question, pageno), entries in groups.items():
        if len(entries) != len(MARKERS) or {item["marker"] for item in entries} != MARKER_SET:
            continue
        geometry = page_layout[pageno - 1]
        header, divider, footer = (geometry[name] for name in ("header", "divider", "footer"))
        if not (header and divider):
            continue
        page = document[pageno - 1]
        if pageno not in printed_by_page:
            printed_by_page[pageno] = list(glyphs(page))
        chosen = measured_choices(page, entries, printed_by_page[pageno])
        if chosen is None:
            continue
        begin = min(glyph.x0 for glyph, _, _ in chosen.values())
        axis = divider["position"]
        right_bound = axis if begin < axis else header["end"]
        record = {"page": pageno, "section": section, "question": question}
        ink_end = max(right for _, _, right in chosen.values())
        y_end = max(rect.y1 for _, rect, _ in chosen.values())
        footer_y = footer["position"] if footer else None
        if ink_end > right_bound + FIT_SLACK_PT or (footer_y is not None and y_end > footer_y + FIT_SLACK_PT):
            issues.append(dict(record, issue="choices_outside_column", message="선지 묶음이 단의 가용 지면을 벗어남",
                               ink_right_pt=round(ink_end, 2), column_right_pt=round(right_bound, 2),
                               bottom_pt=round(y_end, 2), footer_pt=round(footer_y, 2) if footer_y is not None else None))
            continue
        points = [(marker, glyph.x0, (glyph.y0 + glyph.y1) / 2) for marker, (glyph, _, _) in chosen.items()]
        rows = marker_rows(points)
        for row in rows:
            for first, second in zip(row, row[1:]):
                end = chosen[first][2]
                start = chosen[second][0].x0
                if end - start > MARKER_OVERLAP_PT:
                    issues.append(dict(record, issue="choice_value_overlaps_marker", marker=first,
                                       next_marker=second, overlap_pt=round(end - start, 2),
                                       message="선지 값의 끝 획이 같은 줄 다음 원문자 영역을 침범함"))
        if rows == TWO_COLUMNS and not is_compact_choice_grid(points):
            issues.append(dict(record, issue="compact_choice_alignment", message="두 열 선지의 번호 시작선이 맞지 않음",
                               rows=list(rows)))
            continue
        if begin < axis:
            if pageno not in left_fit_ends:
                left_fit_ends[pageno] = left_column_fit_end(page, axis)
            fit_right = left_fit_ends[pageno]
        else:
            fit_right = right_bound
        available = fit_right - begin
        widths = {marker: right - glyph.x0 for marker, (glyph, _, right) in chosen.items()}
        plans = [(layout, round(packed_width(layout, widths), 2)) for layout in
                 (ONE_ROW, THREE_COLUMNS, TWO_COLUMNS, VERTICAL)]
        suitable = next((layout for layout, width in plans if width + FIT_SLACK_PT <= available), None)
        measurement = dict(record, rows=list(rows), available_width_pt=round(available, 2),
                           fit_right_pt=round(fit_right, 2),
                           required_widths_pt={"/".join(layout): width for layout, width in plans})
        measurements.append(measurement)
        if rows == VERTICAL and suitable is not None and suitable != VERTICAL:
            issues.append(dict(measurement, issue="avoidable_vertical_choices",
                               message="계산한 폭에서 선지 묶음을 더 적은 줄에 배치할 수 있음", fitted_rows=list(suitable)))
    return issues, measurements
