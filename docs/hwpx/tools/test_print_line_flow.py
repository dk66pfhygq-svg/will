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

    def test_decimal_score_stays_together_even_if_split_after_the_dot(self):
        for left, right in (("[3.6", "점]"), ("[3.", "6점]"), ("[3", ".6점]")):
            with self.subTest(left=left, right=right):
                _, page = self.make_page()
                self.text(page, 31, 112, "어떤 값인가? " + left)
                self.text(page, 31, 132, right)
                finding, = review_page(page)
                self.assertEqual((finding["issue"], finding["following_text"]), ("split_score", right))
        _, page = self.make_page()
        self.text(page, 31, 112, "어떤 값인가? [3.6점]")
        self.assertEqual(review_page(page), [])

    def test_single_hangul_syllable_and_period_after_unfinished_text(self):
        _, page = self.make_page()
        self.text(page, 36, 112, "운동 방향을 2번 바꾼")
        self.text(page, 55, 132, "다.")
        finding, = review_page(page)
        self.assertEqual((finding["issue"], finding["text"]), ("short_ending", "다."))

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

    def test_short_question_ending_is_detected_before_a_complete_condition(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "두 상수의 곱의 값")
        self.text(page, 31, 134, "은? (단, ")
        self.image(page, fitz.Rect(112, 124, 129, 136))
        self.text(page, 131, 134, "는 상수이다.) [2점]")
        self.text(page, 31, 155, "값은? (단, 양수이다.) [2점]")
        finding, = review_page(page)
        self.assertEqual(finding["issue"], "short_ending")
        self.assertEqual(finding["text"], "은? (단, 는 상수이다.) [2점]")

    def test_imperative_last_syllable_needs_its_previous_context(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "그 값을 구하시")
        self.text(page, 31, 134, "오. [4점]")
        self.text(page, 31, 155, "다음 문항에 답한다")
        self.text(page, 31, 176, "오. [4점]")
        finding, = review_page(page)
        self.assertEqual((finding["issue"], finding["baseline_pt"]), ("short_ending", 134.0))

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
        self.text(page, 315, 134, "고, 극댓값 ")
        self.image(page, fitz.Rect(392, 124, 410, 136))
        self.text(page, 412, 134, "을 가질 때, 값은?")
        finding, = review_page(page)
        self.assertEqual((finding["issue"], finding["question"], finding["text"]),
                         ("short_ending", 20, "고, 극댓값 을 가질 때, 값은?"))

    def test_connective_at_line_start_can_introduce_an_inline_formula(self):
        _, page = self.make_page()
        self.text(page, 31, 112, "말판이 있")
        self.text(page, 31, 134, "고, 숫자 ")
        self.image(page, fitz.Rect(87, 124, 94, 136))
        self.text(page, 96, 134, "이 적혀 있는 칸에 말이 놓여 있다.")
        self.text(page, 31, 156, "함수가 연속이")
        self.text(page, 31, 178, "고, ")
        self.image(page, fitz.Rect(61, 168, 77, 180))
        self.text(page, 79, 178, "이다.")
        self.text(page, 31, 200, "말판이 또 있")
        self.text(page, 31, 222, "고, 숫자 이 적혀 있는 칸")
        self.image(page, fitz.Rect(370, 212, 380, 224))
        finding, = review_page(page)
        self.assertEqual((finding["issue"], finding["baseline_pt"]), ("short_ending", 222.0))


if __name__ == "__main__":
    unittest.main()
