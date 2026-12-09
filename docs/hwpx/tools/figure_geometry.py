"""Compare declared analytic curves and straight strokes with embedded figure ink."""

from io import BytesIO
import json
from math import exp, hypot, isfinite, pi, sqrt
from pathlib import PurePosixPath
from zipfile import ZipFile

from PIL import Image


SAMPLES = 120
MINIMUM_COVERAGE = 0.96
DARK_INK = 110


def polynomial(coefficients, x):
    y = 0.0
    for coefficient in coefficients:
        y = y * x + coefficient
    return y


def ordinate(curve, x):
    kind = curve['kind']
    if kind == 'polynomial':
        return polynomial(curve['coefficients'], x)
    if kind == 'radical':
        scale, shift = curve['vertical']
        return scale * sqrt(polynomial(curve['radicand'], x)) + shift
    if kind == 'rational':
        return polynomial(curve['numerator'], x) / polynomial(curve['denominator'], x)
    if kind == 'normal_density':
        sigma = curve['sigma']
        if not isfinite(sigma) or sigma <= 0:
            raise ValueError('정규분포의 표준편차는 양수여야 합니다.')
        z = (x - curve['mean']) / sigma
        return exp(-0.5 * z * z) / (sigma * sqrt(2 * pi))
    raise ValueError(f'알 수 없는 그래프 함수 유형 {kind!r}')


def evenly_spaced(start, end):
    # Endpoints can contain arrowheads and line caps, which have their own geometry.
    return (start + (end - start) * (i + 0.5) / SAMPLES for i in range(SAMPLES))


def curve_points(curve, transform):
    x0, y0 = transform['origin']
    sx, sy = transform['scale']
    if min(sx, sy) <= 0:
        raise ValueError('그래프 좌표의 가로·세로 배율은 양수여야 합니다.')
    return [(x0 + sx * x, y0 - sy * ordinate(curve, x))
            for x in evenly_spaced(*curve['domain'])]


def segment_points(segment):
    (x0, y0), (x1, y1) = segment['points']
    dx, dy = x1 - x0, y1 - y0
    if segment.get('axis') == 'horizontal' and abs(dy) > 0.01:
        raise ValueError('가로축의 두 끝 높이가 다릅니다.')
    if segment.get('axis') == 'vertical' and abs(dx) > 0.01:
        raise ValueError('세로축의 두 끝 가로 위치가 다릅니다.')
    length = hypot(dx, dy)
    if length < 10:
        raise ValueError('검사할 선분이 너무 짧습니다.')
    return list(zip(evenly_spaced(x0, x1), evenly_spaced(y0, y1))), (-dy / length, dx / length)


def dark_at(pixels, size, x, y):
    i, j = round(x), round(y)
    return 0 <= i < size[0] and 0 <= j < size[1] and pixels[i, j] <= DARK_INK


def ink_coverage(pixels, size, points, radius):
    offsets = [(i, j) for i in range(-radius, radius + 1) for j in range(-radius, radius + 1)
               if i * i + j * j <= radius * radius]
    if any(not isfinite(a) or not isfinite(b) or not (0 <= a < size[0] and 0 <= b < size[1]) for a, b in points):
        raise ValueError('검사 좌표가 그림 경계를 벗어납니다.')
    matched = sum(any(dark_at(pixels, size, x + i, y + j) for i, j in offsets) for x, y in points)
    return matched / len(points)


def stroke_width_ratio(pixels, size, points, normal, radius):
    ux, uy = normal
    probe = max(7, radius * 3)
    counts = sorted(sum(dark_at(pixels, size, x + offset * ux, y + offset * uy)
                        for offset in range(-probe, probe + 1)) for x, y in points)
    thin, thick = counts[len(counts) // 10], counts[len(counts) * 9 // 10]
    return (thick + 0.5) / (thin + 0.5)


def measure_figure(image, figure):
    rgba = image.convert('RGBA')
    white = Image.new('RGBA', image.size, 'white')
    white.alpha_composite(rgba)
    gray = white.convert('L')
    pixels, size = gray.load(), gray.size
    radius = min(12, max(2, round(min(size) * 0.004)))
    curves, segments = figure.get('curves', []), figure.get('segments', [])
    if not curves and not segments:
        raise ValueError('그림마다 수식 곡선이나 선분 검수 위치를 지정해야 합니다.')
    results = []
    for curve in curves:
        points = curve_points(curve, figure['map'])
        results.append({'name': curve['name'], 'coverage': ink_coverage(pixels, size, points, radius)})
    for segment in segments:
        points, normal = segment_points(segment)
        metrics = {'name': segment['name'], 'coverage': ink_coverage(pixels, size, points, radius)}
        if segment.get('uniform'):
            metrics['stroke_width_ratio'] = stroke_width_ratio(pixels, size, points, normal, radius)
        results.append(metrics)
    return results


def audit_figure_geometry(hwpx, proof):
    """Validate the measured image bytes, with source geometry supplied independently."""
    figures = json.loads(proof.read_text(encoding='utf-8'))['figures']
    if not figures:
        raise ValueError('그림 검수 대장에 그림 한 개 이상이 필요합니다.')
    issues, reports = [], []
    with ZipFile(hwpx) as package:
        for figure in figures:
            raster = figure['raster']
            path = PurePosixPath(raster)
            if path.parent != PurePosixPath('BinData') or path.suffix.lower() not in ('.png', '.jpg', '.jpeg'):
                raise ValueError(f'내장 이미지 경로가 아닙니다 ({raster})')
            with Image.open(BytesIO(package.read(raster))) as image:
                measures = measure_figure(image, figure)
            for measure in measures:
                record = {'raster': raster, **measure}
                reports.append(record)
                if measure['coverage'] < MINIMUM_COVERAGE:
                    issues.append(dict(record, issue='figure_ink_off_geometry',
                                       message='정의한 곡선 또는 직선 위치에 그림 획이 충분히 이어지지 않음'))
                if measure.get('stroke_width_ratio', 1.0) > 1.8:
                    issues.append(dict(record, issue='figure_stroke_width_varies',
                                       message='검사한 한 선분 내 획 굵기 차이가 큼'))
    return issues, reports
