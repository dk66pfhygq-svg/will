import unittest

import fitz

from native_layout import audit_document


def print_page(document, *, folio=1, folio_side=None, folio_y=822,
               center_start=70, center_end=790, footer=True,
               footer_start=31, footer_stroke=0.33, footer_gap=False, footer_y=790,
               header=True, header_y=57, body=True, folio_inset=31):
    page = document.new_page(width=595, height=841)
    if header:
        page.draw_line((31, header_y), (564, header_y), width=0.33)
    if center_start is not None:
        page.draw_line((297.5, center_start), (297.5, center_end), width=0.33)
    if footer and footer_gap:
        page.draw_line((footer_start, footer_y), (295, footer_y), width=footer_stroke)
        page.draw_line((300, footer_y), (564, footer_y), width=footer_stroke)
    elif footer:
        page.draw_line((footer_start, footer_y), (564, footer_y), width=footer_stroke)
    page.insert_text((31, 45), "Mathematics")
    if body:
        page.insert_text((36, 85), "1. First problem")
    if folio is not None:
        side = folio_side or ("right" if folio % 2 else "left")
        digits = str(folio)
        right = page.rect.width - folio_inset - fitz.get_text_length(digits, fontsize=9)
        x = {"left": folio_inset, "right": right, "center": 294}[side]
        page.insert_text((x, folio_y), digits, fontsize=9)
    return page


def issue_codes(report):
    return {issue["code"] for issue in report["issues"]}


class NativeLayoutTests(unittest.TestCase):
    def test_valid_two_column_print_and_folio_offset(self):
        with fitz.open() as document:
            print_page(document, folio=20)
            print_page(document, folio=21)
            report = audit_document(document, first_folio=20)
        self.assertEqual(report["page_count"], 2)
        self.assertEqual([page["layout"] for page in report["pages"]], ["two_columns"] * 2)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["reviews"], [])

    def test_footer_gap_endpoint_and_stroke_errors(self):
        with fitz.open() as document:
            print_page(document, center_end=784, footer_gap=True,
                       footer_start=41, footer_stroke=0.75)
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {
            "page_rule_gap", "header_footer_extent", "header_footer_stroke", "center_footer_join"
        })
        self.assertEqual(report["pages"][0]["footer"]["gaps"], (5.0,))

    def test_gapless_split_border_is_one_footer(self):
        with fitz.open() as document:
            page = print_page(document, footer=False)
            page.draw_line((31, 790), (297.5, 790), width=0.33)
            page.draw_line((297.5, 790), (564, 790), width=0.33)
            report = audit_document(document)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["pages"][0]["footer"]["gaps"], ())

    def test_blank_body_and_folio_side_value(self):
        with fitz.open() as document:
            print_page(document, folio=7, folio_side="left", body=False)
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {"empty_body", "folio_side", "folio_value"})

    def test_folio_above_footer(self):
        with fitz.open() as document:
            print_page(document, folio_y=776)
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {"folio_above_footer"})

    def test_folio_placement_includes_mirrored_side_and_lower_margins(self):
        with fitz.open() as document:
            print_page(document, folio=1)
            print_page(document, folio=2, folio_y=824, folio_inset=35)
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {"folio_margin_asymmetry"})
        finding = report["issues"][0]
        self.assertEqual(finding["outside_and_lower_margin_pt"][0], 35)
        self.assertEqual(finding["other_margins_pt"][0], 31)
        self.assertAlmostEqual(finding["other_margins_pt"][1] - finding["outside_and_lower_margin_pt"][1], 2)

    def test_repeated_rule_height_flags_outlier_with_intact_divider_join(self):
        with fitz.open() as document:
            print_page(document, folio=19, center_end=793.25, footer_y=793.25)
            print_page(document, folio=20, center_end=790.125, footer_y=790.125)
            print_page(document, folio=21, center_end=790.375, footer_y=790.375)
            report = audit_document(document, first_folio=19)
        self.assertEqual(report["reviews"], [])
        issue, = report["issues"]
        self.assertEqual(issue, {"page": 1, "code": "repeated_rule_height_drift",
                                 "footer_y_pt": 793.25, "divider_end_y_pt": 793.25,
                                 "boundary_y_pt": 793.25, "reference_y_pt": 790.25,
                                 "reference_pages": [2, 3], "drift_pt": 3})

    def test_repeated_rule_height_reports_ambiguous_reference(self):
        with fitz.open() as document:
            print_page(document, folio=1)
            print_page(document, folio=2, center_end=794, footer_y=794)
            report = audit_document(document)
        self.assertEqual(report["issues"], [])
        observation, = report["reviews"]
        self.assertEqual(observation["code"], "repeated_rule_height_ambiguous")
        self.assertEqual([v["boundary_y_pt"] for v in observation["measurements"]], [790, 794])

    def test_repeated_rule_height_separates_different_headers(self):
        with fitz.open() as document:
            print_page(document, folio=1, header_y=53, center_end=782, footer_y=782)
            print_page(document, folio=2)
            print_page(document, folio=3)
            report = audit_document(document)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["reviews"], [])

    def test_repeated_rule_height_excludes_full_width_solution_and_allows_optional_footer(self):
        with fitz.open() as document:
            print_page(document, folio=1, center_start=None, footer_y=780)
            print_page(document, folio=2, center_start=170, footer=False, body=False).insert_text(
                (31, 185), "Answer explanation"
            )
            print_page(document, folio=3)
            report = audit_document(document, kind="solution", full_width_pages=[1])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["reviews"], [])

    def test_crossing_body_ink_uses_object_bounds(self):
        with fitz.open() as document:
            page = print_page(document)
            page.insert_text((252, 130), "Cross-column heading")
            page.draw_rect((280, 300, 320, 330), width=0.33)
            pixmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 5, 5), False)
            pixmap.clear_with(0)
            page.insert_image((62, 779, 82, 799), pixmap=pixmap)
            report = audit_document(document)
        self.assertEqual({(item["code"], item["object"]) for item in report["issues"]}, {
            ("body_crosses_divider", "text"), ("body_crosses_divider", "vector"),
            ("body_below_footer", "image"),
        })

    def test_solution_quick_answers_above_divider_and_optional_footer(self):
        with fitz.open() as document:
            page = print_page(document, body=False, footer=False, center_start=170)
            page.insert_text((31, 76), "빠른 정답", fontname="korea")
            page.draw_rect((31, 86, 564, 153), width=0.33)
            page.draw_line((297.5, 86), (297.5, 153), width=0.33)
            page.draw_line((31, 116), (564, 116), width=0.33)
            page.insert_text((31, 185), "Explanation")
            report = audit_document(document, kind="solution")
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["reviews"], [])
        self.assertAlmostEqual(report["pages"][0]["divider"]["start"], 170, places=2)

    def test_exam_requires_divider_even_on_an_empty_right_column(self):
        with fitz.open() as document:
            print_page(document, center_start=None)
            report = audit_document(document)
            declared = audit_document(document, full_width_pages=[1])
        self.assertEqual(issue_codes(report), {"center_rule_missing"})
        self.assertEqual(report["reviews"], [])
        self.assertEqual(issue_codes(declared), {"exam_full_width_forbidden"})
        self.assertEqual(declared["reviews"], [])
        self.assertIsNone(declared["pages"][0]["divider"])

    def test_observed_full_width_body_without_divider(self):
        with fitz.open() as document:
            page = print_page(document, center_start=None, body=False)
            page.insert_text((36, 85), "A long piece of body text spans the usual column division. " * 2)
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {"exam_full_width_forbidden"})
        self.assertEqual(report["reviews"], [])
        self.assertEqual(report["pages"][0]["layout"], "observed_full_width")

    def test_observed_full_width_graphic_without_divider(self):
        with fitz.open() as document:
            page = print_page(document, center_start=None, body=False)
            page.draw_rect((31, 86, 564, 153), width=0.33)
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {"exam_full_width_forbidden"})
        self.assertEqual(report["pages"][0]["layout"], "observed_full_width")

    def test_exam_rejects_divider_starting_below_full_width_body_content(self):
        with fitz.open() as document:
            page = print_page(document, center_start=170, body=False)
            page.draw_rect((31, 86, 564, 153), width=0.33)
            page.insert_text((31, 185), "Problem text")
            report = audit_document(document)
        self.assertEqual(issue_codes(report), {"body_crosses_divider"})

    def test_exam_cannot_declare_full_width_when_divider_is_present(self):
        with fitz.open() as document:
            print_page(document)
            report = audit_document(document, full_width_pages=[1])
        self.assertEqual(issue_codes(report), {"exam_full_width_forbidden"})
        self.assertEqual(report["pages"][0]["layout"], "two_columns")

    def test_solution_full_width_declaration_still_supported(self):
        with fitz.open() as document:
            print_page(document, center_start=None)
            report = audit_document(document, kind="solution", full_width_pages=[1])
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["reviews"], [])
        self.assertEqual(report["pages"][0]["layout"], "full_width")

    def test_solution_full_width_declaration_with_divider_is_inconsistent(self):
        with fitz.open() as document:
            print_page(document)
            report = audit_document(document, kind="solution", full_width_pages=[1])
        self.assertEqual(issue_codes(report), {"divider_on_declared_full_width_page"})


if __name__ == "__main__":
    unittest.main()
