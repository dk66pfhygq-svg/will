import unittest

from equation_style import equation_findings, equation_issues
from normalize_equations import normalize_equation


class EquationBoundaryTest(unittest.TestCase):
    def check_change(self, source, expected, *codes):
        findings = list(equation_findings(source))
        self.assertEqual([f.get('code') for f in findings], list(codes))
        self.assertEqual(normalize_equation(source), expected)
        self.assertEqual(normalize_equation(expected), expected)
        self.assertEqual(list(equation_issues(expected)), [])

    def test_exponential_sum_keeps_the_last_coefficient_and_fractional_powers(self):
        stem = ('lim _{n rarrow ∞} {1} over {n^{2}} LEFT ( e^{{2} over {n}}'
                '+2e^{{4} over {n}}+3e^{{6} over {n}}+CDOTS+')
        self.check_change(stem + 'ne^{2} RIGHT )', stem + 'n"e" ^{2} RIGHT )', 'exponent-command')

    def test_only_whole_commands_next_to_powers(self):
        self.check_change('2ne^2+le ^{-3}+ge^{{x} over {2}}+in^{k}+ni^n',
                          '2n"e" ^2+l"e" ^{-3}+g"e" ^{{x} over {2}}+i"n" ^{k}+n"i" ^n',
                          *(['exponent-command'] * 5))
        for safe in ('n e^{2}', 'n{e}^{2}', 'n"e" ^{2}', 'xe^{x}+2e^{2}', 'ax^{3}+by^{3}',
                     'pi^{2}+mu^{2}+omega^{2}', 'sin ^{2} x', 'bar {rm AB} it ^{2}',
                     'x ne y^{2}', 'x NEQ 0', 'x LEQ y', 'x in A', 'x ≠ y^{3}', '"ne^2"'):
            with self.subTest(script=safe):
                self.check_change(safe, safe)

    def test_no_guessing_a_lost_base_or_the_scope_of_a_group(self):
        for script in ('≠^{2}', 'NEQ^2', 'LE^{x}', '{ne}^{2}', 'ne`^{2}', 'ne^', 'to^{2}'):
            with self.subTest(script=script):
                self.assertEqual(normalize_equation(script), script)
                self.assertEqual(next(equation_findings(script))['code'], 'exponent-command')

    def test_negative_endpoints(self):
        for source in ('a<-3', 'x<-1', '-5<a<-3', 'x<-0.25', 'x<-{1} over {2}',
                       'x<-sqrt {2}', 'LEFT ( a+1 RIGHT )<-2'):
            with self.subTest(script=source):
                self.check_change(source, source.replace('<-', '"<"-'), 'negative-bound')
        self.check_change('x < -1', 'x "<" -1')
        self.check_change('a"<"-3', 'a"<"-3')
        self.check_change('ne^{2}<-3', 'n"e" ^{2}"<"-3', 'exponent-command', 'negative-bound')

    def test_arrows_and_other_relations_retain_their_meaning(self):
        for safe in ('x larrow 3', 'x←3', 'a<->b', 'a<--b', 'x->-1', 'x rarrow -1',
                     'lim _{x -> -1} x', 'a>-3', 'x LEQ -3', 'x<=-1', 'x<3', 'x<−3',
                     'LEFT <-1 RIGHT >', '"a<-3 ne^2"'):
            with self.subTest(script=safe):
                self.check_change(safe, safe)
        for ambiguous in ('A<-B', 'x<-a', 'lim _{x<-3} x'):
            with self.subTest(script=ambiguous):
                self.assertEqual(normalize_equation(ambiguous), ambiguous)
                self.assertEqual(next(equation_findings(ambiguous))['code'], 'ambiguous-left-arrow')

    def test_quoted_regions_do_not_shift_offsets_in_the_stored_script(self):
        script = '"ne^{2} a<-3"+ne^{2}<-3'
        self.assertEqual([f['position'] for f in equation_findings(script)],
                         [script.rindex('ne') + 1, script.rindex('<') + 1])
        self.assertEqual(normalize_equation(script), '"ne^{2} a<-3"+n"e" ^{2}"<"-3')
