import json
from io import BytesIO
from math import exp, pi, sin, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from PIL import Image, ImageDraw

from figure_geometry import audit_figure_geometry


class FigureGeometryTest(unittest.TestCase):
    def audit(self, image, figure):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'figure.hwpx'
            data = BytesIO()
            image.save(data, 'PNG')
            raster = 'BinData/test.png'
            with ZipFile(path, 'w') as archive:
                archive.writestr(raster, data.getvalue())
            proof = root / 'geometry.json'
            proof.write_text(json.dumps({'figures': [{'raster': raster, **figure}]}), encoding='utf-8')
            return audit_figure_geometry(path, proof)

    def test_polynomial_trace_requires_ink_on_the_analytic_curve(self):
        figure = {'map': {'origin': [150, 210], 'scale': [35, 28]},
                  'curves': [{'name': 'f', 'kind': 'polynomial', 'coefficients': [0.65, 0, 0],
                              'domain': [-2.8, 2.8]}]}
        for amplitude, expected in ((0, []), (11, ['figure_ink_off_geometry'])):
            with self.subTest(amplitude=amplitude):
                image = Image.new('L', (300, 240), 'white')
                xs = [i / 50 for i in range(-140, 141)]
                points = [(150 + 35 * x, 210 - 28 * 0.65 * x * x + amplitude * sin(x * 10)) for x in xs]
                ImageDraw.Draw(image).line(points, fill='black', width=3)
                issues, _ = self.audit(image, figure)
                self.assertEqual([item['issue'] for item in issues], expected)

    def test_axis_tilt_and_nonuniform_stroke_are_distinct(self):
        figure = {'segments': [{'name': 'x-axis', 'points': [[20, 80], [280, 80]],
                                'axis': 'horizontal', 'uniform': True}]}
        raster = Image.new('L', (302, 150), 'white')
        draw = ImageDraw.Draw(raster)
        draw.line([(18, 80), (150, 80)], fill='black', width=3)
        draw.line([(150, 80), (285, 80)], fill='black', width=8)
        self.assertEqual([r['issue'] for r in self.audit(raster, figure)[0]], ['figure_stroke_width_varies'])
        tilted = Image.new('L', (302, 150), 'white')
        ImageDraw.Draw(tilted).line([(20, 73), (280, 91)], fill='black', width=3)
        self.assertIn('figure_ink_off_geometry', [r['issue'] for r in self.audit(tilted, figure)[0]])

    def test_normal_density_requires_its_normalized_peak(self):
        figure = {'map': {'origin': [120, 175], 'scale': [30, 180]},
                  'curves': [{'name': 'N', 'kind': 'normal_density', 'mean': 1, 'sigma': 0.6,
                              'domain': [-0.6, 2.6]}]}
        for amplitude, expected in ((1, []), (0.72, ['figure_ink_off_geometry'])):
            with self.subTest(amplitude=amplitude):
                image = Image.new('L', (225, 180), 'white')
                xs = [i / 50 for i in range(-30, 131)]
                ys = [amplitude * exp(-((x - 1) / 0.6) ** 2 / 2) / (0.6 * sqrt(2 * pi)) for x in xs]
                points = [(120 + 30 * x, 175 - 180 * y) for x, y in zip(xs, ys)]
                ImageDraw.Draw(image).line(points, fill='black', width=3)
                findings, _ = self.audit(image, figure)
                self.assertEqual([item['issue'] for item in findings], expected)


if __name__ == '__main__':
    unittest.main()
