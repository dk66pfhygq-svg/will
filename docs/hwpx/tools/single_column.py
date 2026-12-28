"""Apply and check local leading for long exam questions kept in one column."""

from copy import deepcopy
import re

from score_notation import SCORE, score_value

PAR = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HEAD = "{http://www.hancom.co.kr/hwpml/2011/head}"
DEFAULT = 180
NUMBER = re.compile(r"^\s*(\d+)\.\s*$")


def column_plan(record):
    """The source page/column are provenance, not the destination coordinates."""
    if "single_column" not in record:
        return None
    plan = record["single_column"]
    if not isinstance(plan, dict) or set(plan) - {"source_page", "source_column", "line_spacing"}:
        raise ValueError("single_column에는 원문 쪽·단과 적용 줄 간격을 기록하세요.")
    page, column = plan.get("source_page"), plan.get("source_column")
    spacing = plan.get("line_spacing", DEFAULT)
    if (type(page) is not int or page < 1 or type(column) is not int or column not in (1, 2)
            or type(spacing) is not int or not 100 < spacing <= DEFAULT):
        raise ValueError("원문 쪽(1부터), 단(1·2), 줄 간격(100% 초과, 180% 이하 정수)을 확인하세요.")
    return dict(source_page=page, source_column=column, line_spacing=spacing)


def heading(paragraph):
    for run in paragraph.findall(PAR + "run"):
        text = "".join("".join(t.itertext()) for t in run.findall(PAR + "t")).strip()
        if text:
            match = NUMBER.fullmatch(text)
            return int(match[1]) if match else None
    return None


def text_paragraph(paragraph):
    """Exclude standalone artwork and table anchors. Include display math."""
    for run in paragraph.findall(PAR + "run"):
        if run.find(PAR + "equation") is not None:
            return True
        if any("".join(t.itertext()).strip() for t in run.findall(PAR + "t")):
            return True
    return False


def question_blocks(sections):
    """Keep the owning cell and its nested condition/solution boxes together."""
    for name, section in sections:
        for container in [section, *section.iter(PAR + "subList")]:
            direct = container.findall(PAR + "p")
            starts = [(i, n) for i, p in enumerate(direct) if (n := heading(p)) is not None]
            for index, (start, number) in enumerate(starts):
                stop = starts[index + 1][0] if index + 1 < len(starts) else len(direct)
                block = [p for parent in direct[start:stop] for p in parent.iter(PAR + "p")]
                yield name, number, block


def scoped_spacing(sections, inventory):
    """Resolve exceptions by paragraph object, never by shared paragraph style."""
    raw = inventory.get("questions", []) if isinstance(inventory, dict) else []
    rows = list(raw.values()) if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise ValueError("questions 목록을 확인하세요.")
    plans = []
    for row in rows:
        if isinstance(row, dict) and "single_column" in row:
            if (type(row.get("question")) is not int or not isinstance(row.get("options"), str)
                    or "score" not in row or not isinstance(row.get("section"), str)):
                raise ValueError("한 단 배치 대상의 원본대장 항목을 확인하세요.")
            plans.append((row, column_plan(row)))
    allowed, errors = {}, []
    if not plans:
        return allowed, errors
    blocks = list(question_blocks(sections))
    for row, plan in plans:
        number = row.get("question")
        matches = [(part, block) for part, n, block in blocks if n == number]
        if len(matches) != 1 or sum(isinstance(r, dict) and r.get("question") == number for r in rows) != 1:
            errors.append((f"{number}번", "한 단 배치 대상 번호를 원본대장과 본문에서 하나로 특정할 수 없습니다."))
            continue
        part, block = matches[0]
        place = f"{part} {number}번"
        if any(p.get(key) in {"1", "true"} for p in block[1:] for key in ("pageBreak", "columnBreak")):
            errors.append((place, "한 단 배치 문항 안에서 강제 단·쪽 나눔이 발견됐습니다."))
            continue
        paragraphs = [p for p in block if text_paragraph(p)]
        text = "".join("".join(t.itertext()) for p in paragraphs
                       for t in p.findall(f"{PAR}run/{PAR}t"))
        scores = [score_value(value) for value in SCORE.findall(text)]
        options = "".join(c for c in text if c in "①②③④⑤")
        if ((row.get("score") is not None and scores != [row["score"]])
                or sorted(options) != sorted(row.get("options", ""))):
            errors.append((place, "같은 단의 문항 번호부터 끝 배점·선지까지 원본대장과 대조하세요."))
            continue
        for p in paragraphs:
            allowed[p] = plan["line_spacing"]
    return allowed, errors


def apply_spacing(header, scoped):
    """Clone only the styles needed by a builder after it has joined the blocks."""
    styles = header.find(f".//{HEAD}paraProperties")
    if styles is None:
        raise ValueError("문단 모양 목록이 없습니다.")
    original = {style.get("id"): style for style in styles}
    if [style.get("id") for style in styles] != [str(i) for i in range(len(styles))]:
        raise ValueError("문단 모양 ID와 목록 순서를 확인하세요.")
    cloned = {}
    for p, percent in scoped.items():
        old = p.get("paraPrIDRef")
        if old not in original or type(percent) is not int or not 100 < percent <= DEFAULT:
            raise ValueError("문단 모양 참조와 적용 줄 간격을 확인하세요.")
        key = old, percent
        if key not in cloned:
            clone = deepcopy(original[old])
            lines = list(clone.iter(HEAD + "lineSpacing"))
            if not lines or any(line.get("type") != "PERCENT" for line in lines):
                raise ValueError("글자 크기 기준 문단 모양만 복제할 수 있습니다.")
            if all(line.get("value") == str(percent) for line in lines):
                cloned[key] = old
            else:
                for line in lines:
                    line.set("value", str(percent))
                new = str(len(styles))
                clone.set("id", new)
                styles.append(clone)
                cloned[key] = new
        p.set("paraPrIDRef", cloned[key])
    styles.set("itemCnt", str(len(styles)))
