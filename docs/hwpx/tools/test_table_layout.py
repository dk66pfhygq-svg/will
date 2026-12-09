"""Regressions for stored cell roles and printed proof/grid geometry."""

import unittest
from xml.etree import ElementTree as ET

import fitz

from table_layout import (CHOICES, HEAD, PAR, choice_cells, compact_marking_on_page,
                          compact_probability_on_page, roman_print_group, stored_table_issues)


def cell(parent, value, *, alignment="CENTER", style="0"):
    node = ET.SubElement(parent, PAR + "tc")
    contents = ET.SubElement(node, PAR + "subList")
    if alignment is not None:
        contents.set("vertAlign", alignment)
    p = ET.SubElement(contents, PAR + "p", paraPrIDRef=style)
    ET.SubElement(ET.SubElement(p, PAR + "run"), PAR + "t").text = value
    return node


def new_page(test):
    document = fitz.open()
    test.addCleanup(document.close)
    return document.new_page(width=595, height=841)


def grid(page, widths, heights, *, x=31, y=180):
    xs, ys = [x], [y]
    for width in widths:
        xs.append(xs[-1] + width)
    for height in heights:
        ys.append(ys[-1] + height)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]))
    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y))
    return xs, ys


class TableStructureTest(unittest.TestCase):
    def setUp(self):
        self.section = ET.Element(PAR + "section")
        self.table = ET.SubElement(self.section, PAR + "tbl", id="8")
        self.styles = {str(key): ET.Element(HEAD + "paraPr") for key in range(2)}
        for key, horizontal in enumerate(("CENTER", "LEFT")):
            ET.SubElement(self.styles[str(key)], HEAD + "align", horizontal=horizontal)

    def findings(self):
        return list(stored_table_issues(self.section, "body", self.styles, {}))

    def test_matrix_centers_named_headers_and_values_but_keeps_marker_left(self):
        heading = ET.SubElement(self.table, PAR + "tr")
        for label in ("", "(가)", "(나)"):
            cell(heading, label)
        for index, label in enumerate(CHOICES):
            row = ET.SubElement(self.table, PAR + "tr")
            cell(row, label, style="1")
            cell(row, "짝수", style=str(int(index == 0)))
            cell(row, "홀수", alignment=None if index == 0 else "CENTER")
        self.assertEqual([(code, where) for code, where, _ in self.findings()],
                         [("answer-grid-horizontal", "body tbl#8 (2행 2열)"),
                          ("choice-cell-vertical", "body tbl#8 (2행 3열)")])
        first = self.table.findall(f"{PAR}tr")[1]
        first[1].find(f"{PAR}subList/{PAR}p").set("paraPrIDRef", "0")
        first[2].find(PAR + "subList").set("vertAlign", "CENTER")
        self.assertEqual(self.findings(), [])

    def test_selects_separate_value_cells_without_treating_empty_cells_as_choices(self):
        row = ET.SubElement(self.table, PAR + "tr")
        for marker in CHOICES:
            cell(row, marker)
            cell(row, "3", alignment="TOP" if marker == "③" else "CENTER", style="1")
        cell(row, "", alignment="TOP")
        self.assertEqual([code for code, _, _ in self.findings()], ["choice-cell-vertical"])
        self.assertEqual(choice_cells([[[("text", marker + ",②")]] for marker in CHOICES]), set())

    def test_score_slot_preserves_choice_roles_and_rejects_misplaced_score(self):
        from choice_score import duplicate_stem_scores
        self.section.remove(self.table)
        p = ET.SubElement(self.section, PAR + 'p', id='42')
        run = ET.SubElement(p, PAR + 'run', charPrIDRef='3')
        ET.SubElement(run, PAR + 't').text = '12.'
        stem = ET.SubElement(ET.SubElement(p, PAR + 'run'), PAR + 't')
        stem.text = '옳은 것은?'
        ET.SubElement(ET.SubElement(self.section, PAR + 'p'), PAR + 'run').append(self.table)
        character = ET.Element(HEAD + 'charPr', height='1300')
        ET.SubElement(character, HEAD + 'bold')
        right = ET.Element(HEAD + 'paraPr')
        ET.SubElement(right, HEAD + 'align', horizontal='RIGHT')
        self.styles['2'] = right
        rows = []
        for i, marker in enumerate(CHOICES):
            row = ET.SubElement(self.table, PAR + 'tr')
            rows.append(row)
            cell(row, marker)
            value = cell(row, str(i + 1))
            if i:
                ET.SubElement(value, PAR + 'cellSpan', colSpan='2', rowSpan='1')
        slot = cell(rows[0], '[4.2점]', style='2', alignment='TOP')
        self.assertEqual(self.findings(), [])
        self.assertEqual(list(duplicate_stem_scores(self.section, 'body', {'3': character}, {self.table: 1})), [])
        # The ordinary alignment rule still applies to choices whose content spans two columns.
        rows[-1][1].find(PAR + 'subList').set('vertAlign', 'TOP')
        self.assertEqual([code for code, _, _ in self.findings()], ['choice-cell-vertical'])
        rows[-1][1].find(PAR + 'subList').set('vertAlign', 'CENTER')
        stem.text += ' [4.2점]'
        self.assertEqual([code for code, _, _ in duplicate_stem_scores(self.section, 'body', {'3': character}, {self.table: 1})],
                         ['duplicate-choice-score'])
        slot.set('name', '문항 배점')
        rows[0].remove(slot)
        rows[1].append(slot)
        self.assertEqual([code for code, _, _ in self.findings()], ['choice-score-cell'])
        rows[1].remove(slot)
        rows[0].append(slot)
        slot.find(f'{PAR}subList/{PAR}p').set('paraPrIDRef', '1')
        rows[0][1].find(f'.//{PAR}t').text = '1 [4.2점]'
        self.assertCountEqual([code for code, _, _ in self.findings()], ['choice-score-right', 'choice-score-in-value'])
        rows[0].remove(slot)
        rows[0][1].find(f'.//{PAR}t').text = '다섯 가지이다. [4.2점]'
        self.assertEqual([code for code, _, _ in self.findings()], ['choice-score-in-value'])


class TablePrintTest(unittest.TestCase):
    def proof(self, bad=False):
        page = new_page(self)
        page.draw_line((298, 66), (298, 790))
        page.draw_line((31, 790), (564, 790))
        page.draw_rect(fitz.Rect(31, 87, 275, 260))
        page.insert_text((31, 82), "14.", fontsize=13)
        group, eq = [], {}
        for index, label in enumerate(("i", "ii")):
            y = 115 + index * 65
            page.insert_text((36, y), f"{label})", fontsize=11)
            page.insert_text((90, y), "given", fontsize=11)
            page.insert_text((36 if bad else 60, y + 20), "because", fontsize=11)
            keys = (("s", str(index)), ("s", str(index + 10)))
            for key, box in zip(keys, ((60, y - 10, 84, y + 2),
                                       (36 if bad else 60, y + 29, 100, y + 41)), strict=True):
                eq[key] = {"bbox": box, "base_line": "80"}
            group.append((label, f"{label})givenbecause", keys))
        page.insert_text((36, 243), "therefore the result follows", fontsize=11)
        return page, group, eq

    def test_roman_case_checks_prose_and_equation_but_excludes_the_conclusion(self):
        outputs = roman_print_group(*self.proof(bad=True))
        self.assertEqual([(r["item"], r["text"]) for r in outputs],
                         [("i", "because"), ("i", ""), ("ii", "because"), ("ii", "")])
        self.assertTrue(all(r["issue"] == "roman_case_body_start" and r["question"] == 14 for r in outputs))
        self.assertEqual(roman_print_group(*self.proof()), [])

    def test_marking_compact_review_requires_exact_cell_text(self):
        page = new_page(self)
        widths = [40] * 4
        values = [["A1", "A2", "A3", "A4"]] + [["5", "6", "7", "8"]] * 9
        xs, ys = grid(page, widths, [24] * len(values))
        for r, row in enumerate(values):
            for c, value in enumerate(row):
                page.insert_text((xs[c] + 12, ys[r] + 15), value, fontsize=11)
        found, = compact_marking_on_page(page, "grid", values, widths)
        self.assertEqual(found["issue"], "long_marking_grid_spacing")
        self.assertGreaterEqual(found["spare_total_pt"], 30)
        self.assertLessEqual(found["spare_total_pt"], 42)
        self.assertEqual(compact_marking_on_page(page, "grid", values[:-1] + [["2"] * 4], widths), [])

    def probability(self, heights):
        page = new_page(self)
        widths = [50, 40]
        xs, ys = grid(page, widths, heights)
        values = [[("math", f"{r}-{c}") for c in range(2)] for r in range(2)]
        eq = {}
        for r, row in enumerate(values):
            for c, (_, key) in enumerate(row):
                center = (ys[r] + ys[r + 1]) / 2
                half_height = 12.75 if (r, c) == (1, 1) else 5.5
                eq[key] = {"bbox": (xs[c] + 5, center - half_height, xs[c] + 20, center + half_height),
                           "traits": ("HancomEQN", "1100")}
        return compact_probability_on_page(page, "grid", values, widths, eq)

    def test_probability_grid_keeps_height_for_the_fraction(self):
        found, = self.probability([25.8, 45.6])
        self.assertEqual(found["spare_by_printed_row_pt"], [6, 17.1])
        self.assertEqual(self.probability([18.7, 30.5]), [])


if __name__ == "__main__":
    unittest.main()
