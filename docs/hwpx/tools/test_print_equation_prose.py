import unittest

import fitz

from print_equation_prose import audit_equation_prose, audit_wrapped_particles


class EquationProsePrintTests(unittest.TestCase):
    def setUp(self):
        self.document = fitz.open()
        self.addCleanup(self.document.close)
        self.page = self.document.new_page()
        self.box = fitz.Rect(20, 100, 60, 120)

    def draw_equation_image(self, box, right_ink):
        with fitz.open() as source:
            page = source.new_page(width=box.width, height=box.height)
            page.draw_rect(fitz.Rect(1, 2, right_ink - box.x0, box.height - 3),
                           color=None, fill=(0, 0, 0))
            raster = page.get_pixmap(matrix=fitz.Matrix(4, 4), colorspace=fitz.csGRAY)
            return self.page.insert_image(box, stream=raster.tobytes())

    def equation(self, *, right_ink=52, text="의 값은", x=61, y=112, **change):
        xref = self.draw_equation_image(self.box, right_ink)
        self.page.insert_text((x, y), text, fontsize=11, fontname="korea")
        values = dict(page=1, bbox=self.box, xref=xref, script="x+2", equation_id="400005",
                      question=9, section="공통", following_text=text, base_line=60)
        return [dict(values, **change)]

    def test_reports_actual_ink_gap_even_when_object_and_text_are_adjacent(self):
        finding, = audit_equation_prose(self.document, self.equation())
        self.assertEqual(finding["issue"], "equation_particle_gap")
        self.assertEqual((finding["page"], finding["question"], finding["equation_id"]),
                         (1, 9, "400005"))
        self.assertEqual(finding["equation_bbox_pt"][2], 60)
        self.assertAlmostEqual(finding["equation_right_ink_pt"], 52, delta=0.2)
        self.assertGreater(finding["gap_pt"], 9)

    def test_ignores_a_compact_attachment(self):
        self.assertEqual(audit_equation_prose(self.document, self.equation(right_ink=59)), [])

    def test_uses_a_supported_particle_and_exact_source_adjacency(self):
        equations = self.equation(text="의 값은", following_text=" 의 값은")
        self.assertEqual(audit_equation_prose(self.document, equations), [])
        changed = [dict(equations[0], following_text="가운데")]
        self.assertEqual(audit_equation_prose(self.document, changed), [])
        changed = [dict(equations[0], following_text=None)]
        self.assertEqual(audit_equation_prose(self.document, changed), [])

    def test_does_not_skip_an_intervening_printed_glyph_to_match_the_source(self):
        equations = self.equation(text="가의 값", following_text="의 값")
        self.assertEqual(audit_equation_prose(self.document, equations), [])

    def test_matches_the_visible_clitic_through_a_wrapped_source_prefix(self):
        equations = self.equation(text="가 되도록", following_text="가 되도록 잡는다.", base_line=None)
        finding, = audit_equation_prose(self.document, equations)
        self.assertEqual(finding["particle"], "가")

    def test_does_not_match_a_visually_different_next_line(self):
        equations = self.equation(y=119)
        self.assertEqual(audit_equation_prose(self.document, equations), [])

    def test_does_not_measure_across_an_intervening_inline_image(self):
        equations = self.equation(x=69)
        self.draw_equation_image(fitz.Rect(61, 104, 67, 114), 66)
        self.assertEqual(audit_equation_prose(self.document, equations), [])

    def test_preserves_explicit_italic_labels_and_quoted_space_guards(self):
        equations = self.equation(script="{it C}")
        self.assertEqual(audit_equation_prose(self.document, equations), [])
        guarded = [dict(equations[0], script='x+2 " "')]
        self.assertEqual(audit_equation_prose(self.document, guarded), [])
        upright = [dict(equations[0], script="rm C")]
        self.assertEqual(len(audit_equation_prose(self.document, upright)), 1)

    def test_finds_a_single_particle_wrapped_after_the_end_of_a_row(self):
        self.page.insert_text((5, 112), "식", fontsize=11, fontname="korea")
        equations = self.equation(text="가 성립한다.", x=5, y=134, base_line="60", following_text="가 ")
        finding, = audit_wrapped_particles(self.document, equations)
        self.assertEqual((finding["issue"], finding["particle"]), ("equation_particle_wrapped", "가"))
        self.assertEqual(audit_wrapped_particles(self.document, [dict(equations[0], following_text=" 가 ")]), [])
        self.page.insert_text((64, 112), "가", fontsize=11, fontname="korea")
        self.assertEqual(audit_wrapped_particles(self.document, equations), [])


if __name__ == "__main__":
    unittest.main()
