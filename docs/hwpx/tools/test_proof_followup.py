import unittest

import fitz

from proof_followup import KEEP_TWO_COLUMNS, review_page


class ProofFollowupTests(unittest.TestCase):
    def make_page(self, *, bottom=720, split=True, reference=True, vector_labels=True):
        document = fitz.open()
        self.addCleanup(document.close)
        page = document.new_page(width=595, height=841)
        page.draw_line((297.5, 70), (297.5, 780))
        page.draw_line((31, 780), (564, 780))
        page.insert_text((31, 92), "20.", fontsize=13)
        page.draw_rect((31, 410, 275, bottom))
        if vector_labels:
            for x, y, label in [(145, 463, "(가)"), (180, 503, "(나)")]:
                page.draw_rect((x, y, x + 32, y + 18))
                page.insert_text((x + 5, y + 13), label, fontname="korea", fontsize=11)
        x, y = (313, 92) if split else (31, bottom + 20)
        opener = "위의 (가), (나)에 알맞은 수를 각각" if reference else "두 수를 각각"
        page.insert_text((x, y), opener, fontname="korea", fontsize=11)
        page.insert_text((x, y + 22), "라 할 때 값을 구하시오. [4점]", fontname="korea", fontsize=11)
        return page

    def test_reports_room_and_ends_at_the_next_question(self):
        page = self.make_page()
        page.insert_text((313, 155), "21.", fontsize=13)
        page.insert_text((313, 510), "다음 문항의 끝", fontname="korea", fontsize=11)
        result = review_page(page)
        self.assertEqual(result["status"], "review_same_column")
        self.assertEqual(result["question"], 20)
        self.assertEqual(result["available_pt"], 60)
        self.assertLess(result["followup_pt"], 39)

    def test_counts_the_choice_equation_below_the_score(self):
        page = self.make_page()
        page.insert_text((321, 142), "①", fontname="korea", fontsize=11)
        pixmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 10, 10), False)
        pixmap.clear_with(0)
        page.insert_image((340, 130, 350, 158), pixmap=pixmap)
        result = review_page(page)
        self.assertEqual(result["status"], KEEP_TWO_COLUMNS)
        self.assertGreater(result["followup_pt"], result["available_pt"])

    def test_marks_a_borderline_height_for_review(self):
        result = review_page(self.make_page(bottom=737))
        self.assertEqual(result["status"], "check_in_hancom")

    def test_same_column_or_unrelated_right_text_is_not_a_split_proof(self):
        for options in (dict(split=False), dict(reference=False)):
            with self.subTest(options=options):
                self.assertIsNone(review_page(self.make_page(**options)))

    def test_native_boxes_use_package_evidence_with_a_printed_proof_frame(self):
        page = self.make_page(vector_labels=False)
        self.assertIsNone(review_page(page))
        self.assertIsNone(review_page(page, native_proofs={21: {"가", "나"}}))
        self.assertIsNone(review_page(page, native_proofs={20: {"가", "다"}}))
        result = review_page(page, native_proofs={20: {"가", "나"}})
        self.assertEqual(result["status"], "review_same_column")
        self.assertEqual(result["blank_evidence"], "native_equations")


if __name__ == "__main__":
    unittest.main()
