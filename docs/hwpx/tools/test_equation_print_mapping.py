from xml.etree import ElementTree as ET
import unittest

from equation_print import aligned_images, element_size, floating_table_controls
from package_structure import PAR


class FloatingTableMappingTests(unittest.TestCase):
    def control(self, name, size, table=None, table_size=(60, 70)):
        item = dict(equation_id=name, size=size)
        if table is not None:
            item.update(floating_table=table, floating_table_size=table_size)
        return item

    def image(self, name, size, x=0, y=0):
        return dict(label=name, bbox=(x, y, x + size[0], y + size[1]))

    def pairs(self, controls, images):
        return [(c['equation_id'], i['label']) for c, i in aligned_images(controls, images)]

    def test_relocates_a_declared_contiguous_group_using_both_ordered_streams(self):
        controls = [self.control('previous', (8, 11)), self.control('table-head', (28, 12), 1),
                    self.control('table-one', (29, 11), 1), self.control('table-two', (29, 11), 1),
                    self.control('stem-one', (18, 11)), self.control('stem-two', (29, 11)),
                    self.control('next', (15, 16))]
        images = [self.image('previous', (8, 11), 31), self.image('stem-one', (18, 11), 324),
                  self.image('stem-two', (29, 11), 324, 23), self.image('table-head', (28, 12), 496),
                  self.image('table-one', (29, 11), 495, 20), self.image('table-two', (29, 11), 496, 40),
                  self.image('next', (15, 16), 31, 300)]
        self.assertEqual(self.pairs(controls, images), [(i['label'], i['label']) for i in images])

    def test_leaves_ambiguous_repeated_equal_size_offsets_unmapped(self):
        controls = [self.control('prefix', (8, 11)), self.control('table', (29, 11), 1),
                    self.control('stem', (29, 11))]
        images = [self.image('prefix', (8, 11)), self.image('stem', (29, 11), 100),
                  self.image('table', (29, 11), 490)]
        self.assertEqual(self.pairs(controls, images), [('prefix', 'prefix')])

    def test_rejects_a_sequence_that_cannot_fit_inside_the_floating_table(self):
        controls = [self.control('first-row', (29, 11), 1), self.control('second-row', (29, 11), 1),
                    self.control('stem', (8, 11))]
        images = [self.image('stem', (8, 11)), self.image('first-row', (29, 11), 490),
                  self.image('second-row', (29, 11), 490, 200)]
        self.assertEqual(self.pairs(controls, images), [('stem', 'stem')])

    def test_regular_tables_have_no_ability_to_relocate_a_repeated_size_block(self):
        controls = [self.control('first', (29, 11)), self.control('second', (29, 11)),
                    self.control('stem', (8, 11))]
        images = [self.image('stem', (8, 11)), self.image('first', (29, 11), 490),
                  self.image('second', (29, 11), 490, 20)]
        self.assertEqual(self.pairs(controls, images), [('stem', 'stem')])

    def test_does_not_relocate_on_mismatched_counts(self):
        controls = [self.control('table', (29, 11), 1), self.control('stem', (8, 11))]
        images = [self.image('table', (29, 11))]
        self.assertEqual(self.pairs(controls, images), [])

    def test_recognizes_explicit_xml_float_and_its_anchor_question(self):
        source = f'''<hp:sec xmlns:hp="{PAR[1:-1]}"><hp:p>
          <hp:run><hp:tbl textWrap="SQUARE"><hp:sz width="8300" height="9450"/>
            <hp:pos treatAsChar="0"/><hp:tr><hp:tc><hp:subList><hp:p><hp:run>
            <hp:equation id="123"/>
            </hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl></hp:run>
          <hp:run charPrIDRef="5"><hp:t>25.</hp:t></hp:run>
        </hp:p></hp:sec>'''
        floats = floating_table_controls(ET.fromstring(source), {'5'})
        self.assertEqual([(node.get('id'), info) for node, info in floats.items()],
                         [('123', (1, (83, 94.5), 25))])
        for ordinary in (source.replace('treatAsChar="0"', 'treatAsChar="1"'),
                         source.replace('textWrap="SQUARE"', 'textWrap="TOP_AND_BOTTOM"')):
            self.assertEqual(floating_table_controls(ET.fromstring(ordinary), {'5'}), {})

    def test_requires_finite_positive_absolute_hwp_dimensions(self):
        root = ET.Element(f'{PAR}equation')
        size = ET.SubElement(root, f'{PAR}sz', width='103', height='1200')
        self.assertEqual(element_size(root), (1.03, 12))
        for invalid in ('0', '-1', 'NaN', 'inf', ''):
            with self.subTest(invalid=invalid):
                size.set('width', invalid)
                self.assertIsNone(element_size(root))
        size.set('width', '1000')
        size.set('widthRelTo', 'COLUMN')
        self.assertIsNone(element_size(root))


if __name__ == '__main__':
    unittest.main()
