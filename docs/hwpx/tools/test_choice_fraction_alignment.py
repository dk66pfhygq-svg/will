import unittest

import fitz

from choice_fraction_alignment import audit_choice_fraction_alignment, fraction_scope, glyphs, marker_center, simple_fraction


class ChoiceFractionAlignmentTest(unittest.TestCase):
    def measure(self, offset, *, script='{5} over {8}', marker='①', ambiguous=False, side=None, bridge=False):
        with fitz.open() as document:
            page = document.new_page(width=300, height=150)
            page.insert_text((32, 70), '①', fontname='korea', fontsize=11)
            if ambiguous:
                page.insert_text((32, 75), '①', fontname='korea', fontsize=11)
            center = marker_center(page, next(glyphs(page))[1])
            bar_y = center + offset
            x_right = 85 if side else 60
            frac_x = 72 if side == 'right' else 50
            page.insert_text((frac_x + 2, bar_y - 3), '5', fontsize=7)
            page.insert_text((frac_x + 2, bar_y + 7), '8', fontsize=7)
            page.draw_line((frac_x, bar_y), (frac_x + 7, bar_y), width=0.6)
            if script.startswith('-'):
                page.draw_line((44, center), (48, center), width=0.6)
            if side:
                other_x = 63 if side == 'left' else 44
                page.draw_line((other_x, center), (other_x + 12, center), width=0.6)
            if bridge:
                page.draw_line((44, center), (84, center), width=0.6)
            equations = [dict(page=1, bbox=(43.5, center - 11, x_right, center + 13), xref=None,
                              section='Contents/section0.xml', question=4, marker=marker,
                              equation_id='400022', script=script)]
            return audit_choice_fraction_alignment(document, equations)

    def test_reports_the_signed_offset_from_printed_ink(self):
        finding, = self.measure(2)
        self.assertEqual((1, 4, '①', '400022'), tuple(finding[k] for k in ('page', 'question', 'marker', 'equation_id')))
        self.assertAlmostEqual(finding['delta_pt'], 2, delta=0.2)
        self.assertAlmostEqual(self.measure(-2)[0]['delta_pt'], -2, delta=0.2)

    def test_signed_fraction_uses_its_rule_and_leaves_leading_minus_out(self):
        finding, = self.measure(2, script='-{5} over {8}')
        self.assertAlmostEqual(finding['delta_pt'], 2, delta=0.2)

    def test_prefixed_fraction_with_logarithm_isolates_its_left_rule(self):
        for script in ('{1} over {3} ln ` 2', '{1} over {3} rm ln it ` 2'):
            with self.subTest(script=script):
                finding, = self.measure(2, script=script, side='left')
                self.assertEqual('left', finding['fraction_scope'])
                self.assertAlmostEqual(finding['delta_pt'], 2, delta=0.2)
                self.assertEqual([], self.measure(2, script=script, side='left', bridge=True))
        self.assertIsNone(fraction_scope('{1} over {3} rm ln ` 2'))
        self.assertIsNone(fraction_scope('{1} over {3} rm ln it ` 2+x'))

    def test_trailing_fraction_with_subtraction_isolates_its_right_rule(self):
        script = 'e^{3}-{1} over {e}'
        finding, = self.measure(2, script=script, side='right')
        self.assertEqual('right', finding['fraction_scope'])
        self.assertAlmostEqual(finding['delta_pt'], 2, delta=0.2)
        self.assertEqual([], self.measure(0.08, script=script, side='right'))

    def test_accepts_a_whole_fraction_with_pi_and_radical_in_numerator(self):
        script = '{8 pi+8-8 sqrt {5}} over {7}'
        finding, = self.measure(2, script=script)
        self.assertEqual('whole', finding['fraction_scope'])
        self.assertAlmostEqual(finding['delta_pt'], 2, delta=0.2)

    def test_skips_aligned_or_ambiguous_prints(self):
        self.assertEqual([], self.measure(0.5))
        self.assertEqual([], self.measure(2, marker=None))
        self.assertEqual([], self.measure(2, marker='②'))
        self.assertEqual([], self.measure(2, ambiguous=True))

    def test_excludes_internal_or_multiple_fraction_commands(self):
        self.assertTrue(simple_fraction('-{7} over {8}'))
        self.assertTrue(simple_fraction('{{sqrt {2}} over {2}}'))
        self.assertFalse(simple_fraction('a+{5} over {8}'))
        self.assertFalse(simple_fraction('LEFT ( {5} over {8} RIGHT )'))
        self.assertFalse(simple_fraction('{5} over {{8} over {3}}'))
        self.assertFalse(simple_fraction('{"over"} over {1}'))
        self.assertIsNone(fraction_scope('e^{3}-{1} over {{e} over {2}}'))
        self.assertIsNone(fraction_scope('{1} over {3} l n 2'))
        self.assertIsNone(fraction_scope('{ over {'))
        self.assertEqual([], self.measure(2, script='{5} over {{8} over {3}}'))


if __name__ == '__main__':
    unittest.main()
