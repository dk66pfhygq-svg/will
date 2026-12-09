"""Check source evidence against the image assets actually used by an HWPX."""

from dataclasses import asdict
from hashlib import file_digest
import json
import re
from zipfile import ZipFile

from package_structure import CORE, PAR, location, package_parts, read_xml


SOURCE_TYPES = {"camera", "non_camera", "unknown"}
TREATMENTS = {"retained", "edited", "redrawn"}
SHA256 = re.compile(r"[0-9a-fA-F]{64}")


def finding(code, location, message):
    return {"code": code, "location": location, "message": message}


def text_present(value):
    return isinstance(value, str) and bool(value.strip())


def is_sha256(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def embedded_figures(archive):
    """Resolve actual image references through the package's container and manifest."""
    package_issues = []
    xml = read_xml(archive, package_issues)
    parts = package_parts(set(archive.namelist()), xml, package_issues) if xml else None
    if package_issues:
        return {}, [asdict(issue) for issue in package_issues]
    if parts is None:
        return {}, [finding("figure-package", "HWPX", "그림 참조를 찾을 본문 패키지가 없습니다.")]

    items, header, sections = parts
    assets, issues = {}, []
    for part in [header, *sections]:
        root = xml[part]
        pictures = {image: picture for picture in root.iter(f"{PAR}pic")
                    for image in picture.iter(f"{CORE}img")}
        for image in root.iter(f"{CORE}img"):
            place = location(part, pictures.get(image, image))
            binary_id = image.get("binaryItemIDRef")
            if binary_id in assets:
                assets[binary_id]["locations"].append(place)
                continue
            item, member = items.get(binary_id, (None, None))
            if (not member or not item.get("media-type", "").lower().startswith("image/")
                    or item.get("isEmbeded", item.get("isEmbedded")) not in {"1", "true"}):
                issues.append(finding("figure-unresolved-reference", place,
                                      f"그림 ID {binary_id!r}에 대응하는 내장 그림을 찾을 수 없습니다."))
                continue
            with archive.open(member) as stream:
                digest = file_digest(stream, "sha256").hexdigest()
            assets[binary_id] = {"member": member, "sha256": digest, "locations": [place]}
    return assets, issues


def declared_figures(proof):
    ledger = json.loads(proof.read_text(encoding="utf-8-sig"))
    if not isinstance(ledger, dict) or not isinstance(ledger.get("figures"), list):
        raise ValueError("그림 출처 대장에 figures 목록을 지정하세요.")
    records = {}
    for entry in ledger["figures"]:
        if not isinstance(entry, dict) or not text_present(entry.get("binary_id")):
            raise ValueError("그림 출처 대장의 모든 항목에 binary_id를 지정하세요.")
        binary_id = entry["binary_id"]
        if binary_id in records:
            raise ValueError(f"그림 출처 대장에 ID {binary_id!r}가 중복됩니다.")
        records[binary_id] = entry
    return records


def check_source(record, digest, place, issues, reviews):
    source_type, treatment = record.get("source_type"), record.get("treatment")
    if not text_present(source_type) or source_type not in SOURCE_TYPES or source_type == "unknown":
        reviews.append(finding("figure-source-unknown", place, "원본을 촬영했는지 출처를 확인하세요."))
        return False
    if not text_present(record.get("source")):
        reviews.append(finding("figure-source-evidence-missing", place, "원본과 그림 위치를 확인할 기록이 필요합니다."))
    if not text_present(treatment) or treatment not in TREATMENTS:
        reviews.append(finding("figure-treatment-unknown", place, "그림에 적용한 처리 방법을 기록하세요."))
    if source_type != "camera":
        return False
    if treatment in ("retained", "edited"):
        issues.append(finding("figure-camera-not-redrawn", place, "촬영 원본의 그림은 다시 그려야 합니다."))
    elif treatment == "redrawn" and not text_present(record.get("redraw")):
        reviews.append(finding("figure-redraw-evidence-missing", place, "재작도 기록이나 편집 원본을 확인하세요."))
    source_digest = record.get("source_sha256")
    if source_digest is None:
        return False
    if not is_sha256(source_digest):
        reviews.append(finding("figure-source-digest-invalid", place, "촬영 원본의 SHA-256을 확인하세요."))
        return False
    if source_digest.lower() == digest:
        issues.append(finding("figure-camera-original-reused", place, "촬영 원본과 내장 그림이 같은 파일입니다."))
    return True


def audit_figure_provenance(hwpx, proof):
    """Match documented source and drawing evidence to saved assets by SHA-256."""
    records = declared_figures(proof)
    with ZipFile(hwpx) as archive:
        assets, issues = embedded_figures(archive)
    reviews = []
    matched_assets, camera_assets, camera_source_hashes = 0, 0, 0
    for binary_id, asset in assets.items():
        member, digest = asset["member"], asset["sha256"]
        place = f'{asset["locations"][0]} ({member}, {binary_id})'
        record = records.get(binary_id)
        if record is None:
            reviews.append(finding("figure-provenance-missing", place, "내장 그림의 출처 대장 항목이 없습니다."))
            continue
        if record.get("member") != member:
            issues.append(finding("figure-member-mismatch", place,
                                  f"대장 경로 {record.get('member')!r}가 실제 내장 경로와 다릅니다."))
        recorded_digest = record.get("sha256")
        if not is_sha256(recorded_digest):
            reviews.append(finding("figure-digest-missing", place, "검수한 내장 그림의 SHA-256을 기록하세요."))
        elif recorded_digest.lower() != digest:
            issues.append(finding("figure-digest-mismatch", place, "대장의 내장 그림 SHA-256이 현재 파일과 다릅니다."))
        elif record.get("member") == member:
            matched_assets += 1
        if record.get("source_type") == "camera":
            camera_assets += 1
        if check_source(record, digest, place, issues, reviews):
            camera_source_hashes += 1

    for binary_id in sorted(records.keys() - assets.keys()):
        issues.append(finding("figure-provenance-unused", binary_id,
                              "그림 출처 대장 ID에 해당하는 내장 그림 참조가 없습니다."))
    coverage = {"embedded_assets": len(assets), "declared_assets": len(records),
                "matched_assets": matched_assets, "camera_assets": camera_assets,
                "camera_source_hashes_compared": camera_source_hashes}
    return issues, reviews, coverage
