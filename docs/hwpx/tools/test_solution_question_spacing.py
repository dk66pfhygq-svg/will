import unittest

import fitz

from native_layout import page_report
from solution_question_spacing import audit_solution_question_spacing


class SolutionQuestionSpacingTests(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)

    def page(self, divided=True):
        page = self.doc.new_page(width=480, height=560)
        page.draw_line((24, 40), (456, 40))
        page.draw_line((24, 510), (456, 510))
        if divided:
            page.draw_line((240, 58), (240, 510))
        return page

    def text(self, page, x, y, content):
        page.insert_text((x, y), content, fontsize=10, fontname='korea')

    def heading(self, page, number, y, *, right=False):
        self.text(page, 250 if right else 24, y, f'{number}번 미분')
        self.text(page, 410 if right else 195, y, '정답 3')

    def body(self, page, baselines, *, right=False):
        for y in baselines:
            self.text(page, 250 if right else 24, y, '미분하면 극값을 구한다.')

    def two_solutions(self, second_heading):
        page = self.page()
        self.heading(page, 21, 69)
        self.body(page, [90, 110, 130])
        self.heading(page, 22, second_heading)
        self.body(page, [second_heading + 21, second_heading + 41])
        return page

    def test_one_missing_and_two_blank_lines(self):
        for y, wanted in [(170, None), (150, 'solution_spacing_too_small'),
                          (190, 'solution_spacing_too_large')]:
            with self.subTest(y=y):
                self.two_solutions(y)
                result = audit_solution_question_spacing(self.doc)
                self.assertEqual(result['coverage'], dict(headings=2, same_column_pairs=1, column_starts=1))
                self.assertEqual(result['status'], 'fail' if wanted else 'pass', result)
                self.assertEqual([x['code'] for x in result['issues']], [wanted] if wanted else [])
                if wanted:
                    self.assertEqual(result['issues'][0]['question'], 22)
                self.doc.delete_page(0)

    def test_raster_measures_ink_of_final_figure_instead_of_its_canvas_or_preceding_text(self):
        for pixels, wanted in [(bytes([0]) * 800, 'fail'), (bytes([0]) * 80 + bytes([255]) * 720, 'pass')]:
            with self.subTest(wanted=wanted):
                page = self.two_solutions(172)
                image = fitz.Pixmap(fitz.csGRAY, 40, 20, pixels, False)
                page.insert_image(fitz.Rect(35, 131, 100, 159), pixmap=image, keep_proportion=False)
                result = audit_solution_question_spacing(self.doc)
                self.assertEqual(result['status'], wanted, result)
                self.doc.delete_page(0)

    def test_earlier_questions_figure_does_not_fill_an_empty_solution(self):
        page = self.page()
        self.heading(page, 1, 69)
        self.body(page, [90, 110, 130])
        page.draw_rect(fitz.Rect(120, 105, 150, 128), color=(0, 0, 0))
        self.heading(page, 2, 170)
        self.heading(page, 3, 210)  # Question 2 has neither text nor a figure.
        self.body(page, [230, 250, 270])
        result = audit_solution_question_spacing(self.doc)
        self.assertEqual(result['status'], 'review', result)
        self.assertEqual([(r['question'], r['code']) for r in result['reviews']],
                         [(3, 'solution_spacing_ink_unconfirmed')])

    def test_continuation_before_first_heading_of_new_column(self):
        page = self.page()
        self.heading(page, 1, 69)
        self.body(page, [90, 110, 130, 150])
        self.body(page, [69, 89, 109], right=True)
        self.heading(page, 2, 149, right=True)
        self.body(page, [170, 190], right=True)
        result = audit_solution_question_spacing(self.doc)
        self.assertEqual(result['status'], 'pass', result)
        second = result['measurements'][1]
        self.assertEqual((second['column'], second['boundary'], second['previous_question']), (2, 'continuation', 1))

    def test_new_column_and_page_have_independent_starts(self):
        page = self.page()
        self.heading(page, 1, 69)
        self.body(page, [90, 110, 130])
        self.heading(page, 2, 69, right=True)
        self.body(page, [90, 110, 130], right=True)
        page = self.page()
        self.heading(page, 3, 69)
        self.body(page, [90, 110, 130])
        result = audit_solution_question_spacing(self.doc)
        self.assertEqual(result['status'], 'pass', result)
        self.assertEqual(result['coverage'], dict(headings=3, same_column_pairs=0, column_starts=3))

    def test_clear_leading_blank_below_measured_column_start(self):
        page = self.page()
        self.heading(page, 1, 92)
        self.body(page, [112, 132, 152, 172])
        result = audit_solution_question_spacing(self.doc)
        self.assertEqual([i['code'] for i in result['issues']], ['solution_spacing_leading_blank'])

    def test_too_little_pitch_evidence_does_not_turn_font_size_into_a_pitch(self):
        page = self.page()
        self.heading(page, 1, 69)
        self.body(page, [90])
        self.heading(page, 2, 130)
        self.body(page, [150])
        result = audit_solution_question_spacing(self.doc)
        self.assertEqual(result['status'], 'review', result)
        self.assertTrue(all(i['code'] == 'solution_spacing_pitch_unconfirmed' for i in result['reviews']))

    def test_full_width_quick_table_is_not_a_preceding_solution(self):
        page = self.page(divided=False)
        self.text(page, 24, 62, '빠른 정답')
        self.text(page, 24, 85, '1   3')
        self.heading(page, 1, 122)
        self.body(page, [142, 162, 182])
        self.heading(page, 2, 222)
        self.body(page, [242, 262])
        geometry = page_report(page, 1, 'solution', True)[0]
        result = audit_solution_question_spacing(self.doc, page_layout=[geometry])
        self.assertEqual(result['status'], 'pass', result)
        self.assertEqual(result['coverage'], dict(headings=2, same_column_pairs=1, column_starts=0))


if __name__ == '__main__':
    unittest.main()
