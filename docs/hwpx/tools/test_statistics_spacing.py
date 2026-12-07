from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from statistics_spacing import audit_hwpx, require_statistics_spacing, terminal_x_spacings


class StatisticsSpacingTest(unittest.TestCase):
    def test_missing_spaces_in_expectation_and_variance(self):
        script = 'rm E it (X^{2})=2 rm E it (X), rm V it (X)'
        sites = list(terminal_x_spacings(script))
        self.assertEqual(['E', 'V'], [site.operator for site in sites])
        self.assertTrue(all(script[site.offset:] == value and not site.conforms
                            for site, value in zip(sites, ['X), rm V it (X)', 'X)'], strict=True)))

    def test_one_backtick_with_normal_and_scalable_parentheses(self):
        equations = ['rm E it (36X`)', 'sigma({X ` })', 'rm P it LEFT (1 LEQ X ` RIGHT )']
        for script in equations:
            with self.subTest(script=script):
                site, = terminal_x_spacings(script)
                self.assertTrue(site.conforms)
        for extra in ('', '``', '~', '`~'):
            with self.subTest(extra=extra):
                site, = terminal_x_spacings(f'rm V it (X{extra})')
                self.assertFalse(site.conforms)

    def test_general_functions_and_decorated_endings(self):
        equations = [
            'f(X)', 'rm P it (0, X)', 'rm E it ("X")', 'rm E (X)',
            'rm E it (X^{2})', 'rm E it (X_{i})', 'rm P it (X=x)',
            'rm E it (bar{X``})', 'rm E it (bar X)', 'rm E it (sqrt{X})',
            'rm E it (1 over {X})', 'rm E it (X+1)',
        ]
        for script in equations:
            with self.subTest(script=script):
                self.assertEqual([], list(terminal_x_spacings(script)))

    def test_rejects_bad_saved_equation_in_later_section(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'book.hwpx'
            for gap in (' ', ' ` '):
                paragraph = Element('p')
                equation = SubElement(paragraph, '{urn:paragraph}equation', id='400001')
                SubElement(equation, '{urn:paragraph}script').text = f'rm E it (X{gap})'
                with ZipFile(path, 'w') as book:
                    book.writestr('Contents/section0.xml', '<section/>')
                    book.writestr('Contents/section1.xml', tostring(paragraph))
                section, object_id, _, site = next(audit_hwpx(path))
                self.assertEqual(('Contents/section1.xml', '400001'), (section, object_id))
                if site.conforms:
                    require_statistics_spacing(path)
                else:
                    with self.assertRaisesRegex(ValueError, '400001'):
                        require_statistics_spacing(path)


if __name__ == '__main__':
    unittest.main()
