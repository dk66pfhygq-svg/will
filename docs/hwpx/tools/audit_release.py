#!/usr/bin/env python3
"""Run HWPX package and optional Hancom print checks against the typesetting standard."""

import argparse
from dataclasses import asdict
from hashlib import file_digest
import json
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from equation_style import equation_issues


PHASE_NAMES = {
    "package": "HWPX 구조",
    "equations": "수식 스크립트",
    "print_provenance": "출력 PDF 식별",
    "print_layout": "PDF 지면",
    "line_flow": "PDF 줄바꿈",
    "proof_followup": "증명 발문 배치",
    "source_inventory": "원본 문항대장 대조",
    "choice_values": "원본 선지 값 대조",
}
STATUS_NAMES = {"pass": "표시 사항 없음", "fail": "실패", "review": "검토 필요",
                "not_run": "미실시", "not_applicable": "해당 없음"}
BLOCKING = {"fail", "review"}
PRINT_FINDINGS = {
    "split_score": "배점이 다른 줄로 갈라짐",
    "isolated_score": "배점만 한 줄에 남음",
    "orphan_condition_opener": "줄 끝에 조건 도입부만 남음",
    "short_ending": "짧은 발문 끝부분이 홀로 남음",
    "exam_full_width_forbidden": "문제지에 전폭 배치를 사용할 수 없음",
    "center_rule_missing": "문제지의 중앙 세로선이 빠짐",
    "body_crosses_divider": "문항 본문이나 개체가 두 단을 가로지름",
}


def check_result(issues, *, reviews=()):
    return {
        "status": "fail" if issues else "review" if reviews else "pass",
        "issues": issues,
        "reviews": list(reviews),
    }


def file_identity(path):
    with path.open("rb") as handle:
        return {"path": str(path), "sha256": file_digest(handle, "sha256").hexdigest()}


def check_hwpx(path, *, kind="exam", native_proofs=None):
    from package_structure import audit_package

    issues, scripts = audit_package(path, kind=kind, native_proofs=native_proofs)
    package = check_result([asdict(issue) for issue in issues])
    if scripts is None:
        return {"package": package, "equations": {"status": "not_run"}}
    equations = [{"location": f"{section} #{object_id}", "message": rule, "script": script}
                 for section, object_id, script in scripts for rule in equation_issues(script)]
    return {"package": package, "equations": check_result(equations)}


def require_hwpx(path, *, kind="exam"):
    """Require the same structural and equation checks in builders before release."""
    phases = check_hwpx(path, kind=kind)
    messages = []
    for name, result in phases.items():
        for item in result.get("issues", []):
            messages.append(f'{PHASE_NAMES[name]} · {item["location"]} · {item["message"]}')
    if messages:
        raise ValueError(f"HWPX 자동 검사 오류 {len(messages)}곳\n" + "\n".join(messages))


def hancom_export(metadata):
    return any(re.search(r"\b(?:hancom(?: pdf)?|haansoft|hwp)\b", (metadata.get(field) or ""), re.I)
               for field in ("creator", "producer"))


def check_print(path, *, kind, first_folio, full_width_pages, expected=None, native_proofs=None):
    try:
        import fitz
    except ImportError as error:
        raise ValueError("출력 PDF 검사는 PyMuPDF가 필요합니다.") from error

    from native_layout import audit_document
    from print_line_flow import audit_line_flow
    from proof_followup import KEEP_TWO_COLUMNS, review_page

    with fitz.open(path) as document:
        if not document.is_pdf or document.needs_pass or len(document) == 0:
            raise ValueError(f"열 수 있는 출력 PDF가 필요합니다 ({path})")
        metadata = {field: document.metadata.get(field) for field in ("creator", "producer")}
        provenance_reviews = []
        if not hancom_export(metadata):
            provenance_reviews.append({"message": "PDF 메타데이터에 한컴 출력 정보가 없음"})
        phases = {"print_provenance": {**check_result([], reviews=provenance_reviews), **metadata}}
        layout = audit_document(document, kind=kind, first_folio=first_folio,
                                full_width_pages=full_width_pages)
        phases["print_layout"] = {**layout, **check_result(layout["issues"], reviews=layout["reviews"])}
        if kind == "exam":
            phases["line_flow"] = check_result(audit_line_flow(document))
            proof = [item for page in document
                     if (item := review_page(page, native_proofs=native_proofs)) is not None]
            needs_review = [dict(item, message="증명 발문이 상자 아래에 들어가는지 한컴에서 확인")
                            for item in proof if item["status"] != KEEP_TWO_COLUMNS]
            phases["proof_followup"] = {**check_result([], reviews=needs_review), "measurements": proof}
        else:
            phases["line_flow"] = {"status": "not_applicable"}
            phases["proof_followup"] = {"status": "not_applicable"}
        if expected is not None:
            from source_compare import compare

            phases["source_inventory"] = compare(document, expected)
    return phases


def audit_release(hwpx, *, pdf=None, expected=None, kind="exam", first_folio=1, full_width_pages=()):
    """Return the coverage and findings for the artifacts explicitly supplied."""
    if expected is not None and kind != "exam":
        raise ValueError("원본 문항대장 대조는 문제지에 적용합니다.")
    inputs = {"hwpx": file_identity(hwpx)}
    native_proofs = {} if pdf is not None and kind == "exam" else None
    phases = check_hwpx(hwpx, kind=kind, native_proofs=native_proofs)
    phases.update({name: {"status": "not_run"} for name in PHASE_NAMES if name not in phases})
    source = None
    if expected is not None:
        inputs["expected"] = file_identity(expected)
        source = json.loads(expected.read_text(encoding="utf-8-sig"))
        if not isinstance(source, dict) or not {"questions", "choice_values"}.intersection(source):
            raise ValueError("원본대장 JSON에 questions 또는 choice_values를 지정합니다.")
        if "choice_values" in source:
            from choice_values import compare_choice_values

            try:
                phases["choice_values"] = compare_choice_values(hwpx, source["choice_values"])
            except (OSError, BadZipFile, ParseError, KeyError) as error:
                phases["choice_values"] = check_result(
                    [], reviews=[{"message": f"HWPX 선지를 읽을 수 없음 ({error})"}]
                )
    if pdf is not None:
        inputs["pdf"] = file_identity(pdf)
        phases.update(check_print(pdf, kind=kind, first_folio=first_folio,
                                  full_width_pages=full_width_pages,
                                  expected=source if source and "questions" in source else None,
                                  native_proofs=native_proofs))
    return {"kind": kind, "inputs": inputs, "checks": phases}


def report_text(report):
    for name, result in report["checks"].items():
        status = STATUS_NAMES[result["status"]]
        findings = result.get("issues", []) + result.get("reviews", [])
        print(f"{PHASE_NAMES[name]} — {status}" + (f" ({len(findings)}건)" if findings else ""))
        for item in findings:
            location = item.get("location") or (f'{item["page"]}쪽' if "page" in item else "")
            question = f'{item["question"]}번' if item.get("question") is not None else ""
            code = item.get("code") or item.get("issue")
            message = item.get("message") or PRINT_FINDINGS.get(code, code) or str(item)
            evidence = item.get("text") or item.get("script") or ""
            print("  " + " · ".join(value for value in (location, question, message, evidence) if value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hwpx", type=Path, metavar="HWPX")
    parser.add_argument("--pdf", type=Path, help="PDF exported from the final HWPX in Hancom")
    parser.add_argument("--expected", type=Path, help="Independent question inventory JSON")
    parser.add_argument("--kind", choices=("exam", "solution"), default="exam")
    parser.add_argument("--first-folio", type=int, default=1)
    parser.add_argument("--full-width-page", type=int, action="append", default=[],
                        help="Physical page explicitly approved for full width in a solution PDF")
    parser.add_argument("--json", action="store_true", help="Include input hashes and measurements")
    args = parser.parse_args()
    if args.first_folio < 1 or any(page < 1 for page in args.full_width_page):
        parser.error("쪽 번호는 양의 정수로 지정합니다.")
    if args.pdf is None and (args.first_folio != 1 or args.full_width_page):
        parser.error("쪽 배치 옵션에는 --pdf가 필요합니다.")
    try:
        result = audit_release(args.hwpx, pdf=args.pdf, expected=args.expected, kind=args.kind,
                               first_folio=args.first_folio, full_width_pages=args.full_width_page)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        report_text(result)
    return int(any(check["status"] in BLOCKING for check in result["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
