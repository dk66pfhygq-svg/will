from pathlib import Path
import tempfile
import unittest
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZipFile

from equation_parentheses import normalize_parentheses
from equation_style import (
    audit_density_case_spacing, audit_parallel_text, equation_findings, equation_issues, fix_conditional_probability_spacing,
    normalize_composition, normalize_logarithms, normalize_parallel_relation, normalize_terminal_by_spacing,
    parallel_text_edits, require_equation_style,
)
from normalize_equations import normalize_equation
from triangle_notation import normalize_triangle_symbol


class EquationStyleTest(unittest.TestCase):
    def assert_rule(self, script, rule):
        self.assertTrue(any(rule in issue for issue in equation_issues(script)), script)

    def test_direction_signs_are_inline_and_powers_keep_their_exponents(self):
        old = 'lim _{x -> -1^{-}} f(x)+lim _{x -> 1^{+}} f(x)'
        self.assertEqual(2, len(list(equation_issues(normalize_parentheses(old)))))
        for valid in ('lim _{x rarrow -1-} {} f(x)+lim _{x rarrow 1+} {} f(x)',
                      'lim _{t -> a-} f(t)', 'lim _{x -> -1} f(x)',
                      'lim _{x rarrow 2^{2}} x^{2}', 'lim _{x -> -INF} f(x)'):
            with self.subTest(valid=valid):
                self.assertEqual([], list(equation_issues(normalize_parentheses(valid))))

    def test_italic_s_prime_spacing(self):
        for bad in ('S prime(t)', 'S` prime(t)', 'S```` prime(t)', 'S′(t)', 'S^{prime}(t)'):
            with self.subTest(bad=bad):
                self.assertEqual(1, len(list(equation_issues(normalize_parentheses(bad)))))
        for valid in ('S`` prime(t)', 'rm S prime it (t)', 'it f prime (t)', 'it s prime (t)'):
            with self.subTest(valid=valid):
                self.assertEqual([], list(equation_issues(normalize_parentheses(valid))))

    def test_function_composition_spacing_tracks_each_operator(self):
        rule = '합성기호 양옆'
        for script, count in (
                ('f ` circ `` g', 1),
                ('f CIRC`g', 1),
                ('f~CIRC g', 1),
                ('f " " CIRC g', 1),
                ('f CIRC " " g', 1),
                ('f `` CIRC ` g', 1),
                ('f ``` ∘ `` g', 1),
                ('(f ` circ f CIRC ` f)(x)=1', 2),
                ('(f `` circ `` f circ f)(x)=1', 1),
                ('h_2 `circ` f=g', 1)):
            with self.subTest(script=script):
                self.assertEqual(count, sum(rule in issue for issue in equation_issues(script)))
        for script in (
                '(h circ g) prime (5)', '(f CIRC f CIRC f)(x)=1',
                'f ∘ LEFT ( g circ h RIGHT )', 'h_2 CIRC f=g',
                '"f ` circ ` g"', '"f ` ∘ ` g"', 'circ', '∘', '{circ}', 'f(circ)',
                'circumference=f(x)', '90^{circ}', 'x=(90∘C)', 'f circ RIGHT )'):
            with self.subTest(script=script):
                self.assertFalse(any(rule in issue for issue in equation_issues(script)))

    def test_composition_normalization_does_not_remove_unrelated_spacing(self):
        for before, after in (
                ('f `` circ `` f`CIRC~g', 'f CIRC f CIRC g'),
                ('f`rm CIRC it~g', 'f rm CIRC it g'),
                ('f" "`CIRC`"   "g', 'f CIRC g'),
                ('h_2`circ`f=g', 'h_2 CIRC f=g'),
                ('f∘LEFT ( ` g circ h ` RIGHT )', 'f CIRC LEFT ( ` g CIRC h ` RIGHT )'),
                ('f CIRC LEFT ( g " " RIGHT )', 'f CIRC LEFT ( g " " RIGHT )'),
                ('f CIRC " g " + " "', 'f CIRC " g " + " "'),
                ('"f `circ` g"+90^{`circ}', '"f `circ` g"+90^{`circ}'),
                ('f circ ` circ g', 'f circ ` circ g')):
            with self.subTest(before=before):
                self.assertEqual(after, normalize_composition(before))
                self.assertEqual(after, normalize_composition(after))
        self.assertEqual(
            'LEFT ( f CIRC f RIGHT ) LEFT ( x RIGHT )+rm ln it ` t',
            normalize_equation('(f `` circ `` f)(x)+ln t'),
        )

    def test_geometric_triangle_normalization_preserves_vertex_labels_and_style(self):
        for before, after in (
                ('triangle rm ABD', '△ rm ABD'), ('rm  TRIANGLE ABC', 'rm  △ ABC'),
                ('{( TRIANGLE  rm CBD``의````넓이) it} over {( TRIANGLE  rm CAD``의````넓이) it} ``',
                 '{( △  rm CBD``의````넓이) it} over {( △  rm CAD``의````넓이) it} ``'),
                ('▵ {rm A_1 B_{2} C′} CONG Delta rm DEF', '△ {rm A_1 B_{2} C′} CONG △ rm DEF'),
                ('∆ABC의 넓이', '△ABC의 넓이'), ('"▵" rm ABD', '△ rm ABD')):
            with self.subTest(before=before):
                self.assertEqual(after, normalize_triangle_symbol(before))
                self.assertEqual(after, normalize_triangle_symbol(after))
                self.assert_rule(before, '세 꼭짓점 앞의 삼각형')
                self.assertFalse(any('세 꼭짓점 앞의 삼각형' in issue for issue in equation_issues(after)))
        self.assertEqual('△ rm ABD', normalize_equation('triangle rm ABD'))

    def test_triangle_rule_preserves_delta_and_nonvertex_symbols(self):
        for script in ('DELTA t', 'Δx', '𝛥x', '∆T', 'Delta rm ABC', '∆ABC + x', 'DELTA=4',
                       'LAPLACE f', 'A triangle B', '▲12', 'triangle ABCD', 'triangle foo',
                       'rm "triangle ABC"', '"▵ABC" + DELTA E', '△ rm CDB'):
            with self.subTest(script=script):
                self.assertEqual(script, normalize_triangle_symbol(script))
                self.assertFalse(any('세 꼭짓점 앞의 삼각형' in issue for issue in equation_issues(script)))

    def test_parallel_relation_uses_one_slanted_glyph_and_preserves_operands(self):
        for before, after in (
                ('j parallel k', 'j ⫽ k'),
                ('parallel', '⫽'),
                ('bar {rm AD} PARALLEL bar {rm CB}', 'bar {rm AD} ⫽ bar {rm CB}'),
                ('j_1∥k_2', 'j_1⫽k_2'),
                ('rm bar{B_1 C_1} // rm barBC', 'rm bar{B_1 C_1} ⫽ rm barBC'),
                ('j parallel k, m parallel n', 'j ⫽ k, m ⫽ n')):
            with self.subTest(before=before):
                self.assertEqual(after, normalize_parallel_relation(before))
                self.assertEqual(after, normalize_parallel_relation(after))
                self.assertEqual(after, normalize_equation(before))
                self.assert_rule(before, '평행 관계에는')
                self.assertFalse(any('평행 관계에는' in issue for issue in equation_issues(after)))

    def test_parallel_check_preserves_norms_delimiters_quotes_and_other_slashes(self):
        for script in ('LEFT ∥ v RIGHT ∥', '∥v∥', 'a∥v∥', 'a∥x+y∥b', 'a || b',
                       'LEFT | a RIGHT |', 'j // k', 'x/y',
                       'rm "A parallel B"', 'rm A "∥" B', 'rm bar{AB} "//" rm bar{BC}'):
            with self.subTest(script=script):
                self.assertEqual(script, normalize_parallel_relation(script))
                self.assertFalse(any('평행 관계에는' in issue for issue in equation_issues(script)))

    def test_parallel_text_check_requires_isolated_token_between_segment_equations(self):
        namespace = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'
        body = Element('body')

        def paragraph(identity, mark, left='rm bar{B_1 C_1}', right='rm barBC'):
            row = SubElement(body, namespace + 'p', id=identity)
            for kind, content in (('equation', left), ('t', mark), ('equation', right)):
                node = SubElement(SubElement(row, namespace + 'run'), namespace + kind)
                (SubElement(node, namespace + 'script') if kind == 'equation' else node).text = content
            return row

        row = paragraph('42', ' // ')
        self.assertEqual([(node.text, value) for node, value in parallel_text_edits(row)], [(' // ', ' ⫽ ')])
        self.assertEqual(list(parallel_text_edits(paragraph('43', 'http://example.com'))), [])
        self.assertEqual(list(parallel_text_edits(paragraph('44', '//', left='n', right='m'))), [])
        self.assertEqual(list(parallel_text_edits(paragraph('45', '||'))), [])
        self.assertEqual(list(parallel_text_edits(paragraph('46', '⫽'))), [])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'parallel.hwpx'
            with ZipFile(path, 'w') as package:
                package.writestr('Contents/section0.xml', tostring(body))
            findings = list(audit_parallel_text(path))
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0][:2], ('Contents/section0.xml', '42'))
        self.assertIn('평행 관계에는', findings[0][2])

    def test_physical_spaces_between_sets_and_visible_operators(self):
        prefix = 'X=LEFT { 1,`2 RIGHT },'
        suffix = 'Y=LEFT { 1,`2,`3 RIGHT }'
        for gap in ('~~', '~', ' ', '`', '```'):
            with self.subTest(gap=gap):
                self.assertEqual(1, len(list(equation_issues(prefix + gap + suffix))))
        for valid in (prefix + '``' + suffix, '△ ABC SIM △ DEF', '"~"',
                      'LEFT {a_{n} RIGHT },` LEFT {b_{n} RIGHT }',
                      'X=LEFT {a_{n} RIGHT },``Y=LEFT {b_{n} RIGHT }'):
            with self.subTest(valid=valid):
                self.assertEqual([], list(equation_issues(valid)))
        self.assert_rule('X=LEFT {a_{n} RIGHT },`Y=LEFT {b_{n} RIGHT }', '두 집합 정의식')

    def test_event_complement_spacing_and_parenthesis_are_independent(self):
        # 2020학년도 사관학교 나형 1번, 가형 18번과 2026년 6월 평가원.
        ground_truth = (
            'A^{C} cap B^{` C}', 'n LEFT ( A^{C} ` RIGHT )',
            'rm P it LEFT ( A cap B^{` C} ` RIGHT )={3} over {8}',
        )
        for script in ground_truth:
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(script)))
        self.assert_rule('A^{C} cap B^{C}', '이탤릭 B의 여사건')
        self.assert_rule('A^{C} cap B^C', '이탤릭 B의 여사건')
        self.assert_rule('A^{C} cap B^{`` C}', '이탤릭 B의 여사건')
        self.assert_rule('n(A^{C} ` )', '여사건으로 끝나는 확률·원소 수')
        self.assert_rule('rm P it LEFT ( A cap B^{` C} RIGHT )', '여사건으로 끝나는 확률·원소 수')
        self.assert_rule('rm P it (A cap B^{C})', '여사건으로 끝나는 확률·원소 수')
        for script in ('AB^{C}+y', 'f(B^{C})', 'rm B^{C}', 'rm P it (A^{C} cup B `)'):
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(normalize_parentheses(script))))

    def test_terminal_italic_b_y_spacing_preserves_other_math(self):
        sample = 'rm P it LEFT ( A^{C} ` RIGHT )=rm P it LEFT ( B RIGHT )'
        expected = sample.replace('B RIGHT', 'B ` RIGHT')
        compounds = ('rm P it LEFT ( B ` vert ` B RIGHT )+rm E it LEFT ( aY RIGHT )'
                     '+rm E it LEFT ( 2Y RIGHT )+rm E it LEFT ( Y^{2} RIGHT )')
        self.assertEqual(expected, normalize_terminal_by_spacing(sample))
        self.assertEqual(expected, normalize_terminal_by_spacing(expected))
        self.assert_rule(sample, '이탤릭 B 바로 뒤')
        self.assertEqual(compounds.replace(' B RIGHT', ' B ` RIGHT').replace(' 2Y RIGHT', ' 2Y ` RIGHT'),
                         normalize_terminal_by_spacing(compounds))
        for source in ('rm E it (Y)', 'rm E it LEFT ( Y `` RIGHT )', 'rm E it LEFT ( Y " " RIGHT )'):
            with self.subTest(source=source):
                self.assertEqual('rm E it LEFT ( Y ` RIGHT )', normalize_equation(source))
        for source in ('rm P it LEFT ( rm B RIGHT )', 'rm P it LEFT ( rm B it RIGHT )',
                       'rm E it LEFT ( Y^{2} RIGHT )', 'rm E it LEFT ( Y_1 RIGHT )',
                       'rm E it LEFT ( bar Y RIGHT )', 'rm E it LEFT ( bar{Y} RIGHT )',
                       'rm P it LEFT ( B^{` C} ` RIGHT )', 'rm E it LEFT ( y RIGHT )',
                       'LEFT [ x, ` B RIGHT )', 'phantom{LEFT ( B RIGHT )}', '"LEFT ( Y RIGHT )"'):
            with self.subTest(source=source):
                self.assertEqual(source, normalize_terminal_by_spacing(source))
                self.assertFalse(any('바로 뒤와 닫는 소괄호' in issue for issue in equation_issues(source)))

    def test_italic_scalar_following_an_upright_segment(self):
        for source in ('bar {rm PQ}=k', 'bar {rm PF}=k', 'BAR {RM AB} = t'):
            with self.subTest(source=source):
                self.assert_rule(source, '스칼라 변수는 it')
                fixed = normalize_equation(source)
                self.assertIn('} it =', fixed)
                self.assertEqual([], list(equation_issues(fixed)))
        for source in ('bar {rm PQ}=7', 'bar {rm PQ} it =k', 'bar {rm PQ}=it k',
                       'bar {rm PQ}=rm QR', 'bar {PQ}=k', '"bar {rm PQ}=k"'):
            self.assertEqual(source, normalize_equation(source))

    def test_mean_bar_extends_inside_mark_and_needs_scalable_statistical_group(self):
        # 2021학년도 사관학교 가형 23번, 2026학년도 사관학교 확률과 통계.
        valid = ('{bar{X``}}', '{bar{x``}}+sigma',
                 'rm E it LEFT ( {bar{X``}} RIGHT ) + sigma LEFT ( {bar{X``}} RIGHT )',
                 'sigma LEFT ( 2 {bar{X``}}+1 RIGHT ) LEQ {1} over {3}',
                 'rm P it LEFT ( 98 LEQ {bar{X``}} LEQ 102 RIGHT )=0.9876',
                 '{bar{AB}}+{bar{rm XY}}+bar{z}', '{bar{X``}}_{1}', 'f({bar{x``}})')
        for script in valid:
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(normalize_parentheses(script))))
        for script in ('{bar{X}}``', '{bar{X` `}}', '{bar{`` X}}', 'overline{x``}', 'bar X'):
            with self.subTest(script=script):
                self.assert_rule(script, '표본평균은 bar 안')
        for script in ('rm E it ({bar{X``}})', 'rm P it (98 LEQ {bar{X``}} LEQ 102)',
                       'sigma LEFT ( 2 {bar{X``}}+1)'):
            with self.subTest(script=script):
                self.assert_rule(script, '표본평균이 들어간')

    def test_absolute_values_in_2028_exam_and_solution(self):
        for source, target, count in (
                ('vert ` c ` vert =2 vert ` b ` vert', 'LEFT | c RIGHT | =2 LEFT | b RIGHT |', 2),
                ('LEFT | ` a_{1} ` RIGHT |+LEFT | ` a_{2} ` RIGHT |',
                 'LEFT | a_{1} RIGHT |+LEFT | a_{2} RIGHT |', 2),
                ('f LEFT ( x RIGHT )=vert ` 2 rm sin it ` ax+b ` vert',
                 'f LEFT ( x RIGHT )=LEFT | 2 rm sin it ` ax+b RIGHT |', 1),
                ('vert ` h LEFT ( x RIGHT ) ` vert = LEFT | {g LEFT ( x RIGHT )-g LEFT ( k RIGHT )} over {x-k} RIGHT |',
                 'LEFT | h LEFT ( x RIGHT ) RIGHT | = LEFT | {g LEFT ( x RIGHT )-g LEFT ( k RIGHT )} over {x-k} RIGHT |', 1),
                ('rm P it LEFT ( vert ` X-5 ` vert LEQ 3 RIGHT )',
                 'rm P it LEFT ( LEFT | X-5 RIGHT | LEQ 3 RIGHT )', 1)):
            with self.subTest(source=source):
                found = list(equation_findings(source))
                self.assertEqual([f.get('code') for f in found], ['absolute-value'] * count)
                self.assertEqual(found[0]['position'], source.index('vert' if 'vert' in source else 'LEFT |') + 1)
                self.assertEqual(normalize_equation(source), target)
                self.assertEqual(normalize_equation(target), target)
                self.assertEqual(list(equation_issues(target)), [])

    def test_scalar_bars_at_each_depth_use_default_inner_spacing(self):
        for source, target in (
                ('vert ` it Z `` vert', 'LEFT | it Z RIGHT |'),
                ('LEFT | ` Z `` RIGHT |', 'LEFT | Z RIGHT |'),
                ('LEFT | ` {x_{2}} over {x_{1}} RIGHT |', 'LEFT | {x_{2}} over {x_{1}} RIGHT |'),
                ('left vert ~ x " " right vert', 'LEFT | x RIGHT |'),
                ('|x|=2|y|', 'LEFT | x RIGHT |=2 LEFT | y RIGHT |'),
                ('∣x∣', 'LEFT | x RIGHT |'),
                ('LEFT | ` vert ` x ` vert + a ` RIGHT |', 'LEFT | LEFT | x RIGHT | + a RIGHT |'),
                ('vert vert x vert -1 vert', 'LEFT | LEFT | x RIGHT | -1 RIGHT |'),
                ('|x||y|', 'LEFT | x RIGHT | LEFT | y RIGHT |'),
                ('| |x| |', 'LEFT | LEFT | x RIGHT | RIGHT |'),
                ('abs(x-1)', 'LEFT | x-1 RIGHT |'),
                ('{1} over {LEFT | ` f(t) ` RIGHT |}', '{1} over {LEFT | f LEFT ( t RIGHT ) RIGHT |}'),
                ('LEFT { x ` vert ` |x|<1 RIGHT }', 'LEFT { x ` vert ` LEFT | x RIGHT |<1 RIGHT }'),
                ('rm P it LEFT ( |Z| LEQ 2 ` vert ` A RIGHT )',
                 'rm P it LEFT ( LEFT | Z RIGHT | LEQ 2 ` vert ` A RIGHT )')):
            with self.subTest(source=source):
                self.assert_rule(source, '절댓값')
                self.assertEqual(normalize_equation(source), target)
                self.assertEqual(normalize_equation(target), target)
                self.assertEqual(list(equation_issues(target)), [])

    def test_unrelated_bars_are_unchanged(self):
        for script in ('LEFT | vec {rm OA}+vec {rm BC} RIGHT |', 'vert vec {rm OA} vert',
                       'LEFT | matrix{a & b # c & d} RIGHT |', 'LEFT || v RIGHT ||', '||v||',
                       'rm P it LEFT ( B ` vert ` A RIGHT )', 'LEFT { x ` | ` x>0 RIGHT }',
                       'LEFT . f LEFT ( x RIGHT ) RIGHT |_{a}^{b}', 'a | b', 'j ⫽ k', 'rm ABS it',
                       '"vert x vert" + "|x|"', 'A vert B,` C vert D'):
            with self.subTest(script=script):
                self.assertEqual(normalize_equation(script), script)
                self.assertFalse(any('절댓값' in message for message in equation_issues(script)))

    def test_invalid_bar_scopes_require_review(self):
        for script in ('LEFT | x', 'x RIGHT |', 'LEFT | ` RIGHT |', 'vert x', 'vert x # y vert',
                       'vert x & y vert', 'abs x', 'LEFT | x vert', 'vert x vert + vert y'):
            with self.subTest(script=script):
                self.assertEqual(normalize_equation(script), script)
                self.assertIn('ambiguous-absolute-value', [f.get('code') for f in equation_findings(script)])


    def test_conditional_probability_bar_requires_one_short_space_on_each_side(self):
        # 2026년 9월 평가원 확률과 통계 24번.
        before = ('rm P it LEFT ( B vert A RIGHT )={2} over {3}, ` '
                  'rm P it LEFT ( A^{C} ` RIGHT )={2} over {5}')
        after = before.replace('B vert A', 'B ` vert ` A')
        self.assert_rule(before, '조건부확률의 조건 구분 막대')
        self.assertEqual([], list(equation_issues(after)))
        self.assertEqual(after, fix_conditional_probability_spacing(before))
        self.assertEqual(after, fix_conditional_probability_spacing(after))

        for bar in ('B|A', 'B ~ | `` A', 'B `` vert ` A', 'B ` VERT A'):
            script = f'rm P it ({bar})'
            with self.subTest(script=script):
                self.assert_rule(script, '조건부확률의 조건 구분 막대')
                corrected = fix_conditional_probability_spacing(script)
                self.assertEqual([], list(equation_issues(normalize_parentheses(corrected))))
                self.assertEqual(corrected, fix_conditional_probability_spacing(corrected))
        self.assertEqual('rm P it (A ` vert ` B)+rm P it (B ` | ` A)',
                         fix_conditional_probability_spacing('rm P it (A vert B)+rm P it (B|A)'))
        self.assertEqual('rm P it ({A ` vert ` B})', fix_conditional_probability_spacing('rm P it ({A vert B})'))

    def test_conditioning_bar_excludes_absolute_values_and_nested_set_builders(self):
        for script in ('rm P it (vert ` Z `` vert LEQ 1.96)',
                       'rm P it (LEFT | ` X ` RIGHT | LEQ 1)',
                       'rm P it (X in LEFT { x ` vert ` x>0 RIGHT })',
                       'rm P it (1,` 2)', 'it P(B vert A)', 'rm A vert B',
                       'rm P it (A vert )', 'rm P it ( vert A)',
                       '"rm P it (A vert B)"'):
            with self.subTest(script=script):
                self.assertFalse(any('조건부확률' in issue for issue in equation_issues(script)))
                self.assertEqual(script, fix_conditional_probability_spacing(script))
        self.assertEqual('rm P it (X in LEFT { x ` vert ` x>0 RIGHT } ` vert ` A)',
                         fix_conditional_probability_spacing('rm P it (X in LEFT { x ` vert ` x>0 RIGHT } vert A)'))
        self.assertEqual('rm P it (LEFT | ` Z `` RIGHT | LEQ 1 ` vert ` A)',
                         fix_conditional_probability_spacing('rm P it (LEFT | ` Z `` RIGHT | LEQ 1 vert A)'))

    def test_fraction_group_and_parenthesis_scope(self):
        for script in ('{Q(1)} over {R(3)}', 'LEFT ( x + {1} over {2} RIGHT ) (x^{2}+1)',
                       'LEFT ( f(x)+{1} over {2} RIGHT )', '(x)+{1} over {2}'):
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(normalize_parentheses(script))))
        for script in ('x over {2}', '{x} over 2', '{} over {2}', '{1} over {`}'):
            with self.subTest(script=script):
                self.assert_rule(script, '분자와 분모는 각각 비어 있지 않은')
        self.assert_rule('LEFT ( f(x+{1} over {2}) RIGHT )', '세로 분수의 범위를 감싸는 소괄호')
        self.assert_rule('( x+{1} over {2} )', '세로 분수의 범위를 감싸는 소괄호')

    def test_coordinates_lists_and_set_builders_use_distinct_spacing(self):
        valid = ('(x,` y)`` (x>0)', 'rm A,`B,`C', '(x,` y)(x+y)',
                 'LEFT ( {1} over {2},` 2 RIGHT )', 'LEFT { x` | ` x>0 RIGHT }',
                 'A=LEFT { x` vert ` (f CIRC g)(x)=f(x),``x"는 실수" RIGHT }',
                 'LEFT {1,`2,`3 RIGHT },``X=LEFT {a_{n} RIGHT }', 'p(x>0, y>0)')
        for script in valid:
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(normalize_parentheses(script))))
        self.assert_rule('(x ,` y)', '단순 나열의 쉼표')
        self.assert_rule('LEFT ( {1} over {2}, 2 RIGHT )', '단순 나열의 쉼표')
        self.assert_rule('rm A,B,C', '단순 나열의 쉼표')
        self.assert_rule('LEFT {1, `2,3 RIGHT }', '단순 나열의 쉼표')
        self.assert_rule('(x,` y)` (x>0)', '이어지는 괄호 조건')
        self.assert_rule('(x,` y)``(x>0)', '이어지는 괄호 조건')
        self.assert_rule('LEFT { x ` vert x>0 RIGHT }', '조건 구분 막대')
        self.assert_rule('LEFT { x ` vert ` x>0,` x"는 실수" RIGHT }', '한글 조건을 잇는 쉼표')

    def test_function_spacing_keeps_upright_point_labels_and_full_log_bases(self):
        valid = ('F ` (x)', 'F ` LEFT ( {1} over {3} RIGHT )', 'rm F(1,` 2)',
                 'rm log it _{{1} over {2}} ` x',
                 'rm log it _{2} ` LEFT ( {x} over {3} RIGHT )',
                 'rm log it _{3} ` {ab}', 'rm ln it ` t', '"log x"')
        for script in valid:
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(normalize_parentheses(script))))
        self.assert_rule('F(x)=x^{3}-x^{2}+x', '이탤릭 대문자 함수 F')
        self.assert_rule('F`` LEFT ( {1} over {3} RIGHT )', '이탤릭 대문자 함수 F')
        for script in ('log _{3} (x-3)', 'ln`` x', 'log _{{1} over {2} `} x'):
            with self.subTest(script=script):
                self.assert_rule(script, '진수 앞에 백틱 한 개')

    def test_each_log_name_is_upright_before_any_base_or_power(self):
        source = 'log _{3} ` a TIMES log _{3} ` b=2'
        result = 'rm log it _{3} ` a TIMES rm log it _{3} ` b=2'
        self.assertEqual(2, sum('로그 함수 이름' in issue for issue in equation_issues(source)))
        self.assertEqual(result, normalize_logarithms(source))
        self.assertEqual([], list(equation_issues(result)))
        for before, after in (
            ('rm log _{a} it ` 3', 'rm log it _{a} ` 3'),
            ('rm log _{it a} it ` 3', 'rm log it _{it a} ` 3'),
            ('rm log _{bar {rm AB}} it ` x', 'rm log it _{bar {rm AB}} it ` x'),
            ('log _{3}^{2} (x-3)', 'rm log it _{3}^{2} ` (x-3)'),
            ('log_12x', 'rm log it _12 ` x'),
            ('ln^{2} x', 'rm ln it ^{2} ` x'),
            ('ln~ t TIMES ln `` x', 'rm ln it ` t TIMES rm ln it ` x'),
            ('rm LOG it ` x TIMES LN y', 'rm log it ` x TIMES rm ln it ` y'),
            ('log _{{1} over {2}}LEFT ( y RIGHT )', 'rm log it _{{1} over {2}} ` LEFT ( y RIGHT )'),
            ('{ln} t+log x', '{rm ln it} ` t+rm log it ` x'),
            ('ln ` {log _a x}', 'rm ln it ` {rm log it _a ` x}'),
        ):
            with self.subTest(before=before):
                self.assertEqual(after, normalize_logarithms(before))
                self.assertEqual(after, normalize_logarithms(after))
                self.assertFalse(any('로그' in issue for issue in equation_issues(after)))
        for unchanged in ('"log x, ln t"', 'longitude+LNG', 'log', '{rm ln}', 'log _{a}', 'ln = 1'):
            with self.subTest(unchanged=unchanged):
                self.assertEqual(unchanged, normalize_logarithms(unchanged))

    def test_legacy_spacing_before_a_log_base_is_removed(self):
        for before, after in (
            ('log`_2 ``9', 'rm log it _2 ` 9'),
            ('log`  _{sqrt {6}} ``2', 'rm log it _{sqrt {6}} ` 2'),
            ('log` _{2`} p', 'rm log it _{2} ` p'),
            ('rm log it `_`{3}`9', 'rm log it _ {3}`9'),
            ('log `_{`{1} over {x ` y}`}`t', 'rm log it _{{1} over {x ` y}}`t'),
            ('ln ` ^{2}` x', 'rm ln it ^{2}` x'),
            ('log~_a~^2 y', 'rm log it _a ^2 ` y'),
        ):
            with self.subTest(before=before):
                self.assert_rule(before, '밑·위첨자 앞이나 묶음 가장자리')
                self.assertEqual(after, normalize_logarithms(before))
                self.assertEqual(after, normalize_logarithms(after))
                self.assertEqual([], list(equation_issues(after)))
        self.assertEqual('"log`_2 ``9"', normalize_logarithms('"log`_2 ``9"'))
        self.assertEqual('rm log it _{x ` y} ` p',
                         normalize_logarithms('rm log it _{x ` y} ` p'))

    def test_case_rows_split_only_at_their_own_level(self):
        # 2022학년도 사관학교 공통 14번. 한 열 연립식에는 조건 열이 없다.
        three = ('h(x)={cases{eqalign{`` f(x) # } & eqalign{`` (x < -1) # } # '
                 'eqalign{`` g(x) # } & eqalign{`` (-1 LEQ x LEQ a) # } # '
                 '`` f(x-m)+n & `` (x>a)}}')
        one_column = '{cases{eqalign{x+y=1 # }&#x-y=2&}}'
        multiline_condition = ('{cases{eqalign{`` x # } & eqalign{`` (x<1) # } # '
                               '`` y & `` LEFT ( eqalign{x=1 # x>2} RIGHT )}}')
        for script in (three, one_column, multiline_condition):
            with self.subTest(script=script):
                self.assertEqual([], list(equation_issues(normalize_parentheses(script))))
        self.assert_rule(three.replace('`` (-1', '` (-1'), '값과 조건 앞에 백틱 두 개씩')
        self.assert_rule(three.replace('eqalign{`` g(x) # }', '`` g(x)'), '값·조건 양쪽에 eqalign')
        self.assert_rule(three.replace('`` (x>a)', 'eqalign{`` (x>a) # }'), '마지막 행에 eqalign')
        self.assert_rule(one_column.replace('eqalign{x+y=1 # }', 'x+y=1'), '한 열 연립식')
        self.assert_rule(one_column.replace('x-y=2', 'eqalign{x-y=2 # }'), '한 열 연립식')

    def test_two_branch_case_padding_is_required_in_the_density_definition(self):
        bare = ('f LEFT ( x RIGHT )=cases{ `` 2kx & `` LEFT ( 0 LEQ x<1 RIGHT ) # '
                '`` k LEFT ( 3-x RIGHT ) & `` LEFT ( 1 LEQ x LEQ 3 RIGHT )}')
        fixed = bare.replace('`` 2kx & `` LEFT ( 0 LEQ x<1 RIGHT ) #',
                             'eqalign{`` 2kx # } & eqalign{`` LEFT ( 0 LEQ x<1 RIGHT ) # } #')
        self.assertEqual([], list(equation_issues(bare)))
        self.assertEqual([], list(equation_issues(fixed)))
        for prose, script, follows, detected in (
                ('연속확률변수의 확률밀도함수가', bare, True, True),
                ('연속확률변수의 확률 밀도 함수는 다음과 같다.', bare, True, True),
                ('확률밀도함수가', bare, False, True),
                ('확률밀도함수가', fixed, True, False),
                ('함수는', bare, True, False),
                ('확률밀도함수의 그래프가 다음과 같을 때,', bare, True, False),
        ):
            with self.subTest(prose=prose, script=script, follows=follows):
                body = Element('section')
                first = SubElement(body, 'p')
                SubElement(SubElement(first, 'run'), 't').text = prose
                paragraph = SubElement(body, 'p') if follows else first
                equation = SubElement(SubElement(paragraph, 'run'), 'equation', id='400137')
                SubElement(equation, 'script').text = script
                with tempfile.TemporaryDirectory() as directory:
                    dest = Path(directory) / 'problem.hwpx'
                    with ZipFile(dest, 'w') as book:
                        book.writestr('Contents/section0.xml', tostring(body))
                    findings = list(audit_density_case_spacing(dest))
                    self.assertEqual(detected, bool(findings))
                    if detected:
                        self.assertEqual('400137', findings[0][1])
                        self.assertIn('eqalign', findings[0][2])
                        with self.assertRaisesRegex(ValueError, '확률밀도함수'):
                            require_equation_style(dest)
                    else:
                        require_equation_style(dest)

    def test_saved_hwpx_applies_prior_and_new_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / 'problem.hwpx'
            for script, errors in (('S prime,~~rm E it (X)', 4), ('S`` prime,``rm E it LEFT ( X ` RIGHT )', 0),
                                   ('rm P it (A cap B^{C})', 3), ('rm P it LEFT ( A cap B^{` C} ` RIGHT )', 0)):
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
