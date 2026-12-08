import unittest
from xml.etree import ElementTree as ET

from answer_flow import audit_answer_flow


HWPML = "http://www.hancom.co.kr/hwpml/2011/"
XML = f'<hs:sec xmlns:hs="{HWPML}section" xmlns:hp="{HWPML}paragraph">{{body}}</hs:sec>'


def text(value):
    return f"<hp:run><hp:t>{value}</hp:t></hp:run>"


def equation(script):
    return f"<hp:run><hp:equation><hp:script>{script}</hp:script></hp:equation></hp:run>"


def paragraph(identifier, content, attrs=""):
    return f'<hp:p id="{identifier}" {attrs}>{content}</hp:p>'


def findings(body):
    section = ET.fromstring(XML.format(body=body))
    return audit_answer_flow([("Contents/section0.xml", section)])


class AnswerFlowTest(unittest.TestCase):
    def setUp(self):
        self.heading = text("29.") + text(" 두 주머니의 공을 꺼내는 시행을 한다.")
        self.statement = text("사건이 일어날 확률은 ") + equation("{q} over {p}") + text("이다.")
        self.request = equation("p+q") + text("의 값을 구하시오.") + text(" (단, 서로소이다.) [4점]")

    def test_probabilistic_introduction_is_preserved_as_its_own_paragraph(self):
        body = paragraph(1, self.heading) + paragraph(2, self.statement) + paragraph(3, self.request)
        issues = findings(body)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["question"], 29)
        self.assertEqual(issues[0]["location"], "Contents/section0.xml p#2 → p#3")

    def test_geometry_uses_same_fraction_and_sum_within_its_own_cell(self):
        statement = self.heading + text("제곱의 값이 ") + equation("{b} over {a}") + text("이다.")
        request = equation("b ` + ` a") + text("의 값은?")
        body = f"<hp:subList>{paragraph(1, statement)}{paragraph(2, request)}</hp:subList>"
        self.assertEqual(len(findings(body)), 1)

    def test_dependent_fraction_clause_is_reported_before_a_matching_sum(self):
        statement = self.heading + text("어떤 값이 ") + equation("{q} over {p}") + text("일 때,")
        self.assertEqual(len(findings(paragraph(1, statement) + paragraph(2, self.request))), 1)

    def test_connected_or_unrelated_expressions_are_not_reported(self):
        self.assertEqual(findings(paragraph(1, self.heading + self.statement + self.request)), [])
        alternate = equation("p+r") + text("의 값을 구하시오.")
        self.assertEqual(findings(paragraph(1, self.heading + self.statement) + paragraph(2, alternate)), [])
        tall_fraction = equation("{q} over {p} sqrt {3}") + text("이다.")
        self.assertEqual(findings(paragraph(1, self.heading + tall_fraction) + paragraph(2, self.request)), [])

    def test_intervening_images_and_explicit_column_breaks_are_not_reported(self):
        statement = paragraph(1, self.heading + self.statement)
        picture = paragraph(2, "<hp:run><hp:pic/></hp:run>")
        self.assertEqual(findings(statement + picture + paragraph(3, self.request)), [])
        self.assertEqual(findings(statement + paragraph(3, self.request, 'columnBreak="1"')), [])

    def test_tall_standalone_calculation_is_not_reported(self):
        context = paragraph(1, self.heading + equation("f(t),g(t)") + text("는 미분가능한 함수이다."))
        limit = paragraph(2, equation("lim _{t rarrow 1} {9 f prime (t)-4 g prime (t)} over {t-1}") + text("의 값은?"))
        self.assertEqual(findings(context + limit), [])


if __name__ == "__main__":
    unittest.main()
