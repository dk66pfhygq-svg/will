#!/usr/bin/env python3
"""Collect WebHWP screen, print and reopen evidence on disposable copies.

Run separately from audit_release.py. Only the editor bootstrap is online.
A successful run still requires visual comparison with the source.
"""

import argparse
from base64 import b64decode
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

from audit_release import hancom_export
from package_structure import PAR, package_parts, read_xml


# The official HWP SDK live demo embeds this same-origin editor. Opening
# the control directly keeps unrelated demo UI and analytics out of the session.
URL = "https://livedemo.sdk.hancom.com/wasm/webhwpctrl/hwpctrl.html"
READY = """() => {
    const e = document.querySelector('#hwpctrl_frame')?.contentWindow;
    return e?.hwpInitialized && e?.sdkInitialized && Boolean(window.HwpCtrlApp?.hwpCtrlImpl)
        && typeof e.HwpApp?.document?.getPath === 'function'
        && typeof e.readFileWasm === 'function' && typeof e.fileopen === 'function'
        && typeof e.HwpApp.document.saveAs === 'function';
}"""
OFFLINE = """() => navigator.onLine === false &&
    document.querySelector('#hwpctrl_frame')?.contentWindow?.navigator.onLine === false"""
CURRENT = "document.querySelector('#hwpctrl_frame')?.contentWindow?.HwpApp?.document?.getPath?.() || ''"
EXPORT = """async name => {
    const frame = document.querySelector('#hwpctrl_frame').contentWindow;
    const doc = frame.HwpApp.document;
    const path = doc.getPath();
    const dest = path.slice(0, path.lastIndexOf('/') + 1) + name;
    const format = name.endsWith('.pdf') ? 'PDFA' : 'HWPX';
    if (!await doc.saveAs(dest, format, "")) return null;
    const data = frame.readFileWasm(dest);
    if (!data?.length) return null;
    let text = '';
    for (let i = 0; i < data.length; i += 16384)
        text += String.fromCharCode(...data.subarray(i, i + 16384));
    return btoa(text);
}"""
REPLACE = """([find, replacement]) => {
    const h = HwpCtrlApp.hwpCtrlImpl;
    function run(name, items) {
        const action = h.CreateAction(name), params = action.CreateSet();
        action.GetDefault(params);
        for (const [key, value] of Object.entries(items)) params.SetItem(key, value);
        return action.Execute(params);
    }
    h.Run("MoveDocBegin");
    return run("RepeatFind", {FindString:find, IgnoreMessage:1, Direction:0})
        && run("InsertText", {Text:replacement});
}"""
EQUATION = """replacement => {
    let eq = HwpCtrlApp.hwpCtrlImpl.HeadCtrl;
    while (eq && eq.CtrlID !== "eqed") eq = eq.Next;
    if (!eq) return null;
    if (replacement !== null) {
        const props = eq.Properties;
        props.SetItem("String", replacement);
        eq.Properties = props;
    }
    return eq.Properties.Item("String");
}"""
BODY_MARK, CELL_MARK, FORMULA = "검수본문", "검수칸", "2471 + 503"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def contents(path):
    """Read only the declared body sections, including nested table cells."""
    issues = []
    with ZipFile(path) as book:
        xml = read_xml(book, issues)
        parts = package_parts(set(book.namelist()), xml, issues)
        if issues or not parts:
            raise ValueError(f"HWPX 본문 구조를 확인하세요. {issues[:2]}")
        sections = [xml[name] for name in parts[2]]
    texts = [n.text.strip() for s in sections for n in s.iter(PAR + "t") if n.text and n.text.strip()]
    tables = [t for s in sections for t in s.iter(PAR + "tbl")]
    cells = [n.text.strip() for t in tables for n in t.findall(
        f"./{PAR}tr/{PAR}tc/{PAR}subList/{PAR}p/{PAR}run/{PAR}t") if n.text and n.text.strip()]
    equations = [n.findtext(PAR + "script", "") for s in sections for n in s.iter(PAR + "equation")]
    return texts, cells, len(tables), equations


def samples(content, body, cell):
    texts, cells, table_count, equations = content
    if any(mark in text for mark in (BODY_MARK, CELL_MARK) for text in texts) or FORMULA in equations:
        raise ValueError("검수용 표기가 이미 있는 문서입니다. 납품 원본을 확인하세요.")
    if not body:
        candidates = (m.group().strip() for text in texts if not re.search(r"\d+번\s", text)
                      for m in re.finditer(r"[가-힣][가-힣 ]{8,23}", text))
        body = next((t for t in candidates if sum(t in text for text in texts) == 1), None)
    if not body or sum(t.count(body) for t in texts) != 1:
        raise ValueError("본문에서 한 번만 나오는 짧은 구절을 --body로 지정하세요.")
    if table_count and not cell:
        cell = next((t for t in cells if re.fullmatch("[①②③④⑤]", t)), None)
    if (table_count or cell) and (not cell or cell in body or not any(cell in t for t in cells)):
        raise ValueError("본문과 구별되는 표 셀의 글자를 --cell로 지정하세요.")
    return body, cell


def start_editor(browser, report, timeout):
    context = browser.new_context(viewport={"width": 1540, "height": 1800}, service_workers="block")
    context.route_web_socket("**/*", lambda ws: ws.close())
    page = context.new_page()
    report["stage"] = "sdk_load"
    try:
        response = page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    except Exception as error:
        if "ERR_TUNNEL_CONNECTION_FAILED" in str(error):
            report["connection_hint"] = "SDK 연결 실패. 공식 Live Demo의 편집기 주소와 프록시 CONNECT 응답을 확인하세요."
        raise
    report["sdk_http_status"] = response.status if response else None
    if not response or not response.ok or page.url != URL:
        raise RuntimeError("웹한글 SDK 편집기 주소 변경 또는 응답 오류. 사본을 열지 않았습니다.")
    report["stage"] = "sdk_ready"
    page.wait_for_function(READY, timeout=timeout * 1000)
    report["stage"] = "offline"
    context.set_offline(True)
    context.route("**/*", lambda route: route.abort())
    page.wait_for_function(OFFLINE, timeout=10000)
    report["offline_before_open"] = True
    return page


def open_copy(page, path, name):
    if page.url != URL or page.evaluate(OFFLINE) is not True:
        raise RuntimeError("오프라인 상태를 확인할 수 없어 사본을 열지 않았습니다.")
    previous = page.evaluate(CURRENT)
    # The current SDK accepts a browser File in the embedded control.
    # No form submission, server conversion or network access is involved.
    page.evaluate("""() => {
        const input = document.createElement("input");
        input.type = "file";
        input.id = "offline-copy";
        input.hidden = true;
        document.body.append(input);
    }""")
    upload = page.locator("input#offline-copy")
    upload.set_input_files(
        {"name": name, "mimeType": "application/hwp+zip", "buffer": path.read_bytes()})
    upload.evaluate("""input => {
        const frame = document.querySelector('#hwpctrl_frame').contentWindow;
        if (navigator.onLine || frame.navigator.onLine) throw Error('offline required');
        const file = input.files[0];
        input.remove();
        return frame.fileopen(file);
    }""")
    # The demo assigns each open a new directory and its own filename.
    page.wait_for_function(f"last => ({CURRENT}) !== last && ({CURRENT}).toLowerCase().endsWith('.hwpx')",
                           arg=previous, timeout=45000)


def export(page, dest):
    data = page.evaluate(EXPORT, dest.name)
    if not data:
        raise ValueError(f"웹한글에서 {dest.name}을 저장하지 못했습니다.")
    dest.write_bytes(b64decode(data, validate=True))


def print_pages(path):
    import fitz

    with fitz.open(path) as pdf:
        if not pdf.is_pdf or not len(pdf) or not hancom_export(pdf.metadata):
            raise ValueError(f"{path.name}의 한컴 출력 정보와 쪽수를 확인하세요.")
        return [{"size": list(page.rect), "pixels": sha256(page.get_pixmap().samples).hexdigest()}
                for page in pdf]


def capture_pages(page, folder, count, report):
    folder.mkdir()
    report["screens"] = []
    for n in range(1, count + 1):
        action = "MoveDocBegin" if n == 1 else "MovePageDown"
        page.evaluate("name => { HwpCtrlApp.hwpCtrlImpl.Run(name); }", action)
        page.wait_for_function(r"""([number, count]) => {
            const frame = document.querySelector('#hwpctrl_frame').contentWindow;
            const status = frame.document.body.innerText.match(/(\d+)\s*\/\s*(\d+)\s*쪽/);
            return status && Number(status[1]) === number && Number(status[2]) === count;
        }""", arg=[n, count], timeout=10000)
        page.wait_for_timeout(350)  # let the editor finish painting after moving
        name = f"page-{n:03d}.png"
        page.screenshot(path=folder / name)
        report["screens"].append(name)


def verify_edits(path, pdf_path, equations, cell):
    import fitz

    texts, cells, _, scripts = contents(path)
    if not any(BODY_MARK in t for t in texts) or (cell and not any(CELL_MARK in t for t in cells)):
        raise ValueError("본문 또는 표 셀의 변경을 저장 사본에서 확인할 수 없습니다.")
    if len(equations) != len(scripts) or (equations and scripts.count(FORMULA) != 1):
        raise ValueError("저장 사본에서 수식 개수와 편집한 수식을 확인하세요.")
    with fitz.open(pdf_path) as pdf:
        pages = [re.sub(r"\s+", "", p.get_text()) for p in pdf]
    found = {mark: [i for i, t in enumerate(pages, start=1) if mark in t]
             for mark in ([BODY_MARK, CELL_MARK] if cell else [BODY_MARK])}
    if not all(found.values()):
        raise ValueError("재열기 PDF에서 편집한 글자의 위치를 확인하세요.")
    return found


def collect(page, args, report):
    src, out = args.hwpx, args.out
    if args.ink_probe:
        report["stage"] = "ink_probe"
        report["ink_probe_sha256"] = digest(args.ink_probe)
        contents(args.ink_probe)
        open_copy(page, args.ink_probe, "ink-probe.hwpx")
        export(page, out / "ink-probe.pdf")
        report["ink_probe_pages"] = len(print_pages(out / "ink-probe.pdf"))
    report["stage"] = "open"
    open_copy(page, src, "source.hwpx")
    count = page.evaluate("HwpCtrlApp.hwpCtrlImpl.PageCount")
    report["editor_pages"] = count
    report["stage"] = "print"
    export(page, out / "original.pdf")
    baseline = print_pages(out / "original.pdf")
    report["pdf_pages"] = len(baseline)
    if count != len(baseline):
        raise ValueError("편집기와 한컴 출력의 쪽수가 다릅니다.")
    report["stage"] = "screens"
    capture_pages(page, out / "screens", count, report)

    report["stage"] = "resave"
    saved = out / "resaved.hwpx"
    export(page, saved)
    contents(saved)
    report["stage"] = "reopen"
    open_copy(page, saved, "reopen.hwpx")
    export(page, out / "reopened.pdf")
    comparison = print_pages(out / "reopened.pdf")
    report["reopened_pages"] = len(comparison)
    report["matching_prints"] = baseline == comparison

    report["stage"] = "edit"
    doc = contents(src)
    body, cell = samples(doc, args.body, args.cell)
    equations = doc[3]
    open_copy(page, src, "edit-copy.hwpx")
    for anchor, mark in ((body, BODY_MARK), (cell, CELL_MARK)):
        if anchor and not page.evaluate(REPLACE, [anchor, mark]):
            raise ValueError(f"{mark} 편집에 실패했습니다. --body와 --cell을 확인하세요.")
    if equations and page.evaluate(EQUATION, FORMULA) != FORMULA:
        raise ValueError("대표 수식의 내용을 변경하지 못했습니다.")
    edited = out / "edited.hwpx"
    export(page, edited)
    report["stage"] = "edit_reopen"
    open_copy(page, edited, "edit-reopen.hwpx")
    if equations and page.evaluate(EQUATION, None) != FORMULA:
        raise ValueError("재열기 후 수식의 변경이 유지되지 않았습니다.")
    export(page, out / "edited.pdf")
    page.screenshot(path=out / "edited.png")
    report["edited_marks"] = verify_edits(edited, out / "edited.pdf", equations, cell)
    report["edits"] = {"body": body, "cell": cell or "해당 없음",
                       "equation": FORMULA if equations else "해당 없음"}
    if not report["matching_prints"]:
        raise ValueError("변경 없이 다시 저장한 사본의 출력이 다릅니다. 두 PDF를 대조하세요.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("hwpx", type=Path, nargs="?")
    group.add_argument("--probe", action="store_true", help="문서 없이 SDK와 오프라인 전환 확인")
    parser.add_argument("--out", type=Path, help="검수 결과를 담을 새 디렉터리")
    parser.add_argument("--body", help="편집 시험용 본문 구절")
    parser.add_argument("--cell", help="편집 시험용 표 셀 글자")
    parser.add_argument("--ink-probe", type=Path, help="같은 세션에서 출력할 여유 폭·높이 수식 검수용 HWPX")
    parser.add_argument("--chromium", help="설치된 Chromium 실행 파일 경로")
    parser.add_argument("--timeout", type=int, default=480, help="SDK 초기화 대기 한도(초)")
    args = parser.parse_args()
    if args.probe and (args.body or args.cell or args.ink_probe):
        parser.error("--probe는 문서를 열지 않습니다. 문서 옵션을 제외하세요.")
    if args.ink_probe and (not args.ink_probe.is_file() or args.ink_probe.suffix.lower() != ".hwpx"
                           or args.ink_probe.samefile(args.hwpx)):
        parser.error("--ink-probe에는 최종본과 별개의 HWPX 사본이 필요합니다.")
    if not args.probe and (not args.out or not args.hwpx.is_file() or args.hwpx.suffix.lower() != ".hwpx"):
        parser.error("검수할 .hwpx 파일과 --out 새경로를 지정하세요.")
    if args.out:
        if args.out.exists():
            parser.error("이전 검수 증거를 보존하려면 새 --out 경로를 지정하세요.")
        args.out.mkdir(parents=True)
    report = {"stage": "dependencies", "time": datetime.now(timezone.utc).isoformat(),
              "url": URL, "native_hancom_verified": False, "visual_review": "미실시"}
    try:
        from playwright.sync_api import sync_playwright

        report["pymupdf"] = version("PyMuPDF")
        if args.hwpx:
            report["stage"] = "input"
            report["sha256"] = digest(args.hwpx)
            contents(args.hwpx)
        report["playwright"] = version("playwright")
        report["stage"] = "chromium"
        with sync_playwright() as pw:
            executable = args.chromium or shutil.which("chromium") or shutil.which("chromium-browser")
            browser = pw.chromium.launch(headless=True, executable_path=executable)
            try:
                report["chromium"] = browser.version
                page = start_editor(browser, report, args.timeout)
                report["webhwp"] = page.evaluate("HwpCtrlApp.hwpCtrlImpl.Version")
                if args.hwpx:
                    collect(page, args, report)
                report["stage"] = "probe_ready" if args.probe else "evidence_ready"
            finally:
                browser.close()
    except Exception as exc:
        report["error"] = f"{type(exc).__name__} {exc}"[:700]
    if args.hwpx and "sha256" in report:
        report["source_unchanged"] = args.hwpx.is_file() and digest(args.hwpx) == report["sha256"]
        if not report["source_unchanged"]:
            report["error"] = "입력 파일이 바뀌었습니다. 해당 파일로 다시 검사하세요."
    if args.out:
        report["files"] = {str(p.relative_to(args.out)): digest(p) for p in args.out.rglob("*") if p.is_file()}
        (args.out / "evidence.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, ensure_ascii=False))
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
