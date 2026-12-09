import unittest

import fitz

from source_compare import compare, matches_compact_options


def entry(number, score, choices="", section="공통"):
    return dict(section=section, question=number, score=score, options=choices)


class SourceComparisonTests(unittest.TestCase):
    def make_document(self):
        document = fitz.open()
        self.addCleanup(document.close)
        return document

    def add_page(self, document, *, divider=True, rules=True, section=None):
        page = document.new_page(width=595, height=841)
        if rules:
            page.draw_line((31, 58), (564, 58))
            page.draw_line((31, 790), (564, 790))
            if divider:
                page.draw_line((297.5, 70), (297.5, 790))
        if section:
            page.insert_text((390, 40), f"수학 · {section}", fontname="korea", fontsize=9.5)
        return page

    def question(self, page, number, x, y, score=None):
        page.insert_text((x, y), f"{number}.", fontsize=13)
        if score is not None:
            page.insert_text((x + 21, y), f"값은? [{score}점]", fontname="korea", fontsize=11)

    def test_visual_column_order_and_nonconsecutive_numbers_with_three_plus_two(self):
        document = self.make_document()
        page = self.add_page(document)
        self.question(page, 7, 313, 93, 3)
        self.question(page, 44, 31, 320, 4)
        self.question(page, 12, 31, 95, 4)
        page.insert_text((188, 130), "③", fontname="korea", fontsize=11)
        page.insert_text((40, 129), "①", fontname="korea", fontsize=11)
        page.insert_text((115, 128), "②", fontname="korea", fontsize=11)
        page.insert_text((115, 150), "⑤", fontname="korea", fontsize=11)
        page.insert_text((40, 150), "④", fontname="korea", fontsize=11)
        expected = dict(questions={"first": entry(12, 4, "①②③④⑤"),
                                   "middle": entry(44, 4), "last": entry(7, 3)})
        result = compare(document, expected)
        self.assertEqual(result["status"], "pass", result["issues"])
        self.assertEqual([row["question"] for row in result["observed"]], [12, 44, 7])
        self.assertEqual(result["observed"][2]["region"], 2)

    def test_identifies_score_and_choice_errors_at_the_observed_question(self):
        document = self.make_document()
        page = self.add_page(document, divider=False)
        self.question(page, 4, 31, 93, 3)
        page.insert_text((41, 125), "①", fontname="korea", fontsize=11)
        page.insert_text((103, 125), "③", fontname="korea", fontsize=11)
        page.insert_text((165, 125), "②", fontname="korea", fontsize=11)
        report = compare(document, dict(questions=[entry(4, 4, "①②③")]))
        self.assertEqual(report["status"], "fail")
        self.assertEqual({item["issue"] for item in report["issues"]}, {"score", "option_markers"})
        for item in report["issues"]:
            self.assertEqual((item["question"], item["page"], item["region"]), (4, 1, 1))

    def test_exact_two_column_three_row_options_preserve_marker_identity(self):
        for fifth_x, expected_status in ((40, "pass"), (166, "fail")):
            with self.subTest(fifth_x=fifth_x):
                document = self.make_document()
                page = self.add_page(document)
                self.question(page, 26, 31, 93, 3)
                for marker, x, y in (("③", 166, 140), ("①", 40, 140), ("④", 166, 174),
                                     ("②", 40, 174), ("⑤", fifth_x, 208)):
                    page.insert_text((x, y), marker, fontname="korea", fontsize=11)
                result = compare(document, dict(questions=[entry(26, 3, "①②③④⑤")]))
                self.assertEqual(result["status"], expected_status, result["issues"])

    def test_compact_layout_handles_hancom_right_marker_emitted_first(self):
        locations = [dict(page=1, region=1, bbox_pt=[x, y, x + 77, y + 36])
                     for x, y in ((168, 618), (34, 618), (168, 651), (34, 651), (34, 680))]
        observed = dict(options="③①④②⑤", option_locations=locations)
        self.assertTrue(matches_compact_options("①②③④⑤", observed))
        locations[2]["region"] = 2
        self.assertFalse(matches_compact_options("①②③④⑤", observed))

    def test_order_mismatch_is_distinct_from_missing_and_unexpected_question(self):
        document = self.make_document()
        page = self.add_page(document, divider=False)
        self.question(page, 10, 31, 93)
        self.question(page, 5, 31, 300)
        self.question(page, 18, 31, 510)
        result = compare(document, dict(questions=[entry(5, None), entry(10, None), entry(17, None)]))
        self.assertEqual(result["status"], "fail")
        self.assertEqual({item["issue"] for item in result["issues"]},
                         {"question_order", "missing_question", "unexpected_question"})
        self.assertEqual(result["issues"][0]["observed"], [10, 5, 18])

    def test_unnumbered_followup_in_right_column_and_inline_prose_reference(self):
        document = self.make_document()
        page = self.add_page(document)
        self.question(page, 20, 31, 92)
        page.insert_text((36, 260), "보기의 ① 표기를 가리킨다.", fontname="korea", fontsize=11)
        page.insert_text((313, 95), "위 빈칸을 이용하여 구하시오. [4점]", fontname="korea", fontsize=11)
        self.question(page, 21, 313, 250, 3)
        result = compare(document, dict(questions=[entry(20, 4), entry(21, 3)]))
        self.assertEqual(result["status"], "pass", result["issues"])
        self.assertEqual(result["observed"][0]["score_locations"][0]["region"], 2)

    def test_adjacent_score_belongs_to_the_current_question_in_merged_and_separate_pdf_runs(self):
        for separate in (False, True):
            with self.subTest(separate=separate):
                doc = self.make_document()
                page = self.add_page(doc)
                self.question(page, 11, 313, 92, 3)
                self.question(page, 12, 313, 160)
                if separate:
                    page.insert_text((313, 185), "① 첫째", fontname="korea", fontsize=11)
                    page.insert_text((523, 185), "[4.2점]", fontname="korea", fontsize=11)
                else:
                    page.insert_text((313, 185), "① 첫째     [4.2점]", fontname="korea", fontsize=11)
                page.insert_text((313, 210), "② 둘째", fontname="korea", fontsize=11)
                self.question(page, 13, 313, 290, 2)
                expected = [entry(11, 3), entry(12, 4.2, "①②"), entry(13, 2)]
                result = compare(doc, dict(questions=expected))
                self.assertEqual(result["status"], "pass", result["issues"])
                self.assertEqual(result["observed"][1]["scores"], [4.2])
                self.assertEqual(len(result["observed"][1]["option_locations"]), 2)

    def test_sections_can_be_reordered_and_repeat_printed_numbers(self):
        document = self.make_document()
        page = self.add_page(document, section="미적분")
        self.question(page, 23, 31, 92, 3)
        page = self.add_page(document, section="기하")
        self.question(page, 23, 31, 92, 4)
        expected = dict(questions=[entry(23, 4, section="기하"), entry(23, 3, section="미적분")])
        result = compare(document, expected)
        self.assertEqual(result["status"], "pass", result["issues"])
        self.assertEqual([row["section"] for row in result["observed"]], ["미적분", "기하"])
        required = compare(document, dict(expected, section_order=["기하", "미적분"]))
        self.assertEqual([item["issue"] for item in required["issues"]], ["section_order"])

    def test_explicit_reading_regions_support_another_layout(self):
        document = self.make_document()
        page = self.add_page(document, rules=False)
        self.question(page, 32, 31, 92, 3)
        self.question(page, 47, 313, 175, 4)
        expected = dict(questions=[entry(47, 4), entry(32, 3)])
        self.assertEqual(compare(document, expected)["status"], "review")
        expected["page_layout"] = {"1": {"regions": [[300, 60, 580, 790], [20, 60, 295, 790]]}}
        result = compare(document, expected)
        self.assertEqual(result["status"], "pass", result["issues"])
        self.assertEqual(result["pages"][0]["reading_basis"], "explicit")

    def test_missing_body_text_cannot_pass(self):
        document = self.make_document()
        page = self.add_page(document, section="공통")
        image = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 20, 20), False)
        image.clear_with(0)
        page.insert_image((31, 80, 260, 450), pixmap=image)
        result = compare(document, dict(questions=[entry(1, 2)]))
        self.assertEqual(result["status"], "review")
        self.assertIn("text_unavailable", [item["issue"] for item in result["issues"]])

    def test_split_score_cannot_be_counted_as_a_complete_token(self):
        document = self.make_document()
        page = self.add_page(document, divider=False)
        self.question(page, 18, 31, 92)
        page.insert_text((300, 92), "[4", fontsize=11)
        page.insert_text((31, 114), "점]", fontname="korea", fontsize=11)
        report = compare(document, dict(questions=[entry(18, 4)]))
        self.assertEqual(report["status"], "fail")
        self.assertEqual(report["issues"][0]["issue"], "score")
        self.assertEqual(report["issues"][0]["observed"], [])

    def test_decimal_score_is_compared_without_rounding_to_an_integer(self):
        document = self.make_document()
        page = self.add_page(document)
        self.question(page, 9, 31, 92, 3.6)
        self.assertEqual(compare(document, dict(questions=[entry(9, 3.6)]))["status"], "pass")
        finding, = compare(document, dict(questions=[entry(9, 3.5)]))["issues"]
        self.assertEqual(finding["observed"], [3.6])


if __name__ == "__main__":
    unittest.main()
