"""Regression cases for labels on shaded faces and unboxed chart legends."""

from io import BytesIO
import unittest

from PIL import Image, ImageDraw

from figure_drawing import check_label, draw_dimension_guide, draw_label
from figure_label_background import background_boxes


def example(plate=None):
    image = Image.new("RGB", (180, 110), "#c6c6c6")
    draw = ImageDraw.Draw(image)
    for x in range(7, 170, 8):
        if x < 52 or x > 123:
            draw.line((x, 51, x + 3, 51), fill="black")
        draw.line((x, 76, x + 3, 76), fill="black")
    if plate:
        draw.rectangle((55, 42, 122, 63), fill=plate)
    draw.text((69, 46), "13 cm", fill="black")
    return image


def png_with_label(plate):
    stream = BytesIO()
    example(plate).save(stream, format="PNG")
    return stream.getvalue()


class LabelBackgroundTest(unittest.TestCase):
    def test_locates_opaque_plate_and_accepts_unchanged_face(self):
        for color in ("white", "#fff1b0", "#ababab"):
            with self.subTest(color=color):
                self.assertEqual(list(background_boxes(example(color))), [[55, 42, 123, 64]])
        self.assertEqual(list(background_boxes(example())), [])

    def test_preserves_transparency_and_finds_multiple_labels(self):
        image = Image.new("RGBA", (390, 130), "white")
        image.paste(example("white"), (5, 10))
        image.paste(example("white"), (200, 10))
        self.assertEqual(list(background_boxes(image)), [[60, 52, 128, 74], [255, 52, 323, 74]])
        transparent = example().convert("RGBA")
        transparent.putalpha(0)
        self.assertEqual(list(background_boxes(transparent)), [])

    def test_grid_open_point_and_stroke_are_not_text_plates(self):
        image = Image.new("RGB", (280, 230), "white")
        draw = ImageDraw.Draw(image)
        for x in range(10, 260, 80):
            draw.line((x, 10, x, 190), fill="#bfbfbf", width=3)
        for y in range(10, 200, 60):
            draw.line((10, y, 250, y), fill="#bfbfbf", width=3)
        draw.text((100, 90), "A 13", fill="black")
        draw.ellipse((45, 60, 65, 80), fill="white", outline="black", width=2)
        draw.rectangle((190, 145, 220, 177), fill="#c6c6c6")
        draw.rectangle((195, 154, 215, 166), fill="black")
        self.assertEqual(list(background_boxes(image)), [])


class FigureDrawingTest(unittest.TestCase):
    def setUp(self):
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        fig = Figure(figsize=(3, 2), dpi=120)
        self.canvas = FigureCanvasAgg(fig)
        self.ax = fig.add_axes((0, 0, 1, 1), xlim=(0, 100), ylim=(100, 0), facecolor="#c6c6c6")

    def test_detects_legacy_dimension_box_in_flattened_figure(self):
        self.ax.text(50, 50, "13 cm", ha="center", va="center", fontsize=10,
                     bbox=dict(pad=0.2, fc="white", ec="none"))
        self.canvas.draw()
        image = Image.frombytes("RGBA", self.canvas.get_width_height(), bytes(self.canvas.buffer_rgba()))
        stream = BytesIO()
        image.convert("RGB").save(stream, format="JPEG", quality=92)
        with Image.open(stream) as compressed:
            for variant in (image, compressed):
                (x, y, r, b), = background_boxes(variant)
                self.assertTrue(x < image.width / 2 < r and y < image.height / 2 < b)

    def test_rejects_styles_including_late_changes(self):
        from matplotlib.patheffects import withStroke

        for style in (dict(bbox=dict(fc="white", ec="none")),
                      dict(backgroundcolor="white"),
                      dict(bbox=dict(fc="none", ec="black")),
                      dict(path_effects=[withStroke(linewidth=2, foreground="white")])):
            with self.subTest(style=style), self.assertRaises(ValueError):
                draw_label(self.ax, 50, 50, "13 cm", **style)
        self.assertEqual(len(self.ax.texts), 0)
        label = draw_label(self.ax, 50, 50, "13 cm")
        label.set_bbox(dict(fc="white", alpha=0.7))
        with self.assertRaises(ValueError):
            check_label(label)

    def test_gap_on_curved_guide_preserves_face_and_both_endpoints(self):
        label = draw_label(self.ax, 50, 50, "13 cm", ha="center", va="center")
        original, = self.ax.plot([0, 100], [70, 70], "k--")
        pts = [(10, 60), (35, 52), (50, 50), (65, 52), (90, 60)]
        left, right = draw_dimension_guide(self.ax, pts, label)
        self.assertEqual(tuple(left.get_xydata()[0]), pts[0])
        self.assertEqual(tuple(right.get_xydata()[0]), pts[-1])
        self.assertTrue(left.is_dashed() and right.is_dashed())
        self.assertEqual(original.get_xydata().tolist(), [[0, 70], [100, 70]])
        self.canvas.draw()
        box = label.get_window_extent(self.canvas.get_renderer())
        gap = self.canvas.get_renderer().points_to_pixels(1.25)
        self.assertAlmostEqual(self.ax.transData.transform(left.get_xydata()[-1])[0], box.x0 - gap)
        self.assertAlmostEqual(self.ax.transData.transform(right.get_xydata()[-1])[0], box.x1 + gap)
        self.assertIsNone(label.get_bbox_patch())
        image = Image.frombytes("RGBA", self.canvas.get_width_height(), bytes(self.canvas.buffer_rgba()))
        self.assertEqual(list(background_boxes(image)), [])
        self.assertLessEqual(max(image.convert("L").getextrema()), 198)

    def test_outside_label_keeps_guide_and_endpoint_mask_fails(self):
        label = draw_label(self.ax, 50, 50, "13 cm", ha="center", va="center")
        points = [(10, 70), (90, 70)]
        line, = draw_dimension_guide(self.ax, points, label)
        self.assertEqual(list(map(tuple, line.get_xydata())), points)
        for path in ([(50, 50), (90, 50)], [(10, 50), (50, 50)],
                     [(10, 50), (90, 50), (10, 50)]):
            with self.assertRaises(ValueError):
                draw_dimension_guide(self.ax, path, label)
        self.assertEqual(len(self.ax.lines), 1)
