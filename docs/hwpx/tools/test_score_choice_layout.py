"""Geometry regressions for a score beside the first choice row."""

import unittest

import fitz

from print_line_flow import review_page
from score_choice_layout import MARKERS, position_on_page


class ChoiceScoreTest(unittest.TestCase):
    def layout(self, *, moved=False, dy=0, dx=0, extra_width=0, long_choice=False,
               equation_at_end=False, continuation=False, split_stem=False, duplicate_space=False, score="[4점]"):
        doc = fitz.open()
        self.addCleanup(doc.close)
        page = doc.new_page(width=600, height=840)
        page.draw_line((300, 60), (300, 790))
        page.draw_line((20, 790), (580, 790))
        x = 318
        first, last = "Find the value of", "the given expression?"
        right = x + 19 + fitz.get_text_length(first + " " + last, fontsize=11) + 10 + extra_width
        edge = {"divider": {"position": 300, "start": 60, "end": 790}, "header": {"end": right}}
        page.insert_text((x, 100), "12.  " if duplicate_space else "12.", fontsize=13)
        page.insert_text((x + (32 if duplicate_space else 19), 100), first + (" " + last if moved and not split_stem else ""), fontsize=11)
        if not moved or split_stem:
            page.insert_text((x, 120), last, fontsize=11)
        if not moved:
            page.insert_text((x + fitz.get_text_length(last, fontsize=11) + 4, 120), score, fontname="korea", fontsize=11)
        first_y = 120 if moved and not split_stem else 140
        for index, marker in enumerate(MARKERS):
            y = first_y + index * 25 + (18 if index and continuation else 0)
            page.insert_text((x, y), marker, fontname="korea", fontsize=11)
            body = "abc" if index or not long_choice else "A quite long answer that takes all the space"
            page.insert_text((x + 15, y), body, fontsize=11)
        if continuation:
            page.insert_text((x + 15, first_y + 18), "continuation", fontsize=11)
        if equation_at_end:
            image = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 60, 15), False)
            image.clear_with(0)
            page.insert_image(fitz.Rect(right - 58, first_y - 9, right - 37, first_y + 2), pixmap=image)
        if moved:
            page.insert_text((right - fitz.get_text_length(score, fontname="korea", fontsize=11) + dx,
                              first_y + dy), score, fontname="korea", fontsize=11)
        return page, position_on_page(page, edge)

    def test_detects_only_when_stem_fits_and_first_choice_has_room(self):
        _, (issues, reviews, measured) = self.layout()
        self.assertFalse(issues or measured)
        self.assertEqual([hit["issue"] for hit in reviews], ["score_forces_stem_wrap"])
        self.assertEqual(self.layout(extra_width=-55)[1], ([], [], []))
        self.assertEqual(self.layout(extra_width=70)[1], ([], [], []))
        self.assertEqual(self.layout(long_choice=True)[1], ([], [], []))
        self.assertEqual(self.layout(equation_at_end=True)[1], ([], [], []))
        self.assertEqual(self.layout(continuation=True)[1], ([], [], []))

    def test_duplicate_number_space_is_considered_before_moving_a_score(self):
        _, (issues, reviews, _) = self.layout(extra_width=40, duplicate_space=True)
        self.assertFalse(issues)
        self.assertEqual([f["issue"] for f in reviews], ["score_fits_after_heading_spacing"])

    def test_separate_decimal_score_near_first_baseline_and_no_isolated_score(self):
        for dy in (-1, 0, 1):
            with self.subTest(dy=dy):
                page, (issues, reviews, measured) = self.layout(moved=True, dy=dy, score="[3.5점]")
                self.assertEqual(issues + reviews, [])
                self.assertEqual([v["score"] for v in measured], ["[3.5점]"])
                self.assertNotIn("isolated_score", [f["issue"] for f in review_page(page)])

    def test_displaced_score_and_option_equation_overlap(self):
        _, (issues, _, _) = self.layout(moved=True, dx=-12, dy=9)
        self.assertEqual({f["issue"] for f in issues}, {"choice_score_baseline", "choice_score_right_edge"})
        _, (issues, _, _) = self.layout(moved=True, equation_at_end=True)
        self.assertEqual([f["issue"] for f in issues], ["choice_score_separation"])

    def test_relocated_score_with_leftover_break_or_crowded_first_choice(self):
        _, (issues, _, _) = self.layout(moved=True, split_stem=True)
        self.assertEqual([f["issue"] for f in issues], ["choice_score_stem_still_wrapped"])
        _, (_, reviews, _) = self.layout(moved=True, continuation=True)
        self.assertEqual([f["issue"] for f in reviews], ["score_narrows_first_choice"])

    def test_recognizes_label_even_when_option_prose_and_score_overlap(self):
        _, (issues, _, _) = self.layout(moved=True, dx=-150)
        self.assertEqual({f["issue"] for f in issues}, {"choice_score_separation", "choice_score_right_edge"})


if __name__ == "__main__":
    unittest.main()
