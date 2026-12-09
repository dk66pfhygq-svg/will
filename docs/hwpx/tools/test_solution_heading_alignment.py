import unittest

import fitz

from native_layout import page_report
from solution_answers import SolutionQuestion
from solution_heading_alignment import audit_solution_heading_alignment


class SolutionHeadingAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)

    def page(self, *, divided=True):
        page = self.doc.new_page(width=480, height=560)
        page.draw_line((24, 45), (456, 45))
        page.draw_line((24, 510), (456, 510))
        if divided:
            page.draw_line((240, 55), (240, 510))
        return page

    def print(self, page, x, y, text):
        page.insert_text((x, y), text, fontsize=10, fontname='korea')

    def answer(self, page, end, y, value='3'):
        width = fitz.get_text_length(value, fontname='helv', fontsize=10)
        self.print(page, end - width - 24, y, '정답')
        page.insert_text((end - width, y + .6), value, fontname='helv', fontsize=10)

    def audit(self, **options):
        return audit_solution_heading_alignment(self.doc, **options)

    def test_both_column_edges_and_independent_separate_cells(self):
        page = self.page()
        self.print(page, 24, 90, '선택형 1번 정적분')
        self.print(page, 250, 90, '서답형 1번 넓이')
        self.answer(page, 230, 90)
        self.answer(page, 456, 90, '-3')
        result = self.audit()
        self.assertEqual(result['status'], 'pass', result)
        self.assertEqual(result['coverage'], {'headings': 2, 'aligned': 2})
        self.assertEqual([m['target_x_pt'] for m in result['measurements']], [230, 456])

    def test_separate_line_and_left_placed_answer_fail(self):
        page = self.page()
        self.print(page, 24, 90, '1번 정적분')
        self.answer(page, 225, 125)
        self.print(page, 250, 90, '2번 극값')
        self.answer(page, 400, 90)
        result = self.audit()
        self.assertEqual(result['status'], 'fail', result)
        self.assertEqual({x['code'] for x in result['issues']},
                         {'solution_answer_on_separate_line', 'solution_answer_not_right_aligned'})

    def test_answer_label_and_value_must_form_one_group(self):
        page = self.page()
        self.print(page, 24, 90, '1번 미분')
        self.print(page, 100, 90, '정답')
        page.insert_text((230 - fitz.get_text_length('3', fontsize=10), 90),
                         '3', fontsize=10)
        self.print(page, 250, 90, '2번 미분')
        self.answer(page, 456, 90)
        result = self.audit()
        self.assertEqual(result['status'], 'fail', result)
        self.assertEqual([issue['code'] for issue in result['issues']],
                         ['solution_heading_answer_label_detached'])

    def test_divider_without_evidence_of_column_inset_is_not_a_text_edge(self):
        page = self.page()
        self.print(page, 24, 90, '1번 미분')
        self.answer(page, 240, 90)
        result = self.audit()
        self.assertEqual(result['status'], 'review', result)
        self.assertEqual([item['code'] for item in result['reviews']],
                         ['solution_heading_column_inset_unconfirmed'])

    def test_missing_topic_unlabelled_and_empty_answers(self):
        page = self.page()
        self.print(page, 24, 90, '선택형 1번')
        self.answer(page, 230, 90)
        self.print(page, 250, 90, '2번 극값')
        self.print(page, 446, 90, '3')
        self.print(page, 250, 130, '3번 미분')
        self.print(page, 430, 130, '정답')
        result = self.audit()
        self.assertEqual({x['code'] for x in result['issues']},
                         {'solution_heading_topic_missing', 'solution_heading_answer_missing',
                          'solution_heading_answer_value_missing'})

    def test_explicit_full_width_uses_outer_body_edge(self):
        page = self.page(divided=False)
        self.print(page, 32, 90, '7. 다항식')
        self.answer(page, 448, 90)
        geometry, _, _ = page_report(page, 1, 'solution', True)
        self.assertEqual(self.audit(page_layout=[geometry])['status'], 'pass')
        # No rule establishes the actual column layout without the explicit declaration.
        self.assertEqual(self.audit()['status'], 'review')

    def test_obscured_and_graphic_answers_require_review(self):
        page = self.page()
        self.print(page, 24, 90, '1번 정적분')
        self.print(page, 190, 90, '정답')
        page.insert_text((220, 90), '4', fontname='helv', fontsize=10, render_mode=3)
        self.print(page, 250, 90, '2번 극값')
        self.print(page, 408, 90, '정답')
        pix = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 4, 4), False)
        pix.clear_with(50)
        page.insert_image(fitz.Rect(438, 80, 456, 92), pixmap=pix)
        result = self.audit()
        self.assertEqual(result['status'], 'review', result)
        self.assertEqual({x['code'] for x in result['reviews']},
                         {'solution_heading_graphic_answer_unconfirmed', 'solution_heading_visibility_unconfirmed'})

    def test_repeated_body_answer_and_incomplete_coverage(self):
        page = self.page()
        self.print(page, 24, 90, '1번 정적분')
        self.answer(page, 240, 90)
        self.print(page, 24, 124, '정답 3')
        result = self.audit(records=[SolutionQuestion('', 1, '3'), SolutionQuestion('', 2, '5')])
        self.assertIn('solution_answer_repeated_below_heading', [x['code'] for x in result['issues']])
        self.assertIn('solution_heading_count_unconfirmed', [x['code'] for x in result['reviews']])


if __name__ == '__main__':
    unittest.main()
