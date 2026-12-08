"""Find separately saved requests for the sum of a fraction's two variables."""

import re


PAR = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
QUESTION = re.compile(r"^\s*(\d{1,3})\.(?=\s|$)")
FRACTION = re.compile(r"([a-z])over([a-z])")
SUM = re.compile(r"([a-z])\+([a-z])")
QUESTION_ENDING = re.compile(r"^\s*의\s*값(?:을\s*구하시오\.|은\?)")
STATEMENT_ENDING = re.compile(r"^(?:이다\.|일\s*때,)$")


def paragraph_content(paragraph):
    """Read direct editable text and math, keeping other inline objects as boundaries."""
    parts = []
    text = []
    for run in paragraph.findall(f"{PAR}run"):
        for child in run:
            if child.tag == f"{PAR}t":
                text.append("".join(child.itertext()))
                continue
            if child.tag == f"{PAR}ctrl":
                continue
            if joined := "".join(text).strip():
                parts.append(("text", joined))
            text.clear()
            if child.tag == f"{PAR}equation":
                parts.append(("math", child.findtext(f"{PAR}script", "")))
            else:
                parts.append(("object", ""))
    if joined := "".join(text).strip():
        parts.append(("text", joined))
    return parts


def simple_math(script):
    return re.sub(r"[{}\s`]", "", script)


def matching_fraction_and_request(statement, request):
    if (len(statement) < 2 or len(request) < 2 or statement[-1][0] != "text"
            or not STATEMENT_ENDING.fullmatch(statement[-1][1])):
        return False
    first_kind, fraction_script = statement[-2]
    second_kind, sum_script = request[0]
    if first_kind != "math" or second_kind != "math":
        return False
    if request[1][0] != "text" or not QUESTION_ENDING.match(request[1][1]):
        return False
    fraction = FRACTION.fullmatch(simple_math(fraction_script))
    total = SUM.fullmatch(simple_math(sum_script))
    return bool(fraction and total and len(set(fraction.groups())) == 2
                and set(fraction.groups()) == set(total.groups()))


def audit_answer_flow(sections):
    """Return targeted findings for (member path, parsed section element) pairs."""
    issues = []
    for name, section in sections:
        for parent in [section, *section.iter(f"{PAR}subList")]:
            question = None
            previous = None
            previous_content = []
            for paragraph in parent:
                if paragraph.tag != f"{PAR}p":
                    previous = None
                    continue
                content = paragraph_content(paragraph)
                if content and content[0][0] == "text" and (label := QUESTION.match(content[0][1])):
                    question = int(label[1])
                elif (question is not None and previous is not None
                      and paragraph.get("pageBreak") not in {"1", "true"}
                      and paragraph.get("columnBreak") not in {"1", "true"}
                      and matching_fraction_and_request(previous_content, content)):
                    first_id = previous.get("id", "없음")
                    second_id = paragraph.get("id", "없음")
                    issues.append({
                        "code": "split-rational-answer-flow",
                        "location": f"{name} p#{first_id} → p#{second_id}",
                        "question": question,
                        "message": "분수로 제시한 값과 그 분자·분모의 합을 묻는 발문을 한 문단에서 이어지도록 조정하세요.",
                    })
                previous = paragraph
                previous_content = content
    return issues
