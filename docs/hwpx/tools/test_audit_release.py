import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from audit_release import audit_release, require_hwpx


CLI = Path(__file__).with_name("audit_release.py")


class ReleaseAuditTests(unittest.TestCase):
    def test_empty_zip_fails_through_cli_and_builder_gate(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "missing-contents.hwpx"
            with ZipFile(path, "w"):
                pass
            result = subprocess.run([sys.executable, "-B", str(CLI), str(path), "--json"],
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["checks"]["package"]["status"], "fail")
            self.assertEqual(report["checks"]["equations"]["status"], "not_run")
            self.assertEqual(report["checks"]["print_layout"]["status"], "not_run")
            self.assertEqual(report["checks"]["view_alignment"]["status"], "not_run")
            self.assertEqual(report["checks"]["equation_ink"]["status"], "not_run")
            self.assertEqual(report["checks"]["choice_fraction_alignment"]["status"], "not_run")
            self.assertEqual(report["checks"]["choice_layout"]["status"], "not_run")
            self.assertEqual(report["checks"]["equation_prose"]["status"], "not_run")
            self.assertEqual(report["checks"]["source_inventory"]["status"], "not_run")
            self.assertTrue(report["inputs"]["hwpx"]["sha256"])
            with self.assertRaisesRegex(ValueError, "HWPX 자동 검사 오류"):
                require_hwpx(path)

    def test_ink_probe_requires_final_print(self):
        result = subprocess.run(
            [sys.executable, "-B", str(CLI), "final.hwpx", "--ink-probe", "probe.hwpx", "probe.pdf"],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--pdf가 필요합니다", result.stderr)

    def test_solution_heading_layout_runs_without_answer_ledger(self):
        import fitz
        from test_solution_answers import write_solution_hwpx

        with TemporaryDirectory() as folder:
            hwpx = Path(folder) / "solution.hwpx"
            pdf = Path(folder) / "print.pdf"
            write_solution_hwpx(hwpx, [("1", "5")], [("1번", "5")])
            with fitz.open() as doc:
                page = doc.new_page(width=480, height=560)
                page.draw_line((24, 40), (456, 40))
                page.draw_line((24, 510), (456, 510))
                page.draw_line((240, 58), (240, 510))
                page.insert_text((30, 80), "선택형 1번 극댓값", fontname="korea", fontsize=10)
                page.insert_text((30, 110), "정답 5", fontname="korea", fontsize=10)
                doc.save(pdf)

            self.assertEqual(audit_release(hwpx, kind="solution")["checks"]
                             ["solution_heading_alignment"]["status"], "not_run")
            checks = audit_release(hwpx, kind="solution", pdf=pdf)["checks"]
            self.assertEqual(checks["solution_heading_alignment"]["status"], "fail", checks)
            self.assertEqual(checks["solution_pdf_answers"]["status"], "not_run")


if __name__ == "__main__":
    unittest.main()
