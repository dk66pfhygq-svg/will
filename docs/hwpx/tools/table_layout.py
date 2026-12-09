"""Check roles identifiable in a saved table and in its Hancom output."""

from collections import defaultdict
import re
from unicodedata import normalize

from answer_flow import PAR, paragraph_content


HEAD = "{http://www.hancom.co.kr/hwpml/2011/head}"
CHOICES = "①②③④⑤"
CHOICE_LABEL = re.compile(r"^[①②③④⑤](?![,，①②③④⑤])")
ROMAN_NUMERALS = ("i", "ii", "iii", "iv", "v")
ROMAN_LABEL = re.compile(r"^(?:\(([ivx]+|[ⅰ-ⅹⅠ-Ⅹ])\)|([ivx]+|[ⅰ-ⅹⅠ-Ⅹ])(?:\)|\.(?=\s|$)))", re.I)
MATRIX_HEADERS = "가나다라마"
MARKING_HEADERS = ("마킹번호", "값")
MARKING_VALUE = re.compile(r"[①②③④⑤](?:,[①②③④⑤])*")
INTEGER = re.compile(r"[0-9]+")
DISTRIBUTION_HEADER = re.compile(r"P\([XYZ]=[xyz]\)")
NORMAL_HEADER = re.compile(r"P\(0(?:leq|<=)Z(?:leq|<=)z\)", re.I)
CELL_ALIGNMENT_PT = 2.0
GRID_EDGE_PT = 0.2
MIN_COMPRESSED_CLEAR_PT = 1.5
MARKING_SPARE_PT = 3
MARKING_SPARE_TOTAL_PT = 25


def plain_text(parts):
    return re.sub(r"\s+", "", "".join(value for kind, value in parts if kind == "text"))


def cell_content(cell):
    return [piece for paragraph in cell.findall(f"{PAR}subList/{PAR}p")
            for piece in paragraph_content(paragraph)]


def cell_rows(table):
    return [row.findall(f"{PAR}tc") for row in table.findall(f"{PAR}tr")]


def rectangular(rows):
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        return False
    for row in rows:
        for cell in row:
            span = cell.find(f"{PAR}cellSpan")
            if span is not None and (span.get("colSpan", "1"), span.get("rowSpan", "1")) != ("1", "1"):
                return False
    return True


def marking_table(content):
    headers = [plain_text(parts) for parts in content[0]]
    return (len(headers) >= 4 and headers == list(MARKING_HEADERS) * (len(headers) // 2)
            and all(kind == "text" for row in content for parts in row for kind, _ in parts))


def choice_cells(content):
    """Require five distinct choice markers and select only their occupied grid cells."""
    starts = []
    for row_index, row in enumerate(content):
        for col_index, parts in enumerate(row):
            if parts and parts[0][0] == "text" and CHOICE_LABEL.match(parts[0][1]):
                starts.append((parts[0][1][0], row_index, col_index))
    if sorted(marker for marker, _, _ in starts) != list(CHOICES):
        return set()
    if all(col == 0 for _, _, col in starts) and len(content[0]) >= 2:
        return {(row, col) for _, row, _ in starts for col, parts in enumerate(content[row]) if parts}
    targets = set()
    for _, row, col in starts:
        targets.add((row, col))
        if (len(content[row][col]) == 1 and content[row][col][0][1] in CHOICES
                and col + 1 < len(content[row]) and content[row][col + 1]
                and not any(other_row == row and other_col == col + 1 for _, other_row, other_col in starts)):
            targets.add((row, col + 1))
    return targets


def answer_matrix(content):
    headers = [plain_text(parts) for parts in content[0]]
    head = [f"({mark})" for mark in MATRIX_HEADERS[:len(headers) - 1]]
    markers = [plain_text(row[0]) for row in content[1:]]
    return (3 <= len(headers) <= 6 and markers == list(CHOICES)
            and headers[0] in {"", "선택지", "번호"} and headers[1:] == head
            and not any(kind != "text" for parts in content[0] for kind, _ in parts))


def para_alignment(paragraph, para_styles, styles):
    style = styles.get(paragraph.get("styleIDRef", "0"))
    fallback = style.get("paraPrIDRef", "0") if style is not None else "0"
    para = para_styles.get(paragraph.get("paraPrIDRef", fallback))
    align = para.find(f"{HEAD}align") if para is not None else None
    return align.get("horizontal") if align is not None else None


def stored_table_issues(section, part, para_styles, styles, char_styles=None):
    from choice_score import answer_rows, duplicate_stem_scores, score_slots, slot_issues, trailing_choice_score
    from long_choices import evidence_of_wrap, prose_choices, stored_paragraph_issues, stored_prose_issues

    yield from stored_paragraph_issues(section, part, para_styles, styles)
    parents = {child: parent for parent in section.iter() for child in parent}
    score_tables = {}
    for table in section.iter(f"{PAR}tbl"):
        rows = cell_rows(table)
        slots = score_slots(rows)
        if slots:
            score_tables[table] = len(slots)
            yield from slot_issues(rows, slots, f"{part} tbl#{table.get('id', '없음')}", para_styles, styles)
            rows = answer_rows(rows, slots)
        else:
            if trailing_choice_score(rows):
                yield ("choice-score-in-value", f"{part} tbl#{table.get('id', '없음')}",
                       "완결된 선지 문장 끝에 붙은 문항 배점은 오른쪽의 별도 셀에 두세요.")
            if not rectangular(rows):
                continue
        if not all(rows):
            continue
        content = [[cell_content(cell) for cell in row] for row in rows]
        choices = choice_cells(content)
        matrix = answer_matrix(content)
        name = "빈칸 선택 답안표" if matrix else "마킹표" if marking_table(content) else ""
        if not choices and not name:
            continue
        prose = prose_choices(content)
        long_group = any(evidence_of_wrap(row[-1], text) for row, text in zip(rows, prose))
        if long_group:
            yield from stored_prose_issues(table, rows, part, parents, para_styles, styles)
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                if not content[r][c]:
                    continue
                place = f"{part} tbl#{table.get('id', '없음')} ({r + 1}행 {c + 1}열)"
                sublist = cell.find(f"{PAR}subList")
                if not long_group and (r, c) in choices and sublist.get("vertAlign", "TOP") != "CENTER":
                    yield ("choice-cell-vertical", place,
                           "선택지 번호와 내용 셀의 세로 정렬을 가운데로 설정하세요.")
                if name and (not matrix or c > 0) and any(
                    align not in {None, "CENTER"} for p in sublist.findall(f"{PAR}p") if paragraph_content(p)
                    for align in [para_alignment(p, para_styles, styles)]
                ):
                    yield ("answer-grid-horizontal", place, f"{name}의 표지와 값은 셀의 가로 가운데에 두세요.")
    if score_tables and char_styles is not None:
        yield from duplicate_stem_scores(section, part, char_styles, score_tables)


def roman_label(text):
    match = ROMAN_LABEL.match(text)
    if match is None:
        return None
    mark = normalize("NFKC", match[1] or match[2]).lower()
    return (mark, match.end()) if mark in ROMAN_NUMERALS else None


def roman_cases(section, member):
    """Restrict print comparisons to case text owned by a recognizable saved proof cell."""
    for table in section.iter(f"{PAR}tbl"):
        rows = cell_rows(table)
        if len(rows) != 1 or len(rows[0]) != 1:
            continue
        cases = []
        for p in rows[0][0].findall(f"{PAR}subList/{PAR}p"):
            pieces = paragraph_content(p)
            if not pieces or pieces[0][0] != "text" or not (label := roman_label(pieces[0][1])):
                continue
            ids = tuple((member, eq.get("id")) for eq in p.findall(f"{PAR}run/{PAR}equation"))
            if not ids or any(not identifier for _, identifier in ids) or any(kind == "object" for kind, _ in pieces):
                cases = []
                break
            cases.append((label[0], plain_text(pieces), ids))
        if 2 <= len(cases) <= len(ROMAN_NUMERALS) and tuple(c[0] for c in cases) == ROMAN_NUMERALS[:len(cases)]:
            yield cases


def cell_dimensions(rows):
    try:
        return [[tuple(int(cell.find(f"{PAR}cellSz").get(axis)) / 100 for axis in ("width", "height"))
                 for cell in row] for row in rows]
    except (AttributeError, TypeError, ValueError):
        return []


def regular_widths(rows):
    sizes = cell_dimensions(rows)
    if not sizes:
        return None
    widths = [size[0] for size in sizes[0]]
    if min(widths) > 0 and all(
        all(abs(w - widths[c]) <= 0.02 and abs(h - row[0][1]) <= 0.02 for c, (w, h) in enumerate(row))
        for row in sizes
    ):
        return widths
    return None


def long_marking_grids(section, char_styles):
    """Describe filled rows where single-line normal-size entries are established."""
    for table in section.iter(f"{PAR}tbl"):
        rows = cell_rows(table)
        if len(rows) < 9 or not rectangular(rows):
            continue
        content = [[cell_content(cell) for cell in row] for row in rows]
        if not marking_table(content):
            continue
        values = [[plain_text(parts) for parts in row] for row in content]
        if not all((MARKING_VALUE if c % 2 == 0 else INTEGER).fullmatch(value)
                   for row in values[1:] for c, value in enumerate(row)):
            continue
        used_runs = [run for row in rows for cell in row for run in cell.findall(f"{PAR}subList/{PAR}p/{PAR}run")
                     if any("".join(t.itertext()).strip() for t in run.findall(f"{PAR}t"))]
        if not used_runs or any(char_styles.get(run.get("charPrIDRef"), {}).get("height") != "1100"
                                for run in used_runs):
            continue
        if widths := regular_widths(rows):
            yield table.get("id"), values, widths


def math_key(parts):
    if len(parts) != 1 or parts[0][0] != "math":
        return ""
    script = re.sub(r"\b(?:rm|it|LEFT|RIGHT)\b", "", parts[0][1], flags=re.I)
    return re.sub(r"[\s`~{}]", "", script)


def probability_grids(section, member):
    """Select recognizable probability grids with one editable value per cell."""
    for table in section.iter(f"{PAR}tbl"):
        rows = cell_rows(table)
        if not rectangular(rows) or len(rows) < 2 or len(rows[0]) < 2:
            continue
        content = [[cell_content(cell) for cell in row] for row in rows]
        first, second = math_key(content[0][0]), math_key(content[0][1])
        distribution = (len(rows) == 2 and first in {"X", "Y", "Z"}
                        and DISTRIBUTION_HEADER.fullmatch(math_key(content[1][0])))
        normal = len(rows[0]) == 2 and first == "z" and NORMAL_HEADER.fullmatch(second)
        if not (distribution or normal):
            continue
        values = []
        for row, parts_row in zip(rows, content, strict=True):
            descriptors = []
            for cell, parts in zip(row, parts_row, strict=True):
                equations = cell.findall(f"{PAR}subList/{PAR}p/{PAR}run/{PAR}equation")
                if len(parts) == 1 and parts[0] == ("text", "합계"):
                    descriptors.append(("text", "합계"))
                elif len(parts) == len(equations) == 1 and parts[0][0] == "math" and equations[0].get("id"):
                    descriptors.append(("math", (member, equations[0].get("id"))))
                else:
                    break
            if len(descriptors) != len(row):
                break
            values.append(descriptors)
        if len(values) == len(rows) and (widths := regular_widths(rows)):
            yield table.get("id"), values, widths


def declared_tables(path):
    from zipfile import BadZipFile, ZipFile

    from long_choices import declared_prose_groups
    from package_structure import header_indexes, package_parts, read_xml

    try:
        with ZipFile(path) as archive:
            problems = []
            xml = read_xml(archive, problems)
            package = package_parts(set(archive.namelist()), xml, problems)
            if package is not None:
                _, header, sections = package
                groups, _ = header_indexes(xml[header], header, problems)
                return ([group for member in sections for group in roman_cases(xml[member], member)],
                        [grid for member in sections for grid in long_marking_grids(xml[member], groups["charProperties"])],
                        [grid for member in sections for grid in probability_grids(xml[member], member)],
                        [group for member in sections for group in declared_prose_groups(xml[member], member)])
    except (OSError, BadZipFile, RuntimeError, ValueError):
        pass
    return [], [], [], []


def roman_text_rows(rows, leader, expected):
    """Use the saved prose as a boundary, so the proof conclusion remains separate."""
    joined = ""
    selected = []
    for line in rows:
        if line.baseline < leader.baseline:
            continue
        joined += plain_text([("text", line.text)])
        if not expected.startswith(joined):
            return []
        selected.append(line)
        if joined == expected:
            return selected
    return []


def check_roman_case(page, frame, axis, lines, leader, end, case, equations, owner):
    from view_alignment import content_left, equation_only_lines

    import fitz

    label, expected_text, _ = case
    mark_right = leader.glyph_spans[end - 1][1]
    images = [fitz.Rect(item["bbox"]) for item in equations]
    start = content_left(leader, images, axis, mark_right + 0.15, frame.x1)
    rows = roman_text_rows(lines, leader, expected_text)
    if start is None or not rows:
        return None
    following = [(row.baseline, content_left(row, images, axis, frame.x0, frame.x1), row.text)
                 for row in rows[1:]]
    following.extend((y, x, "") for y, x in equation_only_lines(equations, rows, frame, frame.x0, frame.x1)
                     if y > leader.baseline + CELL_ALIGNMENT_PT)
    issues = [dict(page=page.number + 1, question=owner, item=label, baseline_pt=round(y, 2),
                   issue="roman_case_body_start", expected_x_pt=round(start, 2), actual_x_pt=round(x, 2),
                   text=text, message="증명 상자에서 이어지는 글과 수식의 시작선을 해당 로마자 항목 본문에 맞추세요.")
              for y, x, text in following if x is not None and abs(start - x) > CELL_ALIGNMENT_PT]
    return start, issues


def roman_print_group(page, group, by_equation):
    import fitz

    from print_line_flow import owner_for_line, printed_body
    from proof_followup import proof_frames, vector_geometry

    equations = [[by_equation[key] for key in case[2]] for case in group]
    lines, questions, _, axis = printed_body(page)
    horizontal, vertical, _ = vector_geometry(page.get_drawings())
    if axis is None:
        return []
    rect = page.rect
    zones = (fitz.Rect(rect.x0, rect.y0, axis, rect.y1), fitz.Rect(axis, rect.y0, rect.x1, rect.y1))
    possible = [frame for zone in zones for frame in proof_frames(horizontal, vertical, zone)
                if all(fitz.Rect(eq["bbox"]) in frame for items in equations for eq in items)]
    if not possible:
        return []
    frame = min(possible, key=lambda item: item.get_area())
    rows = [line for line in lines if frame.x0 <= line.bounds.x0 < frame.x1
            and line.bounds.x1 <= frame.x1 and frame.y0 < line.baseline < frame.y1]
    leaders = [(row, label, end) for row in rows if (mark := roman_label(row.text))
               for label, end in [mark] if row.bounds.x0 - frame.x0 <= 20]
    if tuple(label for _, label, _ in leaders) != tuple(case[0] for case in group):
        return []
    owner = owner_for_line(questions, leaders[0][0])
    anchor = leaders[0][0].bounds.x0
    first_start = None
    issues = []
    for case, (leader, label, end), owned in zip(group, leaders, equations, strict=True):
        checked = check_roman_case(page, frame, axis, rows, leader, end, case, owned, owner)
        if checked is None:
            return []
        start, findings = checked
        issues.extend(findings)
        if first_start is None:
            first_start = start
        if abs(leader.bounds.x0 - anchor) > CELL_ALIGNMENT_PT or abs(start - first_start) > CELL_ALIGNMENT_PT:
            issues.append(dict(page=page.number + 1, question=owner, item=label,
                               issue="roman_case_item_start", expected_x_pt=round(first_start, 2),
                               actual_x_pt=round(start, 2), baseline_pt=round(leader.baseline, 2),
                               expected_label_x_pt=round(anchor, 2), actual_label_x_pt=round(leader.bounds.x0, 2),
                               message="증명 상자의 로마자 표지와 첫 본문을 각각 같은 시작선에 놓으세요."))
    return issues


def grid_edges(horizontal, vertical, widths, nrows):
    """Match a visible ruled lattice with the saved columns and row count."""
    from itertools import accumulate

    width = sum(widths)
    for x0, y0, bottom in sorted(vertical):
        if bottom - y0 < 12 * nrows:
            continue
        xs = list(accumulate(widths, initial=x0))
        ys = sorted({y for y, start, end in horizontal if y0 - GRID_EDGE_PT <= y <= bottom + GRID_EDGE_PT
                     and abs(start - x0) <= GRID_EDGE_PT and abs(end - x0 - width) <= GRID_EDGE_PT})
        if (len(ys) == nrows + 1 and abs(ys[0] - y0) <= GRID_EDGE_PT and abs(ys[-1] - bottom) <= GRID_EDGE_PT
                and all(any(max(abs(x - ax), abs(y0 - a), abs(bottom - b)) <= GRID_EDGE_PT
                            for ax, a, b in vertical) for x in xs[1:])):
            yield xs, ys


def within_grid_row(lines, xs, top, bottom, expected):
    """Confirm exact saved cell text in one printed row and return its ink envelope."""
    contents = [[] for _ in expected]
    occupied = []
    for row in lines:
        if not top < row.baseline < bottom or row.bounds.x1 <= xs[0] or row.bounds.x0 >= xs[-1]:
            continue
        for character, (x0, x1) in zip(row.text, row.glyph_spans):
            if not character.strip() or x1 <= xs[0] or x0 >= xs[-1]:
                continue
            cell = next((i for i, (a, b) in enumerate(zip(xs, xs[1:])) if a < x0 < x1 < b), None)
            if cell is None:
                return None
            contents[cell].append(character)
            occupied.append(row)
    if (["".join(cell) for cell in contents] != expected or len({line.baseline for line in occupied}) != 1
            or any(abs(line.size - 11) > 0.1 for line in occupied)):
        return None
    return min(line.bounds.y0 for line in occupied), max(line.bounds.y1 for line in occupied)


def compact_marking_on_page(page, table_id, values, widths):
    from print_line_flow import printed_body
    from proof_followup import BODY_LINE_PT, vector_geometry

    horizontal, vertical, _ = vector_geometry(page.get_drawings())
    lines, questions, _, axis = printed_body(page)
    matches = []
    for xs, ys in grid_edges(horizontal, vertical, widths, len(values)):
        envelopes = [within_grid_row(lines, xs, top, bottom, row)
                     for top, bottom, row in zip(ys[:-1], ys[1:], values, strict=True)]
        if any(item is None for item in envelopes):
            continue
        spare = []
        for top, bottom, (first, last) in zip(ys[:-1], ys[1:], envelopes, strict=True):
            possible = min(bottom - top - BODY_LINE_PT, 2 * (min(first - top, bottom - last) - MIN_COMPRESSED_CLEAR_PT))
            spare.append(max(0, possible))
        if min(spare) + GRID_EDGE_PT < MARKING_SPARE_PT or sum(spare) < MARKING_SPARE_TOTAL_PT:
            continue
        matches.append(dict(page=page.number + 1, question=table_owner(lines, questions, xs, ys, axis), table_id=table_id,
                            issue="long_marking_grid_spacing", rows=len(values),
                            min_print_row_pt=round(min(b - a for a, b in zip(ys, ys[1:])), 2),
                            spare_total_pt=round(sum(spare), 2),
                            message="한 줄씩 채워진 마킹표의 행에 남는 높이가 큽니다. 글자와 줄 간격을 유지한 시안을 한컴에서 확인하세요."))
    return matches


def table_owner(lines, questions, xs, ys, axis):
    from print_line_flow import owner_for_line

    column = int(axis is not None and xs[0] > axis)
    anchors = [line for line in lines if line.column == column and line.baseline < ys[-1]]
    return owner_for_line(questions, anchors[-1]) if anchors else None


def compact_probability_on_page(page, table_id, values, widths, equations):
    import fitz

    from print_line_flow import printed_body
    from proof_followup import BODY_LINE_PT, vector_geometry

    horizontal, vertical, _ = vector_geometry(page.get_drawings())
    lines, questions, _, axis = printed_body(page)
    matches = []
    for xs, ys in grid_edges(horizontal, vertical, widths, len(values)):
        evidence = []
        for r, row in enumerate(values):
            row_boxes = []
            for c, (kind, source) in enumerate(row):
                cell = fitz.Rect(xs[c], ys[r], xs[c + 1], ys[r + 1])
                if kind == "math":
                    item = equations[source]
                    box = fitz.Rect(item["bbox"])
                    if item["traits"][:2] != ("HancomEQN", "1100") or box not in cell:
                        break
                    row_boxes.append(box)
                else:
                    measured = within_grid_row(lines, (cell.x0, cell.x1), cell.y0, cell.y1, [source])
                    if measured is None:
                        break
                    row_boxes.append(fitz.Rect(cell.x0, measured[0], cell.x1, measured[1]))
            if len(row_boxes) != len(row):
                break
            top, bottom = ys[r:r + 2]
            first = min(box.y0 for box in row_boxes)
            last = max(box.y1 for box in row_boxes)
            possible = min(bottom - top - BODY_LINE_PT, 2 * (min(first - top, bottom - last) - MIN_COMPRESSED_CLEAR_PT))
            evidence.append(round(max(0, possible), 2))
        if len(evidence) == len(values) and max(evidence) >= 3 and sum(evidence) >= 5:
            matches.append(dict(page=page.number + 1, question=table_owner(lines, questions, xs, ys, axis),
                                table_id=table_id, issue="probability_grid_spacing", rows=len(values),
                                spare_by_printed_row_pt=evidence,
                                message="확률 자료표의 각 값 아래위에 남는 공간이 큽니다. 분수와 테두리 여유를 유지한 시안을 한컴에서 확인하세요."))
    return matches


def audit_table_layout(document, path, equations):
    from long_choices import printed_prose_issues

    case_groups, marking, probability, prose = declared_tables(path)
    matches = defaultdict(list)
    for eq in equations:
        matches[eq["member"], eq["equation_id"]].append(eq)
    unique = {key: results[0] for key, results in matches.items() if len(results) == 1}
    issues, reviews = [], []
    for group in case_groups:
        keys = [key for case in group for key in case[2]]
        pages = {unique[key]["page"] for key in keys if key in unique}
        if len(pages) == 1 and all(key in unique for key in keys):
            issues.extend(roman_print_group(document[next(iter(pages)) - 1], group, unique))
    for table_id, values, widths in marking:
        reports = [finding for page in document for finding in compact_marking_on_page(page, table_id, values, widths)]
        if len(reports) == 1:
            reviews.extend(reports)
    for table_id, values, widths in probability:
        keys = [key for row in values for kind, key in row if kind == "math"]
        pages = {unique[key]["page"] for key in keys if key in unique}
        if len(pages) == 1 and all(key in unique for key in keys):
            reports = compact_probability_on_page(document[next(iter(pages)) - 1], table_id, values, widths, unique)
            if len(reports) == 1:
                reviews.extend(reports)
    issues.extend(printed_prose_issues(document, prose, unique))
    return issues, reviews
