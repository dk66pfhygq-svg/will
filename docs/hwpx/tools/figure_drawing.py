"""Draw figure labels and dimension guides on a Matplotlib Axes, without masks."""

from math import isfinite


def check_label(label):
    """Catch backgrounds added through text styles, including after placement."""
    patch = label.get_bbox_patch()
    if patch is not None and patch.get_visible() and (
            patch.get_facecolor()[3] or patch.get_hatch()
            or (patch.get_linewidth() and patch.get_edgecolor()[3])):
        raise ValueError(f'그림 표기 {label.get_text()!r}의 배경과 테두리를 제거하세요.')
    if label.get_path_effects():
        raise ValueError(f'그림 표기 {label.get_text()!r}의 외곽 효과를 제거하세요.')


def draw_label(ax, x, y, text, **style):
    """Create an unboxed label. Check the actual artist, including style defaults."""
    label = ax.text(x, y, text, **style)
    try:
        check_label(label)
    except ValueError:
        label.remove()
        raise
    return label


def _inside_interval(a, b, box):
    """Return the part of segment a–b inside a display-coordinate rectangle."""
    lo, hi = 0.0, 1.0
    for start, end, bottom, top in zip(a, b, box.min, box.max):
        delta = end - start
        if not delta:
            if not bottom <= start <= top:
                return None
            continue
        enter, leave = sorted(((bottom - start) / delta, (top - start) / delta))
        lo, hi = max(lo, enter), min(hi, leave)
        if lo >= hi:
            return None
    return lo, hi


def draw_dimension_guide(ax, points, label, *, gap_pt=1.25, **style):
    """Draw only the dashed dimension stroke outside its own label.

    Use the final linear axes, after setting limits, fonts and label position.
    Points run from one measured endpoint to the other, along the desired arc.
    Draw inward from both ends so the first dash touches each endpoint.
    """
    check_label(label)
    if label.axes is not ax or not ax.transData.is_affine:
        raise ValueError('길이 안내선과 표기를 같은 선형 좌표계에 놓으세요.')
    if not isfinite(gap_pt) or gap_pt <= 0 or len(points) < 2:
        raise ValueError('양의 표기 여백과 길이 안내선의 두 끝점이 필요합니다.')
    if any(len(point) != 2 or not all(map(isfinite, point)) for point in points):
        raise ValueError('길이 안내선의 좌표를 확인하세요.')
    renderer = ax.figure.canvas.get_renderer()
    box = label.get_window_extent(renderer).padded(renderer.points_to_pixels(gap_pt))
    xy = ax.transData.transform(points)
    hits = []
    for i, (a, b) in enumerate(zip(xy, xy[1:])):
        interval = _inside_interval(a, b, box)
        if interval:
            hits.append((i, *interval))
    style.setdefault('scalex', False)
    style.setdefault('scaley', False)
    if 'ls' not in style:
        style.setdefault('linestyle', (0, (1.5, 2.2)))
    if 'lw' not in style:
        style.setdefault('linewidth', 0.5)
    if 'c' not in style:
        style.setdefault('color', 'black')
    if not hits:
        return ax.plot(*zip(*points), **style)

    first, start, _ = hits[0]
    last, _, stop = hits[-1]
    if (first == 0 and start == 0) or (last == len(xy) - 2 and stop == 1):
        raise ValueError('표기가 길이 안내선 끝점을 가립니다. 표기를 옮기세요.')
    if any(i + 1 != j or end < 1 or begin > 0
           for (i, _, end), (j, begin, _) in zip(hits, hits[1:])):
        raise ValueError('길이 안내선이 표기를 여러 번 지납니다. 표기 위치를 확인하세요.')

    def cut(i, fraction):
        point = xy[i] + fraction * (xy[i + 1] - xy[i])
        return ax.transData.inverted().transform(point)

    left = [*points[:first + 1], cut(first, start)]
    right = [*points[:last:-1], cut(last, stop)]
    return [ax.plot(*zip(*piece), **style)[0] for piece in (left, right)]
