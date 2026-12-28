"""Source-scoped paragraph leading and printed column regression cases."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import fitz

from audit_release import audit_release, check_hwpx
from single_column import HEAD, PAR, apply_spacing, column_plan, scoped_spacing
from source_compare import compare
from test_package_structure import CONTAINER, HEADER, MANIFEST, PNG, SECTION


def inventory(percent=135):
    return {"questions": [dict(question=1, section="공통", score=4, options="",
                               single_column=dict(source_page=11, source_column=1, line_spacing=percent))]}


class SingleColumnTests(TestCase):
    def setUp(self):
        self.header = ET.fromstring(HEADER)
        self.section = ET.fromstring(SECTION.replace(">보기<", ">보기 [4점]<"))
        self.sections = [("section0.xml", self.section)]
        self.plan = inventory()
        self.targets, errors = scoped_spacing(self.sections, self.plan)
        self.assertEqual(errors, [])
        self.assertEqual([p.get("id") for p in self.targets], ["1", "3"])
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.hwpx = Path(self.temp.name) / "example.hwpx"

    def save(self):
        with ZipFile(self.hwpx, "w") as z:
            z.writestr("mimetype", "application/hwp+zip")
            z.writestr("META-INF/container.xml", CONTAINER)
            z.writestr("Contents/header.xml", ET.tostring(self.header))
            z.writestr("Contents/content.hpf", MANIFEST)
            z.writestr("Contents/section0.xml", ET.tostring(self.section))
            z.writestr("BinData/example.png", PNG)

    def test_style_clone_and_integrated_check_with_and_without_source(self):
        apply_spacing(self.header, self.targets)
        styles = self.header.find(f".//{HEAD}paraProperties")
        self.assertEqual(styles.get("itemCnt"), "3")
        self.assertEqual([p.get("paraPrIDRef") for p in self.targets], ["2", "2"])
        for style, value in [(styles[0], "180"), (styles[2], "135")]:
            self.assertEqual([n.get("value") for n in style.iter(HEAD + "lineSpacing")], [value, value])
        self.save()
        ledger = self.hwpx.with_suffix(".json")
        ledger.write_text(json.dumps(self.plan))
        result = audit_release(self.hwpx, expected=ledger)["checks"]
        self.assertEqual(result["package"]["status"], "pass")
        self.assertEqual(result["source_inventory"]["status"], "not_run")
        for kwargs in ({}, {"inventory": inventory(145)}, {"kind": "solution", "inventory": self.plan}):
            issues = check_hwpx(self.hwpx, **kwargs)["package"]["issues"]
            self.assertIn("paragraph-spacing", {i["code"] for i in issues})

    def test_no_spacing_leak_into_next_question_or_smaller_body(self):
        other = ET.fromstring(SECTION)[0]
        other.find(f".//{PAR}t").text = "02."
        self.section.append(other)
        targets, errors = scoped_spacing(self.sections, self.plan)
        self.assertFalse(errors)
        apply_spacing(self.header, targets)
        self.assertEqual(other.get("paraPrIDRef"), "0")
        other.set("paraPrIDRef", "2")
        list(targets)[1].find(PAR + "run").set("charPrIDRef", "1")
        self.save()
        issues = check_hwpx(self.hwpx, inventory=self.plan)["package"]["issues"]
        self.assertTrue({"paragraph-spacing", "single-column-body"} <= {i["code"] for i in issues})

    def test_block_break_wrong_score_or_ambiguous_number_cannot_grant_exception(self):
        for key in ("pageBreak", "columnBreak"):
            self.section[1].set(key, "1")
            self.assertFalse(scoped_spacing(self.sections, self.plan)[0])
            self.section[1].set(key, "0")
        self.assertFalse(scoped_spacing(self.sections * 2, self.plan)[0])
        self.plan["questions"][0]["score"] = 3
        self.assertFalse(scoped_spacing(self.sections, self.plan)[0])

    def test_bad_or_incomplete_origin(self):
        for plan in (True, {}, {"source_page": 0, "source_column": 1}, {"source_page": 1, "source_column": 3},
                     *[inventory(v)["questions"][0]["single_column"] for v in [100, 181, "135", False]]):
            with self.assertRaises(ValueError):
                column_plan({"single_column": plan})

    def page(self, doc):
        p = doc.new_page(width=595, height=841)
        for y in (58, 790):
            p.draw_line((31, y), (564, y))
        p.draw_line((297.5, 70), (297.5, 790))
        return p

    def test_printed_tail_in_other_column_or_page_including_image_only(self):
        for reason in ("other_column", "other_page", "picture", "same_column"):
            with self.subTest(reason=reason), fitz.open() as doc:
                p = self.page(doc)
                p.insert_text((31, 90), "1. Question", fontsize=13)
                p.insert_text((31, 300), "End [4점]", fontname="korea", fontsize=11)
                if reason == "other_page":
                    p = self.page(doc)
                    p.insert_text((31, 85), "continued")
                elif reason == "picture":
                    p.insert_image(fitz.Rect(312, 90, 350, 110), stream=PNG)
                else:
                    p.insert_text((31 if reason == "same_column" else 312, 355), "continued")
                report = compare(doc, self.plan)
                self.assertEqual([issue["issue"] for issue in report["issues"]],
                                 [] if reason == "same_column" else ["single_column_split"])

    def test_next_column_begins_with_new_question(self):
        with fitz.open() as doc:
            p = self.page(doc)
            p.insert_text((31, 90), "1. Question", fontsize=13)
            p.insert_text((31, 680), "End [4점]", fontname="korea", fontsize=11)
            p.insert_text((312, 90), "2. Next", fontsize=13)
            p.insert_image(fitz.Rect(312, 120, 350, 155), stream=PNG)
            self.plan["questions"].append(dict(question=2, score=None, options="", section="공통"))
            self.assertEqual(compare(doc, self.plan)["status"], "pass")
