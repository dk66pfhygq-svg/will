from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from choice_values import MARKERS, compare_choice_values


def cell(row, col, contents):
    return (f'<tc><cellAddr rowAddr="{row}" colAddr="{col}"/>'
            f'<subList><p><run>{contents}</run></p></subList></tc>')


def question(number, third_choice, groups=(range(3), range(3, 5))):
    rows = []
    values = ['<t>1</t>', '<t>2</t>', third_choice, '<t>4</t>', '<t>5</t>']
    for row, group in enumerate(groups):
        cells = []
        for index, option in enumerate(group):
            cells.extend([cell(row, 2 * index, f'<t>{MARKERS[option]} </t>'),
                          cell(row, 2 * index + 1, values[option])])
        rows.append(f'<tr>{"".join(cells)}</tr>')
    return (f'<p><run charPrIDRef="7"><t>{number}.</t></run></p>'
            f'<p><run><tbl>{"".join(rows)}</tbl></run></p>')


class ChoiceValuesTest(unittest.TestCase):
    def compare(self, body, *expected):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'choices.hwpx'
            with ZipFile(path, 'w') as archive:
                archive.writestr('Contents/header.xml', '<head><charPr id="7" height="1300"><bold/></charPr></head>')
                archive.writestr('Contents/section0.xml', f'<sec>{body}</sec>')
            return compare_choice_values(path, list(expected))

    def test_wrong_fraction_denominator_fails(self):
        target = {'question': 20, 'marker': '③', 'value': '5/8'}
        wrong = self.compare(question(20, '<equation><script>{5} over {6}</script></equation>'), target)
        self.assertEqual('fail', wrong['status'])
        self.assertEqual('{5} over {6}', wrong['issues'][0]['actual'])
        corrected = self.compare(question(20, '<equation><script>{5} over {8}</script></equation>'), target,
                                 {'question': 20, 'marker': 4, 'value': 4})
        self.assertEqual(('pass', 2), (corrected['status'], corrected['checked']))

    def test_unsupported_choice_and_duplicate_question_require_review(self):
        target = {'question': 20, 'marker': 3, 'value': '5/8'}
        root = question(20, '<equation><script>sqrt {5}</script></equation>')
        for body in (root, root + root):
            with self.subTest(body_count=body.count('<tbl>')):
                result = self.compare(body, target)
                self.assertEqual(('review', 0), (result['status'], result['checked']))
                self.assertEqual([], result['issues'])

    def test_exact_compact_table_keeps_circled_marker_and_right_adjacent_value(self):
        target = {'question': 26, 'marker': '③', 'value': '5/8'}
        third = '<equation><script>{5} over {8}</script></equation>'
        good = self.compare(question(26, third, ((0, 2), (1, 3), (4,))), target)
        self.assertEqual(('pass', 1), (good['status'], good['checked']))
        swapped = self.compare(question(26, third, ((0, 3), (1, 2), (4,))), target)
        self.assertEqual(('review', 0), (swapped['status'], swapped['checked']))

    def test_question_score_after_first_row_does_not_become_a_choice_value(self):
        body = question(12, '<equation><script>{5} over {8}</script></equation>', ((0,), (1,), (2,), (3,), (4,)))
        body = body.replace('</tr>', cell(0, 2, '<t>[4.2점]</t>') + '</tr>', 1)
        result = self.compare(body, {'question': 12, 'marker': 1, 'value': 1},
                              {'question': 12, 'marker': 3, 'value': '5/8'})
        self.assertEqual((result['status'], result['checked']), ('pass', 2))

    def test_no_source_values_is_not_applicable(self):
        self.assertEqual('not_applicable', self.compare('')['status'])


if __name__ == '__main__':
    unittest.main()
