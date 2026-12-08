import unittest

from equation_parentheses import normalize_parentheses, parenthesis_edits, parenthesis_issues
from equation_style import equation_issues
from normalize_equations import normalize_equation


class EquationParenthesesTest(unittest.TestCase):
    def test_closing_parenthesis_leaves_power_outside(self):
        script = '(x+2)^{6}'
        pair, = parenthesis_edits(script)
        self.assertEqual((0, 4), (pair.opening, pair.closing))
        fixed = normalize_parentheses(script)
        self.assertEqual('LEFT ( x+2 RIGHT ) ^{6}', fixed)
        self.assertEqual(fixed, normalize_parentheses(fixed))
        self.assertEqual([], list(equation_issues(fixed)))
        self.assertTrue(any('스크립트 문자 1, 5' in rule for rule in equation_issues(script)))

    def test_handles_nested_arguments_coordinates_and_open_intervals(self):
        cases = {
            'f(g(x)) + (0,`INF)': 'f LEFT ( g LEFT ( x RIGHT ) RIGHT ) + LEFT ( 0,`INF RIGHT )',
            'F ` (x) + rm log it _{2} ` (x-1)': 'F ` LEFT ( x RIGHT ) + rm log it _{2} ` LEFT ( x-1 RIGHT )',
            '((x))': 'LEFT ( LEFT ( x RIGHT ) RIGHT )',
            '(a,`b)``(a>0)': 'LEFT ( a,`b RIGHT )`` LEFT ( a>0 RIGHT )',
            '{Q(1)} over {R(3)}': '{Q LEFT ( 1 RIGHT )} over {R LEFT ( 3 RIGHT )}',
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(expected, normalize_parentheses(original))
                self.assertEqual([], list(equation_issues(expected)))

    def test_preserves_special_delimiters_and_quote_contents(self):
        unchanged = (
            'LEFT ( x RIGHT ) ^{6}', 'LEFT . x RIGHT )', 'LEFT ( x RIGHT .',
            '[0,`1) + (2,`3]', 'LEFT [ a,`b RIGHT ) + LEFT ( c,`d RIGHT ]',
            'LEFT LBRACE x RIGHT RBRACE', '"f(x) and LEFT ( x RIGHT )"',
            '{BOX{``` "(가)" ```}}', 'BOX{(가)}', 'phantom{f(x)}',
            r'\(a+b\)', '()', '(`` )', '(x', 'f(x]) + (y)', '"unterminated (x)',
            'LEFT ( x) + f(y)',
        )
        for script in unchanged:
            with self.subTest(script=script):
                self.assertEqual(script, normalize_parentheses(script))
                self.assertEqual([], list(parenthesis_issues(script)))
        self.assertEqual('LEFT | f LEFT ( x RIGHT ) RIGHT | + [0,`1)',
                         normalize_parentheses('LEFT | f(x) RIGHT | + [0,`1)'))
        self.assertEqual('LEFT [ f LEFT ( x RIGHT ),` z RIGHT )',
                         normalize_parentheses('LEFT [ f(x),` z RIGHT )'))

    def test_preserves_matrix_and_case_row_boundaries(self):
        script = 'f(x)=cases{eqalign{`` g(x)# }&eqalign{`` (x<1)# }#`` y&`` (x GEQ 1)}'
        expected = ('f LEFT ( x RIGHT )=cases{eqalign{`` g LEFT ( x RIGHT )# }&'
                    'eqalign{`` LEFT ( x<1 RIGHT )# }#`` y&`` LEFT ( x GEQ 1 RIGHT )}')
        self.assertEqual(expected, normalize_parentheses(script))
        self.assertEqual('cases{(a#b) & f LEFT ( x RIGHT )}', normalize_parentheses('cases{(a#b) & f(x)}'))

    def test_ordinary_fraction_delimiter_has_one_specific_diagnosis(self):
        findings = list(equation_issues('( x + {1} over {2} )'))
        self.assertEqual(1, len(findings))
        self.assertIn('세로 분수의 범위를 감싸는 소괄호', findings[0])

    def test_scaling_a_statistic_retains_the_terminal_x_space(self):
        fixed = normalize_equation('rm E it (aX ` )')
        self.assertEqual('rm E it LEFT ( aX ` " " RIGHT )', ' '.join(fixed.split()))
        self.assertEqual(fixed, normalize_equation(fixed))
        self.assertEqual([], list(equation_issues(fixed)))
        self.assertTrue(any('백틱 한 개' in issue
                            for issue in equation_issues(fixed.replace('`', ''))))


if __name__ == '__main__':
    unittest.main()
