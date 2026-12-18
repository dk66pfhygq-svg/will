"""Locate possible opaque text plates in the actual, referenced HWPX figures."""

from io import BytesIO
import re
from statistics import median
from zipfile import ZipFile

from figure_provenance import embedded_figures


# A candidate has two long aligned transitions between light tones. Then
# check all four edges and the dark *interior*, not just white pixels.
MIN_CONTRAST = 12
EDGE = re.compile(rb'\xff{9,}')
MAX_SIDE = 1800


def rectangles(rgb, gray):
    from PIL import ImageChops

    above = ImageChops.offset(rgb, 0, 1)
    red, green, blue = ImageChops.difference(rgb, above).split()
    change = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    light = ImageChops.darker(gray, ImageChops.offset(gray, 0, 1))
    edges = ImageChops.darker(change.point(lambda v: 255 if v >= MIN_CONTRAST else 0),
                               light.point(lambda v: 255 if v >= 105 else 0)).tobytes()
    width, height = rgb.size
    previous = {}
    for y in range(1, height):
        for match in EDGE.finditer(edges, y * width, (y + 1) * width):
            x, end = match.start() - y * width, match.end() - y * width
            if not x or end == width:
                continue
            # Resampling may shift either corner by one pixel.
            for dx, dr in ((0, 0), (-1, 0), (0, -1), (1, 0), (0, 1),
                           (-1, -1), (-1, 1), (1, -1), (1, 1)):
                top = previous.get((x + dx, end + dr))
                if top is not None and y - top >= 9:
                    yield x, top, end, y
                    break
            previous[x, end] = y


def is_text_plate(rgb, gray, box):
    """Require a nearly uniform plate, a different surround and glyph-like ink."""
    x, y, r, b = box
    w, h = r - x, b - y
    pixels = rgb.load()
    # Sample just past antialiased edges. Avoid the four corners.
    xs = range(x + 1, r - 1, max(1, w // 64))
    ys = range(y + 1, b - 1, max(1, h // 64))
    # A grid cell also has four edges, but returns to the same fill beyond
    # the grid line. Check the surrounding face at two different distances.
    reach = max(4, min(12, min(w, h) // 8))

    def sample(i, j, dx, dy):
        def color(d):
            return pixels[max(0, min(rgb.width - 1, i + d * dx)),
                          max(0, min(rgb.height - 1, j + d * dy))]
        return color(-1), color(2), color(reach)

    sides = (
        [sample(i, y, 0, -1) for i in xs],
        [sample(i, b - 1, 0, 1) for i in xs],
        [sample(x, j, -1, 0) for j in ys],
        [sample(r - 1, j, 1, 0) for j in ys],
    )
    pairs = [pair for side in sides for pair in side]
    inside, outside, far = [tuple(map(median, zip(*colors))) for colors in zip(*pairs)]
    channel = max(range(3), key=lambda i: abs(inside[i] - outside[i]))
    if (abs(inside[channel] - outside[channel]) < MIN_CONTRAST
            or abs(far[channel] - outside[channel]) > 9):
        return False
    for side in sides:
        clean = sum(abs(a[channel] - inside[channel]) <= 9 and abs(b[channel] - outside[channel]) <= 9
                    for a, b, _ in side)
        if clean < 0.50 * len(side):
            return False
    # Reject outlines or frames whose interior does not share the edge fill.
    histogram = rgb.crop(box).getchannel(channel).histogram()
    if sum(n for value, n in enumerate(histogram) if abs(value - inside[channel]) <= 9) < w * h * 0.55:
        return False
    ink = gray.crop(box).point(lambda v: 255 if v < 105 else 0)
    count = ink.histogram()[255]
    if not 0.008 <= count / (w * h) <= 0.50:
        return False
    left, top, right, bottom = ink.getbbox()
    # A single solid dash on a hidden edge is not a text label.
    return (right - left >= w * 0.20 and bottom - top >= h * 0.25
            and count < 0.90 * (right - left) * (bottom - top))


def background_boxes(image):
    """Return suspected label rectangles in original pixels, right/bottom exclusive."""
    from PIL import Image

    rgba = image.convert('RGBA')
    rgb = Image.new('RGB', rgba.size, 'white')
    rgb.paste(rgba, mask=rgba.getchannel('A'))
    rgb.thumbnail((MAX_SIDE, MAX_SIDE))
    gray = rgb.convert('L')
    sx, sy = image.width / rgb.width, image.height / rgb.height
    detected = []
    for box in rectangles(rgb, gray):
        if not is_text_plate(rgb, gray, box):
            continue
        # Bottom edges arrive in order. Report the specific label, not the
        # entire shaded face around it or a second antialiasing transition.
        x, y, r, b = box
        if not any(x - 2 <= xx and y - 2 <= yy and rr <= r + 2 and bb <= b + 2
                   for xx, yy, rr, bb in detected):
            detected.append(box)
            yield [round(v * scale) for v, scale in zip(box, (sx, sy, sx, sy))]


def audit_figure_labels(hwpx):
    """Inspect used assets once, independently of any supplied drawing ledger."""
    reviews = []
    checked = 0
    with ZipFile(hwpx) as archive:
        assets, errors = embedded_figures(archive)
        coverage = {'embedded_assets': len(assets), 'checked_assets': 0}
        if not assets:
            return errors, reviews, coverage
        try:
            from PIL import Image
        except ImportError:
            reviews.append(dict(code='figure-label-unreadable', location='HWPX',
                                message='내장 그림 표기 배경을 검사하려면 Pillow가 필요합니다.'))
            return errors, reviews, coverage
        for asset in assets.values():
            member = asset['member']
            place = f"{asset['locations'][0]} ({member})"
            try:
                with Image.open(BytesIO(archive.read(member))) as image:
                    boxes = list(background_boxes(image))
            except (OSError, ValueError, Image.DecompressionBombError) as error:
                reviews.append(dict(code='figure-label-unreadable', location=place,
                                    message=f'그림 표기 배경을 확인할 수 없음 ({error})'))
                continue
            checked += 1
            for box in boxes:
                reviews.append(dict(code='figure-label-background', location=place,
                                    raster=member, bbox_px=box,
                                    message=f'글자 뒤 사각형 배경 의심 · 원본 픽셀 {box}에서 음영과 안내선 확인'))
    coverage['checked_assets'] = checked
    return errors, reviews, coverage
