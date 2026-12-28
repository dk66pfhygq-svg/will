import base64
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from audit_release import audit_release, check_hwpx, require_hwpx
from package_structure import validate_package


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCA"
    "O+jMioAAAAASUVORK5CYII="
)
CONTAINER = """
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>
  </rootfiles>
</container>
"""
MANIFEST = """
<package xmlns="http://www.idpf.org/2007/opf/">
  <manifest>
    <item id="header" href="Contents/header.xml" media-type="application/xml"/>
    <item id="section0" href="section0.xml" media-type="application/xml"/>
    <item id="photo" href="BinData/example.png" media-type="image/png" isEmbeded="1"/>
  </manifest>
  <spine><itemref idref="header"/><itemref idref="section0"/></spine>
</package>
"""
HEADER = """
<hh:head xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"
         xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" secCnt="1">
  <hh:refList>
    <hh:fontfaces><hh:fontface lang="HANGUL"><hh:font id="0"/></hh:fontface></hh:fontfaces>
    <hh:charProperties>
      <hh:charPr id="0" height="1100"><hh:fontRef hangul="0"/></hh:charPr>
      <hh:charPr id="1" height="1300"><hh:bold/></hh:charPr>
      <hh:charPr id="2" height="100"/>
    </hh:charProperties>
    <hh:paraProperties>
      <hh:paraPr id="0">
        <hp:switch>
          <hp:case><hh:lineSpacing type="PERCENT" value="180"/></hp:case>
          <hp:default><hh:lineSpacing type="PERCENT" value="180"/></hp:default>
        </hp:switch>
      </hh:paraPr>
      <hh:paraPr id="1"><hh:lineSpacing type="PERCENT" value="160"/></hh:paraPr>
    </hh:paraProperties>
    <hh:styles><hh:style id="0" paraPrIDRef="0" charPrIDRef="0"/></hh:styles>
    <hh:numberings><hh:numbering id="1"><hh:paraHead charPrIDRef="4294967295"/></hh:numbering></hh:numberings>
  </hh:refList>
</hh:head>
"""
SECTION = """
<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"
        xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"
        xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core">
  <hp:p id="1" paraPrIDRef="0" styleIDRef="0">
    <hp:run charPrIDRef="0"><hp:ctrl><hp:pageNum pos="OUTSIDE_BOTTOM" formatType="DIGIT"/></hp:ctrl></hp:run>
    <hp:run charPrIDRef="1"><hp:t>01.</hp:t></hp:run>
    <hp:run charPrIDRef="0"><hp:t> 물음에 답하시오.</hp:t><hp:equation id="6" font="HancomEQN" baseUnit="1100">
      <hp:script>f(x)</hp:script>
    </hp:equation></hp:run>
    <hp:run charPrIDRef="0"><hp:pic id="8"><hc:img binaryItemIDRef="photo"/></hp:pic></hp:run>
  </hp:p>
  <hp:p id="2" paraPrIDRef="1" styleIDRef="0">
    <hp:run charPrIDRef="0"><hp:tbl id="9" borderFillIDRef="0"><hp:tr><hp:tc><hp:subList>
      <hp:p id="3" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>보기</hp:t></hp:run></hp:p>
    </hp:subList></hp:tc></hp:tr></hp:tbl></hp:run>
  </hp:p>
</hs:sec>
"""


class PackageStructureTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.hwpx"

    def write_package(self, *, header=HEADER, section=SECTION, manifest=MANIFEST, image=PNG,
                      section_name="section0.xml"):
        with ZipFile(self.path, "w") as archive:
            archive.writestr("mimetype", "application/hwp+zip")
            archive.writestr("META-INF/container.xml", CONTAINER)
            archive.writestr("Contents/content.hpf", manifest)
            archive.writestr("Contents/header.xml", header)
            archive.writestr("Contents/" + section_name, section)
            if image is not None:
                archive.writestr("BinData/example.png", image)

    def issues(self, **kwargs):
        return {issue.code for issue in validate_package(self.path, **kwargs)}

    def test_checks_used_styles_and_ignores_unused_templates_and_empty_anchors(self):
        self.write_package()
        self.assertEqual(validate_package(self.path), [])

    def test_equation_typography_follows_the_spine_section(self):
        self.write_package(section_name="exam.xml", manifest=MANIFEST.replace("section0.xml", "exam.xml"),
                           section=SECTION.replace("f(x)", "a~ b"))
        report = check_hwpx(self.path)
        self.assertEqual(report["package"]["status"], "pass")
        self.assertEqual(report["equations"]["status"], "fail")
        self.assertEqual(report["equations"]["issues"][0]["location"], "Contents/exam.xml #6")

    def test_equation_boundary_checks_run_on_saved_exam_and_solution_without_pdf(self):
        for kind, unsafe, fixed, code in (
            ('exam', 'ne^{2}', 'n"e" ^{2}', 'exponent-command'),
            ('solution', 'a&lt;-3', 'a"&lt;"-3', 'negative-bound'),
        ):
            with self.subTest(kind=kind):
                self.write_package(section=SECTION.replace('f(x)', unsafe))
                check = audit_release(self.path, kind=kind)['checks']['equations']
                self.assertEqual(check['status'], 'fail')
                issue, = check['issues']
                self.assertEqual(issue['code'], code)
                self.assertEqual(issue['location'], 'Contents/section0.xml #6')
                self.assertEqual(issue['script'], unsafe.replace('&lt;', '<'))
                with self.assertRaisesRegex(ValueError, '스크립트 문자'):
                    require_hwpx(self.path, kind=kind)
                self.write_package(section=SECTION.replace('f(x)', fixed))
                self.assertEqual(check_hwpx(self.path, kind=kind)['equations']['status'], 'pass')

    def test_absolute_values_checked_in_both_release_kinds(self):
        for kind in ('exam', 'solution'):
            with self.subTest(kind=kind):
                source = 'vert ` c ` vert =2 LEFT | ` b ` RIGHT |'
                self.write_package(section=SECTION.replace('f(x)', source))
                result = audit_release(self.path, kind=kind)['checks']['equations']
                self.assertEqual(result['status'], 'fail')
                self.assertEqual(result['absolute_values'], {'canonical': 0, 'nonconforming': 2, 'ambiguous': 0})
                self.assertEqual([item['position'] for item in result['issues']], [1, source.index('LEFT') + 1])
                self.assertTrue(all(item['location'] == 'Contents/section0.xml #6' for item in result['issues']))
                with self.assertRaisesRegex(ValueError, '절댓값'):
                    require_hwpx(self.path, kind=kind)
                fixed = 'LEFT | c RIGHT | =2 LEFT | b RIGHT |'
                self.write_package(section=SECTION.replace('f(x)', fixed))
                result = check_hwpx(self.path, kind=kind)['equations']
                self.assertEqual(result['status'], 'pass')
                self.assertEqual(result['absolute_values'], {'canonical': 2, 'nonconforming': 0, 'ambiguous': 0})

    def test_text_bars_around_simple_and_editable_operands(self):
        for kind in ('exam', 'solution'):
            for label in ('|c|=2|b|', '∣x−1∣', '｜a₁｜'):
                self.write_package(section=SECTION.replace('물음에 답하시오.', label))
                self.assertIn('absolute-value-text', self.issues(kind=kind))
            split = SECTION.replace('물음에 답하시오.', '|').replace('</hp:equation>', '</hp:equation><hp:t>|</hp:t>')
            self.write_package(section=split)
            self.assertIn('absolute-value-text', self.issues(kind=kind))
            self.write_package(section=SECTION.replace('물음에 답하시오.', 'A | 수학 | 문항 P(A|B)+P(C|D) ||v||'))
            self.assertNotIn('absolute-value-text', self.issues(kind=kind))

    def test_geometric_triangle_text_and_split_objects_follow_the_spine(self):
        source = SECTION.replace('f(x)', 'rm ABD').replace(' 물음에 답하시오.', '문항<hp:lineBreak/>▵ABC와 ▵')
        self.write_package(section_name="exam.xml", manifest=MANIFEST.replace("section0.xml", "exam.xml"),
                           section=source)
        checks = check_hwpx(self.path)
        issues = [issue for issue in checks['package']['issues'] if issue['code'] == 'triangle-notation']
        self.assertEqual([issue['location'] for issue in issues], ['Contents/exam.xml p[1] ID=1'])
        self.assertIn('▵ABC와 ▵', issues[0]['message'])
        self.write_package(section=source.replace('▵', '△'))
        self.assertEqual(check_hwpx(self.path)['package']['status'], 'pass')

    def test_split_geometric_delta_observes_controls_and_semantic_context(self):
        base = SECTION.replace(' 물음에 답하시오.', '삼각형 ').replace('f(x)', 'Delta')
        source = base.replace('</hp:equation></hp:run>', '</hp:equation><hp:t>ABC</hp:t></hp:run>')
        self.write_package(section=source)
        self.assertEqual(self.issues(), {'triangle-notation'})
        for valid in (source.replace('삼각형', '변화량'), source.replace('>ABC<', '><hp:lineBreak/>ABC<')):
            self.write_package(section=valid)
            self.assertEqual(self.issues(), set())

    def test_saved_split_rational_prompt_fails_package_audit(self):
        definition = (
            '<hp:run charPrIDRef="0"><hp:t>확률은 </hp:t>'
            '<hp:equation id="20" font="HancomEQN" baseUnit="1100">'
            '<hp:script>{q} over {p}</hp:script></hp:equation><hp:t>이다.</hp:t></hp:run>'
        )
        request = (
            '<hp:run charPrIDRef="0"><hp:equation id="21" font="HancomEQN" baseUnit="1100">'
            '<hp:script>p+q</hp:script></hp:equation>'
            '<hp:t>의 값을 구하시오. [4점]</hp:t></hp:run>'
        )
        start = '<hp:p id="21" paraPrIDRef="0">'
        next_paragraph = '<hp:p id="2" paraPrIDRef="1" styleIDRef="0">'
        split = SECTION.replace(next_paragraph, start + definition + '</hp:p>'
                                + '<hp:p id="22" paraPrIDRef="0">' + request + '</hp:p>' + next_paragraph)
        self.write_package(section=split)
        self.assertEqual(self.issues(), {"split-rational-answer-flow"})
        self.write_package(section=split.replace('</hp:p><hp:p id="22" paraPrIDRef="0">', ''))
        self.assertEqual(self.issues(), set())

    def test_set_definitions_joined_by_a_comma_require_one_editable_equation(self):
        first = 'X=LEFT { 1,`2,`3 RIGHT }'
        second = 'Y=LEFT { 0,`1 RIGHT }'
        equation = '<hp:equation id="{}" font="HancomEQN" baseUnit="1100"><hp:script>{}</hp:script></hp:equation>'
        first_object = SECTION.index('<hp:equation id="6"')
        after_object = SECTION.index('</hp:equation>', first_object) + len('</hp:equation>')
        base = SECTION[:first_object] + '{}' + SECTION[after_object:]
        for comma in ('<hp:t>, </hp:t>', '<hp:t>,<hp:lineBreak/></hp:t>', equation.format(20, '{,``}')):
            with self.subTest(comma=comma):
                self.write_package(section=base.format(equation.format(6, first) + comma + equation.format(21, second)))
                issues = validate_package(self.path)
                self.assertEqual([issue.code for issue in issues], ['split-set-definitions'])
                self.assertIn('Contents/section0.xml p[1] ID=1', issues[0].location)

        self.write_package(section=base.format(equation.format(6, f'{first},``{second}')))
        report = check_hwpx(self.path)
        self.assertEqual(report['package']['status'], 'pass')
        self.assertEqual(report['equations']['status'], 'pass')

        for comma, next_script in (('<hp:t>, 그리고 </hp:t>', second), ('<hp:t>, </hp:t>', 'y=2')):
            with self.subTest(comma=comma, next_script=next_script):
                self.write_package(section=base.format(equation.format(6, first) + comma + equation.format(21, next_script)))
                self.assertEqual(self.issues(), set())

    def test_archive_xml_and_missing_member(self):
        self.path.write_bytes(b"not a zip")
        self.assertEqual(self.issues(), {"archive"})
        self.write_package()
        data = self.path.read_bytes().replace(b"f(x)", b"g(x)")
        self.path.write_bytes(data)
        self.assertEqual(self.issues(), {"zip-crc"})
        self.write_package(section="<bad", image=None)
        self.assertEqual(self.issues(), {"xml", "manifest-target", "document-parts"})

    def test_dangling_references_and_noncontiguous_character_shapes(self):
        header = HEADER.replace('id="2" height="100"', 'id="3" height="100"').replace('hangul="0"', 'hangul="7"')
        section = SECTION.replace('binaryItemIDRef="photo"', 'binaryItemIDRef="missing"').replace(
            'borderFillIDRef="0"', 'borderFillIDRef="19"',
        )
        self.write_package(header=header, section=section)
        self.assertEqual(self.issues(), {"character-style-order", "font-reference", "binary-reference", "resource-reference"})

    def test_image_embedding_signature_and_dimensions(self):
        self.write_package(manifest=MANIFEST.replace('isEmbeded="1"', 'isEmbeded="0"'), image=b"not a PNG")
        self.assertEqual(self.issues(), {"image-embedding", "image-signature"})
        self.write_package(image=PNG[:16] + b"\0" * 8 + PNG[24:])
        self.assertEqual(self.issues(), {"image-dimensions"})

    def test_drawing_text_shade_and_highlight_preserve_shape_fills(self):
        shape = ('<hp:rect id="31"><hc:fillBrush><hc:winBrush faceColor="#C6C6C6"/></hc:fillBrush>'
                 '<hp:drawText><hp:subList><hp:p><hp:run charPrIDRef="0"><hp:t>13 cm</hp:t>'
                 '</hp:run></hp:p></hp:subList></hp:drawText></hp:rect>')
        section = SECTION.replace('</hp:pic>', '</hp:pic>' + shape)
        header = HEADER.replace('id="0" height="1100"', 'id="0" height="1100" shadeColor="none"')
        self.write_package(header=header, section=section)
        self.assertEqual(self.issues(), set())
        marked = section.replace('13 cm', '<hp:markpenBegin color="#FFFFFF"/>13 cm<hp:markpenEnd/>')
        for kind in ("exam", "solution"):
            for h, part in ((header.replace('shadeColor="none"', 'shadeColor="#FFFFFF"'), section),
                            (header, marked)):
                self.write_package(header=h, section=part)
                issues = validate_package(self.path, kind=kind)
                self.assertEqual([i.code for i in issues], ["figure-label-shading"])
                self.assertIn("rect#31", issues[0].location)

    def test_figure_review_blocks_builders_in_both_kinds_without_ledger_or_pdf(self):
        from test_figure_labels import png_with_label

        section = SECTION.replace("f(x)", "f LEFT ( x RIGHT )").replace(
            '</hp:pic>', '</hp:pic><hp:pic id="11"><hc:img binaryItemIDRef="photo"/></hp:pic>')
        for kind in ("exam", "solution"):
            self.write_package(section=section, image=png_with_label("white"))
            result = audit_release(self.path, kind=kind)["checks"]["figure_labels"]
            self.assertEqual(result["status"], "review")
            self.assertEqual(result["coverage"], {"embedded_assets": 1, "checked_assets": 1})
            finding, = result["reviews"]
            self.assertEqual(finding["code"], "figure-label-background")
            self.assertIn("pic#8", finding["location"])
            self.assertEqual(finding["raster"], "BinData/example.png")
            self.assertEqual(finding["bbox_px"], [55, 42, 123, 64])
            with self.assertRaisesRegex(ValueError, "그림 표기 배경"):
                require_hwpx(self.path, kind=kind)
            self.write_package(section=section, image=png_with_label(None))
            self.assertEqual(check_hwpx(self.path, kind=kind)["figure_labels"]["status"], "pass")
            require_hwpx(self.path, kind=kind)

    def test_unreferenced_and_unreadable_figures_are_distinct(self):
        self.write_package(image=PNG[:24])
        result = check_hwpx(self.path)["figure_labels"]
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["reviews"][0]["code"], "figure-label-unreadable")
        self.assertEqual(result["coverage"]["checked_assets"], 0)
        self.write_package(section=SECTION.replace('<hc:img binaryItemIDRef="photo"/>', ''), image=PNG[:24])
        self.assertEqual(check_hwpx(self.path)["figure_labels"]["status"], "not_applicable")

    def test_equation_page_number_and_tiny_anchor(self):
        section = SECTION.replace('baseUnit="1100"', 'baseUnit="1050"').replace(
            "<hp:script>f(x)</hp:script>", "<hp:script/>",
        ).replace('pos="OUTSIDE_BOTTOM"', 'pos="TOP_LEFT"').replace(
            '<hp:run charPrIDRef="0"><hp:tbl', '<hp:run charPrIDRef="2"><hp:tbl',
        )
        self.write_package(section=section)
        self.assertEqual(self.issues(), {"equation-font-size", "equation-script", "page-number-style", "one-point-space"})

    def test_paragraph_spacing_nested_used_fallback_and_alternative(self):
        header = HEADER.replace('<hp:default><hh:lineSpacing type="PERCENT" value="180"/>',
                                '<hp:default><hh:lineSpacing type="AT_LEAST" value="1700"/>')
        section = SECTION.replace('id="3" paraPrIDRef="0"', 'id="3"')
        self.write_package(header=header, section=section)
        issues = validate_package(self.path)
        self.assertEqual([issue.code for issue in issues], ["paragraph-spacing", "paragraph-spacing"])
        self.assertIn("ID=3", issues[1].location)

    def test_question_number_and_space_and_solution_scope(self):
        header = HEADER.replace('height="1300"><hh:bold/>', 'height="1200"><hh:bold/>')
        self.write_package(header=header, section=SECTION.replace(">01.</hp:t>", ">01. </hp:t>"))
        self.assertEqual(self.issues(), {"question-number-size", "question-text-size"})
        self.assertEqual(self.issues(kind="solution"), set())

    def test_plain_numbered_steps_and_explicit_footer_are_accepted(self):
        section = SECTION.replace(
            '<hp:pageNum pos="OUTSIDE_BOTTOM" formatType="DIGIT"/>',
            '<hp:footer><hp:subList><hp:p id="4" paraPrIDRef="1"><hp:run charPrIDRef="0"><hp:t>쪽</hp:t>'
            '<hp:ctrl><hp:autoNum numType="PAGE"/></hp:ctrl></hp:run></hp:p></hp:subList></hp:footer>',
        ).replace(
            '<hp:run charPrIDRef="1"><hp:t>01.</hp:t></hp:run>',
            '<hp:run charPrIDRef="0"><hp:t>1. 풀이</hp:t></hp:run>',
        )
        self.write_package(section=section)
        self.assertEqual(self.issues(), set())

    def test_package_gate_requires_native_box_in_an_identifiable_operand(self):
        legacy = ('<hp:rect id="21"><hp:drawText><hp:subList>'
                  '<hp:p id="22" paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>(가)</hp:t></hp:run></hp:p>'
                  '</hp:subList></hp:drawText><hp:pos treatAsChar="1"/></hp:rect>')
        split = SECTION.replace('<hp:script>f(x)</hp:script>', '<hp:script>a=</hp:script>').replace(
            '</hp:equation></hp:run>', f'</hp:equation>{legacy}</hp:run>', 1)
        self.write_package(section=split)
        self.assertIn('proof-blank-native-box', self.issues())
        native = SECTION.replace('<hp:script>f(x)</hp:script>', '<hp:script>a= {BOX{``` "(가)" ```}}</hp:script>').replace(
            '<hp:equation id="6"', '<hp:equation id="6" version="Equation Version 60"')
        self.write_package(section=native)
        self.assertEqual(self.issues(), set())


if __name__ == "__main__":
    unittest.main()
