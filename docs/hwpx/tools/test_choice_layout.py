import unittest

import fitz

from choice_layout import MARKERS, ONE_ROW, THREE_COLUMNS, TWO_COLUMNS, VERTICAL, audit_choice_layout


class ChoiceLayoutTest(unittest.TestCase):
    def audit(self, rows, widths, *, second_x=174, omit=None, clipped=False, footer=True, right_heading=None):
        with fitz.open() as document:
            page = document.new_page(width=595, height=841)
            if right_heading is not None:
                page.insert_text((right_heading, 95), "10.", fontsize=13)
            columns = {
                1: (40,), 2: (40, second_x), 3: (40, 120, 200), 5: (40, 90, 140, 190, 240),
            }[max(map(len, rows))]
            entries = []
            for r, markers in enumerate(rows):
                for c, marker in enumerate(markers):
                    x, y = columns[c], 135 + r * 32
                    page.insert_text((x, y), marker, fontname="korea", fontsize=11)
                    rect = fitz.Rect(x + 14, y - 17, x + 14 + widths[MARKERS.index(marker)], y + 11)
                    pixmap = fitz.Pixmap(fitz.csGRAY, fitz.IRect(0, 0, 120, 30), False)
                    pixmap.clear_with(255)
                    pixmap.set_rect(fitz.IRect(2, 13, 120 if clipped else 118, 15), (0,))
                    xref = page.insert_image(rect, pixmap=pixmap, keep_proportion=False)
                    if marker != omit:
                        entries.append(dict(page=1, section="미적분", question=26, marker=marker,
                                            bbox=list(rect), xref=xref))
            return audit_choice_layout(document, entries, [dict(header={"end": 564},
                                                               divider={"position": 297.5},
                                                               footer={"position": 790} if footer else None)])

    def test_long_vertical_fractions_have_room_for_exact_compact_pattern(self):
        issues, measurements = self.audit(VERTICAL, (64, 64, 64, 64, 79))
        finding, = issues
        self.assertEqual(finding["issue"], "avoidable_vertical_choices")
        self.assertEqual(finding["fitted_rows"], ["①③", "②④", "⑤"])
        self.assertGreater(finding["required_widths_pt"]["①②③/④⑤"], finding["available_width_pt"])
        self.assertEqual(measurements[0]["rows"], list(VERTICAL))

    def test_valid_compact_and_existing_short_layouts_pass(self):
        for rows, widths in ((TWO_COLUMNS, (64, 64, 64, 64, 79)),
                             (THREE_COLUMNS, (46, 46, 46, 60, 60)),
                             (ONE_ROW, (23, 23, 23, 23, 23))):
            with self.subTest(rows=rows):
                issues, measurements = self.audit(rows, widths)
                self.assertEqual(issues, [])
                self.assertEqual(measurements[0]["rows"], list(rows))

    def test_missing_footer_still_allows_horizontal_fit_measurement(self):
        issues, _ = self.audit(VERTICAL, (64, 64, 64, 64, 79), footer=False)
        self.assertEqual([item["fitted_rows"] for item in issues], [list(TWO_COLUMNS)])

    def test_a_vertical_layout_that_cannot_fit_in_two_columns_stays_vertical(self):
        issues, measurements = self.audit(VERTICAL, (140, 140, 140, 140, 140))
        self.assertEqual(issues, [])
        self.assertGreater(measurements[0]["required_widths_pt"]["①③/②④/⑤"], 297.5 - 40)

    def test_mirrored_body_inset_prevents_claiming_room_inside_column_gutter(self):
        widths = (111, 111, 111, 111, 111)
        self.assertEqual(self.audit(VERTICAL, widths)[0][0]["issue"], "avoidable_vertical_choices")
        issues, measurements = self.audit(VERTICAL, widths, right_heading=318.8)
        self.assertEqual(issues, [])
        self.assertAlmostEqual(measurements[0]["fit_right_pt"], 276.2, places=2)

    def test_oversized_choice_ink_crossing_the_divider_is_reported(self):
        issues, _ = self.audit(TWO_COLUMNS, (64, 64, 64, 64, 79), second_x=235)
        self.assertEqual([item["issue"] for item in issues], ["choices_outside_column"])

    def test_a_compact_row_with_value_intruding_into_next_marker_fails(self):
        issues, _ = self.audit(TWO_COLUMNS, (64, 42, 60, 60, 79), second_x=105)
        finding, = issues
        self.assertEqual(finding["issue"], "choice_value_overlaps_marker")
        self.assertEqual((finding["marker"], finding["next_marker"]), ("①", "③"))

    def test_unmapped_or_maybe_clipped_choices_are_not_used_as_fit_evidence(self):
        widths = (64, 64, 64, 64, 79)
        self.assertEqual(self.audit(VERTICAL, widths, omit="③"), ([], []))
        self.assertEqual(self.audit(VERTICAL, widths, clipped=True), ([], []))


if __name__ == "__main__":
    unittest.main()
