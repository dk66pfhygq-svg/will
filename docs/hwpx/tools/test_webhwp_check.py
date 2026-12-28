"""Offline unit tests. Only an explicit webhwp_check.py run launches Chromium."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from test_package_structure import CONTAINER, HEADER, MANIFEST, PNG, SECTION
import webhwp_check as web


class WebHwpTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.input = self.root / "검수.hwpx"
        with ZipFile(self.input, "w") as z:
            z.writestr("mimetype", "application/hwp+zip")
            z.writestr("META-INF/container.xml", CONTAINER)
            z.writestr("Contents/header.xml", HEADER)
            z.writestr("Contents/content.hpf", MANIFEST)
            z.writestr("Contents/section0.xml", SECTION)
            z.writestr("BinData/example.png", PNG)

    def test_editor_is_ready_and_offline_before_any_document(self):
        browser = MagicMock()
        ctx = browser.new_context.return_value
        page = ctx.new_page.return_value
        page.url = web.URL
        order = []
        page.wait_for_function.side_effect = lambda js, **kw: order.append(js)
        ctx.set_offline.side_effect = lambda state: order.append(state)
        report = {}
        web.start_editor(browser, report, 30)
        self.assertEqual(order, [web.READY, True, web.OFFLINE])
        self.assertTrue(report["offline_before_open"])
        page.locator.assert_not_called()

    def test_no_document_if_online_or_elsewhere(self):
        for url, online in ((web.URL, True), ("https://example.org", False)):
            with self.subTest(url=url, online=online):
                page = MagicMock(url=url)
                page.evaluate.return_value = not online
                with self.assertRaises(RuntimeError):
                    web.open_copy(page, self.input, "temporary.hwpx")
                page.locator.assert_not_called()

    def test_copy_is_byte_identical_and_given_disposable_name(self):
        page = MagicMock(url=web.URL)
        page.evaluate.side_effect = [True, "prior", None]
        web.open_copy(page, self.input, "copy.hwpx")
        data = page.locator.return_value.set_input_files.call_args.args[0]
        self.assertEqual(data["buffer"], self.input.read_bytes())
        self.assertEqual(data["name"], "copy.hwpx")
        page.locator.assert_called_once_with("input#offline-copy")
        self.assertIn("frame.fileopen(file)", page.locator.return_value.evaluate.call_args.args[0])

    def test_http_error_redirect_and_tunnel_stop_before_open(self):
        for redirect, failure in ((False, False), (True, False), (False, True)):
            browser = MagicMock()
            ctx = browser.new_context.return_value
            page = ctx.new_page.return_value
            page.url = "https://example.org" if redirect else web.URL
            page.goto.return_value.ok = redirect
            if failure:
                page.goto.side_effect = RuntimeError("net::ERR_TUNNEL_CONNECTION_FAILED")
            report = {}
            with self.assertRaises(RuntimeError):
                web.start_editor(browser, report, 30)
            self.assertEqual(report["stage"], "sdk_load")
            self.assertEqual("connection_hint" in report, failure)
            ctx.set_offline.assert_not_called()
            page.locator.assert_not_called()

    def test_body_and_cell_need_distinct_targets(self):
        data = web.contents(self.input)
        self.assertEqual(web.samples(data, "물음", "보기"), ("물음", "보기"))
        for body, cell in (("물음", "물음"), ("다른 문서", "보기"), ("물음", None)):
            with self.assertRaises(ValueError):
                web.samples(data, body, cell)

    def test_automatic_samples_skip_headings_and_existing_markers(self):
        body = "서로 다른 두 직선을 그린다"
        sample = (["선택형 1번  각뿔대의 특징", body, "①"], ["①"], 1, [])
        self.assertEqual(web.samples(sample, None, None), (body, "①"))
        self.assertEqual(web.samples(([body], [], 0, []), None, None), (body, None))
        with self.assertRaises(ValueError):
            web.samples(([body, web.BODY_MARK], [], 0, []), None, None)

    def test_preexisting_evidence_is_never_overwritten(self):
        proof = self.root / "evidence.json"
        proof.write_text("previous")
        with patch.object(sys, "argv", ["webhwp_check.py", str(self.input), "--out", str(self.root)]), \
                patch("sys.stderr"), self.assertRaises(SystemExit):
            web.main()
        self.assertEqual(proof.read_text(), "previous")

    def test_probe_does_not_open_a_document_or_certify_the_result(self):
        out = self.root / "probe"
        engine = MagicMock()
        with patch.dict(sys.modules, {"playwright.sync_api": engine}), \
                patch.object(sys, "argv", ["webhwp_check.py", "--probe", "--out", str(out)]), \
                patch.object(web, "version", return_value="1"), patch.object(web, "collect") as collect, \
                patch.object(web, "start_editor") as start, patch("builtins.print"):
            start.return_value.evaluate.return_value = "test"
            engine.sync_playwright.return_value.__enter__.return_value.chromium.launch.return_value.version = "test"
            self.assertEqual(web.main(), 0)
        report = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(report["stage"], "probe_ready")
        self.assertFalse(report["native_hancom_verified"])
        collect.assert_not_called()
