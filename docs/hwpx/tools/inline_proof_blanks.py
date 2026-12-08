"""Check native Hancom BOX labels for inference blanks in editable HWPX."""

from collections import defaultdict
import re

from equation_style import group_closings
from statistics_spacing import TOKEN


PAR = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
LABEL = re.compile(r'\([가나다라마바사아자차카타파하]\)|[A-Z]')
QUESTION = re.compile(r"^\s*(\d+)\.(?:\s|$)")
SPACING = {'`', '~', 'rm', 'it'}
NATIVE_BOX_VERSION = 'Equation Version 60'
TRAILING_OPERATOR = {'=', '<', '>', '≤', '≥', '≠', 'leq', 'geq', 'neq',
                     '+', '-', '*', '/', 'times', 'divide', 'bullet', 'over', '±', '×', '÷'}
LEADING_OPERATOR = {'=', 'times', 'divide', 'bullet', 'over', '×', '÷', '^', '_'}
PROSE_PROMPT = re.compile(r"(?:값은|개수는|공차는|좌표는|길이는|비는|계수는|넓이는|확률은)\s*[:：]?\s*$")
PROSE_RESULT = re.compile(r"^(?:이다|이므로|이어서|으로|인|이 된다|가 된다)")
PROOF_WORDING = re.compile(r"(?:증명한|증명하는|과정이|과정의|과정과)")
CURSOR_MARK = re.compile(r"[\^_]\{(?:it|rm|\{\})*\}", re.IGNORECASE)


def tokens_of(script):
    return [match.group() for match in TOKEN.finditer(script)]


def label_payload(tokens):
    value = ''.join(token for token in tokens if token not in {'`', '~'})
    while (clean := CURSOR_MARK.sub('', value)) != value:
        value = clean
    return value.replace('{}', '').strip('{}')


def box_arguments(tokens, closings):
    """Yield (command, argument end, label, valid) for actual BOX-label attempts."""
    for command, token in enumerate(tokens):
        if token.lower() != 'box':
            continue
        opening = command + 1
        end = closings.get(opening)
        grouped = end is not None and tokens[opening] == '{'
        # For an incomplete group, recover only the immediate label, never a distant one.
        payload = tokens[opening + 1:end] if grouped else tokens[opening:opening + 8]
        material = label_payload(payload)
        if material.startswith('"') and material.endswith('"'):
            material = f'"{material[1:-1].strip()}"'
        text = material.strip('"')
        label = text if LABEL.fullmatch(text) else None
        if not label:
            prefix = re.match(r'^"?(\([가나다라마바사아자차카타파하]\))', material)
            label = prefix[1] if prefix else None
        if not label and (partial := re.fullmatch(r'"?(\([가나다라마바사아자차카타파하])"?', material)):
            label = partial[1] + ')'
        if label:
            yield command, end, label, bool(grouped and material in {label, f'"{label}"'})


def is_visible_pair(tokens, start, end):
    return (tokens[start] in {'(', '['} or
            (tokens[start] in {'{', '|'} and (start > 0 and tokens[start - 1].lower() == 'left'
                                                or tokens[end - 1].lower() == 'right')))


def adaptive_pair(tokens, start, end):
    return (start > 0 and tokens[start - 1].lower() == 'left'
            and tokens[end - 1].lower() == 'right')


def unmatched_parenthesis(tokens, closings, command):
    opens = set(closings)
    closes = set(closings.values())
    return (any(token in {'(', '['} and index not in opens for index, token in enumerate(tokens[:command]))
            or any(token in {')', ']'} and index not in closes
                   for index, token in enumerate(tokens[command + 1:], command + 1)))


def check_equation(script):
    if 'box' not in script.lower():
        return set(), False, []
    tokens = tokens_of(script)
    closings = group_closings(tokens)
    labels = set()
    findings = []
    standalone = False
    for command, end, label, valid in box_arguments(tokens, closings):
        if not valid:
            findings.append(('proof-blank-box-script', label, '빈칸 표지가 하나의 BOX 중괄호 안에 온전히 들어가도록 입력하세요.'))
            continue
        labels.add(label)
        remaining = tokens[:command] + tokens[end + 1:]
        standalone = all(token.lower() in SPACING | {'{', '}'} for token in remaining)
        pairs = [(start, closing) for start, closing in closings.items()
                 if start < command < end < closing and is_visible_pair(tokens, start, closing)]
        if (unmatched_parenthesis(tokens, closings, command)
                or any(not adaptive_pair(tokens, start, closing) for start, closing in pairs)):
            findings.append(('proof-blank-box-delimiters', label,
                             '빈칸의 기존 바깥 괄호를 같은 수식의 LEFT·RIGHT 쌍으로 맞추세요.'))
    return labels, standalone, findings


def paragraph_items(paragraph):
    for run in paragraph.findall(f"{PAR}run"):
        for child in run:
            if child.tag != f"{PAR}t" or len(child) or node_text(child).strip():
                yield child


def node_text(node):
    return ''.join(node.itertext())


def math_script(node):
    if node is not None and node.tag == f"{PAR}equation":
        return node.findtext(f"{PAR}script", "")
    return ""


def prose(node):
    return node_text(node).strip() if node is not None and node.tag == f"{PAR}t" else ""


def meaningful_math(node):
    tokens = [token.lower() for token in tokens_of(math_script(node)) if token.lower() not in SPACING]
    while tokens and tokens[0] == '{' and group_closings(tokens).get(0) == len(tokens) - 1:
        tokens = tokens[1:-1]
    return tokens


def equation_continues(before, after):
    left, right = meaningful_math(before), meaningful_math(after)
    if left and left[-1] in TRAILING_OPERATOR:
        return True
    if right and right[0] in LEADING_OPERATOR:
        return True
    if left and right and left[-1] in {'(', '['}:
        closings = group_closings(left + right)
        return closings.get(len(left) - 1, -1) >= len(left)
    return False


def one_cell_table(table):
    rows = table.findall(f"{PAR}tr")
    return len(rows) == 1 and len(rows[0].findall(f"{PAR}tc")) == 1


def legacy_label(node):
    """Recognize labeled frame objects, never infer bitmap contents from dimensions."""
    if node is None:
        return None
    if node.tag == f"{PAR}pic":
        texts = [node.get('alt', ''), node.get('description', ''),
                 node.findtext(f"{PAR}shapeComment", "") or ""]
        for text in texts:
            if LABEL.fullmatch(text.strip()):
                return text.strip()
        return None
    if node.tag == f"{PAR}rect":
        layer = node.find(f"{PAR}drawText/{PAR}subList")
    elif node.tag == f"{PAR}tbl":
        layer = node
    else:
        return None
    if layer is None or any(child is not layer and child.tag in {
        f"{PAR}rect", f"{PAR}tbl", f"{PAR}pic", f"{PAR}equation", f"{PAR}container"
    } for child in layer.iter()):
        return None
    text = ''.join(node_text(t) for t in layer.iter(f"{PAR}t")).strip()
    return text if LABEL.fullmatch(text) else None


def closest_frame(paragraph, parents):
    node = parents.get(paragraph)
    while node is not None:
        if ((node.tag == f"{PAR}tbl" and one_cell_table(node))
                or (node.tag == f"{PAR}rect" and node.find(f"{PAR}drawText") is not None)):
            return node
        node = parents.get(node)
    return None


def wording_slot(before, after):
    return bool(PROSE_PROMPT.search(prose(before)) and PROSE_RESULT.match(prose(after)))


def treated_as_character(control):
    position = control.find(f"{PAR}pos")
    return position is not None and position.get('treatAsChar') in {'1', 'true'}


def group_labels(control):
    if control.tag != f"{PAR}container":
        return []
    members = (child for group in control.iter(f"{PAR}container") for child in group
               if child.tag in {f"{PAR}rect", f"{PAR}pic", f"{PAR}tbl"})
    labels = [label for child in members if (label := legacy_label(child)) and label.startswith('(')]
    return labels if len(set(labels)) >= 2 else []


def neighboring_item(paragraph, siblings, direction):
    neighbor = siblings.get(paragraph)
    if neighbor is None or neighbor.tag != f"{PAR}p" or any(
        element.get(attribute) in {'1', 'true'}
        for element in (paragraph, neighbor) for attribute in ('pageBreak', 'columnBreak')
    ):
        return None
    items = list(paragraph_items(neighbor))
    return items[0 if direction == 'next' else -1] if items else None


def finding(code, member, paragraph, control, label, message):
    pos = f"{member} p#{paragraph.get('id', '없음')}"
    role = control.tag.rsplit('}', 1)[-1]
    return {
        'code': code, 'location': f"{pos} {role}#{control.get('id', '없음')}",
        'label': label, 'message': f"{label} {message}",
    }


def audit_inline_proof_blanks(sections, *, native_proofs=None):
    """Return editable-BOX findings and optionally collect labels for print review."""
    issues = []
    for name, section in sections:
        parents = {child: parent for parent in section.iter() for child in parent}
        previous = {}
        following = {}
        for parent in section.iter():
            for before, after in zip(parent, list(parent)[1:]):
                previous[after] = before
                following[before] = after
        framed_candidates = defaultdict(list)
        recognized_proof_frames = set()
        question = None
        proof_wording = False
        for paragraph in section.iter(f"{PAR}p"):
            items = [None, *paragraph_items(paragraph), None]
            first = next((item for item in items[1:-1]
                          if item.tag not in {f"{PAR}ctrl", f"{PAR}secPr", f"{PAR}colPr"}), None)
            if match := QUESTION.match(prose(first)):
                question = int(match[1])
                proof_wording = False
            proof_wording |= any(PROOF_WORDING.search(prose(node)) for node in items)
            frame = closest_frame(paragraph, parents)
            for before, node, after in zip(items, items[1:], items[2:]):
                if node is None:
                    continue
                own_paragraph = before is None and after is None
                if own_paragraph:
                    before = neighboring_item(paragraph, previous, 'previous')
                    after = neighboring_item(paragraph, following, 'next')
                if node.tag == f"{PAR}equation":
                    script = math_script(node)
                    labels, standalone, errors = check_equation(script)
                    for code, label, message in errors:
                        issues.append(finding(code, name, paragraph, node, label, message))
                    if labels and node.get('version') != NATIVE_BOX_VERSION:
                        issues.append(finding('proof-blank-box-version', name, paragraph, node,
                                              sorted(labels)[0], f'BOX가 한컴에서 테두리로 표시되도록 수식 버전을 {NATIVE_BOX_VERSION}으로 지정하세요.'))
                    if labels and frame is not None:
                        recognized_proof_frames.add(frame)
                        if native_proofs is not None and question is not None and node.get('version') == NATIVE_BOX_VERSION:
                            native_proofs.setdefault(question, set()).update(
                                label[1:-1] for label in labels if label.startswith('('))
                    if labels and (standalone or not own_paragraph) and equation_continues(before, after):
                        issues.append(finding('proof-blank-box-split', name, paragraph, node,
                                              sorted(labels)[0], '수식의 나머지 기호와 하나의 BOX 수식 개체로 묶으세요.'))
                    elif not labels and not errors:
                        literal = label_payload(tokens_of(script)).strip('"')
                        if literal.startswith('(') and LABEL.fullmatch(literal) and equation_continues(before, after):
                            issues.append(finding('proof-blank-native-box', name, paragraph, node, literal,
                                                  '따로 입력한 표지를 식 안의 BOX로 묶으세요.'))
                    continue
                if proof_wording and (labels := group_labels(node)):
                    issues.append(finding('proof-blank-native-box', name, paragraph, node,
                                          ', '.join(labels), '묶음 개체의 빈칸들을 편집 가능한 한글 수식 BOX로 조판하세요.'))
                    continue
                label = legacy_label(node)
                literal = prose(node)
                attached = bool((label or LABEL.fullmatch(literal)) and equation_continues(before, after))
                if not label and attached:
                    label = literal
                if not label:
                    continue
                operand = attached or wording_slot(before, after)
                record = (paragraph, node, label)
                if operand:
                    issues.append(finding('proof-blank-native-box', name, *record,
                                          '별도 사각형·표·그림 대신 한글 수식의 BOX로 조판하세요.'))
                    if frame is not None:
                        recognized_proof_frames.add(frame)
                elif frame is not None and node.tag != f"{PAR}pic" and treated_as_character(node):
                    framed_candidates[frame].append(record)
        for frame, records in framed_candidates.items():
            if frame not in recognized_proof_frames:
                continue
            for record in records:
                issues.append(finding('proof-blank-native-box', name, *record,
                                      '증명 안의 빈칸을 편집 가능한 한글 수식 BOX로 조판하세요.'))
    return issues
