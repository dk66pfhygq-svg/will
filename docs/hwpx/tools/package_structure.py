"""Check saved HWPX package structure and objective typesetting settings."""

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
from urllib.parse import unquote
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile
import zlib

from answer_flow import audit_answer_flow, paragraph_content
from equation_style import group_closings, is_set_definition
from inline_proof_blanks import audit_inline_proof_blanks
from single_column import DEFAULT, scoped_spacing
from statistics_spacing import TOKEN
from triangle_notation import TRIANGLE_RULE, triangle_text_edits


HWPML = "http://www.hancom.co.kr/hwpml/2011/"
HEAD = f"{{{HWPML}head}}"
PAR = f"{{{HWPML}paragraph}}"
CORE = f"{{{HWPML}core}}"
SECTION = f"{{{HWPML}section}}sec"
OPF = "{http://www.idpf.org/2007/opf/}"
OCF = "{urn:oasis:names:tc:opendocument:xmlns:container}"
CONTAINER = "META-INF/container.xml"
MIME = b"application/hwp+zip"
REFERENCE_GROUPS = {
    "charPrIDRef": ("charProperties", "charPr"),
    "paraPrIDRef": ("paraProperties", "paraPr"),
    "styleIDRef": ("styles", "style"),
    "nextStyleIDRef": ("styles", "style"),
    "tabPrIDRef": ("tabProperties", "tabPr"),
    "borderFillIDRef": ("borderFills", "borderFill"),
    "outlineShapeIDRef": ("numberings", "numbering"),
}
FONT_LANGUAGES = ("hangul", "latin", "hanja", "japanese", "other", "symbol", "user")
QUESTION_LABEL = re.compile(r"[0-9]{1,3}\.")
INLINE_SPACES = {f"{PAR}fwSpace", f"{PAR}nbSpace", f"{PAR}tab"}
LINE_OBJECTS = {f"{PAR}equation", f"{PAR}pic"}
IMAGE_SIGNATURES = {
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/bmp": (b"BM",),
    "image/tiff": (b"II*\x00", b"MM\x00*"),
}


@dataclass(frozen=True)
class Issue:
    code: str
    location: str
    message: str


def location(part, node):
    label = node.tag.rsplit("}", 1)[-1]
    object_id = node.get("id")
    return f"{part} {label}#{object_id}" if object_id is not None else f"{part} {label}"


def member_path(href, members, base=""):
    """Resolve archive-root HWPX paths and local paths relative to the package."""
    if not href:
        return None
    for value in (href, unquote(href)):
        if "\\" in value or re.match(r"(?:[A-Za-z][A-Za-z0-9+.-]*:|/)", value):
            continue
        for candidate in (value, posixpath.normpath(posixpath.join(base, value))):
            if candidate in members and ".." not in PurePosixPath(candidate).parts:
                return candidate
    return None


def read_xml(archive, issues):
    members = archive.namelist()
    for name, count in Counter(members).items():
        if count > 1:
            issues.append(Issue("duplicate-member", name, "ZIP에 같은 경로가 여러 번 있습니다."))
    broken = archive.testzip()
    if broken is not None:
        issues.append(Issue("zip-crc", broken, "ZIP CRC 검사에 실패했습니다."))
        return {}
    if "mimetype" not in members or archive.read("mimetype") != MIME:
        issues.append(Issue("mimetype", "mimetype", "HWPX의 MIME 형식은 application/hwp+zip이어야 합니다."))
    xml = {}
    for name in dict.fromkeys(members):
        if Path(name).suffix.lower() not in {".xml", ".hpf", ".rdf"}:
            continue
        try:
            xml[name] = ET.fromstring(archive.read(name))
        except (ET.ParseError, LookupError, ValueError) as error:
            issues.append(Issue("xml", name, f"XML 구문을 읽을 수 없습니다. {error}"))
    return xml


def package_parts(members, xml, issues):
    container = xml.get(CONTAINER)
    if container is None or container.tag != f"{OCF}container":
        issues.append(Issue("container", CONTAINER, "HWPX 패키지의 container 정의가 필요합니다."))
        return None
    package_paths = []
    for rootfile in container.findall(f"{OCF}rootfiles/{OCF}rootfile"):
        target = rootfile.get("full-path")
        resolved = member_path(target, members)
        if resolved is None:
            issues.append(Issue("container-target", CONTAINER, f"패키지 내부에 {target!r}이 없습니다."))
        if rootfile.get("media-type") == "application/hwpml-package+xml":
            package_paths.append(resolved)
    if len(package_paths) != 1 or package_paths[0] not in xml:
        issues.append(Issue("package-document", CONTAINER, "본문 패키지 정의 파일 하나를 연결해야 합니다."))
        return None
    package_path = package_paths[0]
    package = xml[package_path]
    if package.tag != f"{OPF}package":
        issues.append(Issue("package-document", package_path, "본문 패키지 정의의 최상위 요소는 opf:package여야 합니다."))
        return None
    items = {}
    base = posixpath.dirname(package_path)
    for item in package.findall(f"{OPF}manifest/{OPF}item"):
        item_id = item.get("id")
        if not item_id or item_id in items:
            issues.append(Issue("manifest-id", package_path, f"manifest 항목 ID가 비어 있거나 중복됩니다. {item_id!r}"))
            continue
        href = item.get("href")
        target = member_path(href, members, base)
        if target is None:
            issues.append(Issue("manifest-target", f"{package_path} item#{item_id}", f"내부 파일 {href!r}이 없습니다."))
        items[item_id] = item, target
    spine = []
    for ref in package.findall(f"{OPF}spine/{OPF}itemref"):
        item_id = ref.get("idref")
        if item_id not in items:
            issues.append(Issue("spine-reference", package_path, f"spine이 정의되지 않은 manifest ID {item_id!r}를 참조합니다."))
        else:
            target = items[item_id][1]
            if target in xml and target not in spine:
                spine.append(target)
    headers = [name for name in spine if xml[name].tag == f"{HEAD}head"]
    sections = [name for name in spine if xml[name].tag == SECTION]
    if len(headers) != 1 or not sections:
        issues.append(Issue("document-parts", package_path, "spine에 머리 정의 하나와 본문 구역이 필요합니다."))
        return None
    for name, document in xml.items():
        if document.tag == SECTION and name not in sections:
            issues.append(Issue("unplaced-section", name, "본문 구역이 spine에 연결되지 않았습니다."))
    return items, headers[0], sections


def header_indexes(header, header_path, issues):
    groups = {}
    group_items = set(REFERENCE_GROUPS.values()) | {("bullets", "bullet"), ("memoProperties", "memoPr")}
    for group, item in sorted(group_items):
        path = f"{HEAD}refList/{HEAD}{group}/{HEAD}{item}"
        entries = header.findall(path)
        ids = [entry.get("id") for entry in entries]
        if len(set(ids)) < len(ids) or None in ids:
            issues.append(Issue("resource-id", f"{header_path} {group}", "자원 ID가 비어 있거나 중복됩니다."))
        if group == "charProperties" and ids != [str(index) for index in range(len(ids))]:
            issues.append(Issue("character-style-order", f"{header_path} {group}",
                                "글자 모양 ID가 0부터 저장 순서대로 연속해야 합니다."))
        groups[group] = dict(zip(ids, entries))
    fonts = {face.get("lang", "").lower(): {font.get("id") for font in face.findall(f"{HEAD}font")}
             for face in header.findall(f"{HEAD}refList/{HEAD}fontfaces/{HEAD}fontface")}
    return groups, fonts


def check_references(root, part, groups, fonts, items, archive, images_seen, issues):
    bad_references = set()
    for node in root.iter():
        if not node.tag.startswith((HEAD, PAR, CORE)):
            continue
        for attribute, value in node.attrib.items():
            if attribute in REFERENCE_GROUPS:
                group = REFERENCE_GROUPS[attribute][0]
            elif node.tag == f"{HEAD}heading" and attribute == "idRef":
                group = {"NUMBER": "numberings", "BULLET": "bullets"}.get(node.get("type"))
            elif attribute == "memoShapeIDRef" and value != "0":
                group = "memoProperties"
            else:
                continue
            if group is None or (group == "borderFills" and value == "0"):
                continue  # 0 means no border, and an inactive heading has no resource.
            if node.tag == f"{HEAD}paraHead" and group == "charProperties" and value == "4294967295":
                continue  # Hancom-generated numbering can inherit its character style.
            key = (node.tag, attribute, value)
            if value not in groups[group] and key not in bad_references:
                bad_references.add(key)
                issues.append(Issue("resource-reference", location(part, node),
                                    f"{attribute}={value!r}의 {group} 정의가 없습니다."))
        if node.tag == f"{HEAD}fontRef":
            for language in FONT_LANGUAGES:
                font_id = node.get(language)
                key = (node.tag, language, font_id)
                if font_id is not None and font_id not in fonts.get(language, ()) and key not in bad_references:
                    bad_references.add(key)
                    issues.append(Issue("font-reference", location(part, node),
                                        f"{language} 글꼴 ID {font_id!r}의 정의가 없습니다."))
        binary_id = node.get("binaryItemIDRef")
        if binary_id is None and node.tag != f"{CORE}img":
            continue
        if binary_id not in items:
            issues.append(Issue("binary-reference", location(part, node),
                                f"바이너리 ID {binary_id!r}의 manifest 항목이 없습니다."))
        elif node.tag == f"{CORE}img" and binary_id not in images_seen:
            images_seen.add(binary_id)
            check_image(items[binary_id], binary_id, archive, location(part, node), issues)


def check_image(entry, binary_id, archive, image_location, issues):
    item, target = entry
    if item.get("isEmbeded", item.get("isEmbedded")) not in {"1", "true"}:
        issues.append(Issue("image-embedding", image_location, f"그림 {binary_id!r}을 HWPX에 내장해야 합니다."))
    mime = item.get("media-type", "").split(";", 1)[0].strip().lower()
    if not mime.startswith("image/") or mime == "image/":
        issues.append(Issue("image-mime", image_location, f"그림 {binary_id!r}의 MIME 형식이 올바르지 않습니다."))
    if target is None:
        return
    with archive.open(target) as data:
        prefix = data.read(24)
    signatures = IMAGE_SIGNATURES.get(mime)
    if not prefix or (signatures and not prefix.startswith(signatures)):
        issues.append(Issue("image-signature", target, f"그림 파일의 서명이 {mime!r} 형식과 일치하지 않습니다."))
    elif mime == "image/png" and (
        len(prefix) < 24 or prefix[8:16] != b"\x00\x00\x00\rIHDR"
        or not all(int.from_bytes(prefix[start:start + 4], "big") for start in (16, 20))
    ):
        issues.append(Issue("image-dimensions", target, "PNG의 IHDR 및 가로·세로 크기를 확인하세요."))


def check_equation(node, part, issues):
    place = location(part, node)
    if node.get("font") != "HancomEQN" or node.get("baseUnit") != "1100":
        issues.append(Issue("equation-font-size", place,
                            f"수식은 HancomEQN 11pt여야 합니다. font={node.get('font')!r}, baseUnit={node.get('baseUnit')!r}"))
    script = node.find(f"{PAR}script")
    if script is None or not (script.text or "").strip():
        issues.append(Issue("equation-script", place, "편집 가능한 한글 수식 스크립트가 비어 있습니다."))


def run_text(run):
    return "".join("".join(text.itertext()) for text in run.findall(f"{PAR}t"))


def text_spacing(para_style, place, issues, percent=DEFAULT):
    if para_style is None:
        return
    spacings = [(item.get("type"), item.get("value")) for item in para_style.iter(f"{HEAD}lineSpacing")]
    if not spacings or any(spacing != ("PERCENT", str(percent)) for spacing in spacings):
        issues.append(Issue("paragraph-spacing", place,
                            f"문단 모양 {para_style.get('id')!r}의 줄 간격을 {percent}%로 설정해야 합니다. {spacings}"))


def check_question(runs, texts, char_styles, place, issues):
    visible = [index for index, content in enumerate(texts) if content.strip()]
    if not visible:
        return
    first = visible[0]
    marker = QUESTION_LABEL.match(texts[first])
    if marker is None:
        return
    # A dot followed immediately by a digit may be a decimal in a table cell.
    after = texts[first][marker.end():]
    if after and not after[0].isspace():
        return
    subsequent = runs[first + 1:]
    if not after.strip() and not any(text.strip() for text in texts[first + 1:]) and not any(
        run.find(f"{PAR}equation") is not None for run in subsequent
    ):
        return
    number = char_styles.get(runs[first].get("charPrIDRef"))
    if number is not None:
        bold = number.find(f"{HEAD}bold") is not None
        if after.strip() and not bold:
            return  # A plain, single-run numbered list is ambiguous.
        if number.get("height") != "1300" or not bold:
            issues.append(Issue("question-number-size", place, f"문항 번호({marker[0]})에는 마침표까지 13pt 굵게 적용해야 합니다."))
    if after or any(
        texts[index] and (char_style := char_styles.get(runs[index].get("charPrIDRef"))) is not None
        and char_style.get("height") != "1100"
        for index in range(first + 1, len(runs))
    ):
        issues.append(Issue("question-text-size", place, f"{marker[0]} 뒤의 공백과 같은 문단 지문은 11pt여야 합니다."))


def standalone_set_definition(script):
    tokens = TOKEN.findall(script)
    ends = group_closings(tokens)
    return ends.get(3) == len(tokens) - 1 and is_set_definition(tokens, ends, 3)


def check_split_set_definitions(paragraph, place, issues):
    parts = paragraph_content(paragraph)
    for before, separator, after in zip(parts, parts[1:], parts[2:]):
        if before[0] != "math" or after[0] != "math":
            continue
        kind, value = separator
        math_comma = kind == "math" and re.sub(r'[{}\s`~\"]', "", value) == ","
        if value != "," and not math_comma:
            continue
        if standalone_set_definition(before[1]) and standalone_set_definition(after[1]):
            issues.append(Issue("split-set-definitions", place,
                                "쉼표로 잇는 두 집합 정의를 편집 가능한 수식 하나에 넣고, 사이 쉼표 뒤에 백틱 두 개를 두세요."))


# A scalar typed as prose, or an equation flanked by text bars, never reaches
# the equation lexer. Match only simple operands, excluding P(A|B) and ||v||.
TEXT_ABSOLUTE = re.compile(
    r"(?<![|∣｜])[|∣｜](?![|∣｜])[ \t]*[+−-]?[a-zA-Z0-9α-ω\ufffc]"
    r"[a-zA-Z0-9α-ω\ufffc_³²¹⁰⁴-⁹₀-₉+−*/^ \t-]*[|∣｜](?![|∣｜])"
)


def check_text_absolute_values(paragraph, place, issues):
    parts = paragraph_content(paragraph)
    if not any(kind == "text" and re.search("[|∣｜]", value) for kind, value in parts):
        return
    line = "".join(value if kind == "text" else "\ufffc" if kind == "math" else "\n"
                   for kind, value in parts)
    if TEXT_ABSOLUTE.search(line):
        issues.append(Issue("absolute-value-text", place,
                            "본문 막대로 만든 절댓값을 하나의 편집 가능한 수식 LEFT | 식 RIGHT |로 입력하세요."))


def body_paragraphs(element):
    for child in element:
        if child.tag in {f"{PAR}header", f"{PAR}footer"}:
            continue
        if child.tag == f"{PAR}p":
            yield child
        yield from body_paragraphs(child)


def check_drawing_text(section, part, char_styles, issues):
    """Inspect text highlighting in drawing objects, leaving shape and cell fills intact."""
    for shape in section.iter():
        layer = shape.find(f"{PAR}drawText")
        if layer is None:
            continue
        for run in layer.iter(f"{PAR}run"):
            style = char_styles.get(run.get("charPrIDRef"))
            shade = style.get("shadeColor", "none").lower() if style is not None else "none"
            text = run_text(run).strip()
            if ((text and shade not in {"", "none", "transparent"})
                    or run.find(f"{PAR}t/{PAR}markpenBegin") is not None):
                issues.append(Issue("figure-label-shading", location(part, shape),
                                    f"그림 표기의 글자 음영·형광펜을 제거하세요. {text[:40]}"))
                break


def check_section(section, part, groups, kind, issues, leading):
    from table_layout import stored_table_issues

    char_styles = groups["charProperties"]
    para_styles = groups["paraProperties"]
    check_drawing_text(section, part, char_styles, issues)
    if kind == "exam":
        issues.extend(Issue(*finding) for finding in stored_table_issues(section, part, para_styles, groups["styles"], char_styles))
    for node in section.iter(f"{PAR}equation"):
        check_equation(node, part, issues)
    for index, paragraph in enumerate(body_paragraphs(section), start=1):
        runs = paragraph.findall(f"{PAR}run")
        texts = [run_text(run) for run in runs]
        place = f"{part} p[{index}] ID={paragraph.get('id', '없음')}"
        check_split_set_definitions(paragraph, place, issues)
        check_text_absolute_values(paragraph, place, issues)
        for node, field, _ in triangle_text_edits(paragraph):
            issues.append(Issue("triangle-notation", place, f"{TRIANGLE_RULE} · {getattr(node, field)}"))
        if any(text.strip() for text in texts) or any(child.tag in LINE_OBJECTS for run in runs for child in run):
            style = groups["styles"].get(paragraph.get("styleIDRef", "0"))
            implied = style.get("paraPrIDRef", "0") if style is not None else "0"
            text_spacing(para_styles.get(paragraph.get("paraPrIDRef", implied)), place, issues,
                         leading.get(paragraph, DEFAULT))
            if kind == "exam":
                check_question(runs, texts, char_styles, place, issues)
                if leading.get(paragraph, DEFAULT) < DEFAULT:
                    for run, text in zip(runs, texts):
                        if not text.strip() or QUESTION_LABEL.fullmatch(text.strip()):
                            continue
                        fmt = char_styles.get(run.get("charPrIDRef"))
                        if fmt is not None and fmt.get("height") != "1100":
                            issues.append(Issue("single-column-body", place,
                                                "한 단 배치에서 본문 크기 11pt를 유지하세요."))
                            break
        for run, value in zip(runs, texts):
            char_style = char_styles.get(run.get("charPrIDRef"))
            if char_style is not None and char_style.get("height") == "100" and not value.strip():
                space = bool(value) or any(node.tag in INLINE_SPACES for node in run.iter())
                anchor = any(child.tag not in {f"{PAR}ctrl", f"{PAR}t"} for child in run)
                spacing_run = space or anchor or len(runs) == 1
                if spacing_run:
                    issues.append(Issue("one-point-space", place, "1pt 공백·빈 글줄 또는 개체 앵커를 본문 글자 모양과 문단·개체 여백으로 조정하세요."))
                    break


def check_page_numbers(sections, issues):
    page_numbers = [(name, node) for name, section in sections for node in section.iter(f"{PAR}pageNum")]
    if not page_numbers and not any(
        node.get("numType") == "PAGE" for _, section in sections
        for footer in section.iter(f"{PAR}footer") for node in footer.iter(f"{PAR}autoNum")
    ):
        issues.append(Issue("missing-page-number", sections[0][0], "본문에 자동 쪽 번호가 없습니다."))
    for name, node in page_numbers:
        if node.get("pos") != "OUTSIDE_BOTTOM" or node.get("formatType") != "DIGIT" or node.get("sideChar"):
            issues.append(Issue("page-number-style", location(name, node),
                                "자동 쪽 번호를 아래 바깥쪽에 아라비아 숫자만 표시하도록 설정하세요."))
    for name, section in sections:
        if any(node.get("hidePageNum") in {"1", "true"} for node in section.iter(f"{PAR}pageHiding")):
            issues.append(Issue("hidden-page-number", name, "쪽 번호 숨기기가 설정된 쪽을 확인하세요."))


def audit_package(path: Path, *, kind="exam", native_proofs=None, inventory=None):
    """Check the saved package and return scripts from its declared body sections."""
    if kind not in {"exam", "solution"}:
        raise ValueError(f"Unknown HWPX document kind: {kind}")
    issues = []
    try:
        with ZipFile(path) as archive:
            xml = read_xml(archive, issues)
            if not xml and issues:
                return issues, None
            parts = package_parts(set(archive.namelist()), xml, issues)
            if parts is None:
                return issues, None
            items, header_path, sections = parts
            header = xml[header_path]
            groups, fonts = header_indexes(header, header_path, issues)
            if header.get("secCnt") is not None and header.get("secCnt") != str(len(sections)):
                issues.append(Issue("section-count", header_path, "머리 정의의 secCnt가 spine의 본문 구역 수와 일치하지 않습니다."))
            images_seen = set()
            for name in [header_path, *sections]:
                check_references(xml[name], name, groups, fonts, items, archive, images_seen, issues)
            leading = {}
            if kind == "exam" and inventory is not None:
                try:
                    leading, errors = scoped_spacing(((n, xml[n]) for n in sections), inventory)
                except ValueError as error:
                    errors = [("원본대장", str(error))]
                issues.extend(Issue("single-column", place, message) for place, message in errors)
            for name in sections:
                check_section(xml[name], name, groups, kind, issues, leading)
            if kind == "exam":
                for finding in audit_answer_flow((name, xml[name]) for name in sections):
                    issues.append(Issue(finding["code"], finding["location"], finding["message"]))
            for finding in audit_inline_proof_blanks(((name, xml[name]) for name in sections),
                                                     native_proofs=native_proofs):
                issues.append(Issue(finding["code"], finding["location"], finding["message"]))
            check_page_numbers([(name, xml[name]) for name in sections], issues)
            scripts = [(name, node.get("id", ""), node.findtext(f"{PAR}script", ""))
                       for name in sections for node in xml[name].iter(f"{PAR}equation")]
    except (OSError, BadZipFile, RuntimeError, ValueError, NotImplementedError, zlib.error) as error:
        issues.append(Issue("archive", str(path), f"HWPX ZIP 파일을 읽을 수 없습니다. {error}"))
        return issues, None
    return issues, scripts


def validate_package(path: Path, *, kind="exam") -> list[Issue]:
    """Check the saved document. Use kind='solution' for a solution booklet."""
    return audit_package(path, kind=kind)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, metavar="HWPX")
    parser.add_argument("--kind", choices=("exam", "solution"), default="exam")
    args = parser.parse_args()
    reports = []
    for path in args.files:
        issues = validate_package(path, kind=args.kind)
        reports.append(dict(file=str(path), issue_count=len(issues), issues=[asdict(issue) for issue in issues]))
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return int(any(report["issue_count"] for report in reports))


if __name__ == "__main__":
    raise SystemExit(main())
