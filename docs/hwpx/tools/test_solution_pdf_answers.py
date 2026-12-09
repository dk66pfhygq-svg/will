import unittest

import fitz

from solution_answers import SolutionQuestion
from solution_pdf_answers import compare_pdf_answers


def set_private_a(document, page):
    """Make Helvetica's A extract as a private glyph in a synthetic PDF."""
    fontxref = next(f[0] for f in page.get_fonts() if f[4] == "helv")
    cmap = document.get_new_xref()
    document.update_object(cmap, "<<>>")
    document.update_stream(cmap, b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
                           b"1 begincodespacerange <00> <FF> endcodespacerange "
                           b"1 beginbfchar <41> <E151> endbfchar endcmap end end")
    document.xref_set_key(fontxref, "ToUnicode", f"{cmap} 0 R")


class PrintedSolutionTests(unittest.TestCase):
    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)

    def page(self, *, divided=False):
        page = self.doc.new_page(width=480, height=560)
        page.draw_line((24, 40), (456, 40))
        page.draw_line((24, 510), (456, 510))
        if divided:
            page.draw_line((240, 58), (240, 510))
        return page

    def text(self, page, x, y, value):
        page.insert_text((x, y), value, fontsize=10, fontname="korea")

    def compare(self, *expected, **kwargs):
        return compare_pdf_answers(self.doc, [SolutionQuestion(*r) for r in expected], **kwargs)

    def test_split_heading_columns_and_section_number_resets(self):
        page = self.page(divided=True)
        # Physically the number comes before '번', despite arriving last in
        # the PDF text stream and on a slightly different font baseline.
        for x, section, answer in [(27, "대수", "2"), (250, "기하", "-3")]:
            self.text(page, x, 78, section)
            self.text(page, x + 42, 78, "번 풀이")
            self.text(page, x + 29, 78.7, "7")
            self.text(page, x, 126, "정답")
            self.text(page, x + 28, 126, answer)
        result = self.compare(("대수", 7, "2"), ("기하", 7, "-3"))
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["counts"], {"expected": 2, "observed": 2, "matched": 2})
        self.assertEqual([item["column"] for item in result["items"]], [1, 2])

    def test_standalone_sections_and_answers_embedded_in_headings(self):
        page = self.page()
        for y, text in [(70, "기본"), (95, "12번 풀이 [정답] ③"),
                        (133, "도전"), (160, "12. [답] 7")]:
            self.text(page, 30, y, text)
        result = self.compare(("기본", 12, "③"), ("도전", 12, "7"))
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["counts"]["matched"], 2)

    def test_repeated_standalone_section_cannot_infer_missing_section(self):
        page = self.page()
        for y, text in [(69, "대수 1번"), (93, "정답 2"), (117, "대수"),
                        (141, "1번"), (165, "정답 9")]:
            self.text(page, 30, y, text)
        result = self.compare(("대수", 1, "2"), ("기하", 1, "9"))
        self.assertEqual(result["status"], "fail", result)
        self.assertEqual(result["items"][0]["code"], "printed_heading_duplicate")
        self.assertEqual(result["items"][1]["code"], "printed_heading_unconfirmed")

    def test_qualified_heading_ends_previous_standalone_section(self):
        page = self.page()
        for y, text in [(70, "대수"), (94, "1번 [답] 2"), (118, "2번 [답] 3"),
                        (142, "기하 1번 [답] 4"), (166, "2번 [답] 5")]:
            self.text(page, 30, y, text)
        result = self.compare(("대수", 1, "2"), ("대수", 2, "3"),
                              ("기하", 1, "4"), ("기하", 2, "5"))
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["counts"]["matched"], 4)

    def test_repeated_answers_in_heading_and_body_fail_even_if_identical(self):
        for inline in ["7", "9"]:
            with self.subTest(inline=inline):
                page = self.page()
                self.text(page, 30, 72, f"기본 12번 풀이 [정답] {inline}")
                self.text(page, 30, 106, "정답: 7")
                result = self.compare(("기본", 12, "7"))
                self.assertEqual(result["status"], "fail", result)
                self.assertEqual(result["items"][0]["code"], "printed_answer_duplicate")
                self.assertEqual(result["items"][0]["observed_answers"], [inline, "7"])
                self.doc.delete_page(0)

    def test_answer_marker_precedes_heading_number_marker(self):
        page = self.page()
        self.text(page, 30, 72, "5번")
        self.text(page, 30, 104, "정답 2번")
        result = self.compare(("", 5, "2번"))
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["counts"]["observed"], 1)

    def test_vector_minus_and_detached_digits_require_review(self):
        page = self.page()
        self.text(page, 30, 72, "1번")
        self.text(page, 30, 100, "정답:")
        page.draw_line((65, 96), (72, 96))
        self.text(page, 76, 100, "3")
        self.text(page, 30, 146, "2번")
        self.text(page, 30, 174, "정답:")
        self.text(page, 80, 174, "1")
        self.text(page, 180, 174, "2")
        result = self.compare(("", 1, "3"), ("", 2, "12"))
        self.assertEqual(result["status"], "review", result)
        self.assertEqual([i["code"] for i in result["items"]],
                         ["printed_answer_has_vector", "printed_answer_fragments_detached"])

    def test_invisible_heading_or_answer_cannot_certify_a_match(self):
        for hidden_heading, opacity in [(True, 1), (False, 1), (False, 0)]:
            with self.subTest(hidden_heading=hidden_heading, opacity=opacity):
                page = self.page()
                for y, text, hidden in [(72, "1번", hidden_heading),
                                        (100, "정답: 3", not hidden_heading)]:
                    page.insert_text((30, y), text, fontname="korea", fontsize=10,
                                     render_mode=3 if hidden and opacity else 0,
                                     fill_opacity=opacity if hidden else 1)
                result = self.compare(("", 1, "3"))
                self.assertEqual(result["status"], "review", result)
                self.assertEqual(result["counts"]["matched"], 0)
                self.assertTrue(any(i["code"].endswith("visibility_unconfirmed")
                                    for i in result["reviews"]), result)
                self.doc.delete_page(0)

    def test_reversed_order_and_wrong_answer_fail_independently(self):
        page = self.page()
        self.text(page, 30, 72, "21번")
        self.text(page, 30, 94, "정답: 5")
        self.text(page, 30, 140, "8번")
        self.text(page, 30, 166, "정답: -3")
        result = self.compare(("", 8, "3"), ("", 21, "5"))
        self.assertEqual(result["status"], "fail")
        self.assertEqual({i["code"] for i in result["issues"]},
                         {"printed_heading_order", "printed_answer_mismatch"})
        self.assertEqual([entry["number"] for entry in result["observed"]], [21, 8])

    def test_scanned_page_and_ambiguous_unruled_columns_require_review(self):
        self.page()
        page = self.page()
        for x, number in [(30, 1), (260, 2)]:
            self.text(page, x, 72, f"{number}번")
            self.text(page, x, 100, "정답: 3")
        result = self.compare(("", 1, "3"), ("", 2, "3"))
        self.assertEqual(result["status"], "review", result)
        self.assertEqual(result["issues"], [])
        self.assertIn("printed_page_unreadable", [r["code"] for r in result["reviews"]])
        self.assertIn("printed_reading_regions_unclear", [r["code"] for r in result["reviews"]])

    def test_stacked_answer_and_image_next_to_partially_extracted_answer(self):
        for use_image in [True, False]:
            with self.subTest(image=use_image):
                page = self.page()
                self.text(page, 30, 72, "7번")
                self.text(page, 30, 100, "정답: 2")
                if use_image:
                    pixmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 3, 3), False)
                    pixmap.clear_with(32)
                    page.insert_image(fitz.Rect(76, 91, 86, 100), pixmap=pixmap)
                else:
                    page.insert_text((76, 96), "3", fontsize=6)
                result = self.compare(("", 7, "2"))
                self.assertEqual(result["status"], "review", result)
                self.doc.delete_page(0)

    def test_font_specific_private_glyphs_are_reviewed_unless_verified(self):
        page = self.page()
        self.text(page, 30, 72, "9번")
        self.text(page, 30, 98, "정답")
        # Override the font's ToUnicode map to simulate a private glyph
        # appearing in a vendor print PDF, without shipping a vendor font.
        page.insert_text((66, 98), "A", fontname="helv")
        set_private_a(self.doc, page)
        self.assertIn("\ue151", page.get_text())
        for name, wanted in [("WrongFont", "review"), ("Helvetica", "pass")]:
            with self.subTest(font=name):
                result = self.compare(("", 9, "-3"), glyph_map={name: {"\ue151": "-3"}})
                self.assertEqual(result["status"], wanted, result)
        result = self.compare(("", 9, "-3"))
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["items"][0]["code"], "printed_answer_unreadable")
