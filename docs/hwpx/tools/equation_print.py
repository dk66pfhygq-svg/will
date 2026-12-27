"""Relate identifiable Hancom PDF formula images to editable HWPX equations."""

from collections import defaultdict
from math import ceil, isfinite
import re
from zipfile import BadZipFile, ZipFile

import fitz

from package_structure import HEAD, PAR, package_parts, read_xml, run_text


DIMENSION_TOLERANCE = 0.16  # Points, inclusive of PDF and HWPX scale rounding.
CHOICES = frozenset('①②③④⑤')
QUESTION = re.compile(r'([0-9]{1,3})\.\s*')
SUBJECT = re.compile(r'·\s*(공통|확률과 통계|미적분|기하)\s*$')
EQUATION_TRAITS = ('font', 'baseUnit', 'version', 'textColor', 'lineMode')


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


def solution_headings(section):
    """Identify headings with an explicit answer alongside or in the next cell."""
    from solution_answers import ANSWER_MARK, paragraph_value, parse_solution_heading

    paragraphs = list(section.iter(PAR + 'p'))
    values = [paragraph_value(p) for p in paragraphs]
    labels = {}
    for p, text, after in zip(paragraphs, values, values[1:] + ['']):
        if (ANSWER_MARK.search(text) or ANSWER_MARK.match(after)) and (label := parse_solution_heading(text)):
            labels[p] = label
    return labels


def native_controls(path, *, solution=False):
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
        headings = solution_headings(section) if solution else {}
        subject = question = None
        for index, anchor in enumerate(section):
            if index == 0 or anchor.get('pageBreak') in {'1', 'true'}:
                pages.append([])
            for node in anchor.iter():
                if node in headings:
                    label, question = headings[node]
                    subject = label or subject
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


def map_printed_equations(document, path, *, solution=False):
    planned = native_controls(path, solution=solution)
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
    """Compare the whole common rectangle, including any blank trailing columns."""
    if not printed or not probe or len(probe) < len(printed) or len(probe[0]) < len(printed[0]):
        return None
    height, width = len(printed), len(printed[0])
    if any(row != probe[i][:width] for i, row in enumerate(printed)):
        return None
    # A detached exponent or closing parenthesis can disappear completely. Count
    # the lower-right corner once, even if both dimensions were too small.
    right = sum(sum(row[width:]) for row in probe)
    bottom = sum(sum(row[:width]) for row in probe[height:])
    return right, bottom


def probe_key(item):
    return item['script'], item['traits']


RIGHT_CLEARANCE_PT = 1.5


def recommended_width_hwp(*ink_ends_pt):
    """Builder helper: use actual origins-to-ink distances, in pt, from roomy prints."""
    if not ink_ends_pt or any(not isfinite(x) or x <= 0 for x in ink_ends_pt):
        raise ValueError('완전한 끝 획을 측정한 양의 폭이 필요합니다.')
    return ceil((max(ink_ends_pt) + RIGHT_CLEARANCE_PT) * 100 - 1e-8)


def ink_end(rows):
    """Exclusive rightmost ink coordinate, zero for a blank bitmap."""
    return max((row.rfind(b'\x01') + 1 for row in rows), default=0)


def measured_width(equation, rows):
    """Require spare paper on the measuring copy itself, in both dimensions."""
    end = ink_end(rows)
    if not end or not equation['size']:
        return None
    width, height = equation['size']
    step = width / len(rows[0])
    if ((len(rows[0]) - end) * step < RIGHT_CLEARANCE_PT - 1e-6
            or any(map(any, rows[-ceil(RIGHT_CLEARANCE_PT * len(rows) / height):]))):
        return None
    return end * step


def probe_widths(document, equations):
    """Keep prior-session physical extents separate from same-session pixel evidence."""
    widths = {}
    for item in equations:
        end = measured_width(item, ink_bitmap(document, item['xref']))
        if end is None:
            raise ValueError(f"측정본 수식 {item['equation_id']}의 획과 오른쪽·아래 여유를 확인하세요.")
        key = probe_key(item)
        widths[key] = max(widths.get(key, 0), end)
    return widths


def same_raster_scale(size, printed, ref_size, reference):
    # Small objects suffer large *relative* errors when rounded to whole pixels.
    # Compare projected pixel counts, allowing one pixel for rounding both boxes.
    return all(abs(actual - pixels * dim / ref_dim) <= 1.001
               for actual, pixels, dim, ref_dim in zip((len(printed[0]), len(printed)),
                                                      (len(reference[0]), len(reference)), size, ref_size))


def audit_ink(document, equations, *, probe_document=None, probe_equations=(),
              prior_widths=None, measurements=None):
    """Check every occurrence. Only a full, matching reference can clear a hidden suffix."""
    probes = defaultdict(list)
    reference_supplied = probe_document is not None
    for e in (probe_equations if reference_supplied else equations):
        probes[probe_key(e)].append(e)
    cache = {}

    def bitmap(book, xref):
        key = (id(book), xref)
        if key not in cache:
            cache[key] = ink_bitmap(book, xref)
        return cache[key]

    issues, reviews = [], []
    for equation in equations:
        evidence = {field: equation[field] for field in
                    ('page', 'section', 'question', 'equation_id', 'script', 'bbox')}
        printed = bitmap(document, equation['xref'])
        end = ink_end(printed)
        if not end or not equation['size']:
            reviews.append(dict(evidence, issue='equation_ink_unreadable',
                                message='수식의 실제 획이나 크기를 확인할 수 없습니다.'))
            continue
        width, height = equation['size']
        blank = len(printed[0]) - end
        step = width / len(printed[0])
        right = sum(row[-1] for row in printed)
        bottom = sum(printed[-1])
        evidence.update(right_edge_pixels=right, bottom_edge_pixels=bottom,
                        blank_right_columns=blank, blank_right_pt=round(blank * step, 3),
                        width_hwp=round(width * 100))
        key = probe_key(equation)
        results = []
        widths = []
        for other in probes[key]:
            if other is equation or not other['size']:
                continue
            ref_width, ref_height = other['size']
            if ref_width <= width and ref_height <= height:
                continue
            reference = bitmap(probe_document if reference_supplied else document, other['xref'])
            if not reference or not same_raster_scale(equation['size'], printed, other['size'], reference):
                continue
            missing = clipped_suffix(printed, reference)
            if missing is None:
                continue
            results.append(missing)
            if ref_width > width and (extent := measured_width(other, reference)) is not None:
                widths.append(extent)

        # A historical print only supplies a size bound. Mixing ink from different
        # renderer sessions could turn a change in glyph spacing into a false loss.
        if widths:
            widest = max(max(widths), (prior_widths or {}).get(key, 0))
            evidence.update(ink_end_pt=round(max(widths), 3), widest_ink_end_pt=round(widest, 3),
                            recommended_width_hwp=recommended_width_hwp(widest))
        if measurements is not None:
            measurements.append(dict(evidence, compared=reference_supplied and bool(widths)))
        if results and all(sum(r) >= 2 for r in results):
            lost_right, lost_bottom = max(results, key=sum)
            issues.append(dict(evidence, issue='equation_ink_clipped', lost_right_pixels=lost_right,
                               lost_bottom_pixels=lost_bottom, message='같은 수식의 여유 있는 한컴 출력과 비교해 끝 획이 잘렸습니다.'))
        elif any(sum(r) for r in results):
            reviews.append(dict(evidence, issue='equation_ink_uncertain',
                                message='누락이 한 픽셀이거나 대조 결과가 다릅니다. 두 출력을 확대하세요.'))
        elif not results and (right or bottom):
            reviews.append(dict(evidence, issue='equation_ink_at_edge',
                                message='끝 획이 수식 이미지 경계에 닿습니다. 여유 폭·높이를 준 한컴 출력과 대조하세요.'))
        # Half a pixel accounts for quantization of the stored object width.
        elif widths and min(blank * step, width - widest) + step / 2 < RIGHT_CLEARANCE_PT - 1e-6:
            reviews.append(dict(evidence, issue='equation_right_clearance',
                                message='실측한 가장 넓은 끝 획을 기준으로 수식 오른쪽 여유를 다시 확인하세요.'))
        # The older height-only comparison is still useful on its own. It
        # does not count towards the release audit's horizontal coverage.
        elif reference_supplied and not widths and not (results and bottom and not right):
            reviews.append(dict(evidence, issue='equation_ink_unmatched',
                                message='같은 식과 서식의 여유본에서 충분한 폭·높이와 일치하는 획을 확인할 수 없습니다.'))
    return issues, reviews
