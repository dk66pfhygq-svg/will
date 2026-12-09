"""Measure when a complete question fits on one line and its score fits beside ①."""

from dataclasses import dataclass
from statistics import median
import re

from choice_layout import MARKERS
from print_line_flow import line_images, printed_body
from score_notation import SCORE
from source_compare import QUESTION


ALIGNMENT_PT = 2.0
FIT_TOLERANCE_PT = 0.5


def heading_number(line):
    # Earlier sheets use an 11.4-pt number with a 10.5-pt body.
    return QUESTION.match(line.text) if line.size > 11.05 else None


def question_groups(lines):
    for col in {line.column for line in lines}:
        number, group = None, []
        for line in (line for line in lines if line.column == col):
            heading = heading_number(line)
            if heading:
                if group:
                    yield number, group
                number, group = int(heading[1]), []
            if number is not None:
                group.append(line)
        if group:
            yield number, group


def score_free_bounds(line, indices, images, axis):
    """Measure actual text plus inline objects, excluding only the identified score."""
    spans = [span for index, (char, span) in enumerate(zip(line.text, line.glyph_spans))
             if char.strip() and index not in indices]
    spans.extend((box.x0, box.x1) for box in line_images(line, images, axis))
    return (min(x0 for x0, _ in spans), max(x1 for _, x1 in spans)) if spans else None


def word_gap(lines):
    spaces = [line.glyph_spans[i + 1][0] - line.glyph_spans[i - 1][1]
              for line in lines for i in range(1, len(line.text) - 1)
              if line.text[i].isspace() and not line.text[i - 1].isspace() and not line.text[i + 1].isspace()
              and 0 < line.glyph_spans[i + 1][0] - line.glyph_spans[i - 1][1] <= line.size]
    return median(spaces) if spaces else 0.5 * min(line.size for line in lines)


def duplicate_heading_space(line, gap):
    mark = re.match(r"^\d+\.(\s{2,})(?=\S)", line.text)
    if not mark:
        return 0
    end = line.glyph_spans[mark.start(1) - 1][1]
    start = line.glyph_spans[mark.end(1)][0]
    return max(0, start - end - gap)


def right_edge(lines, first, geometry):
    header, divider = geometry.get("header"), geometry.get("divider")
    if not header or not divider:
        return None
    if first.column == 1:
        return header["end"]
    headings = [line.bounds.x0 for line in lines if line.column == 1
                and heading_number(line)]
    return 2 * divider["position"] - min(headings) if headings else None


@dataclass(frozen=True)
class ScoreLabel:
    text: str
    indices: tuple
    left: float
    right: float


def separate_labels(page):
    """Keep a dedicated score span identifiable even when it overlaps an option."""
    import fitz

    labels = []
    raw = page.get_text("rawdict", flags=fitz.TEXTFLAGS_TEXT)
    for block in raw["blocks"]:
        for line in block.get("lines", []):
            chars = [c for span in line["spans"] for c in span["chars"]]
            for m in SCORE.finditer("".join(c["c"] for c in chars)):
                saved = chars[m.start():m.end()]
                labels.append((m.group(), saved[0]["origin"][1],
                               {(c["c"], c["bbox"][0], c["bbox"][2]) for c in saved}))
    return labels


def labels_on_line(line, separate):
    found = {}
    for m in SCORE.finditer(line.text):
        left, right = line.glyph_spans[m.start()][0], line.glyph_spans[m.end() - 1][1]
        found[left, right] = ScoreLabel(m.group(), tuple(range(m.start(), m.end())), left, right)
    for value, y, glyphs in separate:
        if abs(y - line.baseline) > 0.3:
            continue
        indices = tuple(i for i, (ch, (x0, x1)) in enumerate(zip(line.text, line.glyph_spans))
                        if (ch, x0, x1) in glyphs)
        if indices and len(indices) == len(glyphs):
            left = min(line.glyph_spans[i][0] for i in indices)
            right = max(line.glyph_spans[i][1] for i in indices)
            found[left, right] = ScoreLabel(value, indices, left, right)
    return found.values()


def position_on_page(page, geometry):
    lines, _, images, axis = printed_body(page, geometry=geometry)
    separate = separate_labels(page)
    issues, reviews, measured = [], [], []
    if axis is None:
        return issues, reviews, measured
    for number, group in question_groups(lines):
        choice_rows = [i for i, line in enumerate(group) if line.text.startswith("①")]
        scores = [(i, match) for i, line in enumerate(group) for match in labels_on_line(line, separate)]
        if len(choice_rows) != 1 or len(scores) != 1:
            continue
        idx = choice_rows[0]
        first = group[idx]
        if idx == 0 or not all(mark in "".join(line.text for line in group[idx:]) for mark in MARKERS):
            continue
        score_index, score = scores[0]
        source = group[score_index]
        begin, end = score.left, score.right
        near_first = abs(source.baseline - first.baseline) <= 0.65 * first.size and begin > first.bounds.x0
        at_options = near_first or score_index >= idx
        right = right_edge(lines, first, geometry)
        if right is None:
            continue
        upper = [line for line in group[:idx] if not (line is source and near_first)]
        # Only a short, complete numbered stem immediately followed by choices is eligible.
        if (not upper or len(upper) > 3 or first.baseline - upper[-1].baseline > 3 * first.size
                or any(b.baseline - a.baseline > 3 * b.size for a, b in zip(upper, upper[1:]))):
            continue
        if any(box.height > 3 * first.size and box.x0 < right and box.x1 > group[0].bounds.x0
               and box.y0 < first.bounds.y1 and box.y1 > group[0].bounds.y0 for box in images):
            continue
        # A displayed equation or separate figure between text baselines also occupies
        # the stem. Without a continuous inline footprint this fit cannot be inferred.
        inline = [box for line in upper for box in line_images(line, images, axis)]
        if any(box.x0 < right and box.x1 > group[0].bounds.x0 and box.y0 > upper[0].bounds.y0
               and box.y1 < first.bounds.y0 and box not in inline for box in images):
            continue
        stem = []
        for line in upper:
            matches = score.indices if line is source else ()
            if box := score_free_bounds(line, matches, images, axis):
                stem.append((line, box))
        if not stem:
            continue
        ending = re.sub(SCORE, "", stem[-1][0].text).strip()
        if not ending.endswith(("?", "？", ".", "。")):
            continue
        gap = word_gap([line for line, _ in stem])
        stem_width = sum(x1 - x0 for _, (x0, x1) in stem) + gap * (len(stem) - 1)
        available = right - stem[0][1][0]
        score_width = end - begin
        choice_row = [line for line in group if abs(line.baseline - first.baseline) <= ALIGNMENT_PT]
        choice_ends = [box[1] for line in choice_row if (box := score_free_bounds(
            line, score.indices if line is source else (), images, axis))]
        if not choice_ends:
            continue
        choice_end = max(choice_ends)
        separation = word_gap(choice_row)
        later = next((line for line in group[idx + 1:] if line.baseline > first.baseline + ALIGNMENT_PT and line is not source), None)
        continuation = later is not None and later.baseline - first.baseline <= 3 * first.size and later.text[0] not in MARKERS
        record = dict(page=page.number + 1, question=number, score=score.text, first_choice_baseline_pt=round(first.baseline, 2),
                      score_baseline_pt=round(source.baseline, 2), score_right_pt=round(end, 2),
                      column_right_pt=round(right, 2), stem_width_pt=round(stem_width, 2),
                      with_score_width_pt=round(stem_width + gap + score_width, 2), column_width_pt=round(available, 2),
                      first_choice_right_pt=round(choice_end, 2))
        if not at_options:
            spare = duplicate_heading_space(stem[0][0], gap)
            combined = stem_width + gap + score_width
            if (idx >= 2 and spare > 0 and not source.text[max(score.indices) + 1:].strip()
                    and combined > available + FIT_TOLERANCE_PT
                    and combined - spare <= available + FIT_TOLERANCE_PT):
                reviews.append(dict(record, issue="score_fits_after_heading_spacing", excess_space_pt=round(spare, 2),
                                    message="문항 번호 뒤의 중복 공백을 정리하면 발문과 배점이 한 줄에 들어가는지 확인하세요."))
                continue
            # A new line must have been introduced by the score, with room to its
            # right after all choices occupying row one, including equation images.
            if (idx < 2 or source.text[max(score.indices) + 1:].strip()
                    or stem_width > available + FIT_TOLERANCE_PT
                    or stem_width + gap + score_width <= available + FIT_TOLERANCE_PT
                    or choice_end + separation + score_width > right + FIT_TOLERANCE_PT):
                continue
            if continuation:
                continue  # First choice is continued. Preserve its own reading width.
            reviews.append(dict(record, issue="score_forces_stem_wrap",
                                message="발문은 한 줄에 들어가고 첫 선지 줄 오른쪽에 배점 여유가 있습니다. 한컴에서 이 배치를 확인하세요."))
        else:
            if not source.text[max(score.indices) + 1:].strip() and min(score.indices) == 0 and source.baseline - first.baseline > 3 * first.size:
                continue  # An isolated later label has no unique visual attachment to this row.
            record["gap_pt"] = round(begin - choice_end, 2)
            measured.append(record)
            if len(stem) > 1 and stem_width <= available + FIT_TOLERANCE_PT:
                issues.append(dict(record, issue="choice_score_stem_still_wrapped",
                                   message="배점을 옮긴 뒤 한 줄에 들어가는 발문을 이어 쓰세요."))
            if continuation:
                box = score_free_bounds(later, (), images, axis)
                if box and choice_end + separation + box[1] - box[0] <= right + FIT_TOLERANCE_PT:
                    reviews.append(dict(record, issue="score_narrows_first_choice",
                                        message="배점 칸이 첫 선지를 다음 줄로 밀었는지 한컴 지면에서 확인하세요."))
            if abs(source.baseline - first.baseline) > ALIGNMENT_PT:
                issues.append(dict(record, issue="choice_score_baseline", message="배점을 첫 선지 줄 높이에 맞추세요."))
            if abs(right - end) > ALIGNMENT_PT:
                issues.append(dict(record, issue="choice_score_right_edge", message="배점의 닫는 대괄호를 해당 단 본문 오른쪽 끝에 맞추세요."))
            if begin - choice_end < separation - FIT_TOLERANCE_PT:
                issues.append(dict(record, issue="choice_score_separation", message="배점과 첫 선지 줄의 마지막 글자·수식 사이에 분리 여유를 두세요."))
    return issues, reviews, measured


def audit_score_choice_layout(document, page_layout):
    issues, reviews, measured = [], [], []
    for page, geometry in zip(document, page_layout, strict=True):
        found, candidates, positions = position_on_page(page, geometry)
        issues.extend(found)
        reviews.extend(candidates)
        measured.extend(positions)
    return issues, reviews, measured
