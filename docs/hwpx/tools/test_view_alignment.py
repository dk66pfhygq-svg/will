import unittest

import fitz

from view_alignment import review_view_page


class ViewAlignmentTest(unittest.TestCase):
    def page_with_view(self, question, *, right=False):
        document = fitz.open()
        self.addCleanup(document.close)
        page = document.new_page(width=595, height=841)
        page.draw_line((297.5, 70), (297.5, 790))
        page.draw_line((31, 790), (564, 790))
        start = 312.64 if right else 31.14
        page.insert_text((start, 85), f"{question}.", fontsize=13)
        page.draw_line((start, 109), (start, 242))
        page.draw_line((start + 244, 109), (start + 244, 242))
        page.draw_line((start, 109), (start + 91, 109))
        page.draw_line((start + 153, 109), (start + 244, 109))
        page.draw_line((start, 242), (start + 244, 242))
        self.text(page, start + 99, 113, "〈보기〉")
        return page

    @staticmethod
    def text(page, x, y, text):
        page.insert_text((x, y), text, fontname="korea", fontsize=11)

    def label(self, page, x, y, letter):
        self.text(page, x, y, letter)
        page.insert_text((x + 11, y), ".", fontsize=11)

    def test_haksan_q9_prose_line_must_follow_body_start_not_jamo_label(self):
        for continued, expected in ((36.74, 1), (56.42, 0)):
            with self.subTest(continued=continued):
                page = self.page_with_view(9)
                self.label(page, 36.74, 137, "ㄱ")
                self.text(page, 56.42, 137, "가속도가 영이 되는")
                self.text(page, continued, 158, "순간은 3번이다.")
                self.label(page, 36.74, 179, "ㄴ")
                self.text(page, 56.42, 179, "운동 방향을 2번 바꾼다.")
                issues = review_view_page(page)
                self.assertEqual(len(issues), expected)
                if expected:
                    self.assertEqual((issues[0]["question"], issues[0]["item"]), (9, "ㄱ"))
                    self.assertAlmostEqual(issues[0]["actual_x_pt"], 36.74, places=2)

    def test_haksan_q18_uses_leading_formula_extent_before_the_prose(self):
        for formula_x, expected in ((318.80, 1), (338.48, 0)):
            with self.subTest(formula_x=formula_x):
                page = self.page_with_view(18, right=True)
                self.label(page, 318.24, 138, "ㄱ")
                self.text(page, 337.92, 138, "함수가 조건을 만족하면")
                equation_rect = fitz.Rect(formula_x, 151, formula_x + 48, 166)
                bitmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 12, 6), False)
                bitmap.clear_with(30)
                page.insert_image(equation_rect, pixmap=bitmap, keep_proportion=False)
                self.text(page, formula_x + 49, 162, "이다.")
                self.label(page, 318.24, 184, "ㄴ")
                self.text(page, 337.92, 184, "다음 조건을 만족한다.")
                printed = page.get_image_info()[0]["bbox"]
                issues = review_view_page(page, [dict(bbox=printed, base_line="73")])
                self.assertEqual(len(issues), expected)
                if expected:
                    self.assertEqual((issues[0]["question"], issues[0]["text"]), (18, "이다."))
                    self.assertAlmostEqual(issues[0]["actual_x_pt"], 318.80, places=2)
                self.assertEqual(review_view_page(page), [])

    def test_same_lane_item_bodies_have_one_common_start(self):
        page = self.page_with_view(9)
        for letter, x, y, text in (("ㄱ", 56.42, 137, "첫 항목의 본문이다."),
                                   ("ㄴ", 56.98, 159, "수식 여백 크기의 차이만 있다."),
                                   ("ㄷ", 64.42, 181, "이 항목은 시작선이 다르다.")):
            self.label(page, 36.74, y, letter)
            self.text(page, x, y, text)
        finding, = review_view_page(page)
        self.assertEqual((finding["issue"], finding["reference_item"], finding["item"]),
                         ("view_item_start_misaligned", "ㄱ", "ㄷ"))

    def test_equation_only_row_uses_first_control_in_its_lane(self):
        page = self.page_with_view(18, right=True)
        for item, y in (("ㄱ", 138), ("ㄴ", 184)):
            self.label(page, 318.24, y, item)
            self.text(page, 337.92, y, "함수가 조건을 만족한다.")
        bitmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 12, 6), False)
        bitmap.clear_with(30)
        for x in (338.48, 405):
            page.insert_image((x, 151, x + 48, 166), pixmap=bitmap, keep_proportion=False)
        equations = [dict(bbox=image["bbox"], base_line="73") for image in page.get_image_info()]
        self.assertEqual(review_view_page(page, equations), [])


if __name__ == "__main__":
    unittest.main()
