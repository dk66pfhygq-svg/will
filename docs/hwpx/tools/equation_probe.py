"""Make a disposable, single-column HWPX for measuring complete equation ink."""

import argparse
from math import ceil
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from equation_print import EQUATION_TRAITS, element_size
from package_structure import HWPML, PAR, SECTION, package_parts, read_xml


def probe_section(section):
    """Keep the section definition and a roomy instance of each distinct formula."""
    settings = section.find(f".//{PAR}secPr")
    page = section.find(f".//{PAR}secPr/{PAR}pagePr")
    if page is None or (margin := page.find(PAR + "margin")) is None:
        raise ValueError("구역의 용지 설정을 읽을 수 없습니다. 별도의 수식 측정본을 사용하세요.")

    formulas = {}
    width, height = 45000, 8200
    for eq in section.iter(PAR + "equation"):
        size = element_size(eq)
        script = eq.findtext(PAR + "script")
        if not size or not script or eq.find(PAR + "pos") is None:
            raise ValueError(f"수식 {eq.get('id')}의 스크립트·크기·위치를 확인하세요.")
        width = max(width, ceil(size[0] * 100) + 1500)
        height = max(height, ceil(size[1] * 100) + 1500)
        formulas.setdefault((script, tuple(eq.get(k) for k in EQUATION_TRAITS)), eq)

    # Explicit pages let map_printed_equations check every formula against the PDF.
    # The generous dimensions belong only to the probe, never to the student copy.
    page.attrib.update(width=str(max(59528, width + 13000)), height=str(max(84189, height * 2 + 15000)),
                       landscape="WIDELY")
    margin.attrib.update(left="3000", right="3000", top="3000", bottom="3000",
                         header="0", footer="0", gutter="0")
    per_page = max(1, min(6, 70000 // (height + 2000)))
    para_style = section[0].get("paraPrIDRef", "0")
    char_style = section.find(f".//{PAR}run").get("charPrIDRef", "0")
    folio = section.find(f".//{PAR}ctrl/{PAR}pageNum")
    out = ET.Element(SECTION, section.attrib)
    for index, equation in enumerate(formulas.values() or [None]):
        p = ET.SubElement(out, PAR + "p", id=str(index), paraPrIDRef=para_style, styleIDRef="0",
                          pageBreak="1" if index and index % per_page == 0 else "0",
                          columnBreak="0", merged="0")
        if index == 0:
            run = ET.SubElement(p, PAR + "run", charPrIDRef=char_style)
            run.append(settings)
            ET.SubElement(ET.SubElement(run, PAR + "ctrl"), PAR + "colPr", id="", type="NEWSPAPER",
                          layout="LEFT", colCount="1", sameSz="1", sameGap="0")
            if folio is not None:
                ET.SubElement(run, PAR + "ctrl").append(folio)
        run = ET.SubElement(p, PAR + "run", charPrIDRef=char_style)
        ET.SubElement(run, PAR + "t").text = f"P{index:03} "
        if equation is not None:
            equation.find(PAR + "sz").attrib.update(width=str(width), height=str(height))
            equation.find(PAR + "pos").attrib.update(treatAsChar="1", affectLSpacing="0",
                                                      vertOffset="0", horzOffset="0")
            equation.set("baseLine", "40")
            ET.SubElement(p, PAR + "run", charPrIDRef=char_style).append(equation)
    return ET.tostring(out, xml_declaration=True, encoding="utf-8"), len(formulas)


def make_probe(source, destination):
    """Create a new package. Never edit or replace the original or a previous probe."""
    for prefix, name in (("hp", "paragraph"), ("hc", "core"), ("hs", "section")):
        ET.register_namespace(prefix, HWPML + name)
    with ZipFile(source) as archive:
        issues = []
        xml = read_xml(archive, issues)
        parts = package_parts(set(archive.namelist()), xml, issues)
        if issues or not parts:
            raise ValueError(f"HWPX 본문 구조를 확인하세요. {issues[:2]}")
        sections = {name: probe_section(xml[name]) for name in parts[2]}
        count = sum(n for _, n in sections.values())
        if not count:
            raise ValueError("측정할 편집 수식이 없습니다.")
        with ZipFile(destination, "x") as target:
            for member in archive.infolist():
                data = sections[member.filename][0] if member.filename in sections else archive.read(member)
                target.writestr(member, data)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, help="New diagnostic HWPX, never a release file")
    args = parser.parse_args()
    try:
        print("측정용 수식 수", make_probe(args.source, args.destination))
    except (OSError, ValueError, BadZipFile) as error:
        parser.error(str(error))
