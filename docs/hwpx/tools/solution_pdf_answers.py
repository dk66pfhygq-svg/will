"""Compare printed solution headings and final answer lines with an ordered ledger."""

from collections import Counter, defaultdict
from dataclasses import replace
import re
import unicodedata

import fitz

from native_layout import Rule, page_report, vector_boxes
from print_line_flow import BASELINE_TOLERANCE_PT, line_images, printed_body
from source_compare import read_lines
from solution_answers import ANSWER_MARK, normalize_answer, parse_solution_heading, resolve_labels


def verified_glyph_map(proof, pdf_sha256):
    """Use independent readings of private-use glyphs only for the exact PDF they describe."""
    if not isinstance(proof, dict) or not isinstance(proof.get("sha256"), str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", proof["sha256"]):
        raise ValueError("pdf_glyphs.sha256에는 판독한 PDF의 SHA-256을 지정합니다.")
    if not isinstance(proof.get("fonts"), dict) or not proof["fonts"]:
        raise ValueError("pdf_glyphs.fonts에는 글꼴별 전용 문자 판독표가 필요합니다.")
    result = {}
    for font, entries in proof["fonts"].items():
        if not isinstance(font, str) or not font.strip() or not isinstance(entries, dict) or not entries:
            raise ValueError("pdf_glyphs에 PDF의 글꼴 이름과 판독한 문자를 지정합니다.")
        readings = {}
        for code, value in entries.items():
            match = re.fullmatch(r"U\+([0-9A-Fa-f]{4,6})", code) if isinstance(code, str) else None
            point = int(match[1], 16) if match else 0
            if point > 0x10FFFF or unicodedata.category(chr(point)) != "Co" or chr(point) in readings:
                raise ValueError(f"pdf_glyphs의 {font}에서 전용 문자 코드를 확인하세요: {code}")
            if (not isinstance(value, str) or len(value) != 1 or not value.isprintable()
                    or value.isspace() or value == "\ufffd"):
                raise ValueError(f"pdf_glyphs의 {font} {code}에는 확인한 문자 한 개가 필요합니다.")
            readings[chr(point)] = value
        result[font] = readings
    return result if proof["sha256"].lower() == pdf_sha256 else None


# A standalone label can touch a formula or option glyph. Do not match prose
# such as "정답률", "정답은", or a heading for the quick-answer table.
ANSWER = re.compile(r"^\s*(?:\[\s*(?:정\s*)?답\s*\]|(?:정\s*)?답(?![가-힣]))\s*[:：]?\s*(.*)$")


def unreadable(text):
    return any(char == "\ufffd" or unicodedata.category(char) == "Co" for char in text)


def private_glyphs(page, glyph_map):
    """Attach manually verified substitutions only to the exact font's glyphs."""
    indexed = defaultdict(list)
    if glyph_map:
        for block in page.get_text("rawdict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    font_map = glyph_map.get(span["font"], {})
                    for glyph in span["chars"]:
                        char = glyph["c"]
                        if len(char) == 1 and unicodedata.category(char) == "Co":
                            key = glyph["bbox"][0], glyph["bbox"][2], char
                            indexed[key].append((glyph["origin"][1], font_map.get(char, char)))
    return indexed


def separate_answer_label(line):
    """Recover the missing word boundary of a tab-separated, printed 정답 label.

    Only the label's edges can acquire a separator. A gap inside the answer stays
    observable through the original glyph boxes and is checked by visible_answer.
    """
    breaks = set()
    for label in re.finditer('정답', line.text):
        for i in (label.start(), label.end()):
            if not 0 < i < len(line.text) or line.text[i - 1].isspace() or line.text[i].isspace():
                continue
            left, right = line.glyph_spans[i - 1][1], line.glyph_spans[i][0]
            # Use the same word-space scale as the printed heading alignment check.
            if right - left >= 0.3 * line.size:
                breaks.add(i)
    if not breaks:
        return line
    characters, boxes = [], []
    for i, (char, span) in enumerate(zip(line.text, line.glyph_spans, strict=True)):
        if i in breaks:
            characters.append(' ')
            boxes.append((line.glyph_spans[i - 1][1], span[0]))
        characters.append(char)
        boxes.append(span)
    return replace(line, text=''.join(characters), glyph_spans=tuple(boxes))


def physical_rows(lines, private):
    """Rejoin font runs with slight baseline drift in their actual x order."""
    groups = []
    for line in lines:  # printed_body returns columns first, then baselines
        if groups:
            first = groups[-1][0]
            if (line.column == first.column and line.baseline - first.baseline
                    <= min(1.5, min(first.size, line.size) * 0.15)):
                groups[-1].append(line)
                continue
        groups.append([line])
    for group in groups:
        if len(group) == 1 and not private:
            line = separate_answer_label(group[0])
            yield line, line.text
            continue
        # A baseline can contain the first and last fragments of a heading,
        # while the number sits between them on a slightly shifted baseline.
        chars = []
        bounds = fitz.Rect()
        for part in group:
            bounds |= part.bounds
            for (left, right), char in zip(part.glyph_spans, part.text, strict=True):
                values = {value for y, value in private.get((left, right, char), ())
                          if abs(y - part.baseline) <= BASELINE_TOLERANCE_PT}
                value = values.pop() if len(values) == 1 else char
                chars.extend((left, right, c) for c in value)
        chars.sort(key=lambda entry: entry[0])
        text = "".join(c for _, _, c in chars)
        spans = tuple((left, right) for left, right, _ in chars)
        line = separate_answer_label(replace(group[0], bounds=bounds, text=text, glyph_spans=spans))
        yield line, line.text


def page_ink(page, geometry):
    """Separate invisible text and candidate vector ink from the measured frame."""
    hidden = [fitz.Rect(span["bbox"]) for span in page.get_texttrace()
              if span["type"] == 3 or span["opacity"] == 0]
    frame = [Rule(**geometry[key]) if geometry.get(key) else None
             for key in ("divider", "footer", "header")]
    vectors = list(vector_boxes(page.get_drawings(), page.rect, *frame))
    return hidden, vectors


def visible_answer(page_lines, line, match, images, axis, hidden, vectors):
    answer = match[1].strip()
    if not answer or unreadable(answer):
        return answer, "printed_answer_unreadable"
    if any(line.bounds.intersects(box) for box in hidden):
        return answer, "printed_answer_visibility_unconfirmed"
    # A gap from the label to the first answer glyph is normal. A large gap
    # between two parts of the answer may separate distinct table/column cells.
    spans = [bounds for char, bounds in zip(line.text[match.start(1):],
                                            line.glyph_spans[match.start(1):], strict=True)
             if not char.isspace()]
    if any(right[0] - left[1] > 1.5 * line.size for left, right in zip(spans, spans[1:])):
        return answer, "printed_answer_fragments_detached"
    label_end = len(line.text[:match.start(1)].rstrip())
    left = line.glyph_spans[label_end - 1][1] if label_end else line.bounds.x0
    strip = fitz.Rect(left - 0.5, line.bounds.y0, line.bounds.x1 + 1.5 * line.size, line.bounds.y1)
    if axis and line.column == 0:
        strip.x1 = min(strip.x1, axis)
    if any(image.intersects(strip) for image in line_images(line, images, axis)):
        return answer, "printed_answer_has_image"
    for box in vectors:
        # Ignore broad backgrounds enclosing the text strip. A short stroke
        # (including a zero-height horizontal line) can itself be a symbol.
        if strip in box:
            continue
        painted = box + (-0.5, -0.5, 0.5, 0.5)
        if painted.intersects(strip):
            return answer, "printed_answer_has_vector"
    # Raised powers and stacked fractions may not belong to the extracted
    # baseline. Do not certify or reject only the readable part of a formula.
    for other, _ in page_lines:
        if (other is not line and other.column == line.column and
                abs(other.baseline - line.baseline) < max(other.size, line.size) and
                other.bounds.x1 > line.bounds.x0 and
                other.bounds.y0 < line.bounds.y1 and other.bounds.y1 > line.bounds.y0):
            return answer, "printed_answer_has_offset_text"
    return answer, None


def read_print(document, records, layout, glyph_map, reviews):
    sections = tuple(dict.fromkeys(q.section for q in records if q.section))
    observed = []
    active = None
    section = ""
    for page in document:
        page_no = page.number + 1
        geometry = (layout[page.number] if layout is not None else
                    page_report(page, page_no, "solution", False)[0])
        lines, _, images, axis = printed_body(page, geometry=geometry)
        rows = list(physical_rows(lines, private_glyphs(page, glyph_map)))
        if page.rotation or not rows:
            reviews.append(dict(code="printed_page_unreadable", page=page_no))
            active = None
            section = ""
            continue
        if not axis:
            # A page with no discoverable divider can still be single-column.
            # Do not invent reading order when markers start on both sides or
            # a full-width answer table cannot be separated from the body.
            anchors = [line.box.x0 for line in read_lines(page)
                       if ANSWER.match(line.text) or parse_solution_heading(line.text, sections)]
            if ((anchors and max(anchors) - min(anchors) > page.rect.width * 0.25
                 and geometry.get("layout") != "full_width") or
                    any("빠른정답" in "".join(text.split()) for _, text in rows)):
                reviews.append(dict(code="printed_reading_regions_unclear", page=page_no))
                active = None
                section = ""
                continue
        hidden, vectors = page_ink(page, geometry)
        for line, text in rows:
            where = dict(page=page_no, column=line.column + 1,
                         bbox_pt=[round(v, 2) for v in line.bounds])
            obscured = any(line.bounds.intersects(box) for box in hidden)
            if text.strip() in sections:
                active = None
                section = "" if obscured else text.strip()
                if obscured:
                    reviews.append(dict(code="printed_heading_visibility_unconfirmed", text=text, **where))
                continue
            # A line like "정답 2번" explicitly introduces an answer, even
            # though it could also resemble a numbered heading syntactically.
            answer = ANSWER_MARK.match(text) or ANSWER.match(text)
            if not answer:
                heading = parse_solution_heading(text, sections)
                if not heading:
                    continue
                if obscured:
                    reviews.append(dict(code="printed_heading_visibility_unconfirmed", text=text, **where))
                    active = None
                    continue
                group, number = heading
                if group and group != section:
                    section = ""  # A differently qualified heading ends the standalone section.
                active = dict(section=group or section, number=number, text=text,
                              answers=[], **where)
                observed.append(active)
                answer = ANSWER_MARK.search(text)
            if answer:
                value, reason = visible_answer(rows, line, answer, images, axis, hidden, vectors)
                if active is None:
                    reviews.append(dict(code="printed_answer_without_heading", value=value, **where))
                else:
                    active["answers"].append(dict(value=value, review=reason, **where))
    return observed


def compare_pdf_answers(document, records, *, page_layout=None, glyph_map=None):
    """Return coverage, observed reading order and per-item answer evidence.

    records are validated SolutionQuestion instances in source order.
    page_layout, when supplied, contains native_layout's per-page reports.
    glyph_map is a font-name mapping already bound by the caller to this PDF's
    SHA-256. With no mapping, private-use characters always require review.
    """
    issues, reviews = [], []
    observed = read_print(document, records, page_layout, glyph_map, reviews)
    labels = [(item["section"], item["number"]) for item in observed]
    keys = resolve_labels(labels, records)
    expected_order = [q.key for q in records]
    expected = set(expected_order)
    found = defaultdict(list)
    for key, item in zip(keys, observed, strict=True):
        if key is None:
            reviews.append(dict(code="printed_heading_ambiguous", **item))
        else:
            found[key].append(item)
            if key not in expected:
                issues.append(dict(code="printed_heading_unexpected", **item))
    # Missing/unreadable headings should not turn a scan into a mismatch. An
    # inversion among clearly identified headings is independent evidence.
    order = list(dict.fromkeys(key for key in keys if key in expected))
    if order != [key for key in expected_order if key in found]:
        issues.append(dict(code="printed_heading_order", observed=order,
                           expected=[key for key in expected_order if key in found]))

    items = []
    for q in records:
        matches = found[q.key]
        result = dict(section=q.section, number=q.number, expected=q.answer)
        reason = None
        status = "review"
        if not matches:
            reason = "printed_heading_unconfirmed"
        elif len(matches) > 1:
            status, reason = "fail", "printed_heading_duplicate"
            result["pages"] = [entry["page"] for entry in matches]
        else:
            row, = matches
            result.update(page=row["page"], column=row["column"])
            answers = row["answers"]
            if sum(not answer["review"] for answer in answers) > 1:
                status, reason = "fail", "printed_answer_duplicate"
                result["observed_answers"] = [answer["value"] for answer in answers]
            elif len(answers) != 1:
                reason = "printed_answer_unconfirmed"
                result["answer_count"] = len(answers)
            else:
                answer, = answers
                result.update(observed=answer["value"], answer_page=answer["page"],
                              answer_bbox_pt=answer["bbox_pt"])
                reason = answer["review"]
                if not reason:
                    status = "pass" if normalize_answer(answer["value"]) == normalize_answer(q.answer) else "fail"
                    if status == "fail":
                        reason = "printed_answer_mismatch"
        result["status"] = status
        if reason:
            result["code"] = reason
            (issues if status == "fail" else reviews).append(dict(result))
        items.append(result)
    counts = Counter(item["status"] for item in items)
    return dict(status="fail" if issues else "review" if reviews else "pass",
                issues=issues, reviews=reviews, items=items, observed=observed,
                counts=dict(expected=len(records), observed=len(observed), matched=counts["pass"]))
