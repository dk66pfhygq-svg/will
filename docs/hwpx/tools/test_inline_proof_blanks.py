import unittest
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from inline_proof_blanks import audit_inline_proof_blanks


HWPML = "http://www.hancom.co.kr/hwpml/2011/"
XML = f'<hs:sec xmlns:hs="{HWPML}section" xmlns:hp="{HWPML}paragraph">{{body}}</hs:sec>'


def table(content, identifier="10"):
    return (f'<hp:p><hp:run><hp:tbl id="{identifier}"><hp:tr><hp:tc><hp:subList>{content}'
            '</hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>')


def paragraph(identifier, content):
    return f'<hp:p id="{identifier}"><hp:run>{content}</hp:run></hp:p>'


def equation(script):
    return f"<hp:equation><hp:script>{escape(script)}</hp:script></hp:equation>"


def ordinary_equation(identifier, script, baseline, height=1268, width=0, left=0, right=0):
    return (f'<hp:equation id="{identifier}" version="Equation Version 60" font="HancomEQN"'
            f' baseLine="{baseline}" baseUnit="1100"><hp:sz height="{height}" width="{width}"/>'
            f'<hp:outMargin left="{left}" right="{right}"/>'
            f'<hp:script>{escape(script)}</hp:script></hp:equation>')


def rectangle(identifier, label, width=3200, height=1800, relative="ABSOLUTE", inline="1", left=0, right=0):
    return (f'<hp:rect id="{identifier}"><hp:drawText editable="1"><hp:subList><hp:p><hp:run>'
            f'<hp:t>{label}</hp:t></hp:run></hp:p></hp:subList></hp:drawText>'
            f'<hp:sz width="{width}" height="{height}" widthRelTo="{relative}"/>'
            f'<hp:pos treatAsChar="{inline}"/><hp:outMargin left="{left}" right="{right}"/></hp:rect>')


def findings(body):
    section = ET.fromstring(XML.format(body=body))
    return audit_inline_proof_blanks([("Contents/section0.xml", section)])


class InlineProofBlankTest(unittest.TestCase):
    def proof(self, width, height):
        coordinates = (equation("rm B it (") + rectangle("21", "(가)", width, height)
                       + equation(", ` -rm sin it ` a)") + "<hp:t>, </hp:t>"
                       + equation("rm D it (") + "<hp:t> </hp:t>"
                       + rectangle("22", "(나)", width, height) + equation(", ` -rm sin it ` a)"))
        value = ("<hp:t>이므로 </hp:t>" + equation("a=") + rectangle("23", "(다)", width, height)
                 + "<hp:t>이다.</hp:t>")
        tangent = equation("k=-rm tan it (") + rectangle("24", "(다)", width, height) + equation(")")
        return table(paragraph("11", coordinates) + paragraph("12", value) + paragraph("13", tangent))

    def test_parenthesized_math_activates_compact_size_for_inline_siblings(self):
        issues = findings(self.proof(3200, 1800))
        self.assertEqual([item["label"] for item in issues], ["(가)", "(나)", "(다)", "(다)"])
        self.assertEqual([item["bracketed"] for item in issues], [True, True, False, True])
        self.assertTrue(all(item["code"] == "inline-proof-blank-size" for item in issues))
        self.assertEqual(issues[2]["location"], "Contents/section0.xml tbl#10 p#12 rect#23")
        self.assertEqual((issues[2]["width_pt"], issues[2]["height_pt"]), (32, 18))

    def test_exact_compact_dimensions_pass(self):
        self.assertEqual(findings(self.proof(2600, 1400)), [])

    def test_standalone_and_unrelated_shapes_are_not_activated(self):
        matching = equation("k=-rm tan it (") + rectangle("21", "(가)", 2600, 1400) + equation(")")
        centered = paragraph("25", rectangle("31", "(나)"))
        broken_line = paragraph("26", equation("a=") + "<hp:t><hp:lineBreak/></hp:t>"
                                + rectangle("32", "(다)"))
        chart_label = paragraph("27", equation("A(") + rectangle("33", "S") + equation(")"))
        floating = paragraph("28", equation("A(") + rectangle("34", "(가)", inline="0") + equation(")"))
        nested = table(paragraph("29", equation("a=") + rectangle("35", "(가)")), "30")
        self.assertEqual(findings(table(paragraph("24", matching) + centered + broken_line
                                       + chart_label + floating + nested)), [])

    def test_equalities_without_matching_parentheses_are_not_activated(self):
        equality = paragraph("11", equation("a=") + rectangle("21", "(가)", 2400, 1800))
        unmatched = paragraph("12", equation("f(") + rectangle("22", "(나)")
                              + equation(', g(x)+"literal)"'))
        self.assertEqual(findings(table(equality + unmatched)), [])

    def test_closer_can_follow_a_complete_nested_pair(self):
        wrapped = equation("f LEFT (") + rectangle("21", "(가)") + equation(", g(x) RIGHT )")
        self.assertEqual(len(findings(table(paragraph("11", wrapped)))), 1)

    def test_relative_dimensions_are_not_print_sizes(self):
        wrapped = (equation("f(") + rectangle("21", "(가)", 2600, 1400, relative="PARA")
                   + equation(")"))
        self.assertEqual(len(findings(table(paragraph("11", wrapped)))), 1)

    def test_ordinary_parentheses_need_the_calibrated_baseline_with_compact_size(self):
        opening = ordinary_equation("25", "rm B it (", 71)
        closing = ordinary_equation("26", ", ` -rm sin it ` a)", 91)
        wrapped = opening + rectangle("21", "(가)", 2600, 1400) + closing
        issues = findings(table(paragraph("11", wrapped)))
        self.assertEqual([item["code"] for item in issues], ["inline-proof-blank-baseline"])
        self.assertTrue(issues[0]["location"].endswith("rect#21 equation#25"))
        aligned = ordinary_equation("25", "rm B it (", 85) + rectangle("21", "(가)", 2600, 1400) + closing
        self.assertEqual(findings(table(paragraph("11", aligned))), [])

    def test_dynamic_and_differently_sized_fragments_are_outside_baseline_calibration(self):
        dynamic = ordinary_equation("25", "f LEFT (", 71) + rectangle("21", "(가)", 2600, 1400)
        dynamic += ordinary_equation("26", ", g(x) RIGHT )", 71)
        self.assertEqual(findings(table(paragraph("11", dynamic))), [])
        tall = ordinary_equation("25", "rm B it (", 71) + rectangle("21", "(가)", 2600, 1400)
        tall += ordinary_equation("26", ", ` -rm sin it ` a)", 71, height=1400)
        self.assertEqual(findings(table(paragraph("11", tall))), [])

    def test_clearance_sums_the_two_outer_margins_for_measured_fragments(self):
        opening = ordinary_equation("25", "rm  B  it (", 88, width=1152, right=56)
        closing = ordinary_equation("26", ")", 88, width=500, left=56)
        tight = opening + rectangle("21", "(가)", 2600, 1400, left=149, right=149) + closing
        issues = findings(table(paragraph("11", tight)))
        self.assertEqual([item["code"] for item in issues], ["inline-proof-blank-clearance"] * 2)
        self.assertEqual([item["margin_pt"] for item in issues], [2.05, 2.05])
        self.assertEqual([item["minimum_margin_pt"] for item in issues], [2.06, 2.06])
        spaced = opening + rectangle("21", "(가)", 2600, 1400, left=150, right=150) + closing
        self.assertEqual(findings(table(paragraph("11", spaced))), [])

    def test_coordinate_margin_calibrated_only_to_first_print_is_flagged(self):
        for point, width in (("B", 1152), ("D", 1210)):
            with self.subTest(point=point):
                opening = ordinary_equation("25", f"rm {point} it (", 88, width=width, right=56)
                blank = rectangle("21", "(가)", 2600, 1400, left=70)
                closing = ordinary_equation("26", ", ` -rm sin it ` a)", 88)
                issues = findings(table(paragraph("11", opening + blank + closing)))
                self.assertEqual([item["code"] for item in issues], ["inline-proof-blank-clearance"])
                self.assertEqual(issues[0]["margin_pt"], 1.26)
                self.assertEqual(issues[0]["minimum_margin_pt"], 2.06)

    def test_clearance_skips_unmeasured_widths_scripts_and_explicit_spaces(self):
        left = ordinary_equation("25", "rm B it (", 88, width=1153)
        right = ordinary_equation("26", "` )", 88, width=500)
        self.assertEqual(findings(table(paragraph("11", left + rectangle("21", "(가)", 2600, 1400)
                                                   + right))), [])


if __name__ == "__main__":
    unittest.main()
