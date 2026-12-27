import unittest
from unittest.mock import patch

from equation_print import audit_ink


class EquationInkTests(unittest.TestCase):
    def test_distinguishes_clipping_from_ink_touching_the_edge(self):
        rows = [b"\0\1\1\0", b"\0\1\0\0", b"\0\1\1\0"]
        printed = dict(page=1, question=22, section="공통", script="sample", equation_id="1",
                       size=(4, 3), traits=("HancomEQN", "1100", "60", "black"), xref=1,
                       bbox=(0, 0, 4, 3))
        roomy = dict(printed, size=(4, 5), xref=2)
        original, reference = object(), object()
        for extra, expected in ((b"\0\1\1\0", 1), (b"\0\0\0\0", 0)):
            with self.subTest(extra=extra), patch("equation_print.ink_bitmap", side_effect=(
                rows, rows + [extra, b"\0\0\0\0"],
            )):
                issues, reviews = audit_ink(original, [printed], probe_document=reference,
                                            probe_equations=[roomy])
                self.assertEqual(len(issues), expected)
                self.assertEqual(reviews, [])
                if issues:
                    self.assertEqual(issues[0]["lost_bottom_pixels"], 2)

    def test_requires_matching_ink_before_accepting_a_larger_reference(self):
        rows = [b"\1\1\1\0", b"\0\1\0\0"]
        printed = dict(page=1, question=22, section="공통", script="sample", equation_id="1",
                       size=(4, 2), traits=(), xref=1, bbox=(0, 0, 4, 2))
        roomy = dict(printed, size=(4, 4), xref=2)
        with patch("equation_print.ink_bitmap", side_effect=(rows, [b"\0\0\0\1"] * 4)):
            issues, reviews = audit_ink(object(), [printed], probe_document=object(), probe_equations=[roomy])
        self.assertEqual(issues, [])
        self.assertEqual(reviews[0]["issue"], "equation_ink_at_edge")


def formula(index, width=8, height=4, script="f LEFT ( 2 RIGHT )"):
    return dict(page=4, question=12, section=None, script=script, equation_id=str(index),
                size=(width, height), traits=("HancomEQN", "1100", "60", "black", "CHAR"),
                xref=index, bbox=(0, 0, width, height))


def bitmap(*rows):
    return [bytes(map(int, row)) for row in rows]


class RightInkTests(unittest.TestCase):
    def check_pair(self, small, roomy, **kwargs):
        eq = formula(1, len(small[0]), len(small))
        ref = formula(2, len(roomy[0]), len(roomy))
        with patch("equation_print.ink_bitmap", side_effect=(small, roomy)):
            return audit_ink(object(), [eq], probe_document=object(), probe_equations=[ref], **kwargs)

    def test_entire_closing_parenthesis_lost_after_white_column(self):
        # A one-column gap before the final ')' meant neither edge was black.
        small = bitmap("00000000", "01110110", "01000010", "00000000")
        roomy = bitmap("000000001000", "011101100100", "010000100100",
                       "000000001000", "000000000000", "000000000000")
        failures, reviews = self.check_pair(small, roomy)
        self.assertFalse(reviews)
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["issue"], "equation_ink_clipped")
        self.assertEqual(failures[0]["lost_right_pixels"], 4)
        self.assertEqual(failures[0]["right_edge_pixels"], 0)
        self.assertEqual(failures[0]["recommended_width_hwp"], 1150)

    def test_separated_exponent_even_after_several_empty_columns(self):
        small = bitmap("00000000", "01110000", "01000000")
        roomy = bitmap("0000000001100", "0111000000100", "0100000000000",
                       "0000000000000", "0000000000000")
        issues, reviews = self.check_pair(small, roomy)
        self.assertFalse(reviews)
        self.assertEqual(issues[0]["lost_right_pixels"], 3)

    def test_widest_print_is_used_without_comparing_different_sessions_pixelwise(self):
        from equation_print import probe_key
        small = bitmap("01111000", "01001000", "00000000")
        roomy = bitmap("011110000000", "010010000000", "000000000000", "000000000000")
        self.assertEqual(self.check_pair(small, roomy), ([], []))
        widths = {probe_key(formula(1)): 9.0}
        issues, reviews = self.check_pair(small, roomy, prior_widths=widths)
        self.assertFalse(issues)
        self.assertEqual(reviews[0]["issue"], "equation_right_clearance")
        self.assertEqual(reviews[0]["recommended_width_hwp"], 1050)

    def test_touching_or_one_pixel_loss_is_not_a_confirmed_cut(self):
        small = bitmap("0111", "0011", "0000")
        for extra, code in (("0000", "equation_right_clearance"), ("1000", "equation_ink_uncertain")):
            with self.subTest(extra=extra):
                issues, reviews = self.check_pair(
                    small, bitmap("0111" + extra, "00110000", "00000000", "00000000"))
                self.assertFalse(issues)
                self.assertEqual(reviews[0]["issue"], code)

    def test_check_every_instance_not_only_the_first_or_the_widest(self):
        wide = bitmap("01110001100", "00000000000", "00000000000")
        short = bitmap("011100", "000000", "000000")
        ref = bitmap("011100011000000", "000000000000000", "000000000000000", "000000000000000")
        measures = []
        with patch("equation_print.ink_bitmap", side_effect=(wide, ref, short)):
            issues, reviews = audit_ink(object(), [formula(1, 11, 3), formula(2, 6, 3)],
                                        probe_document=object(), probe_equations=[formula(3, 15, 4)],
                                        measurements=measures)
        self.assertFalse(reviews)
        self.assertEqual([item["equation_id"] for item in issues], ["2"])
        self.assertEqual([item["compared"] for item in measures], [True, True])

    def test_incompatible_or_incomplete_prints_cannot_pass_or_confirm_loss(self):
        small = bitmap("01100000", "00000000", "00000000", "00000000")
        good = bitmap("011000000100", "000000000100", *["000000000000"] * 4)
        samples = [
            (formula(2, 12, 6, "f(3)"), good),
            (dict(formula(2, 12, 6), traits=("different",)), good),
            (formula(2, 24, 6), good),
            (formula(2, 12, 6), bitmap("100000000100", *["000000000000"] * 5)),
            (formula(2, 12, 6), bitmap(*["000000000000"] * 6)),
            (formula(2, 8, 4), small),
        ]
        for other, pixels in samples:
            with self.subTest(item=other), patch("equation_print.ink_bitmap", side_effect=(small, pixels)):
                issues, reviews = audit_ink(object(), [formula(1)], probe_document=object(), probe_equations=[other])
                self.assertEqual(issues, [])
                self.assertEqual(reviews[0]["issue"], "equation_ink_unmatched")

    def test_blank_final_image_is_reviewed(self):
        with patch("equation_print.ink_bitmap", return_value=bitmap("0000")):
            issues, reviews = audit_ink(object(), [formula(1)])
        self.assertFalse(issues)
        self.assertEqual(reviews[0]["issue"], "equation_ink_unreadable")

    def test_target_rounds_up_not_down_and_rejects_bad_measurements(self):
        from equation_print import recommended_width_hwp
        self.assertEqual(recommended_width_hwp(100.003, 95.2), 10151)
        self.assertEqual(recommended_width_hwp(168.75, 171.75), 17325)
        for values in [(), (0,), (-2,), (float("nan"),), (float("inf"),)]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                recommended_width_hwp(*values)
