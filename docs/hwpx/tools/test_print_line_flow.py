import unittest

import fitz

from print_line_flow import audit_line_flow, review_page


class PrintLineFlowTests(unittest.TestCase):
    def make_page(self, *, two_columns=True):
        document = fitz.open()
        self.addCleanup(document.close)
        page = document.new_page(width=595, height=841)
        if two_columns:
            page.draw_line((297.5, 70), (297.5, 780))
        page.draw_line((31, 780), (564, 780))
        page.insert_text((31, 92), "20.", fontsize=13)
        return document, page

    @staticmethod
    def text(page, x, y, value):
        page.insert_text((x, y), value, fontsize=11, fontname="korea")

    @staticmethod
    def image(page, bounds):
        pixmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 10, 10), False)
        pixmap.clear_with(0)
        page.insert_image(bounds, pixmap=pixmap)

    def test_reports_split_score_once_at_the_first_fragment(self):
        document, page = self.make_page()
        self.text(page, 31, 112, "어떤 값인가? [3")
        self.text(page, 31, 132, "점]")
        finding, = audit_line_flow(document)
        self.assertEqual(finding["issue"], "split_score")
        self.assertEqual((finding["page"], finding["question"]), (1, 20))
        self.assertEqual(finding["following_text"], "점]")

    def test_detects_a_score_on_its_own_but_keeps_a_score_after_inline_math(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "어떤 값인가?")
        self.text(page, 31, 132, "[3점]")
        self.image(page, fitz.Rect(31, 142, 72, 155))
        self.text(page, 76, 153, "[4점]")
        finding, = review_page(page)
        self.assertEqual(finding["issue"], "isolated_score")
        self.assertEqual(finding["text"], "[3점]")

    def test_condition_containing_an_inline_formula_after_the_comma(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "단서를 확인하시오. (단,")
        self.text(page, 31, 133, "음수가 아니다.)")
        self.text(page, 31, 155, "(단,")
        comma_x = next(line["bbox"][2] for block in page.get_text("dict")["blocks"]
                       for line in block.get("lines", []) if line["spans"][0]["text"] == "(단,")
        self.image(page, fitz.Rect(comma_x + 2, 146, comma_x + 19, 158))
        finding, = review_page(page)
        self.assertEqual(finding["issue"], "orphan_condition_opener")
        self.assertTrue(finding["text"].endswith("(단,"))

    def test_short_ending_and_score_travel_together_but_still_need_prose(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "값을 구하")
        self.text(page, 31, 134, "시오. [4점]")
        self.text(page, 31, 155, "값을 구하시오. [4점]")
        finding, = review_page(page)
        self.assertEqual(finding["issue"], "short_ending")
        self.assertEqual(finding["text"], "시오. [4점]")

    def test_full_width_stem_and_score_share_one_physical_line(self):
        _, page = self.make_page(two_columns=False)
        self.text(page, 228, 112, "어떤 값인가?")
        self.text(page, 325, 112, "[3점]")
        self.assertEqual(review_page(page), [])

    def test_formula_in_another_column_does_not_hide_a_fragment(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "두 변수의 곱의 값")
        self.text(page, 31, 132, "은? [4점]")
        self.image(page, fitz.Rect(342, 121, 370, 134))
        finding, = review_page(page)
        self.assertEqual(finding["issue"], "short_ending")

    def test_short_connective_fragment_and_right_column_question_continuation(self):
        _, page = self.make_page()
        self.text(page, 315, 112, "극소이")
        self.text(page, 315, 134, "고, 극댓값")
        finding, = review_page(page)
        self.assertEqual((finding["issue"], finding["question"], finding["text"]),
                         ("short_ending", 20, "고, 극댓값"))


if __name__ == "__main__":
    unittest.main()
