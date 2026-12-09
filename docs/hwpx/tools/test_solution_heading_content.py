"""Content matching for marked answers beside a solution heading."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import fitz

from solution_answers import SolutionQuestion, audit_solution_answers, paragraph_value
from solution_pdf_answers import compare_pdf_answers
from test_solution_answers import HP, equation, paragraph, table, write_solution_hwpx


class HeadingContentTests(unittest.TestCase):
    def check_hwpx(self, add_heading):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'solution.hwpx'
            write_solution_hwpx(path, [('4', equation('-3'))], [])
            with ZipFile(path) as archive:
                members = {name: archive.read(name) for name in archive.namelist()}
            body = ET.fromstring(members['Contents/answers.xml'])
            add_heading(body)
            members['Contents/answers.xml'] = ET.tostring(body, encoding='utf-8')
            with ZipFile(path, 'w') as archive:
                for name, data in members.items():
                    archive.writestr(name, data)
            return audit_solution_answers(path, [SolutionQuestion('', 4, '-3')])

    def test_native_right_tab_and_immediately_following_equation(self):
        def add_heading(body):
            p = paragraph(body, '4번 변화율', equation('-3'))
            tab = ET.SubElement(p.find(f'{HP}run/{HP}t'), HP + 'tab', type='2', width='6000')
            tab.tail = '정답'
            self.assertEqual(paragraph_value(p), '4번 변화율\t정답-3')

        result = self.check_hwpx(add_heading)
        self.assertEqual(result['status'], 'pass', result)

    def test_marked_answer_in_right_hand_header_cell(self):
        def add_heading(body):
            table(body, [[[('4번 변화율',)], [('정답 ', equation('-3'))]]])

        result = self.check_hwpx(add_heading)
        self.assertEqual(result['status'], 'pass', result)

    def test_inline_picture_cannot_disappear_from_native_answer(self):
        def add_heading(body):
            p = paragraph(body, '4번 변화율', '정답 ', ET.Element(HP + 'pic'), equation('-3'))
            ET.SubElement(p.find(f'{HP}run/{HP}t'), HP + 'tab', type='2', width='6000')

        result = self.check_hwpx(add_heading)
        self.assertEqual(result['status'], 'review', result)
        self.assertEqual(result['coverage']['matched'], 0)

    def pdf_page(self):
        document = fitz.open()
        self.addCleanup(document.close)
        page = document.new_page(width=480, height=560)
        page.draw_line((24, 40), (456, 40))
        page.draw_line((24, 510), (456, 510))
        page.draw_line((240, 58), (240, 510))
        return document, page

    def text(self, page, x, y, value):
        page.insert_text((x, y), value, fontsize=9, fontname='korea')

    def test_pdf_detached_heading_label_and_value_in_each_column(self):
        document, page = self.pdf_page()
        # No literal space separates the title's last Hangul glyph and the right-aligned label.
        for x, title, answer in ((0, '2번 증가', '③'), (222, '3번 감소', '-3')):
            self.text(page, 29 + x, 90, title)
            self.text(page, 183 + x, 90, '정답')
            self.text(page, 207 + x, 90.6, answer)
        result = compare_pdf_answers(document, [SolutionQuestion('', 2, '③'), SolutionQuestion('', 3, '-3')])
        self.assertEqual(result['status'], 'pass', result)
        self.assertEqual([i['column'] for i in result['items']], [1, 2])

    def test_pdf_word_space_smaller_than_half_an_em_still_separates_label(self):
        document, page = self.pdf_page()
        title = '6번 점'
        self.text(page, 29, 90, title)
        span = page.get_text('dict')['blocks'][0]['lines'][0]['spans'][0]
        right = span['bbox'][2] + 0.35 * span['size']
        self.text(page, right, 90, '정답 -4')
        result = compare_pdf_answers(document, [SolutionQuestion('', 6, '-4')])
        self.assertEqual(result['status'], 'pass', result)

    def test_pdf_gap_after_title_does_not_authorize_a_gap_within_the_answer(self):
        document, page = self.pdf_page()
        for x, text in ((29, '8번 식'), (145, '정답'), (170, '1'), (214, '2')):
            self.text(page, x, 90, text)
        result = compare_pdf_answers(document, [SolutionQuestion('', 8, '12')])
        self.assertEqual(result['items'][0]['code'], 'printed_answer_fragments_detached')

    def test_pdf_label_inside_word_without_a_gap_is_not_a_marked_answer(self):
        document, page = self.pdf_page()
        self.text(page, 29, 90, '4번 오정답 ③')
        self.text(page, 29, 130, '5번 함수')
        self.text(page, 177, 130, '정답률 ③')
        result = compare_pdf_answers(document, [SolutionQuestion('', 4, '③'), SolutionQuestion('', 5, '③')])
        self.assertEqual(result['status'], 'review', result)
        self.assertEqual(result['counts']['matched'], 0)


if __name__ == '__main__':
    unittest.main()
