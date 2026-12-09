from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from audit_release import audit_release
from figure_provenance import audit_figure_provenance, embedded_figures
from test_package_structure import CONTAINER, HEADER, MANIFEST, PNG, SECTION


MEMBER = "BinData/example.png"
DIGEST = sha256(PNG).hexdigest()
CAMERA_SOURCE = sha256(b"a separately captured original crop").hexdigest()


class FigureProvenanceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.hwpx"
        self.ledger = Path(folder.name) / "figure-provenance.json"

    def write_package(self, *, manifest=MANIFEST, section=SECTION):
        with ZipFile(self.path, "w") as package:
            package.writestr("mimetype", "application/hwp+zip")
            package.writestr("META-INF/container.xml", CONTAINER)
            package.writestr("Contents/content.hpf", manifest)
            package.writestr("Contents/header.xml", HEADER)
            package.writestr("Contents/section0.xml", section)
            package.writestr(MEMBER, PNG)

    def audit(self, *figures):
        self.ledger.write_text(json.dumps({"figures": figures}), encoding="utf-8")
        return audit_figure_provenance(self.path, self.ledger)

    def record(self, **changes):
        return {"binary_id": "photo", "member": MEMBER, "sha256": DIGEST,
                "source_type": "camera", "source": "Original Q2, identity recorded on page 1",
                "treatment": "redrawn", "redraw": "Q2 redraw SVG and verification",
                "source_sha256": CAMERA_SOURCE, **changes}

    def test_redrawn_camera_picture_with_matching_asset_and_distinct_source(self):
        self.write_package(manifest=MANIFEST.replace('href="BinData/example.png"',
                                                     'href="../BinData/example.png"'))
        issues, reviews, coverage = self.audit(self.record())
        self.assertEqual((issues, reviews), ([], []))
        self.assertEqual(coverage, {"embedded_assets": 1, "declared_assets": 1,
                                    "matched_assets": 1, "camera_assets": 1,
                                    "camera_source_hashes_compared": 1})

    def test_retention_and_cosmetic_edit_both_fail_for_camera_source(self):
        self.write_package()
        for treatment in ("retained", "edited"):
            with self.subTest(treatment=treatment):
                issues, reviews, _ = self.audit(self.record(treatment=treatment))
                self.assertEqual([issue["code"] for issue in issues], ["figure-camera-not-redrawn"])
                self.assertFalse(reviews)

    def test_copy_of_the_source_fails_even_if_marked_redrawn(self):
        self.write_package()
        issues, _, _ = self.audit(self.record(source_sha256=DIGEST.upper()))
        self.assertEqual([issue["code"] for issue in issues], ["figure-camera-original-reused"])

    def test_missing_source_or_redraw_evidence_is_reviewed(self):
        self.write_package()
        issues, reviews, coverage = self.audit(self.record(source="  ", redraw="", source_sha256=None))
        self.assertFalse(issues)
        self.assertEqual({review["code"] for review in reviews},
                         {"figure-source-evidence-missing", "figure-redraw-evidence-missing"})
        self.assertEqual(coverage["camera_source_hashes_compared"], 0)

    def test_confirmed_non_camera_may_be_retained(self):
        self.write_package()
        evidence = self.record(source_type="non_camera", treatment="retained", redraw=None)
        issues, reviews, coverage = self.audit(evidence)
        self.assertEqual((issues, reviews), ([], []))
        self.assertEqual(coverage["camera_assets"], 0)
        _, reviews, _ = self.audit({**evidence, "source_type": "unknown"})
        self.assertEqual([review["code"] for review in reviews], ["figure-source-unknown"])

    def test_requires_current_manifest_path_and_digest(self):
        self.write_package()
        issues, _, coverage = self.audit(self.record(member="BinData/wrong.png", sha256=CAMERA_SOURCE))
        self.assertEqual({issue["code"] for issue in issues},
                         {"figure-member-mismatch", "figure-digest-mismatch"})
        self.assertEqual(coverage["matched_assets"], 0)

    def test_missing_record_and_stale_id_do_not_pass(self):
        self.write_package()
        issues, reviews, coverage = self.audit(self.record(binary_id="stale"))
        self.assertEqual([issue["code"] for issue in issues], ["figure-provenance-unused"])
        self.assertEqual([review["code"] for review in reviews], ["figure-provenance-missing"])
        self.assertIn("pic#8", reviews[0]["location"])
        self.assertEqual(coverage["matched_assets"], 0)

    def test_ignores_an_image_asset_never_used_by_the_document(self):
        self.write_package(section=SECTION.replace('<hc:img binaryItemIDRef="photo"/>', ''))
        issues, reviews, coverage = self.audit()
        self.assertEqual((issues, reviews), ([], []))
        self.assertEqual(coverage["embedded_assets"], 0)

    def test_reused_picture_shares_one_record(self):
        picture = '<hp:pic id="8"><hc:img binaryItemIDRef="photo"/></hp:pic>'
        repeat = picture.replace('id="8"', 'id="88"')
        self.write_package(section=SECTION.replace(picture, picture + repeat))
        with ZipFile(self.path) as package:
            assets, issues = embedded_figures(package)
        self.assertFalse(issues)
        self.assertEqual(assets["photo"]["locations"],
                         ["Contents/section0.xml pic#8", "Contents/section0.xml pic#88"])

    def test_duplicate_record_is_invalid(self):
        self.write_package()
        with self.assertRaisesRegex(ValueError, "중복"):
            self.audit(self.record(), self.record())

    def test_release_runs_provenance_only_when_given_an_evidence_ledger(self):
        self.write_package()
        self.assertEqual(audit_release(self.path)["checks"]["figure_provenance"]["status"], "not_run")
        self.ledger.write_text('{"figures":[]}', encoding="utf-8")
        review = audit_release(self.path, figure_provenance=self.ledger)["checks"]["figure_provenance"]
        self.assertEqual(review["status"], "review")
        self.assertEqual(review["reviews"][0]["code"], "figure-provenance-missing")


if __name__ == "__main__":
    unittest.main()
