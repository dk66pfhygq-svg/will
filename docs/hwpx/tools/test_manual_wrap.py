from collections import defaultdict
import unittest
from xml.etree.ElementTree import fromstring

import fitz

from manual_wrap import candidates_on_page, manual_breaks
from package_structure import PAR


class ManualWrapTest(unittest.TestCase):
    @staticmethod
    def text(page, x, y, string):
        latin, hangul = fitz.Font("helv"), fitz.Font("korea")
        writer = fitz.TextWriter(page.rect)
        for character in string:
            font = latin if character.isascii() else hangul
            writer.append((x, y), character, font=font, fontsize=11)
            x += font.text_length(character, fontsize=11)
        writer.write_text(page)

    def candidate(self, *, right_edge=564, hard_break=True, framed=False):
        namespace = PAR[1:-1]
        break_xml = "<hp:lineBreak/>" if hard_break else " "
        section = fromstring(f'<hp:sec xmlns:hp="{namespace}"><hp:p id="1386953757"><hp:run><hp:t>'
                             f'서로 다른 접선을 그을 수 있도록 하는{break_xml}실수의 범위를 구하시오. [7점]'
                             '</hp:t></hp:run></hp:p></hp:sec>')
        declared = defaultdict(list)
        for row in manual_breaks(section):
            declared[row[2]].append(row)
        with fitz.open() as document:
            page = document.new_page(width=595, height=841)
            page.draw_line((31, 790), (564, 790))
            page.draw_line((297.5, 70), (297.5, 790))
            if framed:
                page.draw_rect(fitz.Rect(307, 110, 563, 185))
            page.insert_text((312.64, 94), "5.", fontsize=13)
            self.text(page, 312.64, 130, "있도록 하는")
            self.text(page, 312.64, 150, "실수의 범위를 구하시오. [7점]")
            return list(candidates_on_page(page, declared, dict(header={"end": right_edge},
                                                                  divider={"position": 297.5})))

    def test_haksan_s5_break_before_real_number_is_a_measured_review(self):
        finding, = self.candidate()
        self.assertEqual((finding["issue"], finding["question"], finding["paragraph_id"]),
                         ("early_manual_wrap", 5, "1386953757"))
        self.assertLess(finding["required_width_pt"], finding["available_width_pt"])

    def test_no_early_wrap_claim_without_space_or_explicit_break(self):
        self.assertEqual(self.candidate(right_edge=490), [])
        self.assertEqual(self.candidate(hard_break=False), [])
        self.assertEqual(self.candidate(framed=True), [])


if __name__ == "__main__":
    unittest.main()
