"""Relate identifiable Hancom PDF formula images to editable HWPX equations."""

from collections import defaultdict
from math import isfinite
import re
from zipfile import BadZipFile, ZipFile

import fitz

from package_structure import HEAD, PAR, package_parts, read_xml, run_text


DIMENSION_TOLERANCE = 0.16  # Points, inclusive of PDF and HWPX scale rounding.
CHOICES = frozenset('①②③④⑤')
QUESTION = re.compile(r'([0-9]{1,3})\.\s*')
SUBJECT = re.compile(r'·\s*(공통|확률과 통계|미적분|기하)\s*$')
EQUATION_TRAITS = ('font', 'baseUnit', 'version', 'textColor')


def element_size(node):
    size = node.find(f'{PAR}sz')
    if size is None or any(size.get(f'{axis}RelTo', 'ABSOLUTE') != 'ABSOLUTE' for axis in ('width', 'height')):
        return None
    try:
        dimensions = tuple(float(size.get(axis)) / 100 for axis in ('width', 'height'))
    except (TypeError, ValueError):
        return None
    return dimensions if all(isfinite(value) and value > 0 for value in dimensions) else None


def marker_values(section):
    """Recognize adjacent marker and value cells made for a single answer choice."""
    markers = {}
    for row in section.iter(f'{PAR}tr'):
        cells = row.findall(f'{PAR}tc')
        for marker, value in zip(cells, cells[1:]):
            label = ''.join(''.join(run.itertext()) for run in marker.iter(f'{PAR}t')).strip()
            if label not in CHOICES or any(item.tag in {f'{PAR}equation', f'{PAR}pic'} for item in marker.iter()):
                continue
            equations = list(value.iter(f'{PAR}equation'))
            text = ''.join(''.join(t.itertext()) for t in value.iter(f'{PAR}t')).strip()
            if len(equations) == 1 and not text and not any(True for _ in value.iter(f'{PAR}pic')):
                markers[equations[0]] = label
    return markers


def text_after_equation(section):
    following = {}
    for paragraph in section.iter(f'{PAR}p'):
        items = [node for run in paragraph.findall(f'{PAR}run') for node in run
                 if node.tag != f'{PAR}t' or node.text or len(node)]
        for before, after in zip(items, items[1:]):
            if before.tag == f'{PAR}equation' and after.tag == f'{PAR}t' and not len(after):
                following[before] = after.text
    return following


def floating_table_controls(section, number_styles):
    """Identify controls inside explicitly wrapped, non-inline tables."""
    members = {}
    float_number = 0
    for paragraph in section.iter(f'{PAR}p'):
        runs = paragraph.findall(f'{PAR}run')
        tables = [table for run in runs for table in run.findall(f'{PAR}tbl')]
        for table in tables:
            position = table.find(f'{PAR}pos')
            size = element_size(table)
            if (table.get('textWrap') != 'SQUARE' or position is None
                    or position.get('treatAsChar') not in {'0', 'false'} or size is None):
                continue
            float_number += 1
            question = next((int(match[1]) for run in runs if run.get('charPrIDRef') in number_styles
                             and (match := QUESTION.fullmatch(run_text(run)))), None)
            for control in table.iter():
                if control.tag in {f'{PAR}equation', f'{PAR}pic'}:
                    members[control] = float_number, size, question
    return members


def native_controls(path):
    """Read the explicit page/section plan and its equations and figures."""
    try:
        with ZipFile(path) as archive:
            issues = []
            documents = read_xml(archive, issues)
            parts = package_parts(set(archive.namelist()), documents, issues)
    except (OSError, BadZipFile, RuntimeError, ValueError):
        return []
    if parts is None:
        return []
    _, header, sections = parts
    number_styles = {e.get('id') for e in documents[header].iter(f'{HEAD}charPr')
                     if e.get('height') == '1300' and e.find(f'{HEAD}bold') is not None}
    pages = []
    for member in sections:
        section = documents[member]
        markers = marker_values(section)
        next_text = text_after_equation(section)
        floats = floating_table_controls(section, number_styles)
        subject = question = None
        for index, anchor in enumerate(section):
            if index == 0 or anchor.get('pageBreak') in {'1', 'true'}:
                pages.append([])
            for node in anchor.iter():
                if node.tag == f'{PAR}run':
                    text = run_text(node)
                    if match := SUBJECT.search(text):
                        subject = match[1]
                        question = None
                    elif node.get('charPrIDRef') in number_styles and (match := QUESTION.fullmatch(text)):
                        question = int(match[1])
                elif node.tag in {f'{PAR}equation', f'{PAR}pic'}:
                    control = {'size': element_size(node)}
                    owner = question
                    if node in floats:
                        table_number, size, anchor_question = floats[node]
                        control.update(floating_table=table_number, floating_table_size=size)
                        if anchor_question is not None:
                            owner = anchor_question
                    if node.tag == f'{PAR}equation':
                        control.update(equation_id=node.get('id'), member=member,
                                       script=node.findtext(f'{PAR}script', ''),
                                       traits=tuple(node.get(key) for key in EQUATION_TRAITS),
                                       section=subject, question=owner, marker=markers.get(node),
                                       following_text=next_text.get(node), base_line=node.get('baseLine'))
                    pages[-1].append(control)
    return pages


def same_size(left, right):
    return left is not None and right is not None and all(
        abs(a - b) <= DIMENSION_TOLERANCE for a, b in zip(left, right)
    )


def aligned_float(controls, boxes, dimensions, indices):
    """Find a unique contiguous relocation that preserves both stream orders."""
    first, count = indices[0], len(indices)
    floated = controls[first:first + count]
    table_size = floated[0]['floating_table_size']
    if (indices != list(range(first, first + count))
            or len({item['floating_table'] for item in floated}) != 1):
        return None
    other = controls[:first] + controls[first + count:]
    matched_order = None
    for offset in range(len(other) + 1):
        if not all(same_size(control['size'], dimensions[offset + index])
                   for index, control in enumerate(floated)):
            continue
        printed = fitz.Rect(boxes[offset])
        for box in boxes[offset + 1:offset + count]:
            printed |= box
        if any(actual - maximum > DIMENSION_TOLERANCE
               for actual, maximum in zip((printed.width, printed.height), table_size)):
            continue
        ordered = other[:offset] + floated + other[offset:]
        if all(same_size(control['size'], dims) for control, dims in zip(ordered, dimensions)):
            if matched_order is not None:
                return None
            matched_order = ordered
    return matched_order


def aligned_images(controls, images):
    if len(controls) != len(images):
        return []
    boxes = [fitz.Rect(item['bbox']) for item in images]
    if any(not box.is_valid or box.is_empty or box.is_infinite for box in boxes):
        return []
    dimensions = [(box.width, box.height) for box in boxes]
    floats = [index for index, control in enumerate(controls) if 'floating_table' in control]
    if floats:
        if reordered := aligned_float(controls, boxes, dimensions, floats):
            return list(zip(reordered, images))
    elif all(same_size(c['size'], dims) for c, dims in zip(controls, dimensions)):
        return list(zip(controls, images))
    # Floating controls may print earlier or later. Only pair physical sizes that
    # are unique in both lists when the content order cannot be confirmed.
    groups = [[i for i, size in enumerate(dimensions) if same_size(c['size'], size)] for c in controls]
    counts = defaultdict(int)
    for matches in groups:
        for i in matches:
            counts[i] += 1
    return [(c, images[matches[0]]) for c, matches in zip(controls, groups)
            if len(matches) == 1 and counts[matches[0]] == 1]


def map_printed_equations(document, path):
    planned = native_controls(path)
    total = sum('equation_id' in control for page in planned for control in page)
    stats = dict(total_equations=total, matched_equations=0, unmapped_pages=[],
                 planned_pages=len(planned), printed_pages=len(document))
    mapped = []
    if len(planned) != len(document):
        return mapped, stats
    for page, controls in zip(document, planned):
        matches = aligned_images(controls, page.get_image_info(xrefs=True))
        eligible = [(control, image) for control, image in matches if control.get('equation_id') and image['xref']]
        if len(eligible) != sum('equation_id' in c for c in controls):
            stats['unmapped_pages'].append(page.number + 1)
        mapped.extend(dict(control, page=page.number + 1, xref=image['xref'], bbox=list(image['bbox']))
                      for control, image in eligible)
    stats['matched_equations'] = len(mapped)
    return mapped, stats


def ink_bitmap(document, xref):
    """Return grayscale glyph ink; transparent pixels contribute on white."""
    px = fitz.Pixmap(document, xref)
    if px.colorspace is None:
        return []
    if px.colorspace.n != 1:
        px = fitz.Pixmap(fitz.csGRAY, px)
    row_width = px.width * px.n
    samples = px.samples
    if px.alpha:
        rows = [bytes(gray + 255 - alpha < 120 for gray, alpha in zip(
            samples[offset:offset + row_width:2], samples[offset + 1:offset + row_width:2]
        )) for offset in range(0, len(samples), row_width)]
    else:
        rows = [bytes(level < 120 for level in samples[offset:offset + row_width])
                for offset in range(0, len(samples), row_width)]
    return rows


def clipped_suffix(printed, probe):
    """Require the wider image to reproduce the overlapping ink before calling loss."""
    if not printed or not probe or len(probe) < len(printed) or len(probe[0]) < len(printed[0]):
        return None
    height, width = len(printed), len(printed[0])
    overlap_difference = sum(a != b for i, row in enumerate(printed) for a, b in zip(row, probe[i]))
    if overlap_difference > max(2, sum(map(sum, printed)) * 0.05):
        return None
    right = sum(sum(row[width:]) for row in probe[:height])
    bottom = sum(sum(row[:width]) for row in probe[height:])
    return right, bottom


def probe_key(item):
    return item['script'], item['traits']


def audit_ink(document, equations, *, probe_document=None, probe_equations=()):
    probes = defaultdict(list)
    for e in probe_equations:
        probes[probe_key(e)].append(e)
    # Exact repetitions at a larger size in the same document also give a reference.
    for e in equations:
        probes[probe_key(e)].append(e)
    cache = {}

    def bitmap(book, xref):
        key = (id(book), xref)
        if key not in cache:
            cache[key] = ink_bitmap(book, xref)
        return cache[key]

    issues, reviews = [], []
    supplied = {id(e) for e in probe_equations}
    for equation in equations:
        printed = bitmap(document, equation['xref'])
        if not printed or not any(map(any, printed)):
            continue
        right = sum(row[-1] for row in printed)
        bottom = sum(printed[-1])
        if not (right or bottom):
            continue
        evidence = {field: equation[field] for field in ('page', 'section', 'question', 'equation_id', 'script', 'bbox')}
        evidence.update(right_edge_pixels=right, bottom_edge_pixels=bottom)
        results = []
        for other in probes[probe_key(equation)]:
            if other is equation or not other['size'] or not equation['size']:
                continue
            if not ((right and other['size'][0] > equation['size'][0] + 1)
                    or (bottom and other['size'][1] > equation['size'][1] + 1)):
                continue
            source = probe_document if id(other) in supplied else document
            reference = bitmap(source, other['xref'])
            if not reference:
                continue
            x, y = equation['size']
            ref_x, ref_y = other['size']
            if (abs(len(printed[0]) / x - len(reference[0]) / ref_x) > .06
                    or abs(len(printed) / y - len(reference) / ref_y) > .06):
                continue
            if (missing := clipped_suffix(printed, reference)) is not None:
                if (missing[0] and not right) or (missing[1] and not bottom):
                    continue
                results.append(missing)
        loss = [r for r in results if sum(r) >= 2]
        if loss and all(sum(r) >= 2 for r in results):
            lost_right, lost_bottom = max(loss, key=sum)
            issues.append(dict(evidence, issue='equation_ink_clipped', lost_right_pixels=lost_right,
                               lost_bottom_pixels=lost_bottom, message='같은 수식의 여유 있는 한컴 출력과 비교해 끝 획이 잘렸습니다.'))
        elif not results or any(sum(r) for r in results):
            reviews.append(dict(evidence, issue='equation_ink_at_edge',
                                message='끝 획이 수식 이미지 경계에 닿습니다. 여유 폭·높이를 준 한컴 출력과 대조하세요.'))
    return issues, reviews
