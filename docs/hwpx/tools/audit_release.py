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

from equation_style import audit_density_case_spacing, audit_parallel_text, equation_findings


PHASE_NAMES = {
    "package": "HWPX 구조",
    "equations": "수식 스크립트",
    "print_provenance": "출력 PDF 식별",
    "print_layout": "PDF 지면",
    "line_flow": "PDF 줄바꿈",
    "view_alignment": "PDF 보기 항목 시작선",
    "table_layout": "PDF 증명 상자와 표 배치",
    "figure_provenance": "내장 그림 출처와 재작도",
    "figure_labels": "그림 표기 배경",
    "figure_geometry": "내장 그래프와 도형의 기하",
    "equation_ink": "PDF 수식 끝 획",
    "choice_fraction_alignment": "PDF 분수 선지 높이",
    "choice_layout": "PDF 선지 배치",
    "score_placement": "PDF 발문과 첫 선지 줄의 배점 배치",
    "equation_prose": "PDF 수식과 조사 연결",
    "proof_followup": "증명 발문 배치",
    "source_inventory": "원본 문항대장 대조",
    "choice_values": "원본 선지 값 대조",
    "solution_answers": "해설 HWPX 문항 번호와 정답 대조",
    "solution_pdf_answers": "출력 PDF 해설 문항 번호와 정답 대조",
    "solution_heading_alignment": "출력 PDF 해설 첫 줄 정답의 오른쪽 정렬",
    "solution_question_spacing": "출력 PDF 해설 문항 사이의 빈 줄",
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
    "repeated_rule_height_drift": "같은 쪽 틀에서 본문 하단선 높이가 달라짐",
    "repeated_rule_height_ambiguous": "같은 쪽 틀에서 본문 하단선 높이 기준을 확인해야 함",
    "equation_particle_gap": "수식 끝 획과 조사의 첫 획 사이가 넓음",
    "equation_particle_wrapped": "조사가 앞줄 끝 수식에서 떨어져 다음 줄을 시작함",
    "view_body_start_misaligned": "보기의 계속 줄이 항목 본문의 시작선에서 벗어남",
    "view_item_start_misaligned": "보기의 같은 열에서 항목 본문의 첫 시작선이 어긋남",
    "printed_page_unreadable": "출력 쪽에서 해설을 판독할 수 없음",
    "printed_reading_regions_unclear": "출력 쪽의 단과 문항 읽기 순서를 확인해야 함",
    "printed_heading_ambiguous": "출력 문항 번호의 소속을 확정할 수 없음",
    "printed_heading_unconfirmed": "출력에서 해당 문항 제목을 확인할 수 없음",
    "printed_heading_unexpected": "대장에 없는 문항이 출력됨",
    "printed_heading_duplicate": "출력에 같은 문항 제목이 중복됨",
    "printed_heading_order": "출력 문항 순서가 대장과 다름",
    "printed_answer_without_heading": "출력 정답에 대응하는 문항 제목을 찾을 수 없음",
    "printed_answer_unconfirmed": "문항에 대응하는 출력 정답을 확인할 수 없음",
    "printed_answer_unreadable": "출력 정답의 문자나 기호를 판독할 수 없음",
    "printed_answer_has_image": "출력 정답에 그림이 있어 확인이 필요함",
    "printed_answer_has_vector": "출력 정답에 선으로 그린 기호가 있어 확인이 필요함",
    "printed_answer_has_offset_text": "출력 정답의 첨자·분수 등 글자의 배치를 확인해야 함",
    "printed_answer_duplicate": "한 문항에 읽을 수 있는 정답이 중복됨",
    "printed_answer_visibility_unconfirmed": "정답 글자가 실제 출력에 보이는지 확인해야 함",
    "printed_heading_visibility_unconfirmed": "문항 제목이 실제 출력에 보이는지 확인해야 함",
    "printed_answer_fragments_detached": "떨어진 출력 문자들을 하나의 정답으로 읽을 수 없음",
    "printed_answer_mismatch": "출력 정답이 원본 대장과 다름",
    "solution_heading_frame_unconfirmed": "해설이 있는 단의 본문 경계를 확인해야 함",
    "solution_heading_page_unreadable": "이 쪽에서 해설 첫 줄을 판독할 수 없음",
    "solution_headings_unconfirmed": "출력 PDF에서 해설 첫 줄을 찾을 수 없음",
    "solution_heading_visibility_unconfirmed": "문항 정보와 정답이 실제 출력에 보이는지 확인해야 함",
    "solution_heading_label_overlap": "왼쪽 문항 정보와 오른쪽 정답이 겹침",
    "solution_heading_column_inset_unconfirmed": "해당 단의 안쪽 여백을 확인해야 함",
    "solution_heading_graphic_answer_unconfirmed": "그림이나 수식으로 인쇄된 답의 끝을 확인해야 함",
    "solution_heading_answer_value_missing": "첫 줄의 정답 표지 뒤에 실제 답이 없음",
    "solution_heading_answer_fragments_detached": "출력에서 답의 글자나 기호가 멀리 떨어져 있음",
    "solution_heading_answer_label_detached": "정답 표지와 실제 답이 한 묶음으로 보이지 않을 만큼 떨어져 있음",
    "solution_heading_offset_answer_unconfirmed": "위아래로 나뉘어 인쇄된 수식의 위치를 확인해야 함",
    "solution_heading_topic_missing": "문항 번호와 정답 사이에 풀이 유형이 없음",
    "solution_heading_count_unconfirmed": "인쇄된 문항 첫 줄의 개수가 원본 대장과 다름",
    "solution_heading_answer_missing": "문항 첫 줄 오른쪽에서 정답을 찾을 수 없음",
    "solution_answer_repeated_below_heading": "첫 줄에 표시한 정답이 별도 줄에 중복됨",
    "solution_answer_on_separate_line": "문항 정보와 정답이 서로 다른 줄에 있음",
    "solution_answer_not_right_aligned": "정답 끝이 해당 단의 본문 오른쪽 끝과 어긋남",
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


def check_hwpx(path, *, kind="exam", native_proofs=None, inventory=None):
    from figure_label_background import audit_figure_labels
    from package_structure import audit_package

    issues, scripts = audit_package(path, kind=kind, native_proofs=native_proofs, inventory=inventory)
    package = check_result([asdict(issue) for issue in issues])
    if scripts is None:
        return {"package": package, "equations": {"status": "not_run"}}
    absolute_counts = {"canonical": 0, "nonconforming": 0, "ambiguous": 0}
    equations = [{"location": f"{section} #{object_id}", "script": script, **finding}
                 for section, object_id, script in scripts
                 for finding in equation_findings(script, absolute_counts=absolute_counts)]
    equations.extend({"location": f"{section} #{object_id}", "message": rule, "script": script}
                     for section, object_id, rule, script in audit_density_case_spacing(path))
    equations.extend({"location": f"{section} p#{paragraph_id}", "message": rule, "script": script}
                     for section, paragraph_id, rule, script in audit_parallel_text(path))
    try:
        errors, reviews, coverage = audit_figure_labels(path)
        labels = check_result(errors, reviews=reviews)
        if labels["status"] == "pass" and not coverage["embedded_assets"]:
            labels["status"] = "not_applicable"
        labels["coverage"] = coverage
    except (OSError, RuntimeError, ValueError, KeyError, ParseError, BadZipFile) as error:
        labels = check_result([{"location": "HWPX", "code": "figure-label-unreadable",
                                "message": f"그림 표기 배경을 검사할 수 없음 ({error})"}])
    equation_check = check_result(equations)
    equation_check["absolute_values"] = absolute_counts
    return {"package": package, "equations": equation_check, "figure_labels": labels}


def require_hwpx(path, *, kind="exam", inventory=None):
    """Require structural, equation and figure checks in builders before release."""
    phases = check_hwpx(path, kind=kind, inventory=inventory)
    messages = []
    for name, result in phases.items():
        for item in result.get("issues", []) + result.get("reviews", []):
            messages.append(f'{PHASE_NAMES[name]} · {item["location"]} · {item["message"]}')
    if messages:
        raise ValueError(f"HWPX 자동 검사 오류 {len(messages)}곳\n" + "\n".join(messages))


def hancom_export(metadata):
    return any(re.search(r"\b(?:hancom(?: pdf)?|haansoft|hwp)\b", (metadata.get(field) or ""), re.I)
               for field in ("creator", "producer"))


def prior_probe_widths(width_probes, current_keys):
    """Use historical prints for sizing only. Never compare pixels across sessions."""
    import fitz

    from equation_print import map_printed_equations, probe_key, probe_widths

    widest = {}
    for hwpx, pdf in width_probes:
        with fitz.open(pdf) as doc:
            if not doc.is_pdf or doc.needs_pass or not len(doc) or not hancom_export(doc.metadata):
                raise ValueError("폭 측정에는 한컴에서 출력한 검수용 PDF가 필요합니다.")
            equations, stats = map_printed_equations(doc, hwpx)
            if not equations or stats["total_equations"] != len(equations):
                raise ValueError("폭 측정본의 편집 수식과 출력 이미지를 모두 대응할 수 없습니다.")
            if current_keys and not any(probe_key(eq) in current_keys for eq in equations):
                raise ValueError(f"이전 측정본 {hwpx}에 최종본과 식·서식이 일치하는 수식이 없습니다.")
            for key, width in probe_widths(doc, equations).items():
                widest[key] = max(widest.get(key, 0), width)
    return widest


def equation_print_results(document, hwpx, ink_probe, *, exam_pages=None, width_probes=()):
    import fitz

    from choice_fraction_alignment import audit_choice_fraction_alignment
    from equation_print import audit_ink, map_printed_equations, probe_key
    from print_equation_prose import audit_equation_prose, audit_wrapped_particles

    equations, coverage = map_printed_equations(document, hwpx, solution=exam_pages is None)
    mapping_reviews = []
    if coverage["unmapped_pages"] or coverage["planned_pages"] != coverage["printed_pages"]:
        pages = ", ".join(map(str, coverage["unmapped_pages"]))
        location = f"{pages}쪽" if pages else "전체"
        mapping_reviews.append({"location": location, "message": "편집 수식과 출력 이미지를 모두 대응할 수 없음"})
    measurements = []
    ink_coverage = {"coverage": coverage, "measurements": measurements}
    if ink_probe is None:
        ink_issues, ink_reviews = audit_ink(document, equations, measurements=measurements)
        if equations:
            ink_reviews.append({"issue": "equation_ink_probe_required",
                                "message": "끝 기호 전체의 누락을 확인하려면 같은 세션의 --ink-probe HWPX PDF를 지정하세요."})
    else:
        probe_hwpx, probe_pdf = ink_probe
        with fitz.open(probe_pdf) as reference:
            if (not reference.is_pdf or reference.needs_pass or not len(reference)
                    or not hancom_export(reference.metadata)):
                raise ValueError("끝 획 대조에는 한컴에서 출력한 검수용 PDF가 필요합니다.")
            probe_equations, probe_coverage = map_printed_equations(reference, probe_hwpx)
            ink_coverage["probe_coverage"] = probe_coverage
            ink_issues, ink_reviews = audit_ink(
                document, equations, probe_document=reference, probe_equations=probe_equations,
                prior_widths=prior_probe_widths(width_probes, {probe_key(eq) for eq in equations}),
                measurements=measurements)
        if (not probe_equations or probe_coverage["unmapped_pages"]
                or probe_coverage["planned_pages"] != probe_coverage["printed_pages"]):
            ink_reviews.append({"message": "검수 사본의 편집 수식과 출력 이미지를 모두 대응할 수 없음"})
    compared = sum(m["compared"] for m in measurements) if ink_probe else 0
    ink_coverage["compared_equations"] = compared
    if ink_probe and compared < len(equations) and not (ink_issues or ink_reviews):
        ink_reviews.append({"issue": "equation_ink_incomplete", "message": "여유본으로 대조하지 못한 수식이 있습니다."})
    alignment_issues = audit_choice_fraction_alignment(document, equations)
    prose_reviews = audit_equation_prose(document, equations)
    phases = {
        "equation_ink": {**check_result(ink_issues, reviews=ink_reviews + mapping_reviews), **ink_coverage},
        "choice_fraction_alignment": {**check_result(alignment_issues, reviews=mapping_reviews), "coverage": coverage},
        "equation_prose": {**check_result(audit_wrapped_particles(document, equations),
                                           reviews=prose_reviews + mapping_reviews), "coverage": coverage},
    }
    if not equations and not mapping_reviews:
        for phase in phases.values():
            if not phase["reviews"]:
                phase["status"] = "not_applicable"
    if exam_pages is not None:
        from choice_layout import audit_choice_layout
        from table_layout import audit_table_layout
        from view_alignment import audit_view_alignment

        issues, measurements = audit_choice_layout(document, equations, exam_pages)
        phases["choice_layout"] = {**check_result(issues, reviews=mapping_reviews), "measurements": measurements}
        if not measurements and not issues and not mapping_reviews:
            phases["choice_layout"]["status"] = "not_applicable"
        phases["view_alignment"] = check_result(audit_view_alignment(document, equations))
        table_issues, table_reviews = audit_table_layout(document, hwpx, equations)
        phases["table_layout"] = check_result(table_issues, reviews=table_reviews)
    return phases


def check_print(path, *, kind, first_folio, full_width_pages, expected=None, native_proofs=None,
                hwpx, ink_probe=None, width_probes=(), solution_questions=None, glyph_map=None):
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
            from manual_wrap import audit_manual_wrap

            phases["solution_heading_alignment"] = {"status": "not_applicable"}
            phases["solution_question_spacing"] = {"status": "not_applicable"}
            manual = [] if provenance_reviews else audit_manual_wrap(document, hwpx, layout["pages"])
            phases["line_flow"] = check_result(audit_line_flow(document), reviews=manual)
            if not provenance_reviews:
                from score_choice_layout import audit_score_choice_layout

                issues, reviews, measured = audit_score_choice_layout(document, layout["pages"])
                phases["score_placement"] = {**check_result(issues, reviews=reviews), "measurements": measured}
            proof = [item for page in document
                     if (item := review_page(page, native_proofs=native_proofs)) is not None]
            needs_review = [dict(item, message="증명 발문이 상자 아래에 들어가는지 한컴에서 확인")
                            for item in proof if item["status"] != KEEP_TWO_COLUMNS]
            phases["proof_followup"] = {**check_result([], reviews=needs_review), "measurements": proof}
        else:
            from solution_heading_alignment import audit_solution_heading_alignment
            from solution_question_spacing import audit_solution_question_spacing

            phases["solution_heading_alignment"] = audit_solution_heading_alignment(
                document, page_layout=layout["pages"], records=solution_questions)
            phases["solution_question_spacing"] = audit_solution_question_spacing(
                document, page_layout=layout["pages"], records=solution_questions)
            phases["line_flow"] = {"status": "not_applicable"}
            phases["score_placement"] = {"status": "not_applicable"}
            phases["proof_followup"] = {"status": "not_applicable"}
            phases["choice_layout"] = {"status": "not_applicable"}
            phases["view_alignment"] = {"status": "not_applicable"}
            phases["table_layout"] = {"status": "not_applicable"}
        if not provenance_reviews:
            phases.update(equation_print_results(document, hwpx, ink_probe, width_probes=width_probes,
                                                 exam_pages=layout["pages"] if kind == "exam" else None))
        if expected is not None:
            from source_compare import compare

            phases["source_inventory"] = compare(document, expected)
        if solution_questions is not None:
            from solution_pdf_answers import compare_pdf_answers

            phases["solution_pdf_answers"] = compare_pdf_answers(
                document, solution_questions, page_layout=layout["pages"], glyph_map=glyph_map)
    return phases


def audit_release(hwpx, *, pdf=None, expected=None, kind="exam", first_folio=1, full_width_pages=(),
                  ink_probe=None, width_probes=(), figure_geometry=None, figure_provenance=None):
    """Return the coverage and findings for the artifacts explicitly supplied."""
    if ink_probe is not None and pdf is None:
        raise ValueError("수식 끝 획 대조에는 --pdf가 필요합니다.")
    if width_probes and not ink_probe:
        raise ValueError("이전 세션의 폭을 반영하려면 최종 세션의 --ink-probe가 필요합니다.")
    inputs = {"hwpx": file_identity(hwpx)}
    native_proofs = {} if pdf is not None and kind == "exam" else None
    source = None
    if expected is not None:
        inputs["expected"] = file_identity(expected)
        source = json.loads(expected.read_text(encoding="utf-8-sig"))
    phases = check_hwpx(hwpx, kind=kind, native_proofs=native_proofs, inventory=source)
    phases.update({name: {"status": "not_run"} for name in PHASE_NAMES if name not in phases})
    if figure_provenance is not None:
        from figure_provenance import audit_figure_provenance

        inputs["figure_provenance"] = file_identity(figure_provenance)
        try:
            issues, reviews, coverage = audit_figure_provenance(hwpx, figure_provenance)
            result = check_result(issues, reviews=reviews)
            if result["status"] == "pass" and not coverage["embedded_assets"]:
                result["status"] = "not_applicable"
            result["coverage"] = coverage
        except (OSError, ValueError, ParseError, BadZipFile) as error:
            result = check_result([], reviews=[{"message": f"그림 출처 대장을 읽을 수 없음 ({error})"}])
        phases["figure_provenance"] = result
    if figure_geometry is not None:
        from figure_geometry import audit_figure_geometry

        inputs["figure_geometry"] = file_identity(figure_geometry)
        try:
            issues, measurements = audit_figure_geometry(hwpx, figure_geometry)
            result = check_result([dict(issue, location=issue["raster"]) for issue in issues])
            result["measurements"] = measurements
        except (OSError, ValueError, TypeError, KeyError, IndexError, ZeroDivisionError, BadZipFile) as error:
            result = check_result([], reviews=[{"message": f"그림 대조 자료를 읽을 수 없음 ({error})"}])
        phases["figure_geometry"] = result
    solution_questions = None
    if expected is not None:
        if kind == "solution":
            from solution_answers import audit_solution_answers, load_solution_questions

            solution_questions = load_solution_questions(source)
            if phases["equations"]["status"] != "not_run":
                phases["solution_answers"] = audit_solution_answers(hwpx, solution_questions)
        elif not isinstance(source, dict) or not {"questions", "choice_values"}.intersection(source):
            raise ValueError("원본대장 JSON에 questions 또는 choice_values를 지정합니다.")
        elif "choice_values" in source:
            from choice_values import compare_choice_values

            try:
                phases["choice_values"] = compare_choice_values(hwpx, source["choice_values"])
            except (OSError, BadZipFile, ParseError, KeyError) as error:
                phases["choice_values"] = check_result(
                    [], reviews=[{"message": f"HWPX 선지를 읽을 수 없음 ({error})"}]
                )
    if pdf is not None:
        inputs["pdf"] = file_identity(pdf)
        glyph_map = None
        has_glyph_proof = solution_questions is not None and "pdf_glyphs" in source
        if has_glyph_proof:
            from solution_pdf_answers import verified_glyph_map

            glyph_map = verified_glyph_map(source["pdf_glyphs"], inputs["pdf"]["sha256"])
        if ink_probe is not None:
            inputs["ink_probe_hwpx"], inputs["ink_probe_pdf"] = map(file_identity, ink_probe)
        if width_probes:
            inputs["width_probes"] = [{"hwpx": file_identity(h), "pdf": file_identity(p)} for h, p in width_probes]
        phases.update(check_print(pdf, kind=kind, first_folio=first_folio,
                                  full_width_pages=full_width_pages,
                                  expected=source if kind == "exam" and source and "questions" in source else None,
                                  solution_questions=solution_questions, glyph_map=glyph_map,
                                  native_proofs=native_proofs, hwpx=hwpx, ink_probe=ink_probe,
                                  width_probes=width_probes))
        if has_glyph_proof and glyph_map is None:
            result = phases["solution_pdf_answers"]
            result["reviews"].append({"code": "pdf_glyph_hash_mismatch",
                                      "message": "다른 PDF의 문자 판독표입니다. 이 출력에서 다시 확인하세요."})
            if result["status"] == "pass":
                result["status"] = "review"
    return {"kind": kind, "inputs": inputs, "checks": phases}


def report_text(report):
    for name, result in report["checks"].items():
        status = STATUS_NAMES[result["status"]]
        findings = result.get("issues", []) + result.get("reviews", [])
        print(f"{PHASE_NAMES[name]} — {status}" + (f" ({len(findings)}건)" if findings else ""))
        if name == "equation_ink" and "compared_equations" in result:
            print(f'  여유본 대조 {result["compared_equations"]}/{result["coverage"]["total_equations"]}개')
        for item in findings:
            location = item.get("location") or (f'{item["page"]}쪽' if "page" in item else "")
            if item.get("equation_id"):
                location += f' 수식 #{item["equation_id"]}'
            number = item.get("question", item.get("number"))
            question = f'{item.get("section") or ""} {number}번'.strip() if number is not None else ""
            code = item.get("code") or item.get("issue")
            message = item.get("message") or PRINT_FINDINGS.get(code, code) or str(item)
            if "recommended_width_hwp" in item:
                message += f' 현재 폭 {item["width_hwp"]}, 권장 폭 {item["recommended_width_hwp"]} 한글 단위'
            evidence = item.get("text") or item.get("script") or ""
            if name in {"solution_answers", "solution_pdf_answers"} and isinstance(item.get("expected"), str):
                observed = item.get("observed")
                if observed is not None:
                    evidence = f'대장 {item["expected"]} / 문서 {observed}'
            print("  " + " · ".join(value for value in (location, question, message, evidence) if value))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hwpx", type=Path, metavar="HWPX")
    parser.add_argument("--pdf", type=Path, help="PDF exported from the final HWPX in Hancom")
    parser.add_argument("--ink-probe", type=Path, nargs=2, metavar=("HWPX", "PDF"),
                        help="Roomier test equations and their Hancom PDF for checking clipped ink")
    parser.add_argument("--width-probe", type=Path, action="append", default=[], nargs=2, metavar=("HWPX", "PDF"),
                        help="Earlier roomy measurement pair for maximum ink widths only (repeatable)")
    parser.add_argument("--expected", type=Path,
                        help="Independent exam inventory or ordered solution question/answer ledger (JSON)")
    parser.add_argument("--figure-provenance", type=Path,
                        help="Complete inventory of embedded figures and their source and redraw records")
    parser.add_argument("--figure-geometry", type=Path,
                        help="Independently solved curves and diagram geometry to compare with embedded images")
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
                               first_folio=args.first_folio, full_width_pages=args.full_width_page,
                               ink_probe=args.ink_probe, width_probes=args.width_probe,
                               figure_geometry=args.figure_geometry,
                               figure_provenance=args.figure_provenance)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        report_text(result)
    return int(any(check["status"] in BLOCKING for check in result["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
