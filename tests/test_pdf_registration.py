"""Editable all-plate paths, registration geometry and native separation samples."""

import base64
import unittest

from advertised_limits import capabilities
from native_vector_fixture import pdf
from pdf_reader import Pdf
from test_pdf_blends_cli import pymupdf
import test_pdf_import as pages
import test_vector_plates_cli as plates


RAMP = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [1 1 1 1] /N 1 >>'
RESOURCES = (b'<< /ColorSpace << /Reg [/Separation /All /DeviceCMYK ' + RAMP + b'] >> '
             b'/ExtGState << /Faint << /CA .25 >> /Over << /OP true /op false >> '
             b'/BlackPoint << /UseBlackPtComp /OFF >> >> >>')
CMYK_GROUP = b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>'


class RegistrationTests(unittest.TestCase):
    setUp = pages.EditablePdfPage.setUp
    read = pages.EditablePdfPage.read
    invoke = pages.EditablePdfPage.invoke
    edit = pages.EditablePdfPage.edit

    def open(self, program, expected=0, fields=b'', **options):
        table = pages.page_objects(program, resources=RESOURCES, fields=fields)
        return self.read(pdf(table), expected, **options)

    def test_edit_strokes_and_reopen_their_width_tint_and_geometry(self):
        opened = self.open(b'/Reg CS .25 SCN 2 w 1 J 2 j 3 M 1 3 m 15 3 l S '
                           b'q 1 SCN 3 w 2 0 0 1 5 4 cm 0 1 m 3 7 6 0 8 1 c s Q '
                           b'0 10 m 15 10 l S', as_placement=True)
        doc = opened['document']
        self.assertEqual(opened['page']['registration_ink'], 'All')
        self.assertEqual(opened['page']['pdf_options'], {'color': 'native_inks_ungrouped'})
        self.assertTrue(doc['items'][0]['content']['frame']['pdf_pass_through'])
        a, b, c = [i for i in doc['items'] if i['content']['type'] == 'vector']
        stroke = a['content']['stroke']
        self.assertEqual((stroke['color'], stroke['cap'], stroke['join'], stroke['miter_limit']),
                         ({'registration': .25}, 'round', 'bevel', 3))
        self.assertEqual(c['content']['stroke'], stroke)
        self.assertEqual(b['content']['stroke']['width'], 3)
        self.assertEqual(b['content']['geometry']['commands'][-1], {'verb': 'close'})
        revised = self.edit(doc, [dict(op='vector', id=a['id'], geometry=a['content']['geometry'],
                                       stroke=dict(stroke, width=4, color={'registration': .75}))])
        delivery = self.invoke(dict(command='document.export', document=revised, format='pdf',
                                    pdf_options=opened['page']['pdf_options']))
        self.assertEqual(delivery['pdf']['registration_paints'], 3)
        reader = Pdf(delivery)
        self.assertNotIn('Group', reader.pages[0])
        self.assertEqual(sum(isinstance(o, list) and o[:3] == ['Separation', 'All', 'DeviceCMYK']
                             for o in reader.objects.values()), 1)
        saved = self.read(base64.b64decode(delivery['data']))
        vectors = [i['content'] for i in saved['document']['items'] if i['content']['type'] == 'vector']
        self.assertEqual([(c['stroke']['width'], c['stroke']['color']['registration']) for c in vectors],
                         [(4, .75), (3, 1), (2, .25)])
        self.assertEqual([c['geometry'] for c in vectors],
                         [i['content']['geometry'] for i in (a, b, c)])
        for fmt in ('svg', 'pdf'):
            error = self.invoke(dict(command='document.export', document=revised, format=fmt), 1)
            self.assertEqual(error['code'], 'UNSUPPORTED')

    def test_rgb_and_process_pens_keep_their_editable_geometry_and_separate_color_state(self):
        data = (b'0 1 0 rg 1 0 0 RG 3 w 2 J 2 j 4 M 1 1 m 9 7 l S '
                b'q 2 0 0 1 3 4 cm /DeviceCMYK CS 1 0 .5 0 SCN 2 w 1 J '
                b'2 3 m 3 7 6 8 11 3 c s Q 1 8 m 7 8 l S 1 1 4 4 re f')
        opened = self.open(data, fields=CMYK_GROUP)
        doc = opened['document']
        self.assertTrue(opened['page']['device_rgb_in_cmyk_group'])
        lines = [i for i in doc['items'] if i['content'].get('stroke')]
        self.assertEqual(len(lines), 3)
        first, ink, last = [i['content']['stroke'] for i in lines]
        self.assertEqual((first['width'], first['cap'], first['join'], first['miter_limit'], first['color']),
                         (3, 'square', 'bevel', 4, [255,0,0,255]))
        self.assertEqual(first, last)
        self.assertEqual(doc['swatches'][ink['color']['swatch']]['definition']['color']['components'],
                         [1,0,.5,0])
        self.assertEqual(doc['items'][-1]['content']['fill'], [0,255,0,255])
        edited = self.edit(doc, [dict(op='vector', id=lines[1]['id'],
                                      geometry=lines[1]['content']['geometry'], stroke=dict(ink, width=5))])
        delivered = self.invoke(dict(command='document.export', format='pdf', document=edited,
                                     pdf_options=opened['page']['pdf_options']))
        streams = b'\n'.join(Pdf(delivered).streams.values())
        self.assertEqual(streams.count(b'\nS\n'), 3)
        self.assertIn(b'1 0 0 RG', streams)
        self.assertIn(b'1 0 0.5 0 K', streams)
        reopened = self.read(base64.b64decode(delivered['data']))['document']
        restored = [i for i in reopened['items'] if i['content'].get('stroke')]
        self.assertEqual([i['content']['stroke']['width'] for i in restored], [3,5,3])
        for before, after in zip(lines, restored, strict=True):
            self.assertEqual(before['content']['geometry'], after['content']['geometry'])
            self.assertEqual(before['transform'], after['transform'])

    def test_process_pen_refusals_are_located_and_fancy_document_pens_keep_their_outlines(self):
        for extra in (b'0 w', b'.0001 w', b'17 M', b'/Faint gs', b'/Over gs', b'[0 0] 0 d'):
            with self.subTest(extra=extra):
                err = self.open(b'1 0 0 RG '+extra+b' 2 2 m 6 8 l S', 1)
                self.assertEqual(err['details']['object'], 4)
        err = self.open(b'1 0 0 RG 2 J 3 3 m 3 3 l S', 1)
        self.assertIn('cap', err['message'])
        doc = self.open(b'1 0 0 RG 2 w 2 2 m 8 8 l S')['document']
        vector = next(i['content'] for i in doc['items'] if i['content'].get('stroke'))
        for change in ({'color':[255,0,0,128]}, {'scaling':'document'}):
            with self.subTest(change=change):
                vector['stroke'].update(change)
                delivery = self.invoke(dict(command='document.export', document=doc, format='pdf'))
                streams = b'\n'.join(Pdf(delivery).streams.values())
                self.assertNotIn(b'\nS\n', streams)
                self.assertIn(b'\nf\n', streams)
                vector['stroke'].update(color=[255,0,0,255], scaling='object')

    def test_dashed_pdf_pens_keep_pattern_phase_and_scoped_edits(self):
        resources = RESOURCES.replace(b'/Faint <<', b'/Pattern << /D 8 0 R >> /Faint <<')
        program = (b'1 0 0 RG 2 w 2 J [7 3 2] -2.5 d 2 3 m 34 3 l S '
                   b'q /Pattern gs 0 1 .25 0 K 1 .125 .25 1 2 12 cm 4 0 m 6 18 8 18 16 8 c s Q '
                   b'/Reg CS .5 SCN 2 24 m 34 24 l S [] 0 d 2 32 m 34 32 l S')
        table = pages.page_objects(program, resources=resources, fields=CMYK_GROUP)
        table[8] = b'[9 0 R 1.25]'
        table[9] = b'[0 4 2 3]'
        opened = self.read(pdf(table))
        options = opened['page']['pdf_options']
        self.assertTrue(options['editable_dashes'])
        def paths(document):
            return [item for item in document['items'] if item['content'].get('stroke')]
        lines = paths(opened['document'])
        first = dict(array=[7,3,2], offset=-2.5)
        self.assertEqual([i['content']['stroke'].get('dash') for i in lines],
                         [first, dict(array=[0,4,2,3], offset=1.25), first, None])
        self.assertEqual(lines[1]['content']['geometry']['commands'], [
            dict(verb='move', to=[4,0]), dict(verb='cubic', control1=[6,18], control2=[8,18],
                                             to=[16,8]), dict(verb='close')])
        self.assertEqual(lines[2]['content']['stroke']['color'], dict(registration=.5))
        edited = self.edit(opened['document'], [
            dict(op='stroke', id=lines[0]['id'], width=3.5)])
        delivered = self.invoke(dict(command='document.export', document=edited,
                                     format='pdf', pdf_options=options))
        self.assertEqual(delivered['pdf']['editable_dashed_pens'], 3)
        data = b'\n'.join(Pdf(delivered).streams.values())
        self.assertEqual(data.count(b'[7 3 2] -2.5 d'), 2)
        self.assertIn(b'[0 4 2 3] 1.25 d', data)
        reopened = self.read(base64.b64decode(delivered['data']))
        self.assertEqual(reopened['page']['pdf_options'], options)
        for before, after in zip(paths(edited), paths(reopened['document']), strict=True):
            self.assertEqual(before['content'], after['content'])
            self.assertEqual(before['transform'], after['transform'])

    def test_dash_array_grammar_limits_and_default_pdf_delivery(self):
        pdf_info = capabilities()['pdf']
        self.assertFalse(pdf_info['editable_dashes']['default'])
        limit = pdf_info['editable_import']['stroke_pens']['dash']['intervals']
        for data in (b'[0 0] 0 d', b'[1 -2] 0 d', b'[[2] 1] 0 d', b'[(2)] 0 d',
                     b'[4 6] d', b'0 [4 6] d', b'[4 6] 1 2 d', b'2 d',
                     b'[1] 0 J', b'[' + b'1 '*(limit+1) + b'] 0 d'):
            with self.subTest(dash=data):
                error = self.open(b'1 0 0 RG ' + data + b' 2 2 m 30 2 l S', 1)
                self.assertEqual(error['details']['object'], 4)
                self.assertNotIn('document', error)
        pattern = b'[' + b'2 '*limit + b'] -1 d'
        imported = self.open(b'1 0 0 RG ' + pattern + b' 2 2 m 30 2 l S')
        doc = imported['document']
        default = self.invoke(dict(command='document.export', document=doc, format='pdf'))
        self.assertNotIn('editable_dashed_pens', default['pdf'])
        self.assertNotIn(b'\nS\n', b'\n'.join(Pdf(default).streams.values()))
        explicit = self.invoke(dict(command='document.export', document=doc, format='pdf',
                                    pdf_options=imported['page']['pdf_options']))
        reopened = self.read(base64.b64decode(explicit['data']))['document']
        stroke, = [i['content']['stroke'] for i in reopened['items'] if i['content'].get('stroke')]
        self.assertEqual(stroke['dash'], dict(array=[2]*limit, offset=-1))
        self.assertNotIn('editable_dashes', self.open(b'1 0 0 RG [] 0 d 0 0 m 8 8 l S')
                         ['page'].get('pdf_options', {}))

        for value in (b'3', b'[[2 1]]', b'[[1 0] 2 1]', b'[[0 0] 0]', b'[[1 /Wrong] 0]'):
            resources = RESOURCES.replace(b'/Faint <<', b'/Bad << /D ' + value + b' >> /Faint <<')
            source = pdf(pages.page_objects(b'/Bad gs 1 0 0 RG 0 0 m 8 8 l S', resources=resources))
            error = self.read(source, 1)
            self.assertEqual(error['details']['object'], 4)
            self.assertNotIn('document', error)

    def test_opaque_sheared_dash_has_no_extra_form_and_faded_pen_keeps_compositing(self):
        source = b'.8 .1 .5 RG 2.5 w 2 J 2 j [0 3 5 2] 1.5 d 1 .125 .25 1 2 12 cm 4 0 m 24 1 l 16 13 l s'
        opened = self.open(source)
        doc = opened['document']
        path, = [i for i in doc['items'] if i['content'].get('stroke')]
        faded = self.edit(doc, [dict(op='properties', id=path['id'], opacity=.5)])
        for drawing, needs_form in [(doc, False), (faded, True)]:
            result = self.invoke(dict(command='document.export', document=drawing,
                                      format='pdf', pdf_options=opened['page']['pdf_options']))
            reader = Pdf(result)
            obj, = [i for i, data in reader.streams.items() if b'[0 3 5 2] 1.5 d' in data]
            self.assertEqual(reader.objects[obj].get('Subtype') == 'Form', needs_form)
            self.assertIn(b'4 0 m\n24 1 l\n16 13 l', reader.streams[obj])

    def test_registration_on_existing_and_additional_spot_plates(self):
        doc = self.open(b'/Reg cs .5 scn 4 2 5 5 re f /Reg CS .75 SC 2 w 1 10 m 12 10 l S',
                        fields=CMYK_GROUP)['document']
        doc['swatches'] = {'a': plates.spot('Blue'), 'b': plates.spot('Bronze')}
        doc['items'][:0] = [plates.rect('base-a', plates.named('a'), (0, 0, 48, 40)),
                            plates.rect('base-b', plates.named('b'), (0, 0, 48, 40))]
        samples = [[6, 35], [6, 30], [1, 1]]
        result = plates.VectorPlateTests.plates(self, doc, samples=samples)
        self.assertEqual([p['id'] for p in result['plates']], ['cyan', 'magenta', 'yellow', 'black', 'a', 'b'])
        self.assertEqual([s['ink_fractions'] for s in result['samples']],
                         [[.5] * 6, [.75] * 6, [0, 0, 0, 0, 0, 1]])

    def test_standalone_print_keeps_a_spot_sheet_without_a_page_group(self):
        spot = b'/Lake [/Separation /Lake /DeviceCMYK ' + RAMP.replace(b'[1 1 1 1]', b'[1 .5 0 0]') + b'] '
        resources = RESOURCES.replace(b'/Reg [', spot + b'/Reg [')
        program = b'/Lake cs .75 scn 0 0 48 40 re f /Reg CS .5 SCN 1.5 w 2.5 2.5 m 44.5 34.5 l S'
        opened = self.read(pdf(pages.page_objects(program, resources=resources)), as_placement=True)
        self.assertEqual(opened['page']['pdf_options'], {'color': 'native_inks_ungrouped'})
        delivery = self.invoke(dict(command='document.export', document=opened['document'], format='pdf',
                                    pdf_options=opened['page']['pdf_options']))
        self.assertNotIn('Group', Pdf(delivery).pages[0])

    def test_receiving_sheet_reports_its_own_pdf_options_before_transfer(self):
        for fields, mode in ((CMYK_GROUP, 'native_inks'), (b'', 'native_inks_ungrouped')):
            sheet = self.open(b'0 .5 1 0 k 0 0 48 40 re f', fields=fields)
            self.assertEqual(sheet['page']['pdf_options'], {'color': mode})
            self.assertNotIn('placement', sheet)
        marks = self.open(b'/Reg CS .5 SCN 2 w 1 2 m 8 2 l S', as_placement=True)
        self.assertIn('destination sheet', marks['placement']['pdf_delivery'])
        self.assertNotIn('pdf_option_overrides', marks['placement'])

    def test_transferred_dashed_frame_keeps_receiver_color_and_editable_pen(self):
        def pen(width):
            return (b'/Reg CS .5 SCN [4 2] 1.5 d ' + str(width).encode()
                    + b' w 0 J 1 j 1 18 m 25 18 l 30 26 l S')
        background = b'.25 0 .5 0 k 0 0 48 40 re f'
        sheet = self.open(background, fields=CMYK_GROUP)
        figure = self.open(pen(2), as_placement=True)
        options = dict(sheet['page']['pdf_options'], **figure['placement']['pdf_option_overrides'])
        self.assertEqual(options, dict(color='native_inks', editable_dashes=True))
        self.assertEqual(figure['page']['pdf_options']['color'], 'native_inks_ungrouped')
        root = figure['placement']['item_id']
        path, = [i for i in figure['document']['items'] if i['content'].get('stroke')]
        drawing = self.edit(sheet['document'], [
            dict(op='transfer', transfer=dict(source=figure['document'], ids=[root], prefix='art')),
            dict(op='transform', id='art-' + root, matrix=[1,0,0,1,4,6]),
            dict(op='stroke', id='art-' + path['id'], width=4)])
        delivered = self.invoke(dict(command='document.export', format='pdf', document=drawing,
                                     pdf_options=options))
        reader = Pdf(delivered)
        self.assertEqual(reader.pages[0]['Group']['CS'], 'DeviceCMYK')
        self.assertEqual(delivered['pdf']['editable_dashed_pens'], 1)
        opened = self.read(reader.data)
        saved, = [i['content']['stroke'] for i in opened['document']['items'] if i['content'].get('stroke')]
        self.assertEqual((saved['width'], saved['dash']), (4, dict(array=[4,2], offset=1.5)))
        self.assertEqual(opened['page']['pdf_options'], options)
        if pymupdf:
            expected = pdf(pages.page_objects(background + b' q 1 0 0 1 4 -6 cm '
                           + b'0 0 48 40 re W n ' + pen(4) + b' Q', fields=CMYK_GROUP, resources=RESOURCES))
            with pymupdf.open(stream=expected, filetype='pdf') as ref, pymupdf.open(
                    stream=reader.data, filetype='pdf') as actual:
                self.assertEqual(actual[0].get_pixmap(dpi=144).samples, ref[0].get_pixmap(dpi=144).samples)

    def test_rgb_operands_remain_rgb_on_a_cmyk_sheet(self):
        opened = self.open(b'.25 .5 .75 rg 0 0 6 4 re f 0 1 0 .25 k 8 0 6 4 re f',
                           fields=CMYK_GROUP, as_placement=True)
        self.assertTrue(opened['page']['device_rgb_in_cmyk_group'])
        self.assertEqual(opened['document']['items'][0]['pdf_device_blending_space'], 'cmyk')
        delivery = self.invoke(dict(command='document.export', document=opened['document'], format='pdf',
                                    pdf_options=opened['page']['pdf_options']))
        reader = Pdf(delivery)
        self.assertEqual(reader.pages[0]['Group']['CS'], 'DeviceCMYK')
        self.assertFalse(any('Group' in obj for obj in reader.objects.values()
                             if isinstance(obj, dict) and obj.get('Subtype') == 'Form'))
        self.assertTrue(any(b'0.25 0.5 0.75 rg' in s for s in reader.streams.values()))

    def test_isolated_rgb_form_keeps_its_space_on_an_ungrouped_marked_page(self):
        resources = b'<< /XObject << /Art 5 0 R >> ' + RESOURCES[2:]
        table = pages.page_objects(b'/Art Do /Reg CS 2 w 1 2 m 8 2 l S', resources=resources)
        group = b'/Group << /S /Transparency /CS /DeviceRGB /I true >>'
        table[5] = pages.stream(b'.7 .1 .2 rg 1 2 4 5 re f',
                                b'/Subtype /Form /BBox [0 0 12 12] /Resources << >> ' + group)
        opened = self.read(pdf(table), as_placement=True)
        self.assertEqual([i['pdf_device_blending_space'] for i in opened['document']['items']
                          if 'pdf_device_blending_space' in i], ['rgb'])
        delivery = self.invoke(dict(command='document.export', document=opened['document'], format='pdf',
                                    pdf_options=opened['page']['pdf_options']))
        reader = Pdf(delivery)
        self.assertNotIn('Group', reader.pages[0])
        self.assertEqual([obj['Group']['CS'] for obj in reader.objects.values()
                          if isinstance(obj, dict) and obj.get('Subtype') == 'Form' and 'Group' in obj],
                         ['DeviceRGB'])

    def test_ungrouped_registration_and_a_separate_blended_object_report_the_source(self):
        resources = RESOURCES.replace(b'/Faint <<', b'/Mix << /BM /Multiply >> /Faint <<')
        program = b'q /Mix gs .1 .2 .3 rg 1 2 4 5 re f Q /Reg CS 2 w 1 2 m 8 2 l S'
        error = self.read(pdf(pages.page_objects(program, resources=resources)), 1)
        self.assertEqual(error['code'], 'UNSUPPORTED')
        self.assertEqual(error['details']['object'], 4)

    def test_edit_a_blended_path_or_form_inside_an_isolated_rgb_print_group(self):
        resources = RESOURCES.replace(b'/ColorSpace', b'/XObject << /Art 5 0 R >> /ColorSpace')
        bounds = b'/Subtype /Form /BBox [0 0 40 30] '
        group = b'/Group << /S /Transparency /I true /CS /DeviceRGB >> '
        mix = b'/Resources << /ExtGState << /Mix << /BM /Multiply /ca .625 >> >> '
        base = b'1 0 1 rg 4 6 20 18 re f /Mix gs '
        shape = b'0 1 1 rg 12 9 18 17 re f'
        for form in (False, True):
            with self.subTest(form=form):
                table = pages.page_objects(b'/Art Do /Reg CS .5 SCN 2 w 2 37 m 44 37 l S',
                                           resources=resources)
                table[5] = pages.stream(base + (b'/Part Do' if form else shape),
                                        bounds + group + mix + b'/XObject << /Part 6 0 R >> >>')
                table[6] = pages.stream(shape, bounds + group + b'/Resources << >>')
                opened = self.read(pdf(table), as_placement=True)
                self.assertEqual(opened['page']['pdf_options'], {'color': 'native_inks_ungrouped'})
                doc = opened['document']
                target, = [i for i in doc['items'] if i['blend'] == 'multiply']
                self.assertEqual(target['content']['type'], 'group' if form else 'vector')
                edited = self.edit(doc, [dict(op='properties', id=target['id'], blend='screen')])
                delivered = self.invoke(dict(command='document.export', document=edited, format='pdf',
                                             pdf_options=opened['page']['pdf_options']))
                self.assertNotIn('Group', Pdf(delivered).pages[0])
                self.assertEqual(delivered['pdf']['registration_paints'], 1)
                reopened = self.read(base64.b64decode(delivered['data']))['document']
                self.assertEqual(sum(i['blend'] == 'screen' for i in reopened['items']), 1)
                pen, = [i['content']['stroke'] for i in reopened['items'] if i['content'].get('stroke')]
                self.assertEqual(pen['color'], {'registration': .5})

                for unsupported_group in (group.replace(b'/I true', b'/I false'),
                                          group.replace(b'/CS /DeviceRGB', b'')):
                    altered = dict(table)
                    altered[5] = table[5].replace(group, unsupported_group)
                    error = self.read(pdf(altered), 1)
                    self.assertEqual(error['code'], 'UNSUPPORTED')
                    self.assertEqual(error['details']['object'], 5)

                # The form's own invocation blends against its parent sheet.
                table[4] = pages.stream(b'q /Top gs /Art Do Q /Reg CS 2 w 2 37 m 44 37 l S')
                table[2] = table[2].replace(b'/Faint <<', b'/Top << /BM /Screen >> /Faint <<')
                error = self.read(pdf(table), 1)
                self.assertEqual((error['code'], error['details']['object']), ('UNSUPPORTED', 4))

    def test_calibrated_gradient_blends_under_an_isolated_group_beside_registration(self):
        from test_pdf_gradient_opacity import sheet
        from test_profiles_cli import builtin

        art = dict(sheet('linear'), output_profile=builtin('srgb'))
        reader = Pdf(self.invoke(dict(command='document.export', document=art, format='pdf')))
        profile = reader.streams[reader.pages[0]['Group']['CS'][1]]
        resources = RESOURCES.replace(b'/ColorSpace', b'/XObject << /Art 5 0 R >> /ColorSpace')
        table = pages.page_objects(b'/Art Do /Reg CS .5 SCN 2 w 2 37 m 44 37 l S', resources=resources)
        table[5] = pages.stream(
            b'/P gs 1 0 1 rg 0 0 32 24 re f /Mix gs /G sh',
            b'/Subtype /Form /BBox [0 0 32 24] /Group << /S /Transparency /I true /CS [/ICCBased 6 0 R] >> '
            b'/Resources << /ColorSpace << /DefaultRGB [/ICCBased 6 0 R] >> /Shading << /G 7 0 R >> '
            b'/ExtGState << /P << /UseBlackPtComp /OFF >> /Mix << /BM /Multiply >> >> >>')
        table[1] = table[1].replace(b'/Catalog', b'/Catalog /Version /2.0')
        table[6] = pages.stream(profile, b'/N 3')
        table[7] = (b'<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 32 0] /Extend [true true] '
                    b'/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>')
        data = pdf(table)
        for _ in range(3):
            opened = self.read(data)
            doc = opened['document']
            self.assertEqual(opened['page']['pdf_options'], {'color': 'native_inks_ungrouped'})
            shading, = [i for i in doc['items'] if (i['content'].get('fill') or {}).get('type') == 'linear']
            blended, = [i for i in doc['items'] if i['blend'] == 'multiply']
            # The exporter can isolate a blended shading in a one-child form.
            if blended != shading:
                self.assertEqual([i for i in doc['items'] if i.get('parent') == blended['id']], [shading])
            self.assertEqual([s['color'] for s in shading['content']['fill']['stops']],
                             [[255, 0, 0, 255], [0, 0, 255, 255]])
            delivery = self.invoke(dict(command='document.export', document=doc, format='pdf',
                                        pdf_options=opened['page']['pdf_options']))
            self.assertEqual(delivery['pdf']['registration_paints'], 1)
            data = Pdf(delivery).data

    def test_alpha_mask_with_a_masked_gradient_keeps_the_mask_on_the_shading(self):
        resources = RESOURCES.replace(b'/ColorSpace', b'/XObject << /Art 5 0 R >> /ColorSpace')
        table = pages.page_objects(b'q 1 0 0 1 2.25 3.25 cm /Art Do Q /Reg CS 2 w 2 37 m 44 37 l S',
                                   resources=resources)
        bounds = b'/Subtype /Form /BBox [0 0 32 24] /Group << /S /Transparency /I true /CS '
        rgb = bounds + b'/DeviceRGB >> /Resources '
        gray = bounds + b'/DeviceGray >> /Resources '
        table[5] = pages.stream(b'1 0 1 rg 0 0 32 24 re f /Ink gs 0 0 0 rg 2 1 28 21 re f',
                                rgb + b'<< /ExtGState << /Ink << /BM /Multiply /SMask << /S /Luminosity /G 6 0 R >> >> >> >>')
        table[6] = pages.stream(b'0 g 0 0 32 24 re f /Mask gs 1 g 0 0 32 24 re f',
                                gray + b'<< /ExtGState << /Mask << /SMask << /S /Alpha /G 7 0 R >> >> >> >>')
        table[7] = pages.stream(b'1 2 24 17 re W n /Mask gs /Ramp sh',
                                rgb + b'<< /ExtGState << /Mask << /SMask << /S /Luminosity /G 8 0 R >> >> >> '
                                b'/Shading << /Ramp 9 0 R >> >>')
        table[8] = pages.stream(b'.5 g 0 0 19 24 re f', gray + b'<< >>')
        table[9] = (b'<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 32 0] /Extend [true true] '
                    b'/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 1 1] /N 1 >> >>')
        opened = self.read(pdf(table))
        delivered = self.invoke(dict(command='document.export', document=opened['document'], format='pdf',
                                     pdf_options=opened['page']['pdf_options']))
        reader = Pdf(delivered)
        gradient, = [obj for obj, data in reader.streams.items() if b' sh\n' in data]
        states = reader.objects[gradient]['Resources']['ExtGState']
        masks = [name for name, ref in states.items() if isinstance(reader.get(ref).get('SMask'), dict)]
        mask_name, = masks
        data = reader.streams[gradient]
        self.assertLess(data.index(b'/' + mask_name.encode() + b' gs'), data.index(b' sh\n'))
        again = self.read(base64.b64decode(delivered['data']))
        self.assertEqual(sum(i.get('artwork_mask', {}).get('mode') == 'alpha' for i in again['document']['items']), 1)

    def test_unrepresentable_strokes_fail_at_their_source(self):
        for op in (b'0 w', b'/Faint gs', b'/Over gs', b'2 SCN', b'[0 0] 0 d'):
            with self.subTest(op=op):
                error = self.open(b'/Reg CS '+op+b' 1 2 m 8 2 l S', 1)
                self.assertEqual(error['details']['object'], 4)
                self.assertIsInstance(error['details']['decoded_byte_offset'], int)
        table = pages.page_objects(b'/Reg CS /BlackPoint gs 1 2 m 8 2 l S', resources=RESOURCES)
        error = self.read(pdf(table).replace(b'%PDF-1.7', b'%PDF-2.0', 1), 1)
        self.assertIn('registration strokes', error['message'])
