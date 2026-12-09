"""Regressions for first-line markers, full column width and hanging prose."""

from xml.etree import ElementTree as ET
import unittest

import fitz

from long_choices import CORE, declared_prose_groups, printed_prose_issues
from table_layout import CHOICES, HEAD, PAR, stored_table_issues


def add_cell(row, text, style, height=1980):
    cell = ET.SubElement(row, PAR + "tc", hasMargin="1")
    sub = ET.SubElement(cell, PAR + "subList", vertAlign="TOP")
    p = ET.SubElement(sub, PAR + "p", paraPrIDRef=style)
    ET.SubElement(ET.SubElement(p, PAR + "run"), PAR + "t").text = text
    ET.SubElement(cell, PAR + "cellSz", width="22000", height=str(height))
    ET.SubElement(cell, PAR + "cellMargin", top="0")
    return cell


class StoredChoices(unittest.TestCase):
    def setUp(self):
        self.section = ET.Element(PAR + "sec")
        self.styles = {}
        for index, indent in enumerate((0, -1400)):
            style = ET.Element(HEAD + "paraPr")
            ET.SubElement(ET.SubElement(style, HEAD + "margin"), CORE + "intent", value=str(indent))
            self.styles[str(index)] = style
        host = add_cell(ET.SubElement(ET.SubElement(self.section, PAR + "tbl"), PAR + "tr"), "", "0")
        self.host = host
        host.find(PAR + "cellSz").set("width", "25000")
        self.table = ET.SubElement(host.find(f"{PAR}subList/{PAR}p/{PAR}run"), PAR + "tbl")
        ET.SubElement(self.table, PAR + "sz", width="25000", widthRelTo="ABSOLUTE")
        ET.SubElement(self.table, PAR + "pos", treatAsChar="1")

    def findings(self):
        return [code for code, _, _ in stored_table_issues(self.section, "body", self.styles, {})]

    def fill(self, *, split, style="0"):
        for index, marker in enumerate(CHOICES):
            row = ET.SubElement(self.table, PAR + "tr")
            text = "선지 본문은 줄을 바꾸어도 첫 번째 글자의 시작 위치에 맞아야 한다."
            if split:
                add_cell(row, marker + " ", "0")
            add_cell(row, text if split else marker + " " + text, style, height=3960 if index == 4 else 1980)

    def test_split_cells_share_first_line_and_use_the_available_width(self):
        self.fill(split=True)
        self.assertEqual(self.findings(), [])
        row = self.table.find(PAR + "tr")
        row[0].find(PAR + "subList").set("vertAlign", "CENTER")
        row[1].find(PAR + "cellMargin").set("top", "250")
        self.table.find(PAR + "sz").set("width", "23500")
        self.assertCountEqual(self.findings(), ["long-choice-first-line", "long-choice-top-margin", "long-choice-width"])
        self.host.find(PAR + "cellMargin").set("right", "1500")
        self.assertNotIn("long-choice-width", self.findings())

    def test_marker_top_can_follow_the_extra_height_of_a_first_line_overbar(self):
        self.fill(split=True)
        row = self.table.find(PAR + "tr")
        run = row[1].find(f"{PAR}subList/{PAR}p/{PAR}run")
        eq = ET.SubElement(run, PAR + "equation")
        ET.SubElement(eq, PAR + "sz", width="4000", height="1364")
        ET.SubElement(eq, PAR + "script").text = "bar {rm AD}"
        row[0].find(PAR + "cellMargin").set("top", "250")
        self.assertEqual(self.findings(), [])
        row[0].find(PAR + "cellMargin").set("top", "1600")
        self.assertEqual(self.findings(), ["long-choice-top-margin"])

    def test_single_cell_or_five_standalone_paragraphs_can_use_hanging_indent(self):
        self.fill(split=False, style="1")
        self.assertEqual(self.findings(), [])
        p = self.table.find(f"{PAR}tr/{PAR}tc/{PAR}subList/{PAR}p")
        p.set("paraPrIDRef", "0")
        self.assertEqual(self.findings(), ["long-choice-hanging-indent"])
        paragraphs = self.table.findall(f"{PAR}tr/{PAR}tc/{PAR}subList/{PAR}p")
        self.section.clear()
        self.section.extend(paragraphs)
        cache = ET.SubElement(p, PAR + "linesegarray")
        for _ in range(2):
            ET.SubElement(cache, PAR + "lineseg")
        self.assertEqual(self.findings(), ["long-choice-hanging-indent"])
        self.assertEqual(len(list(declared_prose_groups(self.section, "body"))), 1)


class PrintedChoices(unittest.TestCase):
    def audit(self, *, marker_y=0, continuation_x=0, mismatch=False, repeat=False, score=False):
        doc = fitz.open()
        self.addCleanup(doc.close)
        prose = ["first", "second", "third", "fourthwrapped", "fifth"]
        for _ in range(2 if repeat else 1):
            page = doc.new_page(width=595, height=841)
            for index, (marker, value) in enumerate(zip(CHOICES, ("first", "second", "third", "fourth", "fifth"))):
                y = 120 + index * 50
                page.insert_text((35, y + (marker_y if index == 3 else 0)), marker, fontname="korea", fontsize=11)
                page.insert_text((50, y), value, fontsize=11)
                if score and index == 0:
                    page.insert_text((230, y), "[4점]", fontname="korea", fontsize=11)
                if index == 3:
                    page.insert_text((50 + continuation_x, y + 19.8), "wrapped", fontsize=11)
        if mismatch:
            prose[0] = "unknown"
        return printed_prose_issues(doc, [("table", prose, [[] for _ in prose])], {})

    def test_first_line_and_continuations_are_independent_measurements(self):
        self.assertEqual(self.audit(), [])
        findings = self.audit(marker_y=9.9, continuation_x=-15)
        self.assertEqual([(v["issue"], v["item"]) for v in findings],
                         [("long_choice_marker_baseline", "④"), ("long_choice_continuation_start", "④")])

    def test_score_after_first_choice_preserves_hanging_line_check(self):
        findings = self.audit(continuation_x=-15, score=True)
        self.assertEqual([(v["issue"], v["item"]) for v in findings], [("long_choice_continuation_start", "④")])

    def test_mismatched_or_ambiguous_source_is_not_attributed_to_a_choice(self):
        self.assertEqual(self.audit(marker_y=9.9, mismatch=True), [])
        self.assertEqual(self.audit(marker_y=9.9, repeat=True), [])


if __name__ == "__main__":
    unittest.main()
