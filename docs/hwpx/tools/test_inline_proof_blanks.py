import unittest
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from inline_proof_blanks import audit_inline_proof_blanks


HWPML = "http://www.hancom.co.kr/hwpml/2011/"
XML = f'<hs:sec xmlns:hs="{HWPML}section" xmlns:hp="{HWPML}paragraph">{{body}}</hs:sec>'


def table(content, identifier="10"):
    return (f'<hp:tbl id="{identifier}"><hp:tr><hp:tc><hp:subList>{content}'
            '</hp:subList></hp:tc></hp:tr><hp:pos treatAsChar="1"/></hp:tbl>')


def paragraph(identifier, content):
    return f'<hp:p id="{identifier}"><hp:run>{content}</hp:run></hp:p>'


def equation(script, identifier="25", version="Equation Version 60"):
    return f'<hp:equation id="{identifier}" version="{version}"><hp:script>{escape(script)}</hp:script></hp:equation>'


def rectangle(identifier, label, inline="1"):
    return (f'<hp:rect id="{identifier}"><hp:drawText editable="1"><hp:subList><hp:p><hp:run>'
            f'<hp:t>{label}</hp:t></hp:run></hp:p></hp:subList></hp:drawText>'
            f'<hp:pos treatAsChar="{inline}"/></hp:rect>')


def findings(body, *, native_proofs=None):
    section = ET.fromstring(XML.format(body=body))
    return audit_inline_proof_blanks([("Contents/section0.xml", section)], native_proofs=native_proofs)


class InlineProofBlankTest(unittest.TestCase):
    def test_june_reference_accepts_complete_native_equations(self):
        content = paragraph("start", "<hp:t>20. 지문</hp:t>")
        scripts = (
            'm={beta} over {alpha}= {BOX{``` "(가)" ```}}',
            'beta= {BOX{``` "(나)" ```}}',
            '={beta} over {-1+log _{m} ` beta}= {BOX{``` "(다)" ```}}',
        )
        proof = ''.join(paragraph(str(i), equation(script)) for i, script in enumerate(scripts))
        native_proofs = {}
        self.assertEqual(findings(content + paragraph("frame", table(proof)), native_proofs=native_proofs), [])
        self.assertEqual(native_proofs, {20: {"가", "나", "다"}})

    def test_historical_box_commands_and_cursor_spacing_remain_valid(self):
        scripts = (
            '{BOX{``(가)``}}',
            '{box{```` "(나)" ````}}',
            '{BOX{{}^{it ^{it}} `````(가)````` _{it}}}',
            'box{````{}^{it}^{it}(가){}_{it}````}',
            '{BOX{~(가) _{`}^{{}^{`}} ~}} `',
            'BOX{x+y}',
        )
        for script in scripts:
            with self.subTest(script=script):
                self.assertEqual(findings(paragraph("10", equation(script))), [])

    def test_native_box_matches_actual_adaptive_delimiters(self):
        box = '{BOX{` "(가)" `}}'
        for script in (f'B LEFT ( {box}, ` -sin a RIGHT )', f'k=-tan LEFT ( {box} RIGHT )',
                       f'x=LEFT [ {box} RIGHT ]', f'x={{ {box} }}'):
            with self.subTest(script=script):
                self.assertEqual(findings(paragraph("10", equation(script))), [])
        for script in (f'B({box}, ` -sin a)', f'k=-tan LEFT ( {box})',
                       f'B LEFT ( {box}', f'x=LEFT [ {box}]'):
            with self.subTest(script=script):
                issues = findings(paragraph("10", equation(script)))
                self.assertEqual([item["code"] for item in issues], ["proof-blank-box-delimiters"])

    def test_legacy_equation_without_native_version_can_print_BOX_as_text(self):
        box = equation('a=BOX{"(가)"}', version='')
        native_proofs = {}
        body = paragraph('start', '<hp:t>20. 지문</hp:t>') + paragraph('frame', table(paragraph('box', box)))
        self.assertEqual([item['code'] for item in findings(body,native_proofs=native_proofs)], ['proof-blank-box-version'])
        self.assertEqual(native_proofs, {})

    def test_rejects_malformed_native_label_only_in_clear_box_context(self):
        for script in ('a=BOX "(가)"', 'a=BOX{"(가)"', 'a=BOX{"(가)"x}', 'a=BOX{"(가"}'):
            with self.subTest(script=script):
                issues = findings(paragraph("10", equation(script)))
                self.assertEqual([item["code"] for item in issues], ["proof-blank-box-script"])

    def test_split_equation_fails_but_prose_blanks_and_complete_neighbors_pass(self):
        box = equation('{BOX{` "(가)" `}}')
        for content in (equation("a=") + box, box + equation("times b"),
                        equation('a=BOX{"(가)"}') + equation("times b"),
                        equation("B(") + box + equation(", -sin a)")):
            self.assertEqual([r["code"] for r in findings(paragraph("10", content))], ["proof-blank-box-split"])
        for content in (equation("a=2") + box, box + equation("b=1"),
                        equation("A") + equation("=B"),
                        '<hp:t>공차는 </hp:t>' + box + '<hp:t>이다.</hp:t>',
                        equation("a=") + "<hp:t><hp:lineBreak/></hp:t>" + box):
            self.assertEqual(findings(paragraph("10", content)), [])

    def test_former_label_shapes_tables_and_evidenced_bitmaps_fail(self):
        labeled_picture = '<hp:pic id="55"><hp:shapeComment>(다)</hp:shapeComment></hp:pic>'
        old_table = table(paragraph("24", "<hp:t>(나)</hp:t>"), "label")
        cases = [
            (equation("a=") + rectangle("21", "(가)"), "rect#21"),
            (equation("B(") + old_table + equation(", b)"), "tbl#label"),
            (labeled_picture + equation("times b"), "pic#55"),
            (equation("{a=}") + equation('"(가)"', "bare"), "equation#bare"),
        ]
        for content, location in cases:
            with self.subTest(location=location):
                result = findings(paragraph("11", content))
                self.assertEqual([item["code"] for item in result], ["proof-blank-native-box"])
                self.assertTrue(result[0]["location"].endswith(location))

    def test_legacy_label_only_table_can_follow_an_operand_in_prior_paragraph(self):
        old_table = ('<hp:tbl id="label"><hp:tr><hp:tc><hp:subList>'
                     + paragraph("p", "<hp:t>(가)</hp:t>")
                     + '</hp:subList></hp:tc><hp:tc/></hp:tr><hp:tr><hp:tc/><hp:tc/></hp:tr></hp:tbl>')
        content = paragraph("first", equation("a=")) + paragraph("next", old_table)
        self.assertEqual([item["code"] for item in findings(content)], ["proof-blank-native-box"])

    def test_grouped_zero_extent_legacy_rectangles_are_detected_in_proof(self):
        group = ('<hp:container id="55">' + rectangle("0", "(가)", "0") + rectangle("0", "(나)", "0")
                 + rectangle("0", "귀납 가정에서 식을 얻는다.", "0") + '</hp:container>')
        proof = paragraph("intro", "<hp:t>이를 증명한 것이다.</hp:t>") + paragraph("group", group)
        result = findings(proof)
        self.assertEqual([item["code"] for item in result], ["proof-blank-native-box"])
        self.assertTrue(result[0]["location"].endswith("container#55"))
        self.assertEqual(findings(paragraph("group", group)), [])

    def test_prose_and_standalone_sibling_legacy_slots_fail_in_proof_frame(self):
        cue = "<hp:t>공차는 </hp:t>" + rectangle("21", "(가)") + "<hp:t>이다.</hp:t>"
        isolated = paragraph("22", rectangle("22", "(나)"))
        content = paragraph("proof", table(paragraph("21", cue) + isolated))
        result = findings(content)
        self.assertEqual([item["label"] for item in result], ["(가)", "(나)"])
        self.assertTrue(all(item["code"] == "proof-blank-native-box" for item in result))

    def test_ordinary_labels_frames_and_unidentified_images_remain_outside_scope(self):
        content = paragraph("1", "<hp:t>(가) 보기를 설명한다.</hp:t>")
        content += paragraph("2", equation("a=2") + rectangle("22", "(나)"))
        content += paragraph("3", equation("x=") + '<hp:pic id="55"/>')
        framed = paragraph("4", table(paragraph("5", "<hp:t>(가) 조건은 다음과 같다.</hp:t>") +
                                      paragraph("6", equation("x=2"))))
        self.assertEqual(findings(content + framed), [])


if __name__ == "__main__":
    unittest.main()
