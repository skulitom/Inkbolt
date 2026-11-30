"""Reopen painted labels with a licensed font and verify their editable geometry."""
import base64
from contextlib import closing
import hashlib
import itertools
import unittest

from native_vector_fixture import pdf
from test_mcp import Client
from test_pdf_import import page_objects, stream
import test_pdf_searchable as searchable


def character_map(rows):
    return (b'/CIDInit /ProcSet findresource begin 12 dict begin begincmap '
            b'/CIDSystemInfo << /Registry (Inkbolt) /Ordering (Fixture) /Supplement 0 >> def '
            b'/CMapName /Fixture def /CMapType 2 def '
            b'1 begincodespacerange <0000> <FFFF> endcodespacerange ' + rows +
            b' endcmap CMapName currentdict /CMap defineresource pop end end')


def label_objects(font, show=b'<00020003> Tj', rows=b'1 beginbfrange <0002> <0003> <0041> endbfrange'):
    objects = page_objects(
        b'0 1 0 rg 32 2 10 7 re f q 0 0 1 rg BT /F 10 Tf 1 0 0 1 4 24 Tm ' + show + b' ET Q',
        resources=b'<< /Font << /F 5 0 R >> >>')
    objects.update({
        5: b'<< /Type /Font /Subtype /Type0 /BaseFont /Fixture /Encoding /Identity-H '
           b'/DescendantFonts [6 0 R] /ToUnicode 9 0 R >>',
        6: b'<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Fixture '
           b'/CIDSystemInfo << /Registry (Inkbolt) /Ordering (Fixture) /Supplement 0 >> '
           b'/FontDescriptor 7 0 R /CIDToGIDMap /Identity /W [2 [600 650]] >>',
        7: b'<< /Type /FontDescriptor /FontName /Fixture /Flags 4 /FontFile2 8 0 R >>',
        8: stream(font, compress=True),
        9: stream(character_map(rows)),
    })
    return objects


def byte_label_objects(font, show):
    """The one-byte code 32 paints an A, and code 33 paints a B."""
    objects = label_objects(font, show)
    objects[5] = (b'<< /Type /Font /Subtype /Type1 /BaseFont /Fixture /FirstChar 32 /LastChar 33 '
                  b'/Widths [600 650] /FontDescriptor 7 0 R /ToUnicode 9 0 R '
                  b'/Encoding << /Type /Encoding /Differences [32 /shape2 /shape3] >> >>')
    del objects[6]
    objects[7] = objects[7].replace(b'/FontFile2', b'/FontFile3')
    objects[8] = stream(font, b'/Subtype /OpenType', compress=True)
    mapping = character_map(b'1 beginbfrange <20> <21> <0041> endbfrange')
    objects[9] = stream(mapping.replace(b'<0000> <FFFF>', b'<00> <FF>'))
    return objects


def ink_label_objects(font, *, cff=False, last=None):
    a, b = (b'<20>', b'<21>') if cff else (b'<0002>', b'<0003>')
    objects = byte_label_objects(font, a + b' Tj') if cff else label_objects(font)
    objects[2] = objects[2].replace(b'/Font <<', b'/ColorSpace << /Ink [/Separation /Marine /DeviceCMYK '
        b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [.25 .5 0 .125] /N 1 >>] >> '
        b'/ExtGState << /On << /op true >> /Fade << /ca .5 >> >> /Font <<')
    objects[4] = stream(b'.25 .5 0 .125 k 4 3 32 4 re f BT /F 10 Tf 1 0 0 1 4 24 Tm ' +
        a + b' Tj /Ink cs .625 scn ' + b + b' Tj 1 0 0 1 4 12 Tm ' + (last or a) + b' Tj ET')
    return objects


class EditablePdfText(unittest.TestCase):
    setUp = searchable.SearchablePdfTests.setUp
    install = searchable.SearchablePdfTests.install
    invoke = searchable.SearchablePdfTests.invoke
    document = searchable.SearchablePdfTests.document
    edit = searchable.SearchablePdfTests.edit
    export = searchable.SearchablePdfTests.export

    def open(self, data, expected=0, **kwargs):
        path = self.directory / 'label.pdf'
        path.write_bytes(data)
        result = self.invoke(dict(command='pdf.import', id='reopened', source_path=str(path),
                                  color_policy='encoded_srgb', **kwargs), expected)
        self.assertEqual(path.read_bytes(), data)
        return result

    def bind(self, data):
        error = self.open(data, 1)
        self.assertEqual(error['code'], 'PDF_FONT_NOT_BOUND')
        self.assertIn('decoded_byte_offset', error['details'])
        return dict(font_root=str(self.store), font_bindings=[
            dict(embedded_sha256=error['details']['embedded_sha256'], font_id='local', font=self.font)])

    def test_named_and_cid_compact_and_truetype_whole_and_subset(self):
        for cff, permissions in itertools.product((False, True), (8, 0x108)):
            with self.subTest(cff=cff, permissions=permissions):
                source = searchable.font_bytes(cff, permissions)
                self.install(source)
                original = self.document(text='AB fi', wrap=False)
                original['resolution_ppi'] = 72
                data = base64.b64decode(self.export(original, 'require_searchable')['data'])
                options = self.bind(data)
                receipt = self.open(data, **options)
                doc = receipt['document']
                frames = [i['content']['frame'] for i in doc['items'] if i['content']['type'] == 'text']
                self.assertEqual([f['text'] for f in frames], ['A', 'B', ' ', 'fi'])
                self.assertEqual(doc['fonts'], {'local': self.font})
                info, = receipt['font_sources']
                self.assertEqual(info['font_id'], 'local')
                self.assertEqual(info['embedded_sha256'] == hashlib.sha256(source).hexdigest(), permissions == 0x108)
                render = lambda d: self.invoke(dict(command='document.render', document=d, font_root=str(self.store)))['data']
                self.assertEqual(render(original), render(doc))
                self.assertEqual(self.source.read_bytes(), source)

    def test_process_and_spot_labels_remain_editable_and_searchable_on_their_plates(self):
        for cff in (False, True):
            with self.subTest(cff=cff):
                font = searchable.font_bytes(cff=cff)
                self.install(font)
                objects = ink_label_objects(font, cff=cff)
                data = pdf(objects)
                doc = self.open(data, **self.bind(data))['document']
                self.assertEqual(doc['vector_canvas']['process_space'], 'cmyk')
                path, *labels = doc['items']
                paints = [i['content']['frame']['style']['fill'] for i in labels]
                self.assertEqual(paints[0], path['content']['fill'])
                self.assertEqual(paints[1], paints[2])
                self.assertEqual(paints[1]['tint'], .625)
                self.assertEqual(doc['swatches'][paints[1]['swatch']]['pdf_colorant'], 'Marine')
                self.assertEqual([i['content']['frame']['text'] for i in labels], list('ABA'))
                changed = self.edit(doc, [dict(op='text_range', id=labels[2]['id'], start=0, end=1, text='B')])
                artifact = self.invoke(dict(command='document.export', document=changed, format='pdf',
                    font_root=str(self.store), pdf_options=dict(color='native_inks', text='require_searchable')))
                self.assertGreater(artifact['pdf']['text_delivery']['embedded_font_programs'], 0)
                saved = base64.b64decode(artifact['data'])
                reopened = self.open(saved, **self.bind(saved))['document']
                frames = [i['content']['frame'] for i in reopened['items'] if i['content']['type'] == 'text']
                self.assertEqual([f['text'] for f in frames], list('ABB'))
                self.assertEqual([f['style']['fill'] for f in frames], paints)
                self.assertEqual(reopened['swatches'], doc['swatches'])

    def test_calibrated_fill_survives_searchable_text_edit(self):
        from test_profiles_cli import linear_profile
        font = searchable.font_bytes()
        self.install(font)
        objects = label_objects(font)
        objects[2] = objects[2].replace(b'/Font <<', b'/ColorSpace << /Cal [/ICCBased 10 0 R] >> /Font <<')
        objects[4] = stream(b'BT /F 10 Tf 1 0 0 1 4 24 Tm /Cal cs .25 .5 .75 scn /Perceptual ri <0002> Tj ET')
        objects[10] = stream(linear_profile(gamma=2), b'/N 3', compress=True)
        data = pdf(objects)
        opened = self.open(data, **self.bind(data))
        doc = opened['document']
        label, = doc['items']
        swatch = label['content']['frame']['style']['fill']['swatch']
        self.assertEqual(doc['swatches'][swatch]['definition']['color']['intent'], 'perceptual')
        edited = self.edit(doc, [dict(op='text_range', id=label['id'], start=0, end=1, text='B')])
        artifact = self.invoke(dict(command='document.export', format='pdf', document=edited,
            font_root=str(self.store), pdf_options={**opened['page']['pdf_options'], 'text':'require_searchable'}))
        saved = base64.b64decode(artifact['data'])
        reopened = self.open(saved, **self.bind(saved))['document']
        frames = [i['content']['frame'] for i in reopened['items'] if i['content']['type'] == 'text']
        self.assertEqual([(f['text'], f['style']['fill']['swatch']) for f in frames], [('B', swatch)])
        self.assertEqual(reopened['swatches'], doc['swatches'])

    def test_profiled_spot_tint_and_second_label_policy_survive_searchable_delivery(self):
        from test_device_color_cli import gray_profile
        font = searchable.font_bytes()
        self.install(font)
        objects = label_objects(font)
        objects[2] = objects[2].replace(b'/Font <<', b'/ColorSpace << /Plate [/Separation /Sea [/ICCBased 10 0 R] '
            b'<< /FunctionType 2 /Domain [0 1] /N 1 /C0 [1] /C1 [.25] >>] >> /Font <<')
        objects[4] = stream(b'BT /F 10 Tf 1 0 0 1 4 24 Tm /Plate cs .375 scn <0002> Tj '
                            b'/Perceptual ri .75 scn <0003> Tj ET')
        objects[10] = stream(gray_profile(), b'/N 1', compress=True)
        data = pdf(objects)
        opened = self.open(data, **self.bind(data))
        doc = opened['document']
        artifact = self.invoke(dict(command='document.export', format='pdf', document=doc,
            font_root=str(self.store), pdf_options={**opened['page']['pdf_options'], 'text':'require_searchable'}))
        saved = base64.b64decode(artifact['data'])
        emitted = self.open(saved, **self.bind(saved))['document']
        self.assertEqual(emitted['swatches'], doc['swatches'])
        key, = doc['swatches']
        self.assertEqual(doc['swatches'][key]['pdf_colorant'], 'Sea')
        frames = [i['content']['frame'] for i in emitted['items'] if i['content']['type']=='text']
        self.assertEqual([(f['text'],f['style']['fill']['tint']) for f in frames],[('A',.375),('B',.75)])
        self.assertEqual(frames[1]['style']['fill']['profile_policy']['intent'], 'perceptual')

    def test_refuses_mixed_ink_pages_and_unsupported_text_compositing_at_source(self):
        font = searchable.font_bytes()
        self.install(font)
        objects = ink_label_objects(font)
        options = self.bind(pdf(objects))
        for state, reason in ((b'/On gs', 'text overprint'), (b'/Fade gs', 'opaque normal fill'),
                              (b'0 g', 'native pdf pages')):
            objects[4] = stream(b'1 0 0 0 k 1 1 3 2 re f BT /F 10 Tf 1 0 0 1 4 24 Tm '
                                + state + b' <0002> Tj ET')
            result = self.open(pdf(objects), 1, **options)
            self.assertEqual(result['code'], 'UNSUPPORTED')
            self.assertIn(reason, result['message'].lower())
            self.assertEqual(result['details']['object'], 4)
            self.assertIsInstance(result['details']['decoded_byte_offset'], int)

    def test_spot_only_text_keeps_word_spacing_and_fill_after_the_text_object(self):
        font = searchable.font_bytes(cff=True)
        self.install(font)
        objects = ink_label_objects(font, cff=True)
        program = b'BT /F 10 Tf 1 0 0 1 4 24 Tm /Ink cs .5 sc 2 Tw ( !) Tj ET'
        objects[4] = stream(program)
        data = pdf(objects)
        options = self.bind(data)
        doc = self.open(data, **options)['document']
        self.assertEqual(doc['vector_canvas']['process_space'], 'cmyk')
        frame = doc['items'][0]['content']['frame']
        span, = frame['ranges']
        self.assertEqual((span['start'], span['end'], span['style']['tracking']), (0, 1, 2))
        fill = frame['style']['fill']
        self.assertEqual(span['style']['fill'], fill)
        self.assertEqual(list(doc['swatches']), [fill['swatch']])
        objects[4] = stream(program + b' 1 1 2 2 re f')
        with_path = self.open(pdf(objects), **options)['document']
        self.assertEqual(with_path['items'][0], doc['items'][0])
        self.assertEqual(with_path['items'][1]['content']['fill'], fill)

    def test_palette_label_reports_expansion_and_retains_the_effective_color(self):
        font = searchable.font_bytes()
        self.install(font)
        objects = label_objects(font, b'/Colors cs 1 sc <0002> Tj')
        objects[2] = objects[2].replace(b'/Font <<', b'/ColorSpace << /Colors '
            b'[/Indexed /DeviceRGB 1 <00000022AA55>] >> /Font <<')
        data = pdf(objects)
        result = self.open(data, **self.bind(data))
        self.assertTrue(any('palette' in loss for loss in result['losses']))
        frame = result['document']['items'][-1]['content']['frame']
        self.assertEqual(frame['style']['fill'], [34, 170, 85, 255])

    def test_revise_one_contiguous_label_via_workspace(self):
        font = searchable.font_bytes()
        self.install(font)
        data = pdf(label_objects(font))
        opts = self.bind(data)
        opts['font_root'] = 'fonts'
        with closing(Client(workspace=self.directory)) as client:
            client.initialize()
            receipt = client.success('pdf.import', id='reopened', source_path='label.pdf',
                                     color_policy='encoded_srgb', **opts)
        doc = receipt['document']
        label, = [i for i in doc['items'] if i['content']['type'] == 'text']
        self.assertEqual(label['content']['frame']['text'], 'AB')
        changed = self.edit(doc, [dict(op='text_range', id=label['id'], start=0, end=2, text='BA')])
        reference = self.open(pdf(label_objects(font, b'<00030002> Tj')), **{**opts, 'font_root': str(self.store)})['document']
        other = lambda d: [i for i in d['items'] if i['id'] != label['id']]
        self.assertEqual(other(doc), other(changed))
        comparable = lambda d: self.invoke(dict(command='document.render', document=d, font_root=str(self.store)))['data']
        self.assertNotEqual(comparable(doc), comparable(changed))
        self.assertEqual(comparable(changed), comparable(reference))
        self.assertGreater(self.export(changed, 'require_searchable')['pdf']['text_delivery']['embedded_font_programs'], 0)

    def test_line_matrices_and_consecutive_strings(self):
        font = searchable.font_bytes()
        self.install(font)
        show = br'(\000\002) Tj <0003> Tj 0 -12 TD <0002> Tj T* <0003> Tj'
        data = pdf(label_objects(font, show))
        doc = self.open(data, **self.bind(data))['document']
        labels = [i for i in doc['items'] if i['content']['type'] == 'text']
        self.assertEqual([i['content']['frame']['text'] for i in labels], list('ABAB'))
        positions = [i['transform'][4:] for i in labels]
        x, y = positions[0]
        self.assertEqual(positions[1:], [[x+6, y], [x, y+12], [x, y+24]])

    def test_quoted_lines_reuse_line_origin_and_keep_spacing_after_the_last_character(self):
        font = searchable.font_bytes()
        self.install(font)
        setup = b'0 1 -1 0 12 8 Tm 9 TL <0002> Tj '
        short = setup + b"""4 1.5 <00020003> " <0002> Tj <0003> '"""
        long = setup + b'4 Tw 1.5 Tc T* <00020003> Tj <0002> Tj T* <0003> Tj'
        data = pdf(label_objects(font, short))
        options = self.bind(data)
        doc = self.open(data, **options)['document']
        self.assertEqual(doc, self.open(pdf(label_objects(font, long)), **options)['document'])
        labels = [i for i in doc['items'] if i['content']['type'] == 'text']
        self.assertEqual([i['content']['frame']['text'] for i in labels], ['A', 'AB', 'A', 'B'])
        x, y = labels[0]['transform'][4:]
        self.assertEqual([i['transform'][4:] for i in labels[1:]], [[x+9,y], [x+9,y-15.5], [x+18,y]])
        self.assertEqual(labels[1]['content']['frame']['style']['tracking'], 1.5)
        for malformed in (b"'", b'<0002> 0 0 "', b'<0002> "', b'0 [<0002>] Tj', b'0 0 [<0002>] "'):
            error = self.open(pdf(label_objects(font, malformed)), 1, **options)
            self.assertEqual(error['code'], 'INVALID_PDF')
            self.assertEqual(error['details']['object'], 4)

    def test_spacing_respects_multibyte_codes_and_restores_the_graphics_state(self):
        font = searchable.font_bytes()
        self.install(font)
        show = (b'8 TL 9 -.5 <00200003> " <0002> Tj ET q 99 Tw 2 Tc '
                b'BT <0002> Tj ET Q BT <0002> Tj')
        rows = b'3 beginbfchar <0020> <0041> <0002> <0041> <0003> <0042> endbfchar'
        objects = label_objects(font, show, rows)
        glyphs = bytearray(2 * 33)
        for code, glyph in ((2, 2), (3, 3), (32, 2)):
            glyphs[2 * code + 1] = glyph
        objects[10] = stream(bytes(glyphs))
        objects[6] = objects[6].replace(b'/Identity /W [2 [600 650]]', b'10 0 R /W [2 [600 650] 32 [600]]')
        data = pdf(objects)
        doc = self.open(data, **self.bind(data))['document']
        labels = [item for item in doc['items'] if item['content']['type'] == 'text']
        self.assertEqual(labels[0]['content']['frame']['text'], 'AB')
        self.assertEqual(labels[1]['transform'][4], 15.5)
        self.assertEqual([i['content']['frame']['style']['tracking'] for i in labels], [-.5, -.5, 2, -.5])

    def test_byte_code_32_retains_word_spacing_and_editable_text(self):
        font = searchable.font_bytes(cff=True)
        self.install(font)
        short = b'8 TL 3 1 ( !) " (! ) Tj (!) Tj'
        data = pdf(byte_label_objects(font, short))
        options = self.bind(data)
        doc = self.open(data, **options)['document']
        labels = [i for i in doc['items'] if i['content']['type'] == 'text']
        frames = [i['content']['frame'] for i in labels]
        self.assertEqual([f['text'] for f in frames], ['AB', 'BA', 'B'])
        self.assertEqual([i['transform'][4] for i in labels], [4, 21.5, 39])
        for index, frame in enumerate(frames[:2]):
            span, = frame['ranges']
            self.assertEqual((span['start'], span['end'], span['style']['tracking']), (index, index+1, 4))
        edited = self.edit(doc, [dict(op='text_range', id=labels[0]['id'], start=1, end=2, text='A')])
        self.assertEqual(edited['items'][doc['items'].index(labels[0])]['content']['frame']['text'], 'AA')
        self.assertGreater(self.export(edited, 'require_searchable')['pdf']['text_delivery']['embedded_font_programs'], 0)

    def test_positioned_array_preserves_each_run_and_advances_only_the_text_matrix(self):
        font = searchable.font_bytes()
        self.install(font)
        show = (br'2 0 0 1 5 21 Tm 10 TL [-50 (\000\002) 200 -75.0 <0003> () 50] TJ '
                b'[] TJ <0002> Tj T* <0003> Tj')
        data = pdf(label_objects(font, show))
        options = self.bind(data)
        doc = self.open(data, **options)['document']
        labels = [item for item in doc['items'] if item['content']['type'] == 'text']
        self.assertEqual([item['content']['frame']['text'] for item in labels], list('ABAB'))
        y = labels[0]['transform'][5]
        self.assertEqual([item['transform'][4:] for item in labels], [[6,y],[15.5,y],[27.5,y],[5,y+10]])

        revised = self.edit(doc, [dict(op='text_range', id=labels[1]['id'], start=0, end=1, text='A')])
        render = lambda d: self.invoke(dict(command='document.render', document=d, font_root=str(self.store)))['data']
        original_pixels = render(doc)
        self.assertNotEqual(original_pixels, render(revised))
        for first_line, actual in [(b'<0003>', doc), (b'<0002>', revised)]:
            reference = (b'2 0 0 1 6 21 Tm <0002> Tj 2 0 0 1 15.5 21 Tm ' + first_line +
                         b' Tj 2 0 0 1 27.5 21 Tm <0002> Tj 2 0 0 1 5 11 Tm <0003> Tj')
            expected = self.open(pdf(label_objects(font, reference)), **options)['document']
            self.assertEqual(render(actual), render(expected))

    def test_horizontal_scale_and_rise_preserve_runs_advances_and_saved_state(self):
        font = searchable.font_bytes(cff=True)
        self.install(font)
        show = (b'2 Tw 1 Tc 50 Tz 3 Ts [( ) 200 (!)] TJ 125 Tz -2 Ts ( !) Tj 8 TL T* (!) Tj '
                b'ET q -100 Tz 5 Ts BT 1 0 0 1 36 12 Tm (!) Tj ET Q BT 1 0 0 1 20 14 Tm (!) Tj')
        # Independently positioned runs express the same six baselines, with
        # the scale baked into Tm and no Tz or Ts anywhere in the reference.
        reference = (b'2 Tw 1 Tc .5 0 0 1 4 27 Tm ( ) Tj .5 0 0 1 7.5 27 Tm (!) Tj '
                     b'1.25 0 0 1 11.25 22 Tm ( !) Tj 1.25 0 0 1 4 14 Tm (!) Tj '
                     b'-1 0 0 1 36 17 Tm (!) Tj 1.25 0 0 1 20 12 Tm (!) Tj')
        inputs = pdf(byte_label_objects(font, show))
        options = self.bind(pdf(byte_label_objects(font, b'(!) Tj')))
        expected = self.open(pdf(byte_label_objects(font, reference)), **options)['document']
        doc = self.open(inputs, **options)['document']
        self.assertEqual(doc, expected)
        labels = [i for i in doc['items'] if i['content']['type'] == 'text']
        self.assertEqual([i['content']['frame']['text'] for i in labels], ['A','B','AB','B','B','B'])
        changed = self.edit(doc, [dict(op='text_range', id=labels[2]['id'], start=1, end=2, text='A')])
        self.assertEqual([i['transform'] for i in changed['items']], [i['transform'] for i in doc['items']])
        saved = base64.b64decode(self.export(changed, 'require_searchable')['data'])
        reopened = self.open(saved, **self.bind(saved))['document']
        render = lambda d: self.invoke(dict(command='document.render', document=d, font_root=str(self.store)))['data']
        self.assertEqual(render(changed), render(reopened))
        self.assertNotEqual(render(changed), render(doc))
        for bad, code in [(b'0 Tz (!) Tj','UNSUPPORTED'), (b'Ts (!) Tj','INVALID_PDF'),
                          (b'10 20 Tz (!) Tj','INVALID_PDF')]:
            error = self.open(pdf(byte_label_objects(font, bad)), 1, **options)
            self.assertEqual(error['code'], code)
            self.assertEqual(error['details']['object'], 4)

    def test_text_array_rejects_mismatched_operators_and_non_text_values(self):
        font = searchable.font_bytes()
        self.install(font)
        options = self.bind(pdf(label_objects(font)))
        for show in (b'<0002> TJ', b'[<0003>] Tj', b'TJ', b'[<0002> [30]] TJ',
                     b'[<0002> /Name] TJ', b'[null] TJ', b'[true] TJ', b'[4 0 R] TJ'):
            with self.subTest(show=show):
                error = self.open(pdf(label_objects(font, show)), 1, **options)
                self.assertEqual(error['code'], 'INVALID_PDF')
                self.assertEqual(error['details']['object'], 4)
                self.assertIsInstance(error['details']['decoded_byte_offset'], int)

    def test_rejects_wrong_width_glyph_unicode_and_unimplemented_text_state(self):
        font = searchable.font_bytes()
        self.install(font)
        opts = self.bind(pdf(label_objects(font)))
        for show, rows, edit_width in [
            (b'<00020003> Tj', b'2 beginbfchar <0002> <0041> <0003> <0042> endbfchar', True),
            (b'<0002> Tj', b'1 beginbfchar <0002> <0042> endbfchar', False),
            (b'<0003> Tj', b'1 beginbfchar <0002> <0041> endbfchar', False),
            (b'<0002> Tj', b'1 beginbfchar <0002> <D800> endbfchar', False),
            (b'<0002> Tj', b'2 beginbfchar <0002> <0041> <0002> <0041> endbfchar', False),
            (b'1 Tr <0002> Tj', b'1 beginbfchar <0002> <0041> endbfchar', False),
        ]:
            with self.subTest(show=show, rows=rows, width=edit_width):
                objects = label_objects(font, show, rows)
                if edit_width:
                    objects[6] = objects[6].replace(b'600 650', b'601 649')
                error = self.open(pdf(objects), 1, **opts)
                self.assertIn(error['code'], ('UNSUPPORTED', 'INVALID_PDF'))
                self.assertEqual(error['details']['object'], 4)

    def test_checks_painted_outlines_and_bound_file_identity(self):
        font = searchable.font_bytes()
        self.install(font)
        objects = label_objects(font, b'<0002> Tj')
        data = pdf(objects)
        opts = self.bind(data)
        objects[6] = objects[6].replace(b'/CIDToGIDMap /Identity', b'/CIDToGIDMap 10 0 R')
        objects[10] = stream(bytes([0, 0, 0, 0, 0, 7]))
        mismatch = self.open(pdf(objects), 1, **opts)
        self.assertEqual(mismatch['code'], 'UNSUPPORTED')
        self.assertIn('outline', mismatch['message'].lower())
        pinned, = opts['font_bindings']
        changed = dict(pinned, embedded_sha256='0'*64)
        error = self.open(data, 1, **{**opts, 'font_bindings':[changed]})
        self.assertEqual(error['details']['embedded_sha256'], hashlib.sha256(font).hexdigest())
        duplicate = self.open(data, 1, **{**opts, 'font_bindings':[pinned, pinned]})
        self.assertEqual(duplicate['code'], 'INVALID_PDF')

    def test_declines_color_font_program_even_if_a_plain_outline_is_present(self):
        tables = searchable.tables(searchable.font_bytes())
        tables[b'COLR'] = bytes(14)
        source = pdf(label_objects(searchable.sfnt(tables)))
        error = self.open(source, 1)
        self.assertEqual(error['code'], 'UNSUPPORTED')
        self.assertEqual(error['details']['object'], 4)
