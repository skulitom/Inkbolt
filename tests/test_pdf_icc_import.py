"""Read calibrated fills, edit their components and verify the delivered ICC stream."""

import base64
import copy
import shutil
import unittest

from cmyk_fixtures import cmyk_profile
from native_vector_fixture import pdf
from pdf_reader import Pdf
from test_device_color_cli import gray_profile
from test_ink_delivery_cli import painted
from test_pdf_blends_cli import poppler_rgb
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


def spot_objects(raw, values, program, group=b''):
    count = len(values)
    paper = [0] * count if count == 4 else [1] * count
    numbers = lambda v: b' '.join(str(c).encode() for c in v)
    table = objects(raw, count, program, page=group)
    entry = b'[/Separation /Panel#20Blue [/ICCBased 5 0 R] 6 0 R]'
    table[2] = table[2].replace(b'/Cal [/ICCBased 5 0 R]', b'/Ink ' + entry + b' /Same ' + entry)
    table[6] = (
        b'<< /FunctionType 2 /Domain [0 1] /C0 ['
        + numbers(paper)
        + b'] /C1 ['
        + numbers(values)
        + b'] /Range ['
        + b'0 1 ' * count
        + b'] /N 1 >>'
    )
    return table


def blended_page(mode=b'Multiply', *, grouped=True, calibrated_page=True):
    group = b'/Group << /S /Transparency /CS [/ICCBased 5 0 R] /I true >>'
    ink = b'/ColorSpace << /Ink [/ICCBased 5 0 R] >>'
    background = b'/Ink cs .62 .17 .77 scn 0 0 48 40 re f '
    front = b'/Front gs /Ink cs .31 .65 .23 scn 8 7 26 22 re f'
    resources = b'<< ' + ink + b' /ExtGState << /Front << /BM /' + mode + b' /ca .625 >> >> >>'
    if grouped:
        table = pages.page_objects(
            b'/Ink cs .13 .74 .53 scn 0 0 48 40 re f /Layer gs /Art Do',
            fields=group if calibrated_page else b'',
            resources=b'<< ' + ink + b' /ExtGState << /Layer << /BM /Screen /ca .7 >> >> /XObject << /Art 6 0 R >> >>')
        table[6] = pages.stream(background + front,
                                b'/Subtype /Form /BBox [3 2 43 37] ' + group + b' /Resources ' + resources)
    else:
        table = pages.page_objects(background + front, fields=group, resources=resources)
    table[5] = pages.stream(linear_profile(gamma=1), b'/N 3 /Alternate /DeviceRGB')
    return pdf(table)


class ProfiledPdf(unittest.TestCase):
    setUp = pages.EditablePdfPage.setUp
    invoke = pages.EditablePdfPage.invoke
    read = pages.EditablePdfPage.read
    edit = pages.EditablePdfPage.edit

    def export(self, doc, options):
        return self.invoke(dict(command='document.export', format='pdf', document=doc, pdf_options=options))

    def test_calibrated_shadings_keep_their_mask_clip_and_independent_hard_stop(self):
        from test_pdf_gradient_opacity import sheet
        from test_profiles_cli import builtin

        for kind in ('linear', 'radial'):
            with self.subTest(kind=kind):
                original = sheet(kind)
                original['output_profile'] = builtin('srgb')
                source = Pdf(self.export(original, {})).data
                opened = self.read(source)
                doc = opened['document']
                owner, = [i for i in doc['items'] if i.get('artwork_mask')]
                self.assertEqual(owner['artwork_mask']['mode'], 'luminance')
                paint = copy.deepcopy(owner['content']['fill'])
                self.assertEqual(paint['type'], kind)
                self.assertEqual(paint['stops'][2], {'offset': .5, 'color': [65, 80, 230, 255]})
                paint['stops'][2]['color'] = [255, 255, 0, 255]
                edited = self.edit(doc, [dict(op='fill', id=owner['id'], paint=paint)])
                untouched = lambda d: [i for i in d['items'] if i['id'] != owner['id']]
                self.assertEqual(untouched(edited), untouched(doc))
                deliveries = []
                for _ in range(3):
                    reader = Pdf(self.export(edited, opened['page']['pdf_options']))
                    deliveries.append(reader.data)
                    color, = [s for s in reader.streams.values() if b' sh\n' in s and b'W n\n' in s]
                    self.assertIn(b'0.75 0 0 0.75 0 0 cm\n10 8 m\n120 8 l\n120 80 l\n10 80 l\nh\nW n', color)
                    self.assertEqual(sum(b'1.5 0 0 0.75 14 11 cm' in s for s in reader.streams.values()), 2)
                    opened = self.read(reader.data)
                    edited = opened['document']
                    self.assertEqual(len(edited['items']), len(doc['items']))
                    self.assertEqual(edited['output_profile'], doc['output_profile'])
                    recovered, = [i for i in edited['items'] if i.get('artwork_mask')]
                    self.assertEqual(recovered['content']['fill'], paint)
                self.assertEqual(deliveries, [deliveries[0]] * 3)

    def test_gradient_requires_exact_working_default_and_reproducible_color_policy(self):
        from test_pdf_gradient_opacity import sheet
        from test_profiles_cli import builtin

        reader = Pdf(self.export(dict(sheet('linear'), output_profile=builtin('srgb')), {}))
        working = reader.streams[reader.pages[0]['Group']['CS'][1]]
        resources = (b'<< /ColorSpace << /DefaultRGB [/ICCBased 5 0 R] >> '
                     b'/Shading << /G 6 0 R >> /ExtGState << /P << /UseBlackPtComp /OFF >> >> >>')
        table = pages.page_objects(b'/P gs /G sh', resources=resources,
                                   fields=b'/Group << /S /Transparency /CS [/ICCBased 7 0 R] >>')
        table[1] = table[1].replace(b'/Catalog', b'/Catalog /Version /2.0')
        table[5] = pages.stream(working, b'/N 3')
        table[6] = (b'<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 32 0] /Extend [true true] '
                    b'/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>')
        table[7] = pages.stream(linear_profile(), b'/N 3')
        opened = self.read(pdf(table))
        self.assertEqual(opened['document']['items'][0]['content']['fill']['type'], 'linear')
        for index, bad in [(5, table[7]), (4, pages.stream(b'/G sh')),
                           (2, table[2].replace(b'/OFF', b'/Default')),
                           (2, table[2].replace(b'/OFF', b'/OFF /RI /AbsoluteColorimetric')),
                           (2, table[2].replace(b'/DefaultRGB', b'/Other'))]:
            failure = self.read(pdf({**table, index: bad}), 1)
            self.assertEqual((failure['code'], failure['details']['object']), ('UNSUPPORTED', 4))
            self.assertIn('gradient', failure['message'])

    def test_calibrated_path_and_group_keep_independent_blends_and_opacities(self):
        opened = self.read(blended_page())
        doc, options = opened['document'], opened['page']['pdf_options']
        foreground, = [i for i in doc['items'] if i.get('blend') == 'multiply']
        group, = [i for i in doc['items'] if i.get('blend') == 'screen']
        self.assertEqual((group['opacity'], group['pdf_blending_profile']), (.7, doc['output_profile']))
        self.assertTrue(group['clip']['pdf_form_box'])
        fill = foreground['content']['fill']
        self.assertEqual(fill['opacity'], .625)
        self.assertEqual(doc['swatches'][fill['swatch']]['definition']['color']['components'], [.31, .65, .23])
        edited = self.edit(doc, [dict(op='properties', id=foreground['id'], blend='difference', opacity=.5)])
        delivery = self.export(edited, options)
        self.assertEqual(delivery['pdf']['blend_modes'], ['Difference', 'Screen'])
        reader = Pdf(delivery)
        clipped, = [o for o in reader.objects.values() if isinstance(o, dict)
                    and o.get('Subtype') == 'Form' and o.get('BBox') == [3, 3, 43, 38]]
        self.assertEqual(clipped['Group']['CS'], reader.pages[0]['Group']['CS'])
        paint = painted(reader)[-1]
        self.assertEqual((paint['state']['BM'], paint['state']['ca'], paint['values']),
                         ('Difference', .3125, [.31, .65, .23]))
        reopened = self.read(reader.data)['document']
        self.assertEqual(reopened['swatches'], doc['swatches'])
        self.assertEqual(reopened['output_profile'], doc['output_profile'])
        self.assertIn('enclosing RGB blending profile',
                      self.read(blended_page(calibrated_page=False), 1)['message'])

    def test_color_dodge_preserves_profiled_palette_bytes_and_fractional_operands(self):
        profile = linear_profile(gamma=1)
        table = pages.page_objects(
            b'/Ink cs .1234 .625 .9 scn 0 0 48 40 re f /Dodge gs /Palette cs 0 scn 0 0 32 40 re f',
            fields=b'/Group << /S /Transparency /CS [/ICCBased 5 0 R] >>',
            resources=(b'<< /ColorSpace << /Ink [/ICCBased 5 0 R] '
                       b'/Palette [/Indexed [/ICCBased 5 0 R] 0 <01feff>] >> '
                       b'/ExtGState << /Dodge << /BM /ColorDodge >> >> >>'))
        table[1] = table[1].replace(b'/Catalog', b'/Catalog /Version /2.0')
        table[5] = pages.stream(profile, b'/N 3')
        opened = self.read(pdf(table))
        reader = Pdf(self.export(opened['document'], opened['page']['pdf_options']))
        back, front = painted(reader)
        self.assertEqual(back['values'], [.1234, .625, .9])
        self.assertEqual(back['space'][0], 'ICCBased')
        self.assertEqual(front['space'], ['Indexed', back['space'], 0, bytes([1, 254, 255])])
        self.assertEqual(reader.streams[back['space'][1]], profile)
        self.assertEqual((front['state']['BM'], front['values']), ('ColorDodge', [0]))
        self.assertEqual(self.read(reader.data)['document']['swatches'], opened['document']['swatches'])

    def test_repeated_calibrated_export_keeps_an_isolated_alpha_mask_editable(self):
        gray_group = b'/Group << /S /Transparency /CS /DeviceGray /I true >>'
        bounds = b'/Subtype /Form /BBox [0 0 48 40] '
        table = pages.page_objects(
            b'/Ink cs .5 .75 .25 scn 0 0 48 40 re f /Masked gs .4 .2 .8 scn 0 0 48 40 re f',
            fields=b'/Group << /S /Transparency /CS [/ICCBased 5 0 R] /I true >>',
            resources=(b'<< /ColorSpace << /Ink [/ICCBased 5 0 R] >> /ExtGState << /Masked '
                       b'<< /BM /Multiply /SMask << /S /Alpha /G 6 0 R >> >> >> >>'))
        table[5] = pages.stream(linear_profile(gamma=1), b'/N 3')
        table[6] = pages.stream(b'/Art Do', bounds + gray_group + b' /Resources << /XObject << /Art 7 0 R >> >>')
        table[7] = pages.stream(b'/Fade gs 1 g 4 6 28 14 re f', bounds + gray_group
                                + b' /Resources << /ExtGState << /Fade << /ca .65 >> >> >>')
        source = pdf(table)
        deliveries = []
        for _ in range(4):
            opened = self.read(source)
            document = opened['document']
            self.assertTrue(any(i.get('artwork_mask', {}).get('mode') == 'alpha' for i in document['items']))
            self.assertTrue(any(i.get('blend') == 'multiply' for i in document['items']))
            self.assertTrue(any(i['content'].get('fill') == {'rgba': [1, 1, 1, .65]} for i in document['items']))
            source = Pdf(self.export(document, opened['page']['pdf_options'])).data
            deliveries.append(source)
        self.assertEqual(deliveries[2:], [deliveries[1]] * 2)
        mask_fill, = [i for i in document['items'] if i['content'].get('fill') == {'rgba': [1, 1, 1, .65]}]
        paint = {'rgba': [1, 1, 1, .35]}
        revised = self.edit(document, [dict(op='fill', id=mask_fill['id'], paint=paint)])
        exported = self.export(revised, opened['page']['pdf_options'])
        reopened = self.read(Pdf(exported).data)['document']
        self.assertIn(paint, [i['content'].get('fill') for i in reopened['items']])

    @unittest.skipUnless(shutil.which('pdftoppm'), 'calibrated PDF pixel comparison requires pdftoppm')
    def test_calibrated_blends_match_independently_drawn_paths_and_clipped_groups(self):
        for grouped in (False, True):
            with self.subTest(grouped=grouped):
                source = blended_page(grouped=grouped)
                opened = self.read(source)
                options = opened['page']['pdf_options']
                doc = opened['document']
                foreground, = [i for i in doc['items'] if i.get('blend') == 'multiply']
                edited = self.edit(doc, [dict(op='properties', id=foreground['id'], blend='difference')])
                edited_pdf = Pdf(self.export(edited, options)).data
                reference = blended_page(b'Difference', grouped=grouped)
                again = self.read(edited_pdf)
                repeat = Pdf(self.export(again['document'], again['page']['pdf_options'])).data
                original_pixels = poppler_rgb(source, 144, 96, 80)
                edited_pixels = poppler_rgb(reference, 144, 96, 80)
                self.assertNotEqual(original_pixels, edited_pixels)
                self.assertEqual(poppler_rgb(Pdf(self.export(doc, options)).data, 144, 96, 80), original_pixels)
                self.assertEqual(poppler_rgb(edited_pdf, 144, 96, 80), edited_pixels)
                self.assertEqual(poppler_rgb(repeat, 144, 96, 80), edited_pixels)

    def test_rgb_page_blending_and_scoped_defaults_survive_placement_and_tint_edits(self):
        blend = linear_profile(gamma=1)
        source_rgb = linear_profile(gamma=2)
        group = b'/Group << /S /Transparency /CS /Blend /I true >>'
        program = (b'1 0 0 rg 0 0 8 8 re f q /Fade gs /Stamp cs .25 scn 4 0 8 8 re f Q '
                   b'/Mark Do /DeviceRGB cs 0 0 1 sc 16 0 4 4 re f')
        resources = (b'<< /ColorSpace << /DefaultRGB [/ICCBased 5 0 R] /Blend [/ICCBased 6 0 R] '
                     b'/Stamp [/Separation /Lake /DeviceRGB << /FunctionType 2 /Domain [0 1] /N 1 '
                     b'/C0 [1 1 1] /C1 [.25 .5 .75] >>] >> /ExtGState << /Fade << /ca .5 >> >> '
                     b'/XObject << /Mark 7 0 R >> >>')
        table = pages.page_objects(program, fields=group, resources=resources)
        table[5] = pages.stream(source_rgb, b'/N 3', compress=True)
        table[6] = pages.stream(blend, b'/N 3', compress=True)
        table[7] = pages.stream(b'0 1 0 rg 12 0 4 4 re f', b'/Type /XObject /Subtype /Form /BBox [0 0 48 40] '
                                b'/Resources << /ColorSpace << /DefaultRGB [/ICCBased 6 0 R] >> >> '
                                b'/Group << /S /Transparency /CS /DeviceRGB /I true >>')
        for placed in (False, True):
            with self.subTest(placed=placed):
                opened = self.read(pdf(table), as_placement=placed)
                doc = opened['document']
                self.assertEqual(base64.b64decode(doc['output_profile']['data']), blend)
                self.assertEqual(doc['vector_canvas']['process_space'], 'rgb')
                self.assertEqual(opened['page']['pdf_options'], {'color':'native_inks'})
                shapes = [i for i in doc['items'] if i['content']['type'] == 'vector']
                fills = [i['content']['fill'] for i in shapes]
                swatches = [doc['swatches'][f['swatch']] for f in fills]
                colors = [s['definition'].get('color') or s['definition']['alternate'] for s in swatches]
                self.assertEqual([base64.b64decode(c['encoding']['profile']['data']) for c in colors],
                                 [source_rgb, source_rgb, blend, source_rgb])
                self.assertEqual([c['components'] for c in colors], [[1,0,0], [.25,.5,.75], [0,1,0], [0,0,1]])
                self.assertEqual(colors[0]['pdf_black_point'], 'reader_default')
                self.assertEqual((swatches[1]['pdf_colorant'], fills[1]['tint'], fills[1]['opacity']),
                                 ('Lake', .25, .5))
                revised = self.edit(doc, [dict(op='fill', id=shapes[1]['id'], paint=dict(fills[1], tint=.75))])
                delivery = self.export(revised, opened['page']['pdf_options'])
                reader = Pdf(delivery)
                self.assertEqual(reader.streams[reader.pages[0]['Group']['CS'][1]], blend)
                reopened = self.read(base64.b64decode(delivery['data']))['document']
                self.assertEqual(reopened['output_profile'], doc['output_profile'])
                self.assertEqual(reopened['swatches'], doc['swatches'])
                self.assertEqual([i['content']['fill']['tint'] for i in reopened['items']
                                  if i['content']['type'] == 'vector'], [1,.75,1,1])

        untagged = dict(table)
        untagged[2] = table[2].replace(b'/DefaultRGB', b'/Other')
        untagged[4] = pages.stream(b'/Stamp cs .5 scn 4 0 8 8 re f')
        error = self.read(pdf(untagged),1)
        self.assertEqual(error['code'], 'UNSUPPORTED')
        self.assertIn('DefaultRGB',error['message'])

        for replacement, cause in ((b'/CS [/ICCBased 5 0 R] /I false', 'nonisolated'),
                                   (b'/CS /DeviceCMYK /I true', 'color space')):
            broken = dict(table)
            broken[7] = table[7].replace(b'/CS /DeviceRGB /I true', replacement)
            error = self.read(pdf(broken), 1)
            self.assertIn(cause, error['message'])
        broken = dict(table)
        broken[6] = pages.stream(gray_profile(), b'/N 1', compress=True)
        self.assertIn('three channels', self.read(pdf(broken), 1)['message'])

    def test_placed_rgb_profile_survives_transfer_to_a_different_sheet(self):
        source_profile = linear_profile(gamma=1)
        host_profile = linear_profile(gamma=2)
        group = b'/Group << /S /Transparency /CS /Cal /I true >>'
        source = objects(source_profile, 3, b'/Cal cs 1 0 0 sc 1 1 20 20 re f', page=group)
        placed = self.read(pdf(source), as_placement=True)
        frame = placed['placement']['item_id']
        host = objects(host_profile, 3, b'/Cal cs 0 .5 0 sc 0 0 36 36 re f', page=group)
        opened = self.read(pdf(host))
        revised = self.edit(opened['document'], [
            dict(op='transfer', transfer=dict(source=placed['document'], ids=[frame], prefix='figure')),
            dict(op='transform', id='figure-' + frame, matrix=[1, 0, 0, 1, 3, 2]),
        ])
        self.assertEqual(revised['output_profile'], opened['document']['output_profile'])
        moved = next(i for i in revised['items'] if i['id'] == 'figure-' + frame)
        self.assertEqual(moved['pdf_blending_profile'], placed['document']['output_profile'])
        result = self.export(revised, opened['page']['pdf_options'])
        reader = Pdf(result)
        self.assertEqual(reader.streams[reader.pages[0]['Group']['CS'][1]], host_profile)
        group_profiles = [
            reader.streams[obj['Group']['CS'][1]] for obj in reader.objects.values()
            if isinstance(obj, dict) and obj.get('Subtype') == 'Form'
            and isinstance(obj.get('Group', {}).get('CS'), list)
        ]
        self.assertIn(source_profile, group_profiles)
        reopened = self.read(base64.b64decode(result['data']))['document']
        self.assertEqual(reopened['output_profile'], revised['output_profile'])
        self.assertIn(moved['pdf_blending_profile'], [i.get('pdf_blending_profile') for i in reopened['items']])

    def test_rgb_default_applies_to_indexed_fills_and_refuses_unrepresentable_image_samples(self):
        source = linear_profile(gamma=1)
        table = pages.page_objects(
            b'/Palette cs 1 sc 0 0 4 4 re f',
            resources=(b'<< /ColorSpace << /DefaultRGB [/ICCBased 5 0 R] '
                       b'/Palette [/Indexed /DeviceRGB 1 <0000004080ff>] >> /XObject << /Pic 6 0 R >> >>'),
        )
        table[5] = pages.stream(source, b'/N 3')
        opened = self.read(pdf(table))
        (ink,) = opened['document']['swatches'].values()
        color = ink['definition']['color']
        self.assertEqual(base64.b64decode(color['encoding']['profile']['data']), source)
        self.assertEqual(color['components'], [64 / 255, 128 / 255, 1])
        table[4] = pages.stream(b'/Pic Do')
        table[6] = pages.stream(bytes([64, 128, 255]), b'/Type /XObject /Subtype /Image '
                                b'/Width 1 /Height 1 /ColorSpace /DeviceRGB /BitsPerComponent 8')
        self.assertIn('remapped profile', self.read(pdf(table), 1)['message'])

    def test_indexed_profile_selects_native_components_and_preserves_edits(self):
        for space, raw, entry in (('gray', gray_profile(), [41]),
                                  ('rgb', linear_profile(gamma=2), [1, 254, 128]),
                                  ('cmyk', cmyk_profile(), [1, 127, 254, 35])):
            with self.subTest(space=space):
                size = len(entry)
                source = pages.page_objects(
                    b'/P cs 0 scn 0 0 20 30 re f /State gs 1 sc 20 0 24 30 re f',
                    resources=(b'<< /ColorSpace << /P [/Indexed 6 0 R 1 7 0 R] /DefaultRGB [/ICCBased 8 0 R] >> '
                               b'/ExtGState << /State << /RI /AbsoluteColorimetric /UseBlackPtComp /OFF >> >> >>'))
                source[1] = source[1].replace(b'/Catalog', b'/Catalog /Version /2.0')
                source[5] = pages.stream(raw, b'/N %d' % size, compress=True)
                source[6] = b'[/ICCBased 5 0 R]'
                source[7] = pages.stream(bytes(size) + bytes(entry), compress=True)
                source[8] = pages.stream(linear_profile(gamma=1), b'/N 3')
                opened = self.read(pdf(source))
                doc = opened['document']
                key = doc['items'][1]['content']['fill']['swatch']
                color = doc['swatches'][key]['definition']['color']
                self.assertEqual(color['components'], [v / 255 for v in entry])
                self.assertEqual(color['encoding']['space'], space)
                self.assertEqual(base64.b64decode(color['encoding']['profile']['data']), raw)
                self.assertEqual((color['intent'], color.get('pdf_black_point', 'off')), ('absolute_colorimetric', 'off'))
                selection = {'intent': 'relative_colorimetric', 'pdf_black_point': 'inherited'}
                self.assertEqual(doc['items'][1]['content']['fill']['pdf_selection_policy'], selection)
                first = doc['items'][0]['content']['fill']['swatch']
                self.assertEqual(doc['swatches'][first]['definition']['color']['components'], [0] * size)
                new_swatch = copy.deepcopy(doc['swatches'][key])
                values = [0.25] * size
                new_swatch['definition']['color']['components'] = values
                edited = self.edit(doc, [dict(op='swatch', id=key, swatch=new_swatch)])
                delivery = self.export(edited, opened['page']['pdf_options'])
                reader = Pdf(delivery)
                again = self.read(base64.b64decode(delivery['data']))['document']
                self.assertEqual(again['items'][1]['content']['fill']['pdf_selection_policy'], selection)
                a, b = painted(reader)
                self.assertEqual((a['values'], b['values']), ([0] * size, values))
                self.assertEqual(reader.streams[b['space'][1]], raw)
                self.assertEqual(b['state']['RI'], 'AbsoluteColorimetric')
                source[7] = pages.stream(bytes(2 * size - 1))
                self.assertEqual(self.read(pdf(source), 1)['code'], 'INVALID_PDF')

    def test_spot_tints_and_profile_are_editable_on_grouped_and_ungrouped_pages(self):
        group = b'/Group << /S /Transparency /CS /DeviceCMYK >>'
        for raw, values in (
            (gray_profile(), [0.5]),
            (linear_profile(gamma=2), [0.25, 0.5, 0.75]),
            (cmyk_profile(), [0.125, 0.25, 0.5, 0.75]),
        ):
            for page, mode in ((b'', 'native_inks_ungrouped'), (group, 'native_inks')):
                with self.subTest(channels=len(values), mode=mode):
                    table = spot_objects(
                        raw, values, b'/Ink cs 1 2 4 4 re f /Same cs .375 scn 8 2 4 4 re f', page
                    )
                    opened = self.read(pdf(table))
                    doc = opened['document']
                    self.assertEqual(opened['page']['pdf_options'], {'color': mode})
                    self.assertEqual(
                        opened['color_policy'], 'retained_ICC_components_spot_alternates_and_rendering_intent'
                    )
                    (key,) = doc['swatches']
                    spot = doc['swatches'][key]
                    self.assertEqual(spot['pdf_colorant'], 'Panel Blue')
                    alt = spot['definition']['alternate']
                    self.assertEqual(alt['components'], values)
                    self.assertEqual(base64.b64decode(alt['encoding']['profile']['data']), raw)
                    first, second = doc['items']
                    self.assertEqual(first['content']['fill']['tint'], 1)
                    fill = second['content']['fill']
                    self.assertEqual((fill['swatch'], fill['tint']), (key, 0.375))
                    revised = self.edit(doc, [dict(op='fill', id=second['id'], paint=dict(fill, tint=0.75))])
                    delivery = self.export(revised, opened['page']['pdf_options'])
                    reader = Pdf(delivery)
                    a, b = painted(reader)
                    self.assertEqual(a['space'], b['space'])
                    self.assertEqual(a['space'][0], 'Separation')
                    self.assertEqual(reader.streams[a['space'][2][1]], raw)
                    self.assertEqual(reader.get(a['space'][3])['C1'], values)
                    self.assertEqual([a['values'], b['values']], [[1], [0.75]])
                    saved = self.read(base64.b64decode(delivery['data']))['document']
                    self.assertEqual(saved['swatches'], doc['swatches'])

    def test_placing_a_page_twice_can_reuse_its_exact_spot_plate(self):
        table = spot_objects(linear_profile(), [0.25, 0.5, 0.75], b'/Ink cs .375 scn 2 2 3 3 re f')
        opened = self.read(pdf(table), as_placement=True)
        frame = opened['placement']['item_id']
        source = opened['document']
        (ink,) = source['swatches']
        path = next(i['id'] for i in source['items'] if i['content']['type'] == 'vector')
        source['swatches']['half'] = dict(name='Half', definition=dict(type='tint', base=ink, tint=0.5))
        body = next(i for i in source['items'] if i['id'] == path)
        body['content']['fill']['swatch'] = 'half'
        sheet = self.invoke(dict(command='document.create', id='sheet', kind='vector', width=96, height=40))

        def transfer(prefix, **options):
            return dict(op='transfer', transfer=dict(source=source, ids=[frame], prefix=prefix, **options))

        first = self.edit(sheet, [transfer('first')])
        first_ink = 'first-' + ink
        first['swatches'][first_ink]['name'] = 'Press label'
        failure = self.invoke(dict(command='document.edit', document=first, expected_revision=first['revision'], operations=[transfer('second')]), 1)
        self.assertEqual(failure['code'], 'INVALID_SWATCH')
        moved = self.invoke(dict(command='document.edit', document=first, expected_revision=first['revision'], operations=[
            transfer('second', reuse_spot_plates=True),
            dict(op='transform', id='second-' + frame, matrix=[1, 0, 0, 1, 48, 0]),
        ]))
        doc = moved['document']
        self.assertEqual(moved['changes'][0]['details']['swatch_ids'], {ink: first_ink, 'half': 'second-half'})
        self.assertEqual(doc['swatches'][first_ink], first['swatches'][first_ink])
        self.assertEqual(set(doc['swatches']), {first_ink, 'first-half', 'second-half'})
        self.assertEqual(doc['swatches']['second-half']['definition']['base'], first_ink)
        fill = dict(body['content']['fill'], swatch='second-half', tint=0.75)
        edited = self.edit(doc, [dict(op='fill', id='second-' + path, paint=fill)])
        delivery = self.export(edited, opened['page']['pdf_options'])
        records = painted(Pdf(delivery))
        self.assertEqual([r['values'] for r in records], [[0.1875], [0.375]])
        self.assertEqual(records[0]['space'], records[1]['space'])
        self.assertEqual(len(delivery['swatches']['pages'][0]['spots']), 1)
        source['swatches'][ink]['definition']['alternate']['components'][0] = 0.125
        failure = self.invoke(dict(command='document.edit', document=first, expected_revision=first['revision'], operations=[
            transfer('second', reuse_spot_plates=True)
        ]), 1)
        self.assertEqual(failure['code'], 'INVALID_SWATCH')
        self.assertIn('alternate', failure['message'])

    def test_one_spot_keeps_paint_specific_intents_and_black_point_settings(self):
        program = (
            b'/Ink cs /Perceptual ri .5 scn 0 2 2 2 re f '
            b'q /Abs gs /Same cs .75 scn 4 2 2 2 re f Q 8 2 2 2 re f'
        )
        data = pdf(spot_objects(linear_profile(), [0.2, 0.5, 0.75], program)).replace(
            b'%PDF-1.7', b'%PDF-2.0'
        )
        opened = self.read(data)
        doc = opened['document']
        (key,) = doc['swatches']
        alt = doc['swatches'][key]['definition']['alternate']
        self.assertEqual((alt['intent'], alt['pdf_black_point']), ('perceptual', 'inherited'))
        fills = [i['content']['fill'] for i in doc['items']]
        self.assertEqual(
            [f.get('profile_policy') for f in fills],
            [None, {'intent': 'absolute_colorimetric', 'pdf_black_point': 'off'}, None],
        )
        delivery = self.export(doc, opened['page']['pdf_options'])
        spots = delivery['swatches']['pages'][0]['spots']
        self.assertEqual([s['alternate'] for s in spots], [alt])
        records = painted(Pdf(delivery))
        self.assertEqual(
            [r['state']['RI'] for r in records], ['Perceptual', 'AbsoluteColorimetric', 'Perceptual']
        )
        self.assertEqual([r['state'].get('UseBlackPtComp') for r in records], [None, 'OFF', None])
        self.assertTrue(all(r['space'] == records[0]['space'] for r in records))
        reopened = self.read(base64.b64decode(delivery['data']))['document']
        self.assertEqual(reopened['swatches'], doc['swatches'])
        self.assertEqual(
            [i['content']['fill'] for i in reopened['items'] if i['content']['type'] == 'vector'], fills
        )

    def test_spot_alternate_conflicts_and_invalid_tint_ranges_are_located(self):
        program = b'/Ink cs .5 scn 0 2 2 2 re f /Same cs .5 scn 4 2 2 2 re f'
        table = spot_objects(linear_profile(), [0.25, 0.5, 0.75], program)
        for a, b in (
            (b'/C0 [1 1 1]', b'/C0 [0 0 0]'),
            (b'/C1 [0.25 0.5 0.75]', b'/C1 [1]'),
            (b'/Range [0 1 0 1 0 1 ]', b'/Range [0 1]'),
            (b'/N 1', b'/N 2'),
        ):
            changed = dict(table)
            self.assertIn(a, changed[6])
            changed[6] = changed[6].replace(a, b)
            error = self.read(pdf(changed), 1)
            self.assertEqual(error['details']['object'], 4)
        changed = dict(table)
        changed[2] = changed[2].replace(
            b'/Same [/Separation /Panel#20Blue [/ICCBased 5 0 R] 6 0 R]',
            b'/Same [/Separation /Panel#20Blue [/ICCBased 5 0 R] 7 0 R]',
        )
        changed[7] = changed[6].replace(b'/C1 [0.25', b'/C1 [0.125')
        error = self.read(pdf(changed), 1)
        self.assertIn('Conflicting alternate', error['message'])
        self.assertEqual(error['details']['object'], 4)

    def test_profiled_spot_overprint_and_frame_compositing(self):
        source = spot_objects(
            linear_profile(),
            [0.25, 0.5, 0.75],
            b'0 1 0 0 k 0 0 18 8 re f /Ink cs /OP gs .375 scn 4 2 4 4 re f',
        )
        source[2] = source[2].replace(b'/ExtGState <<', b'/ExtGState << /OP << /op true /OPM 1 >> ')
        for group in (b'', b'/Group << /S /Transparency /CS /DeviceCMYK >>'):
            table = dict(source)
            table[3] = table[3].replace(b'/Contents', group + b' /Contents')
            opened = self.read(pdf(table))
            paints = [i['content']['fill'] for i in opened['document']['items']]
            self.assertEqual(paints[-1]['overprint'], 'preserve_nonzero')
            delivery = self.export(opened['document'], opened['page']['pdf_options'])
            record = painted(Pdf(delivery))[-1]
            self.assertTrue(record['state']['op'])
            self.assertEqual(record['state']['OPM'], 1)
            saved = self.read(base64.b64decode(delivery['data']))['document']
            self.assertEqual(
                [i['content']['fill'] for i in saved['items'] if i['content']['type'] == 'vector'], paints
            )
        # An opaque clipped frame needs no intermediate transparency buffer.
        table = spot_objects(gray_profile(), [0.5], b'/Ink cs .5 scn 4 2 4 4 re f')
        opened = self.read(pdf(table), as_placement=True)
        frame = opened['placement']['item_id']
        opts = opened['page']['pdf_options']

        def form_groups(doc):
            return [
                o['Group']
                for o in Pdf(self.export(doc, opts)).objects.values()
                if isinstance(o, dict) and o.get('Subtype') == 'Form' and 'Group' in o
            ]

        self.assertEqual(form_groups(opened['document']), [])
        faded = self.edit(opened['document'], [dict(op='properties', id=frame, opacity=0.5)])
        self.assertTrue(any(g.get('I') for g in form_groups(faded)))

    def test_per_paint_policy_rejects_an_unmanaged_replacement(self):
        table = spot_objects(
            gray_profile(), [0.5], b'/Ink cs .375 scn 0 2 2 2 re f /Perceptual ri 4 2 2 2 re f'
        )
        doc = self.read(pdf(table))['document']
        (key,) = doc['swatches']
        replacement = copy.deepcopy(doc['swatches'][key])
        replacement['definition']['alternate'] = dict(space='srgb', components=[0.5, 0.5, 0.5])
        refusal = self.invoke(
            dict(
                command='document.edit',
                document=doc,
                expected_revision=doc['revision'],
                operations=[dict(op='swatch', id=key, swatch=replacement)],
            ),
            1,
        )
        self.assertEqual(refusal['code'], 'INVALID_SWATCH')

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
