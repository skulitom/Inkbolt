"""Read calibrated fills, edit their components and verify the delivered ICC stream."""

import base64
import copy
import unittest

from cmyk_fixtures import cmyk_profile
from native_vector_fixture import pdf
from pdf_reader import Pdf
from test_device_color_cli import gray_profile
from test_ink_delivery_cli import painted
import test_pdf_import as pages
from test_profiles_cli import linear_profile


def objects(raw, n, program, fields=b'', page=b''):
    table = pages.page_objects(
        program,
        resources=(
            b'<< /ColorSpace << /Cal [/ICCBased 5 0 R] /Alias [/ICCBased 5 0 R] >> '
            b'/ExtGState << /Abs << /RI /AbsoluteColorimetric /UseBlackPtComp /OFF >> '
            b'/Reader << /UseBlackPtComp /Default >> >> >>'
        ),
        fields=page,
    )
    table[5] = pages.stream(raw, b'/N %d ' % n + fields, compress=True)
    return table


class ProfiledPdf(unittest.TestCase):
    setUp = pages.EditablePdfPage.setUp
    invoke = pages.EditablePdfPage.invoke
    read = pages.EditablePdfPage.read
    edit = pages.EditablePdfPage.edit

    def export(self, doc, options):
        return self.invoke(dict(command='document.export', format='pdf', document=doc, pdf_options=options))

    def test_three_spaces_preserve_profile_operands_group_and_edited_components(self):
        for space, device, raw, values in (
            ('gray', 'DeviceGray', gray_profile(), [0.5]),
            ('rgb', 'DeviceRGB', linear_profile(gamma=2), [0.25, 0.5, 0.75]),
            ('cmyk', 'DeviceCMYK', cmyk_profile(), [0.125, 0.25, 0.5, 0.75]),
        ):
            n = len(values)
            numbers = b' '.join(str(v).encode() for v in values)
            bounds = b'/Range [' + b'0 1 ' * n + b'] /Alternate /' + device.encode()
            ungrouped = objects(raw, n, b'/Cal cs ' + numbers + b' scn 4 4 20 20 re f', bounds)
            original = self.read(pdf(ungrouped))
            for grouped in (False, True):
                with self.subTest(space=space, grouped=grouped):
                    if grouped:
                        # Read a page emitted by the public native-ink writer.
                        data = base64.b64decode(
                            self.export(original['document'], dict(color='native_inks'))['data']
                        )
                        opened = self.read(data)
                    else:
                        opened = original
                    doc = opened['document']
                    mode = 'native_inks' if grouped else 'native_inks_ungrouped'
                    self.assertEqual(opened['page']['pdf_options'], dict(color=mode))
                    self.assertEqual(
                        opened['color_policy'], 'retained_ICC_process_components_and_rendering_intent'
                    )
                    (swatch,) = doc['swatches']
                    entry = doc['swatches'][swatch]
                    c = entry['definition']['color']
                    self.assertEqual(c['encoding']['space'], space)
                    self.assertEqual(base64.b64decode(c['encoding']['profile']['data']), raw)
                    self.assertEqual(c['components'], values)
                    self.assertEqual(c['pdf_black_point'], 'inherited')
                    replacement = copy.deepcopy(entry)
                    changed = [1 - v for v in values]
                    replacement['definition']['color']['components'] = changed
                    revised = self.edit(doc, [dict(op='swatch', id=swatch, swatch=replacement)])
                    reader = Pdf(self.export(revised, opened['page']['pdf_options']))
                    self.assertEqual('Group' in reader.pages[0], grouped)
                    (record,) = painted(reader)
                    self.assertEqual(record['space'][0], 'ICCBased')
                    self.assertEqual(reader.streams[record['space'][1]], raw)
                    self.assertEqual(record['state']['RI'], 'RelativeColorimetric')
                    self.assertNotIn('UseBlackPtComp', record['state'])
                    self.assertEqual(record['values'], changed)
                    self.assertEqual(doc['swatches'][swatch]['definition']['color']['components'], values)

    def test_aliases_intent_default_components_and_graphics_state(self):
        raw = linear_profile(gamma=2)
        program = (
            b'/Cal cs 0 0 2 2 re f q /Abs gs /Alias cs .25 .5 .75 sc 3 0 2 2 re f '
            b'Q /Alias cs 6 0 2 2 re f /Reader gs /Perceptual ri .25 .5 .75 scn 9 0 2 2 re f'
        )
        data = pdf(objects(raw, 3, program)).replace(b'%PDF-1.7', b'%PDF-2.0')
        opened = self.read(data)
        doc = opened['document']
        self.assertEqual(len(doc['swatches']), 3)
        keys = [item['content']['fill']['swatch'] for item in doc['items']]
        self.assertEqual(keys[0], keys[2])
        colors = [doc['swatches'][key]['definition']['color'] for key in keys]
        self.assertEqual(colors[0]['components'], [0, 0, 0])
        self.assertEqual(
            [c['intent'] for c in colors],
            ['relative_colorimetric', 'absolute_colorimetric', 'relative_colorimetric', 'perceptual'],
        )
        self.assertEqual(
            [c.get('pdf_black_point', 'off') for c in colors],
            ['inherited', 'off', 'inherited', 'reader_default'],
        )
        reader = Pdf(self.export(doc, opened['page']['pdf_options']))
        self.assertEqual(sum(v == raw for v in reader.streams.values()), 1)
        self.assertEqual(
            [r['state'].get('UseBlackPtComp') for r in painted(reader)], [None, 'OFF', None, 'Default']
        )

    def test_clipped_placement_and_mixed_rgb_reopen_with_the_original_profile(self):
        raw = linear_profile(gamma=2)
        program = b'1 0 0 rg 0 0 6 6 re f /Cal cs .25 .5 .75 scn 3 2 20 20 re f'
        placed = self.read(pdf(objects(raw, 3, program)), as_placement=True)
        doc = placed['document']
        frame = placed['placement']['item_id']
        edited = self.edit(doc, [dict(op='transform', id=frame, matrix=[1, 0, 0, 1, 3, 2])])
        delivered = self.export(edited, placed['page']['pdf_options'])
        reader = Pdf(delivered)
        self.assertNotIn('Group', reader.pages[0])
        self.assertFalse(any('Group' in obj for obj in reader.objects.values() if isinstance(obj, dict)))
        reopened = self.read(base64.b64decode(delivered['data']))
        self.assertEqual(reopened['document']['swatches'], doc['swatches'])
        self.assertEqual(reopened['page']['pdf_options'], placed['page']['pdf_options'])
        self.assertEqual(
            pages.EditablePdfPage.rgba(self, reopened['document']), pages.EditablePdfPage.rgba(self, edited)
        )

    def test_distinct_colors_share_the_profile_decode_and_obey_snapshot_budget(self):
        raw = linear_profile(large=True)
        fill = b' scn 0 0 2 2 re f '
        repeated = self.read(pdf(objects(raw, 3, b'/Cal cs ' + (b'.1 .2 .3' + fill) * 12)))
        self.assertEqual(len(repeated['document']['swatches']), 1)
        colors = b''.join(b'0 .2 .%02d' % i + fill for i in range(12))
        refusal = self.read(pdf(objects(raw, 3, b'/Cal cs ' + colors)), 1)
        self.assertEqual(refusal['code'], 'RESOURCE_LIMIT')
        self.assertIn('snapshot budget', refusal['message'])

    def test_rejects_malformed_and_unsupported_profile_semantics_at_the_source(self):
        rgb = linear_profile()
        regular = b'/Cal cs .25 .5 .75 scn 0 0 3 3 re f'
        for table in (
            objects(rgb, 4, regular),
            objects(rgb, 2, regular),
            objects(rgb, 3, regular, b'/Range [0 1]'),
            objects(rgb, 3, regular, b'/Range [0 .5 0 1 0 1]'),
            objects(rgb, 3, regular, b'/Alternate /DeviceGray'),
            objects(rgb[:-1], 3, regular),
            objects(rgb, 3, b'/Cal cs 0 0 scn 0 0 2 2 re f'),
            objects(rgb, 3, b'/Abs gs ' + regular),
            objects(rgb, 3, b'/UnknownIntent ri ' + regular),
        ):
            error = self.read(pdf(table), 1)
            self.assertEqual(error['details']['object'], 4)
            self.assertIsInstance(error['details']['decoded_byte_offset'], int)
        for fields in (b'/op true', b'/UseBlackPtComp /ON', b'/ca .5'):
            table = objects(rgb, 3, b'/Abs gs ' + regular)
            table[2] = table[2].replace(b'/RI /AbsoluteColorimetric /UseBlackPtComp /OFF', fields)
            result = self.read(pdf(table).replace(b'%PDF-1.7', b'%PDF-2.0'), 1)
            self.assertEqual(result['code'], 'UNSUPPORTED')
            self.assertEqual(result['details']['object'], 4)
        for group in (b'', b'/CS /DeviceRGB'):
            page = b'/Group << /S /Transparency ' + group + b' >>'
            self.assertEqual(self.read(pdf(objects(rgb, 3, regular, page=page)), 1)['code'], 'UNSUPPORTED')
