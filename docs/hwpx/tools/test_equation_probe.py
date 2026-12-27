"""Small synthetic HWPX/PDF pairs. No student files or live editor required."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import fitz

from audit_release import audit_release
from equation_print import native_controls, probe_key
from equation_probe import make_probe
from test_package_structure import CONTAINER, HEADER, MANIFEST, PNG


def equation(number, width, script="f LEFT ( 2 RIGHT )", unit=1100):
    return f'''<hp:equation id="{number}" font="HancomEQN" baseUnit="{unit}" version="Equation Version 60">
        <hp:sz width="{width}" height="400"/><hp:pos treatAsChar="1"/>
        <hp:script>{script}</hp:script></hp:equation>'''


def write_hwpx(path, body):
    xml = f'''<hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section"
                      xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
      <hp:p id="0" paraPrIDRef="0"><hp:run charPrIDRef="0">
        <hp:secPr><hp:pagePr><hp:margin/></hp:pagePr></hp:secPr>
        <hp:ctrl><hp:pageNum pos="OUTSIDE_BOTTOM" formatType="DIGIT"/></hp:ctrl>
      </hp:run></hp:p>
      <hp:p id="1" paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>12. 도함수</hp:t></hp:run></hp:p>
      <hp:p id="2" paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>정답 3</hp:t></hp:run></hp:p>
      <hp:p id="3" paraPrIDRef="0"><hp:run charPrIDRef="0">{body}</hp:run></hp:p>
    </hs:sec>'''
    with ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("Contents/header.xml", HEADER)
        z.writestr("Contents/content.hpf", MANIFEST)
        z.writestr("Contents/section0.xml", xml)
        z.writestr("BinData/example.png", PNG)


def write_pdf(path, width, height, last):
    # Simulate the image scale and metadata path used by the Hancom PDF reader.
    data = bytearray([255]) * (width * height)
    for x in (1, 2, 3, 6, last):
        if x < width:
            data[x] = data[x + width] = 0
    with fitz.open() as doc:
        doc.set_metadata({"creator": "HWP synthetic test"})
        page = doc.new_page()
        image = fitz.Pixmap(fitz.csGRAY, width, height, bytes(data), False)
        page.insert_image(fitz.Rect(20, 50, 20 + width, 50 + height), pixmap=image)
        doc.save(path)


class EquationProbeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.input = self.root / "원본.hwpx"
        self.probe = self.root / "여유.hwpx"
        self.pdf = self.root / "원본.pdf"
        self.ref = self.root / "여유.pdf"

    def test_probe_preserves_input_and_covers_nested_formulas_and_traits(self):
        table = f'''<hp:tbl><hp:tr><hp:tc><hp:subList><hp:p><hp:run>
                    {equation(3, 700, unit=1200)}</hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl>'''
        write_hwpx(self.input, equation(1, 800) + equation(2, 900) + table)
        before = self.input.read_bytes()
        self.assertEqual(make_probe(self.input, self.probe), 2)
        originals = native_controls(self.input)[0]
        probes = native_controls(self.probe)[0]
        self.assertEqual(set(map(probe_key, originals)), set(map(probe_key, probes)))
        self.assertEqual(len(probes), 2)
        self.assertTrue(all(w > 9 and h > 4 for w, h in (e["size"] for e in probes)))
        for path in [self.input, self.probe]:
            with self.assertRaises(FileExistsError):
                make_probe(self.input, path)
        self.assertEqual(self.input.read_bytes(), before)

    def test_explicit_page_plan_and_oversized_equation(self):
        write_hwpx(self.input, "".join(equation(i, 47000, str(i)) for i in range(1, 9)))
        self.assertEqual(make_probe(self.input, self.probe), 8)
        pages = native_controls(self.probe)
        self.assertEqual([len(p) for p in pages], [6, 2])
        self.assertGreater(pages[0][0]["size"][0], 470)

    def test_release_signals_hidden_loss_and_uses_maximum_width(self):
        write_hwpx(self.input, equation(1, 800))
        make_probe(self.input, self.probe)
        write_pdf(self.pdf, 8, 4, last=9)
        write_pdf(self.ref, 450, 82, last=9)

        def ink(**options):
            return audit_release(self.input, pdf=self.pdf, kind="solution", **options)["checks"]["equation_ink"]

        self.assertEqual(ink()["status"], "review")
        with self.assertRaisesRegex(ValueError, "--ink-probe"):
            ink(width_probes=[(self.probe, self.ref)])
        result = ink(ink_probe=(self.probe, self.ref))
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["compared_equations"], 1)
        self.assertEqual(result["issues"][0]["question"], 12)
        self.assertEqual(result["issues"][0]["lost_right_pixels"], 2)

        write_hwpx(self.input, equation(1, 1200))
        write_pdf(self.pdf, 12, 4, last=9)
        self.assertEqual(ink(ink_probe=(self.probe, self.ref))["status"], "pass")
        prior = self.root / "이전.pdf"
        write_pdf(prior, 450, 82, last=12)
        report = ink(ink_probe=(self.probe, self.ref), width_probes=[(self.probe, prior)])
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["measurements"][0]["recommended_width_hwp"], 1450)
        self.assertFalse(report["issues"])

    def test_unrelated_prior_measurement_is_not_silently_accepted(self):
        write_hwpx(self.input, equation(1, 1200))
        make_probe(self.input, self.probe)
        write_pdf(self.pdf, 12, 4, last=9)
        write_pdf(self.ref, 450, 82, last=9)
        other = self.root / "다른식.hwpx"
        earlier = self.root / "다른식_측정.hwpx"
        write_hwpx(other, equation(1, 1200, script="x"))
        make_probe(other, earlier)
        with self.assertRaisesRegex(ValueError, "일치하는 수식"):
            audit_release(self.input, pdf=self.pdf, kind="solution", ink_probe=(self.probe, self.ref),
                          width_probes=[(earlier, self.ref)])

    def test_no_equations_does_not_create_empty_probe(self):
        write_hwpx(self.input, "<hp:t>본문</hp:t>")
        with self.assertRaisesRegex(ValueError, "편집 수식"):
            make_probe(self.input, self.probe)
        self.assertFalse(self.probe.exists())
