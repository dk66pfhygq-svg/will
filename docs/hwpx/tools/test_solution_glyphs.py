import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import fitz

from audit_release import audit_release
from solution_pdf_answers import verified_glyph_map
from test_solution_answers import write_solution_hwpx
from test_solution_pdf_answers import set_private_a


def glyph_proof(digest, entries):
    return {"sha256": digest, "fonts": {"Helvetica": entries}}


class SolutionGlyphTests(unittest.TestCase):
    def test_private_codepoints_and_pdf_identity(self):
        digest = "ab" * 32
        proof = glyph_proof(digest.upper(), {"U+E151": "A", "U+F0123": "β", "U+10FFFD": "<"})
        self.assertEqual(verified_glyph_map(proof, digest), {
            "Helvetica": {"\ue151": "A", "\U000f0123": "β", "\U0010fffd": "<"}})
        self.assertIsNone(verified_glyph_map(proof, "cd" * 32))

    def test_invalid_proof_is_rejected_before_substitution(self):
        digest = "cd" * 32
        invalid = [
            None, {"sha256": "xyz", "fonts": {"Helvetica": {"U+E151": "A"}}},
            {"sha256": digest, "fonts": {}}, glyph_proof(digest, {}),
            glyph_proof(digest, {"U+0041": "B"}), glyph_proof(digest, {"U+110000": "B"}),
            glyph_proof(digest, {"E151": "B"}), glyph_proof(digest, {"U+E15A": "A", "U+e15a": "B"}),
            glyph_proof(digest, {"U+E151": ""}), glyph_proof(digest, {"U+E151": "AB"}),
            glyph_proof(digest, {"U+E151": " "}), glyph_proof(digest, {"U+E151": 7}),
        ]
        for proof in invalid:
            with self.subTest(proof=proof), self.assertRaises(ValueError):
                verified_glyph_map(proof, digest)

    def test_public_audit_uses_proof_only_for_the_reviewed_print(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            pdf = directory / "print.pdf"
            ledger = directory / "source.json"
            hwpx = directory / "solution.hwpx"
            answers = [(31, "A"), (38, "8"), (52, "4")]
            write_solution_hwpx(hwpx, [(str(n), a) for n, a in answers],
                                [(f"{n}번", a) for n, a in answers])
            source = {"questions": [{"question": n, "answer": a} for n, a in answers]}
            ledger.write_text(json.dumps(source), encoding="utf-8")
            checks = audit_release(hwpx, kind="solution", expected=ledger)["checks"]
            self.assertEqual(checks["solution_answers"]["status"], "pass")
            self.assertEqual(checks["solution_pdf_answers"]["status"], "not_run")

            with fitz.open() as doc:
                page = doc.new_page(width=480, height=560)
                page.draw_line((24, 40), (456, 40))
                page.draw_line((24, 510), (456, 510))
                # The third line contains a deliberate print-only error.
                printed = [(31, "A", "helv"), (38, "8", "korea"), (52, "9", "korea")]
                for index, (number, value, font) in enumerate(printed):
                    y = 78 + index * 100
                    page.insert_text((30, y), f"{number}번", fontname="korea", fontsize=10)
                    page.insert_text((30, y + 26), "정답", fontname="korea", fontsize=10)
                    page.insert_text((65, y + 26), value, fontname=font, fontsize=10)
                set_private_a(doc, page)
                doc.save(pdf)

            def print_report():
                ledger.write_text(json.dumps(source), encoding="utf-8")
                return audit_release(hwpx, pdf=pdf, kind="solution", expected=ledger)["checks"]["solution_pdf_answers"]

            digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
            source["pdf_glyphs"] = glyph_proof(digest, {"U+E151": "A"})
            report = print_report()
            self.assertEqual([i["status"] for i in report["items"]], ["pass", "pass", "fail"], report)
            self.assertEqual(report["items"][2]["code"], "printed_answer_mismatch")

            # A metadata edit leaves the three answers untouched but changes the file identity.
            with fitz.open(pdf) as doc:
                doc.set_metadata({"title": "Revised print"})
                doc.saveIncr()
            self.assertNotEqual(hashlib.sha256(pdf.read_bytes()).hexdigest(), digest)
            report = print_report()
            self.assertEqual(report["status"], "fail", report)
            self.assertIn("pdf_glyph_hash_mismatch", [r["code"] for r in report["reviews"]])
            self.assertEqual([i["status"] for i in report["items"]], ["review", "pass", "fail"])
            self.assertEqual(report["items"][0]["observed"], "\ue151")
            self.assertEqual(report["items"][2]["observed"], "9")

            source.pop("pdf_glyphs")
            without_proof = print_report()
            self.assertEqual(without_proof["items"], report["items"])
            self.assertNotIn("pdf_glyph_hash_mismatch", [r["code"] for r in without_proof["reviews"]])


if __name__ == "__main__":
    unittest.main()
