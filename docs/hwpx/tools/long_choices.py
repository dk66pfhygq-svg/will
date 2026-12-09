"""Check the first line and hanging continuations of full-column prose choices."""

from collections import defaultdict
import re

from answer_flow import PAR, paragraph_content


CORE = "{http://www.hancom.co.kr/hwpml/2011/core}"
HEAD = "{http://www.hancom.co.kr/hwpml/2011/head}"
MARKERS = "①②③④⑤"
ALIGNMENT_PT = 2.0
BODY_EM = 1100  # 11 pt in HWP units


def prose_choices(content):
    """Recognize a single vertical list with editable prose in its choices."""
    if len(content) != len(MARKERS) or not all(len(row) in (1, 2) for row in content):
        return []
    result = []
    for marker, row in zip(MARKERS, content):
        first = row[0]
        if not first or first[0][0] != "text" or not first[0][1].startswith(marker):
            return []
        if len(row) == 2 and (first != [("text", marker)] or not row[1]):
            return []
        parts = ([("text", first[0][1][1:]), *first[1:]] if len(row) == 1 else row[1])
        if any(kind == "object" for kind, _ in parts):
            return []
        result.append("".join("".join(value.split()) for kind, value in parts if kind == "text"))
    # Numerical answers, ㄱ·ㄴ·ㄷ combinations and columns of short labels are separate roles.
    return result if any(re.search(r"[가-힣]{2}", text) for text in result) else []


def has_line_break(p):
    return (len(p.findall(f"{PAR}linesegarray/{PAR}lineseg")) > 1
            or p.find(f".//{PAR}lineBreak") is not None)


def evidence_of_wrap(cell, prose):
    paragraphs = cell.findall(f"{PAR}subList/{PAR}p")
    if not prose:
        return False
    if (len([p for p in paragraphs if paragraph_content(p)]) > 1
            or any(has_line_break(p) for p in paragraphs)):
        return True
    # Some producers omit line caches. Recognize a row sized for two body lines
    # only with a sentence ending and without a tall formula explaining that height.
    size = cell.find(PAR + "cellSz")
    formulas = cell.findall(f"{PAR}subList/{PAR}p/{PAR}run/{PAR}equation/{PAR}sz")
    if size is None or int(size.get("height", "0")) < 3 * BODY_EM or not re.search(r"[가-힣][.?!。]$", prose):
        return False
    native_width = sum(int(eq.get("width", "0")) for eq in formulas)
    # Avoid treating intentionally tall rows of short answers as wrapped prose.
    # Allow a word/space at the right edge in keep-word mode.
    occupied = BODY_EM * len(re.findall(r"[가-힣]", prose)) + native_width
    return (occupied >= 0.75 * int(size.get("width", "0"))
            and all(int(eq.get("height", "0")) < 1.6 * BODY_EM for eq in formulas))


def paragraph_property(p, para_styles, styles):
    style = styles.get(p.get("styleIDRef", "0"))
    ref = style.get("paraPrIDRef", "0") if style is not None else "0"
    return para_styles.get(p.get("paraPrIDRef", ref))


def margin_value(para, edge):
    values = {int(node.get("value", "0")) for node in para.findall(f".//{HEAD}margin/{CORE}{edge}")}
    return next(iter(values)) if len(values) == 1 else 0


def margin(cell, table, edge):
    explicit = cell.get("hasMargin") in {"1", "true"}
    margins = cell.find(PAR + "cellMargin") if explicit else table.find(PAR + "inMargin")
    return int(margins.get(edge, "0")) if margins is not None else 0


def unused_host_width(table, parents, para_styles, styles):
    """Measure the known usable width of an unaccompanied inline table in a cell."""
    run = parents.get(table)
    p = parents.get(run)
    sublist = parents.get(p)
    host = parents.get(sublist)
    if host is None or host.tag != PAR + "tc" or paragraph_content(p) != [("object", "")]:
        return None
    outer = parents.get(parents.get(host))
    pos, size, host_size = table.find(PAR + "pos"), table.find(PAR + "sz"), host.find(PAR + "cellSz")
    para = paragraph_property(p, para_styles, styles)
    if (outer is None or para is None or pos is None or pos.get("treatAsChar") not in {"1", "true"}
            or size is None or host_size is None or size.get("widthRelTo") != "ABSOLUTE"):
        return None
    width = int(host_size.get("width", "0"))
    for edge in ("left", "right"):
        width -= margin(host, outer, edge) + margin_value(para, edge)
    external = table.find(PAR + "outMargin")
    if external is not None:
        width -= sum(int(external.get(edge, "0")) for edge in ("left", "right"))
    width -= max(0, margin_value(para, "intent"))
    return width - int(size.get("width", "0"))


def stored_prose_issues(table, rows, part, parents, para_styles, styles):
    place = f"{part} tbl#{table.get('id', '없음')}"
    spare = unused_host_width(table, parents, para_styles, styles)
    if spare is not None and spare >= BODY_EM:
        yield ("long-choice-width", place, f"긴 선지 표 바깥에 {spare / 100:g}pt가 남습니다. 본문 셀의 가용 폭을 사용하세요.")
    for marker, row in zip(MARKERS, rows):
        where = f"{place} {marker}"
        if len(row) == 2:
            if any(cell.find(PAR + "subList").get("vertAlign", "TOP") != "TOP" for cell in row):
                yield ("long-choice-first-line", where, "긴 선지의 번호와 내용 셀을 위 정렬해 번호를 첫 글줄에 맞추세요.")
            delta = margin(row[0], table, "top") - margin(row[1], table, "top")
            first = row[1].find(f"{PAR}subList/{PAR}p")
            sizes = first.findall(f"{PAR}run/{PAR}equation/{PAR}sz") if first is not None else []
            extra = max((int(eq.get("height", "0")) - BODY_EM for eq in sizes), default=0)
            if not 0 <= delta <= max(0, extra):
                yield ("long-choice-top-margin", where, "첫 줄 수식의 추가 높이를 넘는 번호·내용 셀의 위 여백 차이를 조정하세요.")
        else:
            paragraphs = row[0].findall(f"{PAR}subList/{PAR}p")
            p = next((p for p in paragraphs if paragraph_content(p)), None)
            if p is None:
                continue
            para = paragraph_property(p, para_styles, styles)
            if para is None or margin_value(para, "intent") >= 0:
                yield ("long-choice-hanging-indent", where,
                       "같은 문단의 긴 선지는 내어쓰기로 둘째 줄부터 번호 뒤 본문 시작선에 맞추세요.")


def paragraph_choice_groups(section):
    """Also accept five independent choice paragraphs in the same text flow."""
    for parent in (section, *section.iter(PAR + "subList")):
        sequence = []
        for p in parent:
            parts = paragraph_content(p) if p.tag == PAR + "p" else []
            label = parts[0][1][:1] if parts and parts[0][0] == "text" else ""
            if label == MARKERS[0]:
                sequence.clear()
            if label != MARKERS[len(sequence)]:
                sequence.clear()
                continue
            sequence.append((p, parts))
            if len(sequence) == len(MARKERS):
                prose = prose_choices([[data] for _, data in sequence])
                if prose:
                    yield [node for node, _ in sequence], prose
                sequence.clear()


def stored_paragraph_issues(section, part, para_styles, styles):
    for paragraphs, _ in paragraph_choice_groups(section):
        for p in paragraphs:
            if not has_line_break(p):
                continue
            para = paragraph_property(p, para_styles, styles)
            if para is None or margin_value(para, "intent") >= 0:
                yield ("long-choice-hanging-indent", f"{part} p#{p.get('id', '없음')}",
                       "긴 선지 문단에 내어쓰기를 적용해 둘째 줄을 번호 뒤 본문 시작선에 맞추세요.")


def declared_prose_groups(section, member):
    from choice_score import answer_rows, score_slots
    from table_layout import cell_content, cell_rows, rectangular

    for table in section.iter(PAR + "tbl"):
        rows = cell_rows(table)
        if slots := score_slots(rows):
            rows = answer_rows(rows, slots)
        elif not rectangular(rows):
            continue
        prose = prose_choices([[cell_content(cell) for cell in row] for row in rows])
        if prose and all(prose):
            keys = [[(member, eq.get("id")) for eq in row[-1].findall(
                f"{PAR}subList/{PAR}p/{PAR}run/{PAR}equation")] for row in rows]
            yield table.get("id"), prose, keys
    for paragraphs, prose in paragraph_choice_groups(section):
        if all(prose):
            keys = [[(member, eq.get("id")) for eq in p.findall(f"{PAR}run/{PAR}equation")] for p in paragraphs]
            yield "p#" + paragraphs[0].get("id", "없음"), prose, keys


def printed_prose_issues(document, groups, equations):
    """Align a unique string of five saved choices to the actual printed glyphs."""
    from print_line_flow import owner_for_line, printed_body
    from score_notation import SCORE

    if not groups:
        return []
    pages = []
    for page in document:
        lines, questions, _, _ = printed_body(page)
        for column in {line.column for line in lines}:
            glyphs = []
            markers = defaultdict(list)
            for line in lines:
                if line.column != column:
                    continue
                # The first choice can share its baseline with a trailing question score.
                score = SCORE.search(line.text) if "①" in line.text else None
                score_ink = range(*score.span()) if score and score.end() == len(line.text) else ()
                for i, (char, (x, _)) in enumerate(zip(line.text, line.glyph_spans)):
                    if i in score_ink:
                        continue
                    if char in MARKERS:
                        markers[char].append((line, x))
                    elif char.strip():
                        glyphs.append((char, line, x))
            pages.append((page.number + 1, questions, glyphs, "".join(c for c, _, _ in glyphs), markers))
    findings = []
    for table_id, prose, keys in groups:
        signature = "".join(prose)
        candidates = []
        for page, qs, glyphs, text, marks in pages:
            start = text.find(signature)
            if start >= 0:
                if text.find(signature, start + 1) >= 0:
                    candidates.clear()
                    break
                candidates.append((page, qs, glyphs, start, marks))
        if len(candidates) != 1:
            continue
        page, questions, glyphs, start, markers = candidates[0]
        measured = []
        for marker, text, ids in zip(MARKERS, prose, keys):
            selected = glyphs[start:start + len(text)]
            start += len(text)
            if any(key not in equations or equations[key]["page"] != page for key in ids):
                continue
            starts = {}
            for _, line, x in selected:
                starts[line.baseline] = min(starts.get(line.baseline, x), x)
            group = [equations[key] for key in ids]
            if any(not str(eq.get("base_line", "")).isdigit() for eq in group):
                continue
            for eq in group:
                x, top, _, bottom = eq["bbox"]
                y = top + (bottom - top) * int(eq["base_line"]) / 100
                nearest = min(starts, key=lambda v: abs(v - y))
                baseline = nearest if abs(nearest - y) <= ALIGNMENT_PT else y
                starts[baseline] = min(x, starts.get(baseline, x))
            measured.append((marker, group, starts))
        if not any(len(starts) > 1 for _, _, starts in measured):
            continue
        for marker, group, starts in measured:
            first, last = min(starts), max(starts)
            candidates = [(line, x) for line, x in markers[marker]
                          if first - 0.9 * line.size <= line.baseline <= last + 0.9 * line.size and x < starts[first]]
            if len(candidates) != 1:
                continue
            label, _ = candidates[0]
            record = dict(page=page, question=owner_for_line(questions, label), table_id=table_id, item=marker)
            # Tall first-line fractions have their own rule for the circled marker.
            if abs(label.baseline - first) > ALIGNMENT_PT and not any(
                re.search(r"\bover\b", eq.get("script", ""), re.I) and eq["bbox"][1] <= first <= eq["bbox"][3]
                for eq in group
            ):
                findings.append(dict(record, issue="long_choice_marker_baseline",
                                     first_baseline_pt=round(first, 2), marker_baseline_pt=round(label.baseline, 2),
                                     message="긴 선지 번호를 내용 첫 줄의 높이에 맞추세요."))
            for y in sorted(starts)[1:]:
                if abs(starts[y] - starts[first]) > ALIGNMENT_PT:
                    findings.append(dict(record, issue="long_choice_continuation_start", baseline_pt=round(y, 2),
                                         first_x_pt=round(starts[first], 2), continuation_x_pt=round(starts[y], 2),
                                         message="긴 선지의 이어지는 줄을 첫 줄의 본문 시작선에 맞추세요."))
    return findings
