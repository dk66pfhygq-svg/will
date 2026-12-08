import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from audit_release import require_hwpx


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


if __name__ == "__main__":
    unittest.main()
