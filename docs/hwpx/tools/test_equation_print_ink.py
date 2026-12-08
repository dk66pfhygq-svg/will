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
