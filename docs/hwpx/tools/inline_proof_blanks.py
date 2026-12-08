"""Check compact editable proof blanks that share a box with parenthesized math."""

from collections import defaultdict
import re


PAR = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
LABEL = re.compile(r"\([가나다라마바사아자차카타파하]\)")
PAREN_TOKEN = re.compile(r'"[^"]*"|[()]')
DYNAMIC_PAREN = re.compile(r"\b(?:LEFT|RIGHT)\b", re.IGNORECASE)
COMPACT_WIDTH = 2600
COMPACT_HEIGHT = 1400
ORDINARY_BASELINE = 88
BASELINE_TOLERANCE = 3
# The minimum saved outer margins preserve a 2.5pt ink gap across Hancom print and reopen.
# Match each measured equation control width before applying its margin requirement.
CALIBRATED_CLEARANCE = {
    ("left", "rm B it ("): (1152, 206),
    ("left", "rm D it ("): (1210, 206),
    ("right", ")"): (500, 206),
}


def blank_label(rectangle):
    position = rectangle.find(f"{PAR}pos")
    if position is None or position.get("treatAsChar") not in {"1", "true"}:
        return None
    text_path = f"{PAR}drawText/{PAR}subList/{PAR}p/{PAR}run/{PAR}t"
    label = "".join("".join(text.itertext()) for text in rectangle.findall(text_path)).strip()
    return label if LABEL.fullmatch(label) else None


def paragraph_items(paragraph):
    for run in paragraph.findall(f"{PAR}run"):
        for child in run:
            # A line break inside <hp:t> must still separate neighboring controls.
            if child.tag != f"{PAR}t" or len(child) or "".join(child.itertext()).strip():
                yield child


def math_script(node):
    if node is not None and node.tag == f"{PAR}equation":
        return node.findtext(f"{PAR}script", "")
    return ""


def encloses_blank(before, after):
    if not before.rstrip(" `\t\r\n").endswith("("):
        return False
    depth = 1
    for token in PAREN_TOKEN.findall(after):
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
            if depth == 0:
                return True
    return False


def containing_table(paragraph, parents):
    node = parents.get(paragraph)
    while node is not None and node.tag != f"{PAR}tbl":
        node = parents.get(node)
    return node


def dimensions(rectangle):
    size = rectangle.find(f"{PAR}sz")
    if size is None:
        return None, None, False
    try:
        width, height = int(size.get("width", "")), int(size.get("height", ""))
    except ValueError:
        return None, None, False
    absolute = all(size.get(relation, "ABSOLUTE") == "ABSOLUTE"
                   for relation in ("widthRelTo", "heightRelTo"))
    return width, height, absolute


def calibrated_fragment(equation):
    size = equation.find(f"{PAR}sz")
    return (equation.get("font") == "HancomEQN" and equation.get("version") == "Equation Version 60"
            and equation.get("baseUnit") == "1100" and size is not None
            and size.get("height") == "1268" and not DYNAMIC_PAREN.search(math_script(equation)))


def baseline_findings(location, label, delimiters, checked):
    for fragment in delimiters:
        if fragment in checked:
            continue
        checked.add(fragment)
        baseline = fragment.get("baseLine", "")
        if baseline.isdecimal() and abs(int(baseline) - ORDINARY_BASELINE) <= BASELINE_TOLERANCE:
            continue
        yield {
            "code": "inline-proof-blank-baseline",
            "location": f"{location} equation#{fragment.get('id', '없음')}",
            "label": label,
            "baseline": baseline or None,
            "message": (f"{label} 상자에 붙은 일반 괄호의 수식 기준선을 {ORDINARY_BASELINE}로 조정하세요. "
                        f"현재 값은 {baseline or '미지정'}입니다."),
        }


def outer_margin(node, side):
    margins = node.find(f"{PAR}outMargin")
    try:
        return int(margins.get(side, "0")) if margins is not None else 0
    except ValueError:
        return 0


def clearance_findings(location, label, blank, delimiters):
    for side, fragment in zip(("left", "right"), delimiters):
        script = " ".join(math_script(fragment).split())
        profile = CALIBRATED_CLEARANCE.get((side, script))
        if profile is None:
            continue
        control_width, minimum = profile
        size = fragment.find(f"{PAR}sz")
        if size.get("width") != str(control_width) or size.get("widthRelTo", "ABSOLUTE") != "ABSOLUTE":
            continue
        opposite = "right" if side == "left" else "left"
        actual = outer_margin(blank, side) + outer_margin(fragment, opposite)
        if actual < minimum:
            yield {
                "code": "inline-proof-blank-clearance",
                "location": f"{location} equation#{fragment.get('id', '없음')}",
                "label": label,
                "margin_pt": actual / 100,
                "minimum_margin_pt": minimum / 100,
                "message": (f"{label} 상자와 괄호 사이의 양쪽 바깥 여백 합을 {minimum / 100:g}pt 이상으로 "
                            f"조정하세요. 현재 {actual / 100:g}pt입니다."),
            }


def audit_inline_proof_blanks(sections):
    """Return size findings for (member path, parsed section element) pairs."""
    issues = []
    for name, section in sections:
        parents = {child: parent for parent in section.iter() for child in parent}
        blanks_by_table = defaultdict(list)
        for paragraph in section.iter(f"{PAR}p"):
            items = [None, *paragraph_items(paragraph), None]
            for before, item, after in zip(items, items[1:], items[2:]):
                if item is None or item.tag != f"{PAR}rect" or not (label := blank_label(item)):
                    continue
                left, right = math_script(before), math_script(after)
                if not (left or right):
                    continue
                table = containing_table(paragraph, parents)
                if table is not None:
                    delimiters = (before, after) if encloses_blank(left, right) else ()
                    blanks_by_table[table].append((paragraph, item, label, delimiters))
        checked_fragments = set()
        for table, blanks in blanks_by_table.items():
            if not any(delimiters for _, _, _, delimiters in blanks):
                continue
            for paragraph, blank, label, delimiters in blanks:
                width, height, absolute = dimensions(blank)
                ids = (table.get("id", "없음"), paragraph.get("id", "없음"), blank.get("id", "없음"))
                location = f"{name} tbl#{ids[0]} p#{ids[1]} rect#{ids[2]}"
                if (width, height, absolute) == (COMPACT_WIDTH, COMPACT_HEIGHT, True):
                    if delimiters and all(calibrated_fragment(fragment) for fragment in delimiters):
                        issues.extend(baseline_findings(location, label, delimiters, checked_fragments))
                        issues.extend(clearance_findings(location, label, blank, delimiters))
                    continue
                actual = (f"현재 {width / 100:g} × {height / 100:g}pt입니다."
                          if width is not None else "현재 상자의 크기 값을 읽을 수 없습니다.")
                if width is not None and not absolute:
                    actual = "현재 상자에 상대 크기가 지정되어 있습니다."
                issues.append({
                    "code": "inline-proof-blank-size",
                    "location": location,
                    "label": label,
                    "width_pt": width / 100 if width is not None else None,
                    "height_pt": height / 100 if height is not None else None,
                    "bracketed": bool(delimiters),
                    "message": f"{label} 수식 빈칸 상자의 절대 크기를 26 × 14pt로 맞추세요. {actual}",
                })
    return issues
