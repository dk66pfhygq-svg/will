from pathlib import Path
import tempfile
import unittest
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from equation_style import equation_issues, require_equation_style


class EquationStyleTest(unittest.TestCase):
    def test_direction_signs_are_inline_and_powers_keep_their_exponents(self):
        old = 'lim _{x -> -1^{-}} f(x)+lim _{x -> 1^{+}} f(x)'
        self.assertEqual(2, len(list(equation_issues(old))))
        for valid in ('lim _{x rarrow -1-} {} f(x)+lim _{x rarrow 1+} {} f(x)',
                      'lim _{t -> a-} f(t)', 'lim _{x -> -1} f(x)',
                      'lim _{x rarrow 2^{2}} x^{2}', 'lim _{x -> -INF} f(x)'):
            with self.subTest(valid=valid):
                self.assertEqual([], list(equation_issues(valid)))

    def test_italic_s_prime_spacing(self):
        for bad in ('S prime(t)', 'S` prime(t)', 'S```` prime(t)', 'S′(t)', 'S^{prime}(t)'):
            with self.subTest(bad=bad):
                self.assertEqual(1, len(list(equation_issues(bad))))
        for valid in ('S`` prime(t)', 'rm S prime it (t)', 'it f prime (t)', 'it s prime (t)'):
            with self.subTest(valid=valid):
                self.assertEqual([], list(equation_issues(valid)))

    def test_physical_spaces_between_sets_and_visible_operators(self):
        prefix = 'X=LEFT { 1,`2 RIGHT },'
        suffix = 'Y=LEFT { 1,`2,`3 RIGHT }'
        for gap in ('~~', '~', ' ', '`', '```'):
            with self.subTest(gap=gap):
                self.assertEqual(1, len(list(equation_issues(prefix + gap + suffix))))
        for valid in (prefix + '``' + suffix, 'triangle ABC SIM triangle DEF', '"~"',
                      'LEFT {a_{n} RIGHT },` LEFT {b_{n} RIGHT }'):
            with self.subTest(valid=valid):
                self.assertEqual([], list(equation_issues(valid)))

    def test_saved_hwpx_applies_prior_and_new_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / 'problem.hwpx'
            for script, errors in (('S prime,~~rm E it (X)', 3), ('S`` prime,``rm E it (X ` )', 0)):
                paragraph = Element('p')
                equation = SubElement(paragraph, '{urn:paragraph}equation', id='400001')
                SubElement(equation, '{urn:paragraph}script').text = script
                with ZipFile(dest, 'w') as book:
                    book.writestr('Contents/section0.xml', tostring(paragraph))
                if errors:
                    with self.assertRaisesRegex(ValueError, f'{errors}곳'):
                        require_equation_style(dest)
                else:
                    require_equation_style(dest)


if __name__ == '__main__':
    unittest.main()
