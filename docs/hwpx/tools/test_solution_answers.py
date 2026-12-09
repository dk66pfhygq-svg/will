import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from audit_release import audit_release
from test_package_structure import CONTAINER, HEADER, MANIFEST, PNG


HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HS = "{http://www.hancom.co.kr/hwpml/2011/section}"


def equation(script):
    obj = ET.Element(HP + "equation", font="HancomEQN", baseUnit="1100")
    ET.SubElement(obj, HP + "script").text = script
    return obj


def paragraph(parent, *parts):
    p = ET.SubElement(parent, HP + "p", paraPrIDRef="0", styleIDRef="0")
    for part in parts:
        run = ET.SubElement(p, HP + "run", charPrIDRef="0")
        if isinstance(part, str):
            ET.SubElement(run, HP + "t").text = part
        else:
            run.append(part)
    return p


def table(parent, rows):
    obj = ET.Element(HP + "tbl", rowCnt=str(len(rows)), colCnt=str(len(rows[0])))
    paragraph(parent, obj)
    for r, row in enumerate(rows):
        tr = ET.SubElement(obj, HP + "tr")
        for c, contents in enumerate(row):
            cell = ET.SubElement(tr, HP + "tc")
            box = ET.SubElement(cell, HP + "subList")
            for parts in contents:
                paragraph(box, *parts)
            ET.SubElement(cell, HP + "cellAddr", rowAddr=str(r), colAddr=str(c))


def write_solution_hwpx(path, pairs, body, *, nested=False):
    section = ET.Element(HS + "sec")
    control = ET.Element(HP + "ctrl")
    ET.SubElement(control, HP + "pageNum", pos="OUTSIDE_BOTTOM", formatType="DIGIT")
    paragraph(section, control)
    if pairs is not None:
        paragraph(section, "빠른 정답")
        rows = []
        for offset in range(0, len(pairs), 5):
            group = list(pairs[offset:offset + 5])
            group += [("", "")] * (5 - len(group))
            rows.append([[(value,)] for pair in group for value in pair])
        table(section, rows)
    paragraphs = []
    for heading, answer in body:
        paragraphs.extend([(heading + "  풀이",), ("주어진 조건을 적용한다.",)])
        if answer is not None:
            parts = answer if isinstance(answer, tuple) else (answer,)
            paragraphs.append(("정답  ", *parts))
    if nested:
        table(section, [[paragraphs]])
    else:
        for parts in paragraphs:
            paragraph(section, *parts)
    for index, p in enumerate(section.iter(HP + "p"), 1):
        p.set("id", str(index))
    for index, e in enumerate(section.iter(HP + "equation"), 1000):
        e.set("id", str(index))
    # A custom spine filename ensures the comparator follows the package manifest.
    with ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/hwp+zip")
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("Contents/content.hpf", MANIFEST.replace("section0.xml", "answers.xml"))
        archive.writestr("Contents/header.xml", HEADER)
        archive.writestr("Contents/answers.xml", ET.tostring(section, encoding="utf-8"))
        archive.writestr("BinData/example.png", PNG)


class SolutionAnswerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.hwpx = Path(tmp.name) / "sample.hwpx"
        self.ledger = Path(tmp.name) / "independent.json"
        self.records = [
            {"section": "대수", "question": 7, "answer": "②"},
            {"section": "기하", "question": 7, "answer": "-18"},
            {"section": "기하", "question": 23, "answer": "−6 < t ≤ 9"},
        ]
        self.pairs = [("대수 7", "②"), ("기하 7", equation("-18")),
                      ("기하 23", equation("-6 < t LEQ 9"))]
        self.body = [("대수 7번", "②"), ("기하 7번", equation("-18")),
                     ("기하 23번", equation("-6 < t LEQ 9"))]

    def write_hwpx(self, pairs, body, *, nested=False):
        write_solution_hwpx(self.hwpx, pairs, body, nested=nested)

    def check(self, expected=None):
        if expected is None:
            expected = {"questions": self.records}
        self.ledger.write_text(json.dumps(expected, ensure_ascii=False), encoding="utf-8")
        return audit_release(self.hwpx, kind="solution", expected=self.ledger)["checks"]["solution_answers"]

    def test_section_reset_nonconsecutive_numbers_and_native_equations(self):
        self.write_hwpx(self.pairs, self.body, nested=True)
        result = self.check()
        self.assertEqual(result["status"], "pass", result)
        for name in ("expected", "quick", "body", "matched"):
            self.assertEqual(result["coverage"][name], 3)
        legacy = {"items": [{"group": row["section"], "number": row["question"], "official": row["answer"]}
                            for row in self.records]}
        self.assertEqual(self.check(legacy)["status"], "pass")

    def test_repeated_numbers_inherit_the_section_only_after_an_explicit_label(self):
        groups = ("대수", "대수", "기하", "기하")
        numbers = (1, 2, 1, 2)
        answers = ("①", "③", "④", "②")
        expected = {"questions": [{"section": group, "question": number, "answer": answer}
                                  for group, number, answer in zip(groups, numbers, answers)]}
        for labels, should_pass in [(("대수 1", "2", "기하 1", "2"), True), (("1", "2", "1", "2"), False)]:
            with self.subTest(labels=labels):
                self.write_hwpx(list(zip(labels, answers)), [(label + "번", answer)
                                                            for label, answer in zip(labels, answers)])
                result = self.check(expected)
                if should_pass:
                    self.assertEqual(result["status"], "pass", result)
                    self.assertEqual(result["coverage"]["matched"], 4)
                else:
                    self.assertIn(result["status"], {"review", "fail"}, result)

    def test_numbers_need_no_section_and_may_start_above_one(self):
        self.write_hwpx([("31", "④")], [("31번", "④")])
        result = self.check({"questions": [{"question": 31, "answer": "④"}]})
        self.assertEqual(result["status"], "pass", result)

    def test_table_continues_onto_next_row_with_empty_trailing_cells(self):
        numbers = [52, 9, 2, 80, 11, 6, 34]
        expected = {"questions": [{"question": n, "answer": str(-n)} for n in numbers]}
        pairs = [(str(n), equation(str(-n))) for n in numbers]
        body = [(str(n) + "번", equation(str(-n))) for n in numbers]
        self.write_hwpx(pairs, body)
        result = self.check(expected)
        self.assertEqual(result["status"], "pass", result)

    def test_quick_reference_requires_full_matching_answer_in_same_solution(self):
        pairs = self.pairs[:2] + [("기하 23", "해설참조")]
        self.write_hwpx(pairs, self.body)
        result = self.check()
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["coverage"]["references"], 1)
        self.assertEqual(result["coverage"]["matched"], len(self.records))
        for answer in (None, "해설참조", equation("-6 LEQ t < 9")):
            with self.subTest(answer=answer):
                self.write_hwpx(pairs, self.body[:2] + [("기하 23번", answer)])
                self.assertIn(self.check()["status"], {"fail", "review"})

    def test_changes_to_one_copy_of_a_value_are_detected(self):
        for surface in ("quick", "body"):
            for index, alternate in [(0, "③"), (1, equation("18")), (2, equation("-6 LEQ t < 9"))]:
                with self.subTest(surface=surface, index=index):
                    pairs, body = self.pairs.copy(), self.body.copy()
                    target = pairs if surface == "quick" else body
                    target[index] = (target[index][0], alternate)
                    self.write_hwpx(pairs, body)
                    result = self.check()
                    self.assertEqual(result["status"], "fail", result)

    def test_identities_and_order_are_checked_on_each_surface(self):
        for surface in ("quick", "body"):
            original = self.pairs if surface == "quick" else self.body
            unknown = ("기하 73" + ("번" if surface == "body" else ""), "②")
            variants = {
                "duplicate": original + original[:1],
                "missing": original[1:],
                "extra": original + [unknown],
                "reordered": [original[1], original[0], original[2]],
            }
            for reason, changed in variants.items():
                with self.subTest(surface=surface, reason=reason):
                    self.write_hwpx(changed if surface == "quick" else self.pairs,
                                    changed if surface == "body" else self.body)
                    result = self.check()
                    self.assertEqual(result["status"], "fail", result)

    def test_unreadable_or_absent_answers_cannot_pass(self):
        for pairs, body in [
            (None, self.body),
            (self.pairs, []),
            (self.pairs, self.body[:2] + [("기하 23번", "판독 불가")]),
            ([(label, "") for label, _ in self.pairs], self.body),
        ]:
            with self.subTest(pairs=pairs, body=body):
                self.write_hwpx(pairs, body)
                result = self.check()
                self.assertIn(result["status"], {"fail", "review"}, result)

    def test_ambiguous_reset_cannot_be_resolved_from_position_alone(self):
        pairs = [("7", a) for _, a in self.pairs[:2]] + self.pairs[2:]
        self.write_hwpx(pairs, self.body)
        self.assertIn(self.check()["status"], {"review", "fail"})

    def test_known_text_plus_unreadable_answer_object_cannot_pass(self):
        drawing = ET.Element(HP + "pic", id="900")
        ET.SubElement(drawing, "{http://www.hancom.co.kr/hwpml/2011/core}img", binaryItemIDRef="photo")
        body = [("대수 7번", ("②", drawing)), *self.body[1:]]
        self.write_hwpx(self.pairs, body)
        self.assertIn(self.check()["status"], {"review", "fail"})

    def test_invalid_ledgers_cannot_supply_independent_answers(self):
        self.write_hwpx(self.pairs, self.body)
        for rows in ([], [{"question": 7}], [{"question": True, "answer": "②"}],
                     [self.records[0], self.records[0]]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.check({"questions": rows})

    def test_cli_exit_code_for_solution_only_audit(self):
        self.ledger.write_text(json.dumps({"questions": self.records}), encoding="utf-8")
        command = [sys.executable, "-B", str(Path(__file__).with_name("audit_release.py")),
                   str(self.hwpx), "--kind", "solution", "--expected", str(self.ledger), "--json"]
        for number, wanted in (("②", 0), ("⑤", 1)):
            with self.subTest(number=number):
                self.write_hwpx(self.pairs, [("대수 7번", number), *self.body[1:]])
                run = subprocess.run(command, capture_output=True, text=True, check=False)
                self.assertEqual(run.returncode, wanted, run.stdout + run.stderr)
                phase = json.loads(run.stdout)["checks"]["solution_answers"]
                self.assertEqual(phase["status"], "pass" if wanted == 0 else "fail")

    def test_missing_ledger_and_pdf_have_independent_not_run_statuses(self):
        self.write_hwpx(self.pairs, self.body)
        checks = audit_release(self.hwpx, kind="solution")["checks"]
        self.assertEqual(checks["solution_answers"]["status"], "not_run")
        self.assertEqual(checks["solution_pdf_answers"]["status"], "not_run")
        self.check()
        report = audit_release(self.hwpx, kind="solution", expected=self.ledger)
        self.assertEqual(report["checks"]["solution_pdf_answers"]["status"], "not_run")
        self.assertEqual(report["checks"]["source_inventory"]["status"], "not_run")
        self.assertTrue(report["inputs"]["expected"]["sha256"])


if __name__ == "__main__":
    unittest.main()
