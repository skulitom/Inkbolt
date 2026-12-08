"""Editable PDF page graphics, located refusals and immutable sources."""
import base64
from contextlib import closing
import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest
import zlib

from native_vector_fixture import pdf
from pdf_reader import Pdf
from cmyk_fixtures import cmyk_profile
from test_profiles_cli import embedded
import test_boards_cli as boards
from test_mcp import Client


def stream(data, fields=b'', compress=False):
    if compress:
        data = zlib.compress(data)
        fields += b' /Filter /FlateDecode'
    return b'<< ' + fields + b' /Length %d >>\nstream\n' % len(data) + data + b'\nendstream'


def page_objects(contents, *, fields=b'', resources=b'<< >>'):
    return {
        1: b'<< /Type /Catalog /Pages 2 0 R >>',
        2: b'<< /Type /Pages /Kids [3 0 R] /Count 1 /MediaBox [0 0 48 40] /Resources ' + resources + b' >>',
        3: b'<< /Type /Page /Parent 2 0 R /Contents 4 0 R ' + fields + b' >>',
        4: stream(contents),
    }


def masked_page(subtype=b'Alpha', color=b'1 0 0 rg', transfer=b'', *, group=True):
    # The mask is established at x=4. Moving the painted object afterward
    # leaves its mask fixed. The mask form itself translates by two points.
    states = b'<< /Mask << /SMask << /S /'+subtype+b' /G 5 0 R '+transfer+b' >> >> /Clear << /SMask /None >> >>'
    objects = page_objects(
        b'q 1 0 0 1 4 0 cm /Mask gs 1 0 0 1 2 0 cm /Paint Do '
        b'q /Clear gs 0 0 1 rg 22 0 2 2 re f Q 0 1 0 rg 28 0 2 2 re f Q '
        b'1 0 0 rg 32 0 2 2 re f',
        resources=b'<< /ExtGState '+states+b' /XObject << /Paint 6 0 R >> >>')
    objects[5] = stream(b'/Half gs '+color+b' 0 0 14 12 re f', b'/Subtype /Form /BBox [0 0 10 12] '
                        b'/Matrix [1 0 0 1 2 0] /Group << /S /Transparency /CS /DeviceGray /I true >> '
                        b'/Resources << /ExtGState << /Half << /ca .5 >> >> >>', compress=True)
    objects[6] = stream(b'1 0 0 rg 0 0 18 12 re f 0 1 0 rg 5 0 13 12 re f',
                        b'/Subtype /Form /BBox [0 0 20 14] ' +
                        (b'/Group << /S /Transparency /I true >>' if group else b''))
    return objects


class EditablePdfPage(unittest.TestCase):
    invoke = boards.BoardCliTests.invoke
    edit = boards.BoardCliTests.edit
    rectangle = boards.BoardCliTests.rectangle

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / 'artwork.pdf'

    def read(self, data, expected=0, **changes):
        self.source.write_bytes(data)
        request = dict(command='pdf.import', id='reopened', source_path=str(self.source), color_policy='encoded_srgb')
        result = self.invoke({**request, **changes}, expected)
        self.assertEqual(self.source.read_bytes(), data)
        if expected == 0:
            self.assertEqual(result['source']['sha256'], hashlib.sha256(data).hexdigest())
        return result

    def rgba(self, doc, scale=1):
        return bytes.fromhex(self.invoke(dict(command='document.render', document=doc, scale=scale))['data'])

    def test_clipped_pdf_gradient_reopens_with_editable_stops_and_stable_extent(self):
        from copy import deepcopy
        from test_pdf_gradient_opacity import sheet
        for kind in ('linear', 'radial'):
            with self.subTest(kind=kind):
                original = sheet(kind)
                exported = self.invoke(dict(command='document.export', document=original, format='pdf'))
                data = base64.b64decode(exported['data'])
                def gradients(doc):
                    return [i for i in doc['items'] if i['content']['type']=='vector'
                            and isinstance(i['content'].get('fill'),dict)
                            and i['content']['fill'].get('type')==kind]
                reopened = self.read(data)['document']
                fields = gradients(reopened)
                self.assertEqual(len(fields), 2)  # Color shading and luminosity shading.
                owner, = [i for i in fields if 'artwork_mask' in i]
                field = deepcopy(owner['content']['fill'])
                self.assertEqual([s['offset'] for s in field['stops']], [0,.5,.5,1,1])
                self.assertEqual(field['end'] if kind=='linear' else field['radius'],
                                 [56,0] if kind=='linear' else 30)
                field['stops'][2]['color'] = [255,255,0,255]
                changed = self.edit(reopened, [dict(op='fill', id=owner['id'], paint=field)])
                self.assertNotEqual(self.rgba(reopened), self.rgba(changed))
                for _ in range(2):
                    artifact = self.invoke(dict(command='document.export', format='pdf', document=changed))
                    changed = self.read(base64.b64decode(artifact['data']))['document']
                    items = {i['id']: i for i in changed['items']}
                    color, = [i for i in gradients(changed)
                              if any(s['color']==[255,255,0,255] for s in i['content']['fill']['stops'])]
                    recovered = color['content']['fill']
                    container = color
                    while 'artwork_mask' not in container and container.get('parent'):
                        container = items[container['parent']]
                    self.assertIn('artwork_mask', container)
                    for key in ('stops','end' if kind=='linear' else 'radius'):
                        self.assertEqual(recovered[key],field[key])

    @unittest.skipUnless(shutil.which('pdftoppm'), 'gradient clip edge check requires pdftoppm')
    def test_gradient_clip_edges_follow_the_original_mask_coordinates(self):
        from test_pdf_blends_cli import poppler_rgb
        from test_pdf_gradient_opacity import sheet
        from test_profiles_cli import builtin

        for kind in ('linear', 'radial'):
            for calibrated in (False, True):
                with self.subTest(kind=kind, calibrated=calibrated):
                    original = sheet(kind)
                    if calibrated:
                        original['output_profile'] = builtin('srgb')
                    source = Pdf(self.invoke(dict(command='document.export', document=original, format='pdf'))).data
                    page = self.read(source)
                    exported = self.invoke(dict(command='document.export', document=page['document'], format='pdf',
                                                pdf_options=page['page'].get('pdf_options', {})))
                    for scale in (1, 2):
                        size = (72*scale, 96*scale, 66*scale)
                        self.assertEqual(poppler_rgb(Pdf(exported).data, *size), poppler_rgb(source, *size))

    def test_repeated_clipped_artwork_does_not_add_a_form_per_save(self):
        table = page_objects(b'/Art Do', resources=b'<< /XObject << /Art 5 0 R >> >>')
        table[5] = stream(b'1.5 2.25 3.75 3 re W n 1 0 0 rg 0 0 8 8 re f /G sh',
                          b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true /CS /DeviceRGB >> '
                          b'/Resources << /Shading << /G 6 0 R >> >>')
        table[6] = (b'<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 8 0] /Extend [true true] '
                    b'/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>')
        data = pdf(table)
        copies = []
        for _ in range(5):
            page = self.read(data)
            doc = page['document']
            self.assertEqual(sum(bool(i.get('clip')) for i in doc['items']), 1)
            data = Pdf(self.invoke(dict(command='document.export', document=doc, format='pdf'))).data
            copies.append(data)
        self.assertEqual(copies[2:], [copies[1]] * 3)

    def test_axial_shading_preserves_clip_and_opacity_and_rejects_unrepresentable_functions(self):
        base = (b'<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 32 0] /Extend [true true] '
                b'/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>')
        def make(definition, following=b''):
            objects = page_objects(b'q 4 4 32 12 re W n 1 0 0 1 4 4 cm /Fade gs /G sh '+following+b' Q',
                                   resources=b'<< /Shading << /G 5 0 R >> /ExtGState << /Fade << /ca .5 >> >> >>')
            objects[5] = definition
            return pdf(objects)
        result = self.read(make(base))
        doc = result['document']
        shaded, = doc['items']
        self.assertEqual(shaded['content']['geometry']['shape'], 'path')
        self.assertEqual([m['item_id'] for m in result['mapping']], [shaded['id'], shaded['id']])
        pix = self.rgba(doc)
        def pixel(x,y): return pix[(48*y+x)*4:(48*y+x+1)*4]
        self.assertEqual(pixel(3,30)[3],0)
        self.assertEqual(pixel(36,30)[3],0)
        self.assertEqual(pixel(20,30)[3],128)
        self.assertLessEqual(abs(pixel(20,30)[0]-124),2)
        self.assertLessEqual(abs(pixel(20,30)[2]-131),2)
        shared = self.read(make(base,b'0 1 0 rg -4 -4 48 40 re f'))['document']
        group, gradient, solid = shared['items']
        self.assertTrue(group['clip']['enabled'])
        self.assertEqual([gradient['parent'],solid['parent']],[group['id']]*2)
        pix = self.rgba(shared)
        self.assertEqual(pixel(3,30)[3],0)
        self.assertGreater(pixel(20,30)[1],100)
        for bad in (base.replace(b'/N 1',b'/N 2'),base.replace(b'1 0 0]',b'1.5 0 0]'),
                    base.replace(b'[true true]',b'[false true]'),base.replace(b'/DeviceRGB',b'/DeviceCMYK'),
                    base.replace(b'/DeviceRGB',b'/DeviceGray'),
                    base.replace(b'/N 1',b'/N 1 /Range [0 .5 0 1 0 1]')):
            failure = self.read(make(bad),1)
            self.assertEqual((failure['code'],failure['details']['object']),('UNSUPPORTED',4))

    def test_precise_stops_survive_pdf_edits_without_byte_rounding(self):
        from copy import deepcopy
        for kind, coords in ((2, b'0 0 48 0'), (3, b'24 20 0 24 20 20')):
            with self.subTest(kind=kind):
                table = page_objects(b'/G sh', resources=b'<< /Shading << /G 5 0 R >> >>')
                table[5] = (b'<< /ShadingType %d /Coords [' % kind + coords +
                            b'] /ColorSpace /DeviceRGB /Extend [true true] /Function '
                            b'<< /FunctionType 2 /Domain [0 1] /C0 [.125 .3125 .75] /C1 [0 0 1] /N 1 >> >>')
                opened = self.read(pdf(table))['document']
                item, = opened['items']
                fill = deepcopy(item['content']['fill'])
                first, last = fill['stops']
                self.assertEqual(first['color'], dict(rgba=[.125,.3125,.75,1]))
                self.assertEqual(last['color'], [0,0,255,255])
                first['color']['rgba'][1] = .60001
                edited = self.edit(opened, [dict(op='fill', id=item['id'], paint=fill)])
                reader = Pdf(self.invoke(dict(command='document.export',document=edited,format='pdf')))
                shading, = [o for o in reader.objects.values() if isinstance(o,dict) and 'ShadingType' in o]
                function = reader.get(shading['Function'])
                self.assertEqual(function['C0'], [.125,.60001,.75])
                self.assertEqual(function['C1'], [0,0,1])
                saved = self.read(reader.data)['document']
                painted, = [i for i in saved['items'] if i['content']['type'] == 'vector']
                self.assertEqual(painted['content']['fill']['stops'],fill['stops'])

    def test_precise_gray_mask_stops_retain_physical_values(self):
        from copy import deepcopy
        for kind, coords in ((2, b'0 0 48 0'), (3, b'24 20 0 24 20 20')):
            with self.subTest(kind=kind):
                table = page_objects(b'/M gs 0 0 1 rg 0 0 48 40 re f',
                    resources=b'<< /ExtGState << /M << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>')
                table[5] = stream(b'/Ramp sh', b'/Type /XObject /Subtype /Form /BBox [0 0 48 40] '
                                  b'/Group << /S /Transparency /CS /DeviceGray /I true >> '
                                  b'/Resources << /Shading << /Ramp 6 0 R >> >>')
                table[6] = (b'<< /ShadingType %d /Coords [' % kind + coords +
                            b'] /ColorSpace /DeviceGray /Extend [true true] /Function '
                            b'<< /FunctionType 2 /Domain [0 1] /C0 [.28205176470588234] /C1 [.624456862745098] /N 1 >> >>')
                imported = self.read(pdf(table))
                self.assertEqual(imported['page']['pdf_options']['color'], 'native_inks_ungrouped')
                doc = imported['document']
                def ramp(d):
                    found, = [i for i in d['items'] if 'stops' in i['content'].get('fill',{})]
                    return found
                item = ramp(doc)
                fill = deepcopy(item['content']['fill'])
                self.assertEqual([s['color']['rgba'] for s in fill['stops']],
                                 [[v,v,v,1] for v in [.28205176470588234,.624456862745098]])
                fill['stops'][0]['color'] = dict(rgba=[.0625]*3+[1])
                edited = self.edit(doc,[dict(op='fill',id=item['id'],paint=fill)])
                original = self.invoke(dict(command='document.export',document=edited,format='pdf',
                                            pdf_options=imported['page']['pdf_options']))
                reader = Pdf(original)
                page, = reader.pages
                self.assertNotIn('Group',page)
                commands = reader.streams[page['Contents']]
                mask, = [name for name, ref in page['Resources']['ExtGState'].items()
                         if isinstance(reader.get(ref).get('SMask'),dict)]
                self.assertLess(commands.index(b'/'+mask.encode()+b' gs'), commands.index(b'0 0 1 rg'))
                shading, = [o for o in reader.objects.values() if isinstance(o,dict) and 'ShadingType' in o]
                self.assertEqual(shading['ColorSpace'], 'DeviceGray')
                fn = reader.get(shading['Function'])
                self.assertEqual((fn['C0'],fn['C1']), ([.0625],[.624456862745098]))
                from test_pdf_blends_cli import pymupdf
                if pymupdf:
                    table[6] = table[6].replace(b'.28205176470588234',b'.0625')
                    with pymupdf.open(stream=pdf(table),filetype='pdf') as ref, \
                            pymupdf.open(stream=reader.data,filetype='pdf') as saved:
                        for alpha in (False,True):
                            expected = ref[0].get_pixmap(dpi=144,alpha=alpha).samples
                            self.assertEqual(saved[0].get_pixmap(dpi=144,alpha=alpha).samples,expected)
                reopened = self.read(reader.data)['document']
                self.assertEqual(ramp(reopened)['content']['fill']['stops'],fill['stops'])

    def test_direct_pdf_shading_retains_coordinates_and_function_until_a_stop_is_added(self):
        from copy import deepcopy
        for kind, coords in [(2,[4,16,28,16]), (3,[16,16,0,16,16,12])]:
            with self.subTest(shading_type=kind):
                objects = page_objects(b'q 2 2 28 28 re W n /G sh Q',
                                       resources=b'<< /Shading << /G 5 0 R >> >>')
                objects[5] = ('<< /ShadingType %d /Coords [%s] /ColorSpace /DeviceRGB /Extend [true true] '
                              '/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>'
                              % (kind, ' '.join(map(str,coords)))).encode()
                document = self.read(pdf(objects))['document']
                item, = document['items']
                field = deepcopy(item['content']['fill'])
                self.assertEqual([s['offset'] for s in field['stops']], [0,1])
                for added_stop in (False, True):
                    if added_stop:
                        field['stops'].insert(1,dict(offset=.5,color=[0,255,0,255]))
                        document = self.edit(document,[dict(op='fill',id=item['id'],paint=field)])
                    reader = Pdf(self.invoke(dict(command='document.export',document=document,format='pdf')))
                    shading, = [o for o in reader.objects.values() if isinstance(o,dict) and 'ShadingType' in o]
                    function = reader.get(shading['Function'])
                    if added_stop:
                        self.assertEqual((function['FunctionType'],function['Bounds']), (3,[.5,1]))
                        restored = self.read(reader.data)['document']
                        painted, = [i for i in restored['items'] if i['content']['type']=='vector']
                        ramp = deepcopy(painted['content']['fill'])
                        self.assertEqual([s['offset'] for s in ramp['stops']], [0,.5,1,1])
                        self.assertEqual(ramp['stops'][-2]['color'],ramp['stops'][-1]['color'])
                        ramp['stops'][-1]['color'] = [255,255,0,255]
                        edited = self.edit(restored,[dict(op='fill',id=painted['id'],paint=ramp)])
                        new = Pdf(self.invoke(dict(command='document.export',document=edited,format='pdf')))
                        shade, = [o for o in new.objects.values() if isinstance(o,dict) and 'ShadingType' in o]
                        pieces = [new.get(ref) for ref in new.get(shade['Function'])['Functions']]
                        self.assertEqual((pieces[-2]['C1'],pieces[-1]['C0'],pieces[-1]['C1']),
                                         ([0,0,1],[1,1,0],[1,1,0]))
                    else:
                        self.assertEqual((shading['Coords'],shading['Domain'],function['FunctionType']), (coords,[0,1],2))

    def test_bilinear_gray_function_preserves_editable_knots_domain_and_painted_edges(self):
        domain = [-2, 2, 1, 3]
        raw_domain = b'[-2 2 1 3]'
        values = [0, 32769, 65535, 65535, 32769, 0]
        def encoded(codes):
            return b''.join(value.to_bytes(2, 'big') for value in codes)
        objects = page_objects(b'/M gs 1 0 0 rg 0 0 48 40 re f', resources=(
            b'<< /ExtGState << /M << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>'))
        objects[5] = stream(b'0 g 0 0 48 40 re f 4 0 0 4 12 8 cm /F sh',
                            b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /CS /DeviceGray /I true >> '
                            b'/Resources << /Shading << /F 6 0 R >> >>')
        objects[6] = b'<< /ShadingType 1 /ColorSpace /DeviceGray /Domain '+raw_domain+b' /BBox [-2 1 2 3] /Function 7 0 R >>'
        fields = b'/FunctionType 0 /Domain '+raw_domain+b' /Size [3 2] /Range [0 1] /BitsPerSample 16 /Order 1'
        objects[7] = stream(encoded(values), fields, compress=True)
        result = self.read(pdf(objects))
        source = result['mask_function_sources']['function-7-0']
        self.assertEqual(source['sample_sha256'], hashlib.sha256(encoded(values)).hexdigest())
        doc = result['document']
        item, = [i for i in doc['items'] if i['content']['type'] == 'samples']
        grid = item['content']['grid']
        self.assertEqual((grid['pdf_function_domain'], grid['sampling']), (domain, 'bilinear'))
        error = self.edit(doc, [dict(op='pixel_warp', id=item['id'], warp=dict(
            type='perspective', corners=[[0,0],[3,0],[3,2],[0,2]]))], 1)
        self.assertEqual(error['code'], 'UNSUPPORTED')
        self.assertIn('sampled PDF function', error['message'])
        changed = list(values)
        changed[1] += 1
        edited = self.edit(doc, [dict(op='sample_replace', id=item['id'], region=dict(x=1,y=0,width=1,height=1),
                                      data_hex=(changed[1].to_bytes(2, 'little') + b'\xff\xff').hex())])
        for snapshot, codes in ((doc, values), (edited, changed)):
            delivery = self.invoke(dict(command='document.export', document=snapshot, format='pdf'))
            output = Pdf(delivery)
            shading, = [obj for obj in output.objects.values() if obj.get('ShadingType') == 1]
            self.assertFalse(any(obj.get('Subtype') == 'Form' and obj.get('Group', {}).get('CS') == 'DeviceRGB'
                                 for obj in output.objects.values()))
            self.assertEqual((shading['Domain'], shading['BBox']), (domain, [-2,1,2,3]))
            self.assertEqual(output.streams[shading['Function']], encoded(codes))
            reopened = self.read(base64.b64decode(delivery['data']))['document']
            again, = [i['content']['grid'] for i in reopened['items'] if i['content']['type'] == 'samples']
            self.assertEqual(again['data_hex'], ''.join(v.to_bytes(2, 'little').hex()+'ffff' for v in codes))
            pixels = self.rgba(snapshot)
            self.assertEqual(pixels, self.rgba(reopened))
            for x,y in [(3,24), (20,24), (4,20), (12,21), (17,26), (19,27)]:
                alpha = 0
                if 4 <= x < 20:
                    u = (x + .5 - 4) / 8
                    v = (28 - y - .5) / 8
                    i = int(u)
                    low = codes[i]*(1-u+i) + codes[i+1]*(u-i)
                    high = codes[i+3]*(1-u+i) + codes[i+4]*(u-i)
                    alpha = round(((1-v)*low+v*high)/65535*255)
                self.assertAlmostEqual(pixels[4*(y*48+x)+3], alpha, delta=1)
        for key, replacement in ((6, objects[6].replace(b'/DeviceGray', b'/DeviceRGB')),
                                 (6, objects[6].replace(b'[-2 1 2 3]', b'[-1 1 2 3]')),
                                 (7, stream(encoded(values), fields.replace(b'/Order 1', b'/Order 3'))),
                                 (7, stream(encoded(values)[:-1], fields))):
            with self.subTest(replacement=replacement[:40]):
                error = self.read(pdf({**objects, key:replacement}), 1)
                self.assertIn(error['code'], ('UNSUPPORTED','INVALID_PDF'))
                self.assertEqual(error['details']['page_index'], 0)

    def test_gray_mask_image_keeps_the_color_policy_of_each_placement(self):
        policies = [
            dict(intent='perceptual', pdf_black_point='off'),
            dict(intent='saturation', pdf_black_point='reader_default'),
            None,
        ]
        objects = page_objects(b'/Mask gs 1 0 0 rg 0 0 48 40 re f',
                               resources=b'<< /ExtGState << /Mask << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>')
        objects[5] = stream(
            b'q /A gs 12 0 0 12 2 8 cm /I Do Q q /B gs 12 0 0 12 17 8 cm /I Do Q '
            b'q 12 0 0 12 32 8 cm /I Do Q',
            b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /CS /DeviceGray /I true >> '
            b'/Resources << /ExtGState << /A << /RI /Perceptual /UseBlackPtComp /OFF >> '
            b'/B << /RI /Saturation /UseBlackPtComp /Default >> >> /XObject << /I 6 0 R >> >>')
        objects[1] = objects[1].replace(b'/Catalog', b'/Catalog /Version /2.0')
        original = bytes.fromhex('1234abcd')
        objects[6] = stream(original, b'/Subtype /Image /Width 2 /Height 1 /BitsPerComponent 16 /ColorSpace /DeviceGray')
        doc = self.read(pdf(objects))['document']

        def samples(document):
            return [i for i in document['items'] if i['content']['type'] == 'samples']

        source = samples(doc)
        self.assertEqual([i['content']['grid'].get('pdf_image_policy') for i in source], policies)
        changed = self.edit(doc, [dict(op='sample_replace', id=source[1]['id'],
                                       region=dict(x=0, y=0, width=1, height=1), data_hex='3512ffff')])
        result = self.invoke(dict(command='document.export', format='pdf', document=changed))
        encoded = base64.b64decode(result['data'])
        parsed = Pdf(result)
        states = [obj for obj in parsed.objects.values() if isinstance(obj, dict) and obj.get('Type') == 'ExtGState']
        self.assertIn(('Perceptual', 'OFF'), [(s.get('RI'), s.get('UseBlackPtComp')) for s in states])
        self.assertIn(('Saturation', 'Default'), [(s.get('RI'), s.get('UseBlackPtComp')) for s in states])
        # The solid owner paints with the mask directly. Inserting an isolated
        # RGB form here changes the printed coverage of a grayscale image.
        self.assertFalse(parsed.pages[0]['Resources'].get('XObject'))
        reopened = self.read(encoded)['document']
        reopened_grids = [i['content']['grid'] for i in samples(reopened)]
        self.assertEqual([g.get('pdf_image_policy') for g in reopened_grids], policies)
        self.assertEqual([g['data_hex'] for g in reopened_grids],
                         ['3412ffffcdabffff', '3512ffffcdabffff', '3412ffffcdabffff'])
        self.assertEqual(self.rgba(reopened), self.rgba(changed))
        invalid_doc = self.invoke(dict(command='document.create', id='ordinary', kind='raster', width=2, height=1))
        grid = dict(source[0]['content']['grid'])
        del grid['pdf_gray_decode']
        invalid_doc['items'] = [dict(id='ordinary', content=dict(type='samples', grid=grid))]
        error = self.invoke(dict(command='document.render', document=invalid_doc), 1)
        self.assertIn('requires a sampled mask image', error['message'])

    def test_sampled_gray_mask_retains_native_codes_and_one_code_edits(self):
        for bits, inverted, mode in [(8, False, 'Luminosity'), (16, False, 'Luminosity'),
                                     (16, True, 'Luminosity'), (16, True, 'Alpha')]:
            with self.subTest(bits=bits, inverted=inverted, mode=mode):
                unit = bits // 8
                maximum = (1 << bits) - 1
                codes = [1, maximum // 2, maximum - 1, 3, maximum // 3, maximum // 4]
                raw = b''.join(code.to_bytes(unit, 'big') for code in codes)
                objects = page_objects(b'/A gs 1 0 0 rg 0 0 48 40 re f', resources=(
                    b'<< /ExtGState << /A << /SMask << /S /' + mode.encode() + b' /G 5 0 R >> >> >> >>'))
                objects[5] = stream(b'.25 g 0 0 48 40 re f q 30 0 0 24 4 8 cm /I Do Q',
                                    b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /CS /DeviceGray /I true >> '
                                    b'/Resources << /XObject << /I 6 0 R >> >>')
                fields = (b'/Subtype /Image /Width 3 /Height 2 /ColorSpace /DeviceGray /Interpolate false '
                          b'/BitsPerComponent ' + str(bits).encode() + (b' /Decode [1 0]' if inverted else b''))
                if mode == 'Alpha':
                    objects[6] = stream(base64.a85encode(zlib.compress(raw)) + b'~>',
                                        fields + b' /Filter [/ASCII85Decode /FlateDecode]')
                else:
                    objects[6] = stream(raw, fields, compress=inverted)
                result = self.read(pdf(objects), as_placement=True)
                doc = result['document']
                self.assertEqual(result['mask_image_sources']['image-6-0']['sample_sha256'],
                                 hashlib.sha256(raw).hexdigest())
                item, = [i for i in doc['items'] if i['content']['type'] == 'samples']
                grid = item['content']['grid']
                values = [maximum - code if inverted else code for code in codes]
                opaque = maximum.to_bytes(unit, 'little')
                self.assertEqual(bytes.fromhex(grid['data_hex']), b''.join(
                    value.to_bytes(unit, 'little') + opaque for value in values))
                self.assertEqual(grid['pdf_gray_decode'], 'inverted' if inverted else 'identity')
                pixels = self.rgba(doc)
                for k, value in enumerate(values):
                    x, y = 9 + 10 * (k % 3), 13 + 12 * (k // 3)
                    self.assertEqual(pixels[(48*y+x)*4+3], 255 if mode == 'Alpha' else round(value*255/maximum))
                edit = dict(op='sample_replace', id=item['id'], region=dict(x=1, y=0, width=1, height=1),
                            data_hex=((values[1]+1).to_bytes(unit, 'little')+opaque).hex())
                edited = self.edit(doc, [edit])
                changed = codes.copy()
                changed[1] += -1 if inverted else 1
                for snapshot, expected in [(doc, codes), (edited, changed)]:
                    output = Pdf(self.invoke(dict(command='document.export', format='pdf', document=snapshot)))
                    n, = [n for n, obj in output.objects.items() if isinstance(obj, dict) and obj.get('Subtype') == 'Image']
                    self.assertEqual(output.objects[n]['BitsPerComponent'], bits)
                    self.assertEqual(output.objects[n]['ColorSpace'], 'DeviceGray')
                    self.assertEqual(output.objects[n].get('Decode', [0,1]), [1,0] if inverted else [0,1])
                    self.assertEqual(output.streams[n], b''.join(code.to_bytes(unit, 'big') for code in expected))
                    mask, = [obj['SMask'] for obj in output.objects.values()
                             if isinstance(obj, dict) and isinstance(obj.get('SMask'), dict)]
                    form = output.get(mask['G'])
                    self.assertIn(n, form['Resources']['XObject'].values())
                bad = self.edit(doc, [dict(edit, data_hex='00' * (unit * 2))], 1)
                self.assertIn('opaque', bad['message'])
                error = self.invoke(dict(command='document.export', format='svg', document=doc), 1)
                self.assertEqual(error['code'], 'UNSUPPORTED')
                if bits == 16 and not inverted:
                    objects[4] = stream(b'/A gs 0 1 0 0 k 0 0 48 40 re f')
                    printed = self.read(pdf(objects))['document']
                    points = [[9 + 10 * (k % 3), 13 + 12 * (k // 3)] for k in range(6)]
                    result = self.invoke(dict(command='document.prepress', document=printed, options=dict(
                        profile=embedded(cmyk_profile()), antialias='none', samples=points)))
                    for sample, value in zip(result['samples'], values, strict=True):
                        cyan, magenta, yellow, black = sample['ink_fractions']
                        self.assertEqual((cyan, yellow, black), (0, 0, 0))
                        self.assertAlmostEqual(magenta, value / maximum, delta=2e-15)

    def test_rgb_image_in_an_alpha_mask_keeps_editable_color_and_coverage(self):
        objects = page_objects(b'/M gs 1 0 0 rg 0 0 48 40 re f',
                               resources=b'<< /ExtGState << /M << /SMask << /S /Alpha /G 5 0 R >> >> >> >>')
        objects[5] = stream(b'q /P gs 30 0 0 20 6 10 cm /I Do Q',
                            b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /CS /DeviceRGB /I true >> '
                            b'/Resources << /ExtGState << /P << /RI /Perceptual >> >> /XObject << /I 6 0 R >> >>')
        fields = b'/Subtype /Image /Width 3 /Height 1 /BitsPerComponent 8 '
        colors = bytes.fromhex('159de2ef310a032554')
        alpha = bytes([0, 128, 255])
        objects[6] = stream(colors, fields + b'/ColorSpace /DeviceRGB /SMask 7 0 R', compress=True)
        objects[7] = stream(alpha, fields + b'/ColorSpace /DeviceGray')
        result = self.read(pdf(objects), as_placement=True)
        doc = result['document']
        # Keep the absence of a page blending group across standalone deliveries.
        # Placed artwork still uses its destination sheet's settings.
        page = self.read(pdf(objects))
        for _ in range(2):
            options = page['page']['pdf_options']
            self.assertEqual(options['color'], 'native_inks_ungrouped')
            delivery = self.invoke(dict(command='document.export', document=page['document'],
                                        format='pdf', pdf_options=options))
            parsed = Pdf(delivery)
            self.assertNotIn('Group', parsed.pages[0])
            self.assertFalse(parsed.pages[0]['Resources'].get('XObject'))
            mask, = [obj['SMask'] for obj in parsed.objects.values()
                     if isinstance(obj, dict) and isinstance(obj.get('SMask'), dict)]
            self.assertEqual(parsed.get(mask['G'])['Group']['CS'], 'DeviceRGB')
            page = self.read(base64.b64decode(delivery['data']))
        gray = self.read(pdf({**objects, 5:objects[5].replace(b'/CS /DeviceRGB', b'/CS /DeviceGray')}))
        gray_mask, = [i['artwork_mask'] for i in gray['document']['items'] if i.get('artwork_mask')]
        self.assertNotIn('rgb_image_group', gray_mask['pdf_form'])
        gray_pdf = Pdf(self.invoke(dict(command='document.export', document=gray['document'],
                                        format='pdf', pdf_options=gray['page']['pdf_options'])))
        mask, = [obj['SMask'] for obj in gray_pdf.objects.values()
                 if isinstance(obj, dict) and isinstance(obj.get('SMask'), dict)]
        self.assertEqual(gray_pdf.get(mask['G'])['Group']['CS'], 'DeviceGray')
        grouped = {**objects, 3:objects[3].replace(b'/Type /Page', b'/Type /Page /Group << /S /Transparency /CS /DeviceRGB /I true >>')}
        self.assertNotEqual(self.read(pdf(grouped))['page'].get('pdf_options', {}).get('color'),
                            'native_inks_ungrouped')

        def samples(snapshot):
            item, = [i for i in snapshot['items'] if i['content']['type'] == 'samples']
            return item['id'], item['content']['grid']

        def verify(snapshot, rgb, coverage):
            _, grid = samples(snapshot)
            self.assertTrue(grid['pdf_rgb_image'])
            self.assertEqual(grid['pdf_image_policy']['intent'], 'perceptual')
            self.assertEqual(bytes.fromhex(grid['data_hex']), b''.join(
                rgb[i*3:i*3+3] + bytes([a]) for i, a in enumerate(coverage)))
            pixels = self.rgba(snapshot)
            self.assertEqual([pixels[4*(48*20+x)+3] for x in (4, 11, 21, 31, 38)], [0, *coverage, 0])
            output = self.invoke(dict(command='document.export', format='pdf', document=snapshot))
            parsed = Pdf(output)
            image, = [n for n, obj in parsed.objects.items()
                      if isinstance(obj, dict) and obj.get('Subtype') == 'Image' and obj['ColorSpace'] == 'DeviceRGB']
            self.assertEqual(parsed.streams[image], rgb)
            self.assertEqual(parsed.streams[parsed.objects[image]['SMask']], coverage)
            return self.read(base64.b64decode(output['data']))['document']

        _, grid = samples(doc)
        from copy import deepcopy
        wrong_mode = deepcopy(doc)
        owner, = [item for item in wrong_mode['items'] if item.get('artwork_mask')]
        owner['artwork_mask']['mode'] = 'luminance'
        self.assertTrue(owner['artwork_mask']['pdf_form'].pop('rgb_image_group'))
        error = self.invoke(dict(command='document.render', document=wrong_mode), 1)
        self.assertEqual(error['code'], 'UNSUPPORTED')
        self.assertIn('mask source', error['message'])
        wrong_samples = deepcopy(doc)
        samples(wrong_samples)[1]['sampling'] = 'bilinear'
        error = self.invoke(dict(command='document.render', document=wrong_samples), 1)
        self.assertIn('nearest straight RGBA8', error['message'])
        self.assertEqual(result['mask_image_sources']['image-6-0']['rgba_sha256'],
                         hashlib.sha256(bytes.fromhex(grid['data_hex'])).hexdigest())
        reopened = verify(doc, colors, alpha)
        edit = dict(op='sample_replace', id=samples(reopened)[0], region=dict(x=1, y=0, width=1, height=1),
                    data_hex='80702055')
        edited = self.edit(reopened, [edit])
        colors = colors[:3] + bytes.fromhex('807020') + colors[6:]
        alpha = bytes([0, 85, 255])
        verify(verify(edited, colors, alpha), colors, alpha)

        objects[7] = stream(b'\xff', fields.replace(b'Width 3', b'Width 1') + b'/ColorSpace /DeviceGray')
        self.assertIn('matching grayscale', self.read(pdf(objects), 1)['message'])
        objects[6] = stream(b'', fields.replace(b'Width 3 /Height 1', b'Width 257 /Height 256') + b'/ColorSpace /DeviceRGB')
        self.assertIn('capacity', self.read(pdf(objects), 1)['message'])
        objects[6] = stream(colors, fields + b'/ColorSpace /DeviceRGB')
        objects[2] = objects[2].replace(b'/Alpha', b'/Luminosity')
        objects[5] = objects[5].replace(b'/CS /DeviceRGB', b'/CS /DeviceGray')
        self.assertIn('DeviceGray', self.read(pdf(objects), 1)['message'])

    def test_sampled_mask_refuses_unsupported_planes_before_publication(self):
        form = b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /CS /DeviceGray >> /Resources << /XObject << /I 6 0 R >> >>'
        objects = page_objects(b'/M gs 0 g 0 0 48 40 re f',
                               resources=b'<< /ExtGState << /M << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>')
        objects[5] = stream(b'/I Do', form)
        base = b'/Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 16'
        for fields, payload, expected in [
                (base, b'\x01', 'length'),
                (base+b' /Interpolate true', b'\0\1', 'interpolated'),
                (base+b' /Mask [0 0]', b'\0\1', 'opaque'),
                (base+b' /Decode [0 .5]', b'\0\1', 'Decode'),
                (base+b' /Filter /FlateDecode /DecodeParms << /Predictor 2 /BitsPerComponent 16 >>',
                 zlib.compress(b'\0\1'), 'prediction'),
                (base.replace(b'/DeviceGray', b'/DeviceRGB'), b'\0'*6, 'DeviceGray'),
                (base.replace(b'/Width 1 /Height 1', b'/Width 257 /Height 256'), b'', 'capacity')]:
            with self.subTest(fields=fields):
                objects[6] = stream(payload, fields)
                error = self.read(pdf(objects), 1)
                self.assertIn(expected, error['message'])
                self.assertIn(6, [error.get('details', {}).get('object'), error.get('details', {}).get('image_object')])

    def test_vector_soft_mask_scope_transfer_and_group_opacity(self):
        for mode, color, tr, alpha in (
                (b'Alpha', b'1 0 0 rg', b'', 128),
                (b'Luminosity', b'.5 g', b'/BC [0] /TR /Identity', 64),
                (b'Alpha', b'0 1 0 0 k', b'/TR << /FunctionType 2 /Domain [0 1] /C1 [.5] /N 1 >>', 64)):
            with self.subTest(mode=mode, tr=tr):
                result = self.read(pdf(masked_page(mode, color, tr)), as_placement=True)
                doc = result['document']
                source, = [i for i in doc['items'] if i['content']['type'] == 'mask_source']
                self.assertIsNone(source.get('parent'))
                group, = [i for i in doc['items'] if i['content']['type'] == 'group' and i.get('artwork_mask')]
                self.assertEqual(group['artwork_mask']['source'], source['id'])
                self.assertFalse(any(i.get('artwork_mask') for i in doc['items'] if i.get('parent') == group['id']))
                dst = self.invoke(dict(command='document.create', id='sheet', kind='vector', width=48, height=40))
                dst['resolution_ppi'] = 72
                root = result['placement']['item_id']
                moved = self.edit(dst, [dict(op='transfer', transfer=dict(source=doc, ids=[root], prefix='copy')),
                                        dict(op='transform', id='copy-'+root, matrix=[1,0,0,1,3,-2])])
                for target, dx, dy in [(doc, 0, 0), (moved, 3, -2)]:
                    pixels = self.rgba(target)
                    def pixel(x, y):
                        i = ((39-y+dy)*48+x+dx)*4
                        return tuple(pixels[i:i+4])
                    self.assertEqual(pixel(5, 5)[3], 0)
                    self.assertEqual(pixel(8, 5), (255, 0, 0, alpha))
                    self.assertEqual(pixel(13, 5), (0, 255, 0, alpha))
                    self.assertEqual(pixel(16, 5)[3], 0)
                    self.assertEqual(pixel(28, 1), (0, 0, 255, 255))
                    self.assertEqual(pixel(34, 1)[3], 0)
                    self.assertEqual(pixel(33, 1), (255, 0, 0, 255))

        plain = self.read(pdf(masked_page(group=False)))['document']
        colored = self.rgba(plain)
        overlap = (34*48+13)*4
        self.assertEqual(colored[overlap+3], 191)
        self.assertTrue(all(i['content']['type'] == 'vector' for i in plain['items'] if i.get('artwork_mask')))

    def test_nested_alpha_mask_keeps_its_colored_gradient_after_an_edit(self):
        from copy import deepcopy
        from test_profiles_cli import builtin
        for kind, coords in [(2, b'4 14 28 14'), (3, b'16 14 0 16 14 12')]:
            with self.subTest(kind=kind):
                group = b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true /CS /DeviceGray >>'
                objects = page_objects(b'/M gs 1 0 0 rg 0 0 48 40 re f', resources=
                                       b'<< /ExtGState << /M << /SMask << /S /Alpha /G 5 0 R >> >> >> >>')
                objects[5] = stream(b'/Nested Do', group + b' /Resources << /XObject << /Nested 6 0 R >> >>')
                objects[6] = stream(b'q 4 8 24 12 re W n /Half gs /G sh Q', group +
                                    b' /Resources << /ExtGState << /Half << /ca .5 >> >> /Shading << /G 7 0 R >> >>')
                objects[7] = (b'<< /ShadingType %d /Coords [' % kind + coords + b'] /ColorSpace /DeviceRGB '
                              b'/Extend [true true] /Function << /FunctionType 2 /Domain [0 1] '
                              b'/C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>')
                def gradient(doc):
                    return next(i for i in doc['items'] if isinstance(i['content'].get('fill'), dict)
                                and 'stops' in i['content']['fill'])
                doc = self.read(pdf(objects))['document']
                item = gradient(doc)
                field = deepcopy(item['content']['fill'])
                field['stops'][0]['color'] = [0,255,0,255]
                changed = self.edit(doc, [dict(op='fill', id=item['id'], paint=field),
                                          dict(op='properties', id=item['id'], opacity=.75)])
                for current, alpha in [(doc, 128), (changed, 191)]:
                    output = Pdf(self.invoke(dict(command='document.export', document=current, format='pdf')))
                    reopened = self.read(output.data)['document']
                    self.assertEqual(gradient(reopened)['content']['fill'], gradient(current)['content']['fill'])
                    pixels = self.rgba(reopened)
                    self.assertEqual(pixels, self.rgba(current))
                    self.assertEqual(pixels[(25*48+10)*4+3], alpha)
                    self.assertEqual(pixels[(4*48+1)*4+3], 0)

                calibrated = dict(changed, output_profile=builtin('srgb'))
                options = {}
                for _ in range(3):
                    output = Pdf(self.invoke(dict(command='document.export', document=calibrated, format='pdf',
                                                  pdf_options=options)))
                    opened = self.read(output.data)
                    calibrated, options = opened['document'], opened['page']['pdf_options']
                    self.assertEqual(gradient(calibrated)['content']['fill'], field)
                    self.assertEqual(self.rgba(calibrated), self.rgba(changed))

    def test_rgb_profiled_alpha_group_preserves_coverage_in_nested_forms(self):
        from test_profiles_cli import linear_profile
        page = b'<< /ExtGState << /M << /SMask << /S /Alpha /G 5 0 R >> >> >> >>'
        objects = page_objects(b'/M gs 1 0 0 rg 0 0 48 40 re f', resources=page)
        group = b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true /CS '
        objects[5] = stream(b'/Half gs /Inner Do', group+b'[/ICCBased 7 0 R] >> /Resources << '
                            b'/ExtGState << /Half << /ca .5 >> >> /XObject << /Inner 6 0 R >> >>')
        objects[6] = stream(b'.2 .7 .9 rg 4 5 10 9 re f', group+b'9 0 R >>')
        objects[9] = b'[/ICCBased 8 0 R]'
        objects[7] = stream(linear_profile(gamma=1), b'/N 3 /Alternate /DeviceRGB')
        objects[8] = stream(linear_profile(gamma=2), b'/N 3 /Alternate /DeviceRGB')
        loaded = self.read(pdf(objects))
        doc = loaded['document']
        self.assertNotIn('output_profile', doc)
        self.assertTrue(any('RGB blending profile in an alpha-mask group' in loss for loss in loaded['losses']))
        inner, = [i for i in doc['items'] if i['content']['type']=='group' and i['opacity']==.5]
        changed = self.edit(doc, [dict(op='properties', id=inner['id'], opacity=.75)])
        for current, alpha in [(doc,128), (changed,191)]:
            preview = self.rgba(current)
            self.assertEqual(preview[(30*48+8)*4+3], alpha)
            self.assertEqual(preview[(30*48+20)*4+3], 0)
            out = Pdf(self.invoke(dict(command='document.export', document=current, format='pdf')))
            self.assertEqual(self.rgba(self.read(out.data)['document']), preview)
        for replacement, value in [(8, stream(b'invalid profile', b'/N 3')),
                                   (8, stream(linear_profile(), b'/N 1 /Alternate /DeviceGray')),
                                   (6, stream(b'1 g 0 0 2 2 re f', group+b'/Missing >>')),
                                   (3, b'<< /Type /Page /Parent 2 0 R /Contents 4 0 R /Resources '+
                                    page.replace(b'/Alpha', b'/Luminosity')+b' >>')]:
            bad = {**objects, replacement:value}
            self.assertIn('details', self.read(pdf(bad), 1))

    def test_reused_pdf_mask_links_edits_but_keeps_owner_placement_and_transfer(self):
        states = (b'<< /A << /SMask << /S /Luminosity /G 5 0 R >> >> '
                  b'/B << /SMask << /S /Luminosity /G 5 0 R '
                  b'/TR << /FunctionType 2 /Domain [0 1] /C1 [.5] /N 1 >> >> >> '
                  b'/C << /SMask << /S /Luminosity /G 6 0 R >> >> '
                  b'/D << /SMask << /S /Alpha /G 5 0 R >> >> >>')
        stamps = [b'q 1 0 0 1 %d 6 cm /%s gs 1 0 0 rg 0 0 8 8 re f Q' % (x, name)
                  for x, name in zip([0, 12, 24, 36], [b'A', b'B', b'C', b'D'])]
        objects = page_objects(b' '.join(stamps), resources=b'<< /ExtGState '+states+b' >>')
        objects[5] = objects[6] = stream(b'.5 g 0 0 8 8 re f', b'/Subtype /Form /BBox [0 0 8 8] '
                                          b'/Group << /S /Transparency /CS /DeviceGray /I true >>')
        doc = self.read(pdf(objects))['document']
        masks = [item['artwork_mask'] for item in doc['items'] if 'artwork_mask' in item]
        self.assertEqual(len(masks), 4)
        self.assertEqual(masks[0]['source'], masks[1]['source'])
        self.assertEqual(len({m['source'] for m in masks}), 3)
        self.assertEqual(masks[1]['pdf_form']['scale'], .5)
        child, = [i for i in doc['items'] if i.get('parent') == masks[0]['source']]
        edited = self.edit(doc, [dict(op='fill', id=child['id'], paint=dict(rgba=[1,1,1,1]))])
        for current, expected in [(doc, [128,64,128,255]), (edited, [255,128,128,255])]:
            preview = self.rgba(current)
            for x, value in zip([3,15,27,39], expected):
                self.assertLessEqual(abs(preview[(30*48+x)*4+3]-value), 1)
            output = Pdf(self.invoke(dict(command='document.export', document=current, format='pdf')))
            reopened = self.read(output.data)['document']
            self.assertEqual(self.rgba(reopened), preview)
            reopened_sources = [i['artwork_mask']['source'] for i in reopened['items'] if 'artwork_mask' in i]
            self.assertEqual(reopened_sources[0], reopened_sources[1])
            self.assertEqual(len(set(reopened_sources)), 3)

    def test_large_vector_shares_one_editable_mask_across_48_placements(self):
        # Each 6 by 6 cell contains a 2 by 2 masked red square.
        stamps = [b'q 1 0 0 1 %d %d cm /M gs 1 0 0 rg 0 0 2 2 re f Q' % (6*x, 6*y)
                  for y in range(6) for x in range(8)]
        table = page_objects(b' '.join(stamps), fields=b'/MediaBox [0 0 48 36]',
                             resources=b'<< /ExtGState << /M << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>')
        table[5] = stream(b'.5 g 0 0 2 2 re f', b'/Subtype /Form /BBox [0 0 2 2] '
                          b'/Group << /S /Transparency /CS /DeviceGray /I true >>')
        source = pdf(table)
        self.assertEqual(self.read(source, 1)['code'], 'RESOURCE_LIMIT')
        doc = self.read(source, resource_profile='large_vector')['document']
        mask_ids = [i['artwork_mask']['source'] for i in doc['items'] if 'artwork_mask' in i]
        self.assertEqual(len(mask_ids), 48)
        self.assertEqual(len(set(mask_ids)), 1)
        path = next(i for i in doc['items'] if i.get('parent') == mask_ids[0])
        edited = self.edit(doc, [dict(op='fill', id=path['id'], paint=[255,255,255,255])])
        for current, alpha in [(doc, 128), (edited, 255)]:
            expected = bytes(alpha if x % 6 < 2 and y % 6 >= 4 else 0 for y in range(36) for x in range(48))
            self.assertEqual(self.rgba(current)[3::4], expected)
            delivered = Pdf(self.invoke(dict(command='document.export', document=current, format='pdf')))
            reopened = self.read(delivered.data, resource_profile='large_vector')['document']
            self.assertEqual(self.rgba(reopened)[3::4], expected)
            self.assertEqual(len({i['artwork_mask']['source'] for i in reopened['items'] if 'artwork_mask' in i}), 1)

    def test_repeated_nested_masks_keep_independent_sources_and_owner_transfer(self):
        # All 40 paths see the same sheet coordinates. A and C name identical
        # but independently editable forms, and B applies half of A's coverage.
        states = (b'/A << /SMask << /S /Luminosity /G 5 0 R >> >> '
                  b'/B << /SMask << /S /Luminosity /G 5 0 R /TR << /FunctionType 2 '
                  b'/Domain [0 1] /C0 [0] /C1 [.5] /N 1 >> >> >> '
                  b'/C << /SMask << /S /Luminosity /G 6 0 R >> >>')
        stamps = [b'q /%s gs 1 0 0 rg %d %d 3 3 re f Q' %
                  ([b'A', b'B', b'C'][i % 3], (i % 8)*6, (i // 8)*8) for i in range(40)]
        objects = page_objects(b' '.join(stamps), resources=b'<< /ExtGState << '+states+b' >> >>')
        fields = (b'/Subtype /Form /BBox [0 0 48 40] '
                  b'/Group << /S /Transparency /CS /DeviceGray /I true >>')
        objects[5] = objects[6] = stream(b'/Nested gs .5 g 0 0 48 40 re f', fields +
                                          b' /Resources << /ExtGState << /Nested << /SMask '
                                          b'<< /S /Luminosity /G 7 0 R >> >> >> >>')
        objects[7] = stream(b'1 g 0 0 48 40 re f', fields + b' /Resources << >>')
        document = self.read(pdf(objects), resource_profile='large_vector')['document']
        for generation in range(3):
            with self.subTest(generation=generation):
                top = [item['artwork_mask'] for item in document['items']
                       if item.get('parent') is None and 'artwork_mask' in item]
                self.assertEqual(len(top), 40)
                self.assertEqual(top[0]['source'], top[1]['source'])
                self.assertNotEqual(top[0]['source'], top[2]['source'])
                masks = {item['artwork_mask']['source'] for item in document['items'] if 'artwork_mask' in item}
                self.assertEqual(len(masks), 3)
                pixels = self.rgba(document)
                for i in range(40):
                    offset = ((38 - (i // 8)*8)*48 + (i % 8)*6 + 1)*4 + 3
                    self.assertAlmostEqual(pixels[offset], [128,64,128][i % 3], delta=1)
                if generation < 2:
                    output = Pdf(self.invoke(dict(command='document.export', document=document, format='pdf')))
                    document = self.read(output.data, resource_profile='large_vector')['document']

    def test_standard_flat_fill_stays_editable_across_pdf_deliveries(self):
        drawing = b'1 .5 0 rg 2 2 14 9 re f'
        grouped = page_objects(b'/A Do', resources=b'<< /XObject << /A 5 0 R >> >>')
        grouped[5] = stream(drawing, b'/Subtype /Form /BBox [0 0 48 40] '
                            b'/Group << /S /Transparency /I true /CS /DeviceRGB >>')
        for label, original in [('plain', pdf(page_objects(drawing))), ('isolated', pdf(grouped))]:
            doc = self.read(original)['document']
            painted = next(i for i in doc['items'] if i['content']['type'] == 'vector')
            doc = self.edit(doc, [dict(op='fill', id=painted['id'], paint=[17,153,85,180])])
            expected = self.rgba(doc)
            deliveries = []
            for generation in range(4):
                with self.subTest(source=label, generation=generation):
                    output = Pdf(self.invoke(dict(command='document.export', format='pdf', document=doc)))
                    deliveries.append(hashlib.sha256(output.data).hexdigest())
                    doc = self.read(output.data)['document']
                    self.assertEqual(len(doc['items']), 2)
                    vectors = [i for i in doc['items'] if i['content']['type'] == 'vector']
                    self.assertEqual(len(vectors), 1)
                    self.assertEqual(self.rgba(doc), expected)
            self.assertEqual(len(set(deliveries[1:])), 1)

    def test_distinct_pdf_masks_keep_independent_edits_after_export(self):
        total = 40
        stamps = [b'q 1 0 0 1 %d %d cm /M%d gs 1 0 0 rg 0 0 2 2 re f Q'
                  % (6 * (i % 8), 6 * (i // 8), i) for i in range(total)]
        states = [b'/M%d << /SMask << /S /Luminosity /G %d 0 R >> >>' % (i, i + 5)
                  for i in range(total)]
        table = page_objects(b' '.join(stamps), fields=b'/MediaBox [0 0 48 30]',
                             resources=b'<< /ExtGState << ' + b' '.join(states) + b' >> >>')
        for i in range(total):
            table[i + 5] = stream(b'.5 g 0 0 2 2 re f', b'/Subtype /Form /BBox [0 0 2 2] '
                                  b'/Group << /S /Transparency /CS /DeviceGray /I true >>')
        original = pdf(table)
        self.assertEqual(self.read(original, 1)['code'], 'RESOURCE_LIMIT')
        document = self.read(original, resource_profile='large_vector')['document']
        def ids(doc):
            return [i['artwork_mask']['source'] for i in doc['items'] if 'artwork_mask' in i]
        self.assertEqual(len(set(ids(document))), total)
        first = ids(document)[0]
        path = next(i for i in document['items'] if i.get('parent') == first)
        edited = self.edit(document, [dict(op='fill', id=path['id'], paint=[255,255,255,255])])
        for doc, first_alpha in [(document, 128), (edited, 255)]:
            deliveries = []
            sizes = []
            for generation in range(3):
                with self.subTest(first_alpha=first_alpha, generation=generation + 1):
                    output = Pdf(self.invoke(dict(command='document.export', document=doc, format='pdf')))
                    doc = self.read(output.data, resource_profile='large_vector')['document']
                    deliveries.append(hashlib.sha256(output.data).hexdigest())
                    sizes.append(len(doc['items']))
                    self.assertEqual((len(ids(doc)), len(set(ids(doc)))), (total, total))
                    pixels = self.rgba(doc)
                    for i in range(total):
                        x, y = 6 * (i % 8), 29 - 6 * (i // 8)
                        self.assertEqual(pixels[4 * (48 * y + x) + 3], first_alpha if i == 0 else 128)
            self.assertEqual(len(set(sizes)), 1, sizes)
            self.assertEqual(deliveries[1], deliveries[2])

    def test_shared_mask_respects_inherited_resources_and_fill(self):
        # Both invoking forms call the same mask. Its /Opacity resolves in the caller.
        objects = page_objects(b'/A Do /B Do', resources=b'<< /XObject << /A 5 0 R /B 6 0 R >> >>')
        for obj, x, alpha in [(5, 0, b'.25'), (6, 12, b'.75')]:
            objects[obj] = stream(b'1 0 0 1 %d 6 cm /M gs 1 0 0 rg 0 0 8 8 re f' % x,
                                  b'/Subtype /Form /BBox [0 0 48 40] /Resources << /ExtGState << '
                                  b'/M << /SMask << /S /Luminosity /G 7 0 R >> >> /Opacity << /ca '+alpha+b' >> >> >>')
        fields = b'/Subtype /Form /BBox [0 0 8 8] /Group << /S /Transparency /CS /DeviceGray /I true >>'
        objects[7] = stream(b'/Opacity gs 1 g 0 0 8 8 re f', fields)
        doc = self.read(pdf(objects))['document']
        self.assertEqual(sum(i['content']['type']=='mask_source' for i in doc['items']), 2)
        preview = self.rgba(doc)
        for x, value in [(3,64), (15,191)]:
            self.assertLessEqual(abs(preview[(30*48+x)*4+3]-value), 1)
        inherited = masked_page(b'Luminosity', b'')
        paint = b'/Mask gs 0 0 8 8 re f'
        inherited[4] = stream(b'q '+paint+b' Q 1 0 0 rg '+paint)
        self.assertEqual(self.read(pdf(inherited), 1)['code'], 'UNSUPPORTED')

    def test_repeated_mask_stays_in_the_standard_profile(self):
        fields = b'/Subtype /Form /BBox [0 0 8 8]'
        group = b' /Group << /S /Transparency /CS /DeviceGray /I true >>'
        m = b'/M << /SMask << /S /Luminosity /G 5 0 R >> >>'
        stamps = [b'q 1 0 0 1 %d %d cm /M gs 1 0 0 rg 0 0 8 8 re f Q' % (x*8,y*10)
                  for y in range(4) for x in range(6)]
        objects = page_objects(b' '.join(stamps), resources=b'<< /ExtGState << '+m+b' >> >>')
        stripes = b' '.join(b'.5 g %d %d 2 2 re f' % (x*2,y*2) for y in range(3) for x in range(4))
        objects[5] = stream(stripes, fields+group)
        doc = self.read(pdf(objects))['document']
        self.assertEqual(len(doc['items']), 37)  # One source, twelve paths and 24 owners.
        source, = {i['artwork_mask']['source'] for i in doc['items'] if 'artwork_mask' in i}
        first = next(i for i in doc['items'] if i.get('parent')==source)
        changed = self.edit(doc, [dict(op='fill',id=first['id'],paint=dict(rgba=[1,1,1,1]))])
        for current, value in [(doc,128), (changed,255)]:
            buf = self.rgba(current)
            for row in range(4):
                for col in range(6):
                    i = ((39-row*10)*48+col*8)*4
                    self.assertEqual(buf[i+3], value)
                    self.assertEqual(buf[i+2*4+3], 128)
            output = Pdf(self.invoke(dict(command='document.export', document=current, format='pdf')))
            forms = {o['SMask']['G'] for o in output.objects.values() if isinstance(o,dict)
                     and isinstance(o.get('SMask'),dict)}
            self.assertEqual(len(forms), 1)
            again = self.read(output.data)['document']
            self.assertEqual(len(again['items']), 37)
            self.assertEqual(self.rgba(again), buf)

    def test_reused_mask_rechecks_form_cycles_and_depth(self):
        fields = b'/Subtype /Form /BBox [0 0 8 8]'
        group = b' /Group << /S /Transparency /CS /DeviceGray /I true >>'
        m = b'/M << /SMask << /S /Luminosity /G 5 0 R >> >>'
        # First interpret 5 -> 6 -> 7 successfully. The second invocation
        # occurs inside form 6, whose /Next now resolves in the page resources.
        outer = b'<< /ExtGState << '+m+b' >> /XObject << /Visit 6 0 R /Next 8 0 R >> >>'
        objects = page_objects(b'q /M gs Q /Visit Do', resources=outer)
        objects[5] = stream(b'/Visit Do', fields+group+b' /Resources << /XObject << /Visit 6 0 R /Next 7 0 R >> >>')
        objects[6] = stream(b'/Next Do', fields)
        objects[7] = stream(b'1 g 0 0 2 2 re f', fields)
        objects[8] = stream(b'/M gs 0 0 8 8 re f', fields)
        self.assertEqual(self.read(pdf(objects), 1)['code'], 'RESOURCE_LIMIT')

        # A cached two-form mask at the end of a longer, acyclic chain
        # must satisfy the same parser depth as a first-time invocation.
        for length, ok in [(30,True),(31,False)]:
            outer = b'<< /ExtGState << '+m+b' >> /XObject << /Root 7 0 R >> >>'
            objects = page_objects(b'q /M gs Q /Root Do', resources=outer)
            objects[5] = stream(b'/Child Do', fields+group+b' /Resources << /XObject << /Child 6 0 R >> >>')
            objects[6] = stream(b'1 g 0 0 2 2 re f', fields)
            for n in range(7, 7+length):
                if n==6+length:
                    objects[n] = stream(b'/M gs 0 0 8 8 re f', fields+b' /Resources << /ExtGState << '+m+b' >> >>')
                else:
                    objects[n] = stream(b'/Root Do', fields+b' /Resources << /XObject << /Root %d 0 R >> >>' % (n+1))
            if ok:
                doc = self.read(pdf(objects))['document']
                self.assertEqual(sum(i['content']['type']=='mask_source' for i in doc['items']), 1)
            else:
                self.assertEqual(self.read(pdf(objects), 1)['code'], 'RESOURCE_LIMIT')

    def test_shared_mask_charges_every_logical_invocation(self):
        from advertised_limits import capabilities
        pairs = 256
        per_use = 1 + pairs*2  # One gs at the call site and q/Q pairs in the form.
        within = capabilities()['pdf']['path_commands'] // per_use
        for count in (within, within+1):
            objects = page_objects(b'/M gs '*count, resources=
                                   b'<< /ExtGState << /M << /SMask << /S /Alpha /G 5 0 R >> >> >> >>')
            objects[5] = stream(b'q Q '*pairs, b'/Subtype /Form /BBox [0 0 8 8] /Group << /S /Transparency >>')
            if count == within:
                self.assertEqual(len(self.read(pdf(objects))['document']['items']), 1)
            else:
                error = self.read(pdf(objects), 1)
                self.assertEqual((error['code'],error['details']['object']), ('RESOURCE_LIMIT',4))
                self.assertIn('drawing operation limit', error['message'])

    def test_nested_gray_mask_fields_and_clipped_color_dodge(self):
        from advertised_limits import capabilities
        limit = capabilities()['artwork_masks']['max_source_depth']
        def sheet(levels):
            objects = page_objects(b'/Mask gs 1 0 0 rg 0 0 48 40 re f',
                                   resources=b'<< /ExtGState << /Mask << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>')
            fields = (b'/Subtype /Form /BBox [0 0 48 40] '
                      b'/Group << /S /Transparency /CS /DeviceGray /I true >> /Resources << /ExtGState ')
            for n in range(levels-1):
                objects[5+n] = stream(b'/Next gs .5 g 0 0 48 40 re f',
                                      fields + b'<< /Next << /SMask << /S /Luminosity /G %d 0 R >> >> >> >>' % (6+n))
            objects[4+levels] = stream(b'.25 g 0 0 48 40 re f q 8 0 16 40 re W n '
                                       b'/D gs .5 g 0 0 48 40 re f Q', fields + b'<< /D << /BM /ColorDodge >> >> >>')
            return pdf(objects).replace(b'%PDF-1.7', b'%PDF-2.0', 1)
        for depth in (1, 3, limit):
            with self.subTest(depth=depth):
                doc = self.read(sheet(depth))['document']
                self.assertEqual(sum(i['content']['type']=='mask_source' for i in doc['items']), depth)
                first = self.rgba(doc)
                for x, value in [(2,.25),(12,.5),(30,.25)]:
                    self.assertAlmostEqual(first[(20*48+x)*4+3], 255*value*.5**(depth-1), delta=.5)
                output = self.invoke(dict(command='document.export', document=doc, format='pdf'))
                reopened = self.read(base64.b64decode(output['data']))['document']
                self.assertEqual(self.rgba(reopened), first)
        failure = self.read(sheet(limit+1), 1)
        self.assertEqual(failure['code'], 'RESOURCE_LIMIT')
        self.assertIn('nesting', failure['message'])

    def test_soft_mask_unsupported_content_is_located(self):
        controls = [
            masked_page(b'Luminosity', b'1 0 0 rg'),
            masked_page(transfer=b'/TR << /FunctionType 2 /Domain [0 1] /C0 [.25] /C1 [.75] /N 1 >>'),
            masked_page(b'Alpha', b'.5 g', b'/BC [.25]'),
        ]
        nested = masked_page()
        nested[5] = stream(b'/Cycle Do', b'/Subtype /Form /BBox [0 0 10 10] '
                           b'/Group << /S /Transparency >> /Resources << /XObject << /Cycle 5 0 R >> >>')
        controls.append(nested)
        inherited = masked_page(b'Luminosity', b'')
        inherited[4] = stream(b'1 g /Mask gs 0 g 0 0 48 40 re f')
        controls.append(inherited)
        for objects in controls:
            with self.subTest(mask=objects[5]):
                result = self.read(pdf(objects), 1, as_placement=True)
                self.assertIn(result['code'], ('RESOURCE_LIMIT', 'UNSUPPORTED'))
                self.assertIn(result['details']['object'], (4, 5))
                self.assertNotIn('document', result)

    def test_luminosity_backdrop_inside_outside_and_after_transfer(self):
        ramp = b'/TR << /FunctionType 2 /Domain [0 1] /C1 [.5] /N 1 >>'
        for backdrop in (.25, 1):
            with self.subTest(backdrop=backdrop):
                src = pdf(masked_page(b'Luminosity', b'0 g', b'/BC [%g] ' % backdrop + ramp))
                doc = self.read(src, as_placement=True)['document']
                group, = [i for i in doc['items'] if i.get('artwork_mask') and i['content']['type'] == 'group']
                mask = group['artwork_mask']
                self.assertEqual(mask['pdf_form'], dict(scale=.5, backdrop_gray=backdrop))
                # A half-opaque black fill hides half the gray backdrop. The
                # transfer halves the result both inside and outside the form.
                rgba = self.rgba(doc)
                def alpha(x):
                    return rgba[(34*48+x)*4+3]
                self.assertEqual(alpha(13), int(backdrop*.25*255+.5))
                self.assertEqual(alpha(20), int(backdrop*.5*255+.5))
                result = self.invoke(dict(command='document.export', format='pdf', document=doc))
                delivered = base64.b64decode(result['data'])
                self.assertIn(b'/BC [%g]' % backdrop, delivered)
                reopened = self.read(delivered)['document']
                self.assertEqual(self.rgba(reopened), rgba)
                svg = self.invoke(dict(command='document.export', format='svg', document=doc), 1)
                self.assertEqual(svg['code'], 'UNSUPPORTED')
                mask['region'][2] = 0
                self.assertEqual(self.rgba(doc)[(34*48+13)*4+3], alpha(20))

        for value in (b'[-.1]', b'[2]', b'[0 1]'):
            malformed = pdf(masked_page(b'Luminosity', b'0 g', b'/BC '+value))
            err = self.read(malformed, 1)
            self.assertEqual(err['details']['object'], 4)
            self.assertNotIn('document', err)

    def test_reverse_transfer_preserves_exterior_and_editable_gray_difference(self):
        objects = page_objects(b'/Mask gs 1 0 0 rg 0 0 48 40 re f',
                               resources=b'<< /ExtGState << /Mask << /ca .5 /SMask << /S /Luminosity /G 5 0 R '
                                         b'/TR << /FunctionType 2 /Domain [0 1] /C0 [.8] /C1 [0] /N 1 >> >> >> >> >>')
        objects[5] = stream(b'.25 g 6 4 28 26 re f /D gs .75 g 12 4 14 26 re f',
                            b'/Subtype /Form /BBox [6 4 34 30] /Group << /S /Transparency /CS /DeviceGray /I true >> '
                            b'/Resources << /ExtGState << /D << /BM /Difference >> >> >>')
        doc = self.read(pdf(objects))['document']
        item, = [i for i in doc['items'] if i.get('blend')=='difference']
        for edited, middle in [(False,51),(True,64)]:
            if edited:
                doc = self.edit(doc,[dict(op='fill',id=item['id'],paint=dict(rgba=[.625,.625,.625,1.]))])
            buf = self.rgba(doc)
            for x, alpha in [(3,102),(9,77),(18,middle),(40,102)]:
                self.assertLessEqual(abs(buf[(20*48+x)*4+3]-alpha),1)
            result = Pdf(self.invoke(dict(command='document.export',document=doc,format='pdf')))
            masks = [o['SMask'] for o in result.objects.values() if isinstance(o,dict)
                     and isinstance(o.get('SMask'),dict) and 'TR' in o['SMask']]
            mask, = [m for m in masks if m['TR'].get('C0')==[.8] and m['TR'].get('C1')==[0]]
            # A second isolated form here changes the exterior coverage in print readers.
            self.assertIn(b'1 0 0 rg',result.streams[result.pages[0]['Contents']])
            self.assertNotIn(b' Do',result.streams[mask['G']])
            self.assertEqual(self.rgba(self.read(result.data)['document']),buf)

    def test_nested_gray_difference_keeps_a_fill_clip_local(self):
        objects = page_objects(b'/M gs 1 0 0 rg 0 0 48 40 re f', resources=
                               b'<< /ExtGState << /M << /SMask << /S /Luminosity /G 5 0 R >> >> >> >>')
        form = b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true /CS /DeviceGray >>'
        objects[5] = stream(b'.25 g 6 4 28 26 re f /D gs /F Do', form +
                            b' /Resources << /ExtGState << /D << /BM /Difference >> >> /XObject << /F 6 0 R >> >>')
        objects[6] = stream(b'.75 g 12 4 14 26 re f',form)
        doc = self.read(pdf(objects))['document']
        source, = [i for i in doc['items'] if i['content']['type']=='mask_source']
        base, = [i for i in doc['items'] if i.get('parent')==source['id'] and i['content']['type']=='vector']
        for clipped, middle in [(False,128),(True,191)]:
            if clipped:
                clip = dict(geometry=dict(shape='rect',x=6,y=0,width=6,height=40))
                doc = self.edit(doc,[dict(op='clip',id=base['id'],clip=clip)])
            pixels = self.rgba(doc)
            for x, alpha in [(3,0),(9,64),(18,middle),(40,0)]:
                self.assertLessEqual(abs(pixels[(20*48+x)*4+3]-alpha),1)
            out = Pdf(self.invoke(dict(command='document.export',document=doc,format='pdf')))
            fields = [o['SMask']['G'] for o in out.objects.values()
                      if isinstance(o,dict) and isinstance(o.get('SMask'),dict)]
            body = out.streams[fields[0]]
            self.assertEqual(body.index(b'q\n') < body.index(b'0.25 g'),clipped)
            self.assertEqual(self.rgba(self.read(out.data)['document']),pixels)
        group, = [i for i in doc['items'] if i['blend']=='difference']
        deliveries = []
        for op in (dict(op='properties',id=group['id'],visible=False),dict(op='remove',id=group['id'])):
            changed = self.edit(doc,[op])
            deliveries.append(self.invoke(dict(command='document.export',document=changed,format='pdf'))['data'])
        self.assertEqual(deliveries[0],deliveries[1])

    def test_isolated_blend_groups_in_alpha_masks_retain_editable_coverage(self):
        from copy import deepcopy
        modes = ('Multiply', 'Screen', 'Darken', 'Lighten', 'ColorBurn', 'ColorDodge', 'Overlay',
                 'HardLight', 'SoftLight', 'Difference', 'Exclusion', 'Hue', 'Saturation', 'Color', 'Luminosity')
        for mode in modes:
            with self.subTest(mode=mode):
                objects = page_objects(b'/Mask gs 1 0 0 rg 0 0 48 40 re f', resources=
                                       b'<< /ExtGState << /Mask << /SMask << /S /Alpha /G 5 0 R >> >> >> >>')
                box = b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true /CS /DeviceRGB >>'
                objects[5] = stream(b'/Back gs 0 1 0 rg 6 4 28 26 re f /Front gs /F Do', box +
                                    b' /Resources << /XObject << /F 6 0 R >> /ExtGState << /Back << /ca .25 >> '
                                    b'/Front << /ca .5 /BM /' + mode.encode() + b' >> >> >>')
                objects[6] = stream(b'0 0 1 rg 12 4 14 26 re f', box)
                if mode in ('ColorDodge', 'ColorBurn'):
                    objects[1] = b'<< /Type /Catalog /Version /2.0 /Pages 2 0 R >>'
                opened = self.read(pdf(objects))
                self.assertTrue(any('nested masks' in loss for loss in opened['losses']))
                doc = opened['document']
                group, = [i for i in doc['items'] if i['blend'].replace('_', '') == mode.lower()]
                self.assertTrue(group['content']['isolated'])
                self.assertEqual(group['opacity'], .5)
                for revised, expected in [(False,159),(True,207)]:
                    if revised:
                        doc = self.edit(doc,[dict(op='properties',id=group['id'],opacity=.75)])
                    pixels = self.rgba(doc)
                    for x, alpha in [(3,0),(9,64),(18,expected),(40,0)]:
                        self.assertLessEqual(abs(pixels[(20*48+x)*4+3]-alpha),1)
                    out = Pdf(self.invoke(dict(command='document.export', document=doc, format='pdf')))
                    self.assertTrue(any(isinstance(o,dict) and o.get('BM')==mode for o in out.objects.values()))
                    reopened = self.read(out.data)['document']
                    self.assertEqual(self.rgba(reopened),pixels)
                owner, = [i for i in doc['items'] if 'artwork_mask' in i]
                other = deepcopy(owner)
                other['id'] = 'luminance-copy'
                other['artwork_mask']['mode'] = 'luminance'
                if mode in ('Difference', 'ColorDodge'):
                    # A shared grayscale source also supports these two luminosity blends.
                    self.edit(doc, [dict(op='add', item=other)])
                    path, = [i for i in doc['items'] if i.get('parent') == group['id']
                             and i['content']['type'] == 'vector']
                    doc = self.edit(doc, [dict(op='fill', id=path['id'], paint=[0, 255, 0, 255])])
                err = self.edit(doc,[dict(op='add',item=other)],1)
                refusal_id = owner['artwork_mask']['source'] if mode in ('Difference', 'ColorDodge') else group['id']
                self.assertEqual((err['code'], err['item_id']), ('UNSUPPORTED', refusal_id))
                if mode == 'Overlay':
                    err = self.edit(doc, [dict(op='properties', id=group['id'], blend='linear_light')], 1)
                    self.assertEqual((err['code'], err['item_id']), ('UNSUPPORTED', group['id']))

    def test_backdrop_survival_transfer_including_exterior_and_opaque_endpoint(self):
        expression = b'{dup 1 ge {pop 0} {dup 1 exch sub exch .5 mul 1 exch sub div} ifelse .75 mul}'
        fields = b'/FunctionType 4 /Domain [0 1] /Range [0 1]'
        objects = masked_page(transfer=b'/TR 7 0 R')
        objects[7] = stream(expression, fields, compress=True)
        result = self.read(pdf(objects), as_placement=True)
        doc = result['document']
        group, = [i for i in doc['items'] if i.get('artwork_mask') and i['content']['type']=='group']
        self.assertEqual(group['artwork_mask']['pdf_form'], dict(scale=.75, survival_opacity=.5))
        rgba = self.rgba(doc)
        at = (34*48)*4
        self.assertEqual(rgba[at+8*4+3], 128)  # .75 * (1-.5)/(1-.5*.5)
        self.assertEqual(rgba[at+20*4+3], 191)  # .75 outside the form
        group['opacity'] = .5
        delivered = self.invoke(dict(command='document.export', format='pdf', document=doc))
        self.assertIn(b'ifelse 0.375 mul', base64.b64decode(delivered['data']))
        for opacity, expected in ((0, 191), (1, 0)):
            objects[5] = stream(b'/Half gs 0 0 10 12 re f', b'/Subtype /Form /BBox [0 0 10 12] '
                                b'/Matrix [1 0 0 1 2 0] /Group << /S /Transparency /I true >> '
                                b'/Resources << /ExtGState << /Half << /ca %d >> >> >>' % opacity)
            self.assertEqual(self.rgba(self.read(pdf(objects))['document'])[at+8*4+3], expected)
        for rejected in (expression.replace(b' div', b' mul'), expression.replace(b'.5 mul', b'2 mul'),
                         expression.replace(b'.75 mul', b'.75 mul .5 mul')):
            objects[7] = stream(rejected, fields)
            self.assertEqual(self.read(pdf(objects), 1)['code'], 'UNSUPPORTED')

    @unittest.skipUnless(shutil.which('pdftoppm'), 'Native PDF separation preview requires pdftoppm')
    def test_transferred_print_page_with_survival_masks_matches_original_in_poppler(self):
        from test_pdf_knockout_inks import sheet
        from test_pdf_blends_cli import poppler_rgb
        for isolated in (False, True):
            with self.subTest(isolated=isolated):
                original = self.invoke(dict(command='document.export', format='pdf', document=sheet(isolated),
                                            pdf_options=dict(color='native_inks')))
                data = base64.b64decode(original['data'])
                result = self.read(data, as_placement=True)
                doc, root = result['document'], result['placement']['item_id']
                sources = [i for i in doc['items'] if i['content']['type'] == 'mask_source']
                self.assertGreater(len(sources), 1)
                self.assertTrue(all(i.get('parent') is None for i in sources))
                self.assertTrue(any(i.get('artwork_mask', {}).get('pdf_form', {}).get('survival_opacity') == .36
                                    for i in doc['items']))
                dst = self.invoke(dict(command='document.create', id='sheet', kind='vector', width=48, height=36))
                dst['resolution_ppi'] = 72
                placed = self.edit(dst, [dict(op='transfer', transfer=dict(source=doc, ids=[root], prefix='copy'))])
                delivery = self.invoke(dict(command='document.export', format='pdf', document=placed,
                                            pdf_options=result['page']['pdf_options']))
                self.assertEqual(poppler_rgb(data, 144, 96, 72),
                                 poppler_rgb(base64.b64decode(delivery['data']), 144, 96, 72))

    def test_device_fill_color_before_paint_and_after_path_construction(self):
        for color in (b'.75 g', b'.125 .5 1 rg', b'0 .25 .5 1 k'):
            with self.subTest(color=color):
                early = self.read(pdf(page_objects(color + b' 0 0 m 12 0 l 12 8 l h f 12 0 3 4 re f')))
                late = self.read(pdf(page_objects(b'0 0 m 12 0 l ' + color + b' 12 8 l h f 12 0 3 4 re f')))
                self.assertNotIn('device_fill_color_in_path', early['page'])
                self.assertTrue(late['page']['device_fill_color_in_path'])
                self.assertEqual(early['document'], late['document'])
                self.assertEqual(early['color_policy'], late['color_policy'])
        writer = self.read(pdf(page_objects(b'1 2 3 4 re h h .5 g f')))
        usual = self.read(pdf(page_objects(b'.5 g 1 2 3 4 re f')))
        self.assertEqual(writer['document'], usual['document'])
        for suffix in (b'1 0 rg f', b'2 g f', b'W 1 0 0 rg n', b'q f Q', b'1 0 0 1 1 0 cm f'):
            with self.subTest(suffix=suffix):
                result = self.read(pdf(page_objects(b'1 1 4 4 re ' + suffix)), 1)
                self.assertEqual(result['details']['object'], 4)

    def test_catalog_labels_leave_physical_page_selection_and_edits_intact(self):
        objects = page_objects(b'1 0 0 rg 0 0 20 10 re f')
        objects[2] = objects[2].replace(b'3 0 R]', b'3 0 R 5 0 R]').replace(b'/Count 1', b'/Count 2')
        objects[5] = b'<< /Type /Page /Parent 2 0 R /Contents 6 0 R >>'
        objects[6] = stream(b'0 0 1 rg 0 0 20 10 re f')
        catalog = objects[1][:-2]
        ranges = b'[0 << /S /D >> 1 << /S /D >>]'
        objects[7] = b'<< /Kids [8 0 R] >>'
        objects[8] = b'<< /Limits [0 1] /Nums ' + ranges + b' >>'
        for labels in (b'<< /Nums ' + ranges + b' >>', b'7 0 R'):
            objects[1] = catalog + b' /PageLabels ' + labels + b' >>'
            data = pdf(objects)
            for index, color in [(0, [255, 0, 0, 255]), (1, [0, 0, 255, 255])]:
                for placed in (False, True):
                    with self.subTest(labels=labels, index=index, placed=placed):
                        opened = self.read(data, page_index=index, as_placement=placed)
                        self.assertEqual(opened['source']['page_index'], index)
                        self.assertEqual(opened['source']['page_labels'], 'source_only')
                        self.assertTrue(any('Navigation labels' in loss for loss in opened['losses']))
                        doc = opened['document']
                        shape, = [item for item in doc['items'] if item['content']['type'] == 'vector']
                        self.assertEqual(shape['content']['fill'], color)
                        self.assertEqual(shape.get('parent'), opened.get('placement', {}).get('item_id'))
            edited = self.edit(doc, [dict(op='fill', id=shape['id'], paint=[0, 255, 0, 255])])
            delivered = self.invoke(dict(command='document.export', document=edited, format='pdf'))
            reader = Pdf(delivered)
            self.assertNotIn('PageLabels', reader.catalog)
            self.assertEqual(reader.paths()[0]['color'], [0, 1, 0])
            self.assertEqual(self.read(data, 1, page_index=2)['code'], 'INVALID_REQUEST')
        objects[1] = catalog + b' /PageLabels null >>'
        self.assertNotIn('page_labels', self.read(pdf(objects))['source'])
        for malformed in (b'42', b'<< /Kids 42 >>', b'<< /Kids [] /Nums [] >>'):
            objects[1] = catalog + b' /PageLabels ' + malformed + b' >>'
            self.assertEqual(self.read(pdf(objects), 1)['code'], 'INVALID_PDF')

    def test_catalog_producer_is_source_metadata(self):
        objects = page_objects(b'1 0 0 rg 2 3 8 5 re f')
        catalog = objects[1][:-2]
        expected = self.read(pdf(objects))['document']
        for info in (b'<< /Producer (Fixture writer) >>', b'null', b'5 0 R'):
            with self.subTest(info=info):
                objects[1] = catalog + b' /Info ' + info + b' >>'
                objects[5] = b'<< /Producer <616263> >>'
                receipt = self.read(pdf(objects))
                self.assertEqual(expected, receipt['document'])
                self.assertTrue(any('Metadata' in loss for loss in receipt['losses']))
        for info in (b'<< /Producer 12 >>', b'<< /Other (unexpected) >>'):
            objects[1] = catalog + b' /Info ' + info + b' >>'
            self.assertIn(self.read(pdf(objects), 1)['code'], ('INVALID_PDF', 'UNSUPPORTED'))

    def test_rgb_and_lab_spot_tints_keep_their_alternate_and_plate(self):
        from test_ink_delivery_cli import painted
        group = b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>'
        lab = b'[/Lab << /WhitePoint [.9642 1 .8249] /BlackPoint [0 0 0] /Range [-128 127 -128 127] >>]'
        for space, base, paper, ink, limits in [
            ('srgb', b'/DeviceRGB', [1,1,1], [.125,.625,.875], [0,1,0,1,0,1]),
            ('lab', lab, [100,0,0], [64.125,-37.25,51.875], [0,100,-128,127,-128,127]),
        ]:
            with self.subTest(space=space):
                resources = b'<< /ColorSpace << /Sun [/Separation /Lake#20Blue '+base+b' 5 0 R] >> >>'
                table = page_objects(b'/Sun cs 0 0 16 40 re f .375 scn 16 0 16 40 re f 0 scn 32 0 16 40 re f',
                                     fields=group, resources=resources)
                def operands(values):
                    return b'['+b' '.join(str(v).encode() for v in values)+b']'
                table[5] = (b'<< /FunctionType 2 /Domain [0 1] /Range '+operands(limits)+
                            b' /C0 '+operands(paper)+b' /C1 '+operands(ink)+b' /N 1 >>')
                opened = self.read(pdf(table))
                doc = opened['document']
                key, = doc['swatches']
                spot = doc['swatches'][key]
                self.assertEqual(spot['pdf_colorant'], 'Lake Blue')
                self.assertEqual(spot['definition']['alternate'], dict(space=space, components=ink))
                paths = [i for i in doc['items'] if i['content']['type'] == 'vector']
                self.assertEqual([i['content']['fill']['tint'] for i in paths], [1,.375,0])
                edited = self.edit(doc, [dict(op='fill', id=paths[1]['id'], paint=dict(swatch=key,tint=.8125))])
                reader = Pdf(self.invoke(dict(command='document.export', document=edited, format='pdf',
                                              pdf_options=opened['page']['pdf_options'])))
                paints = painted(reader)
                self.assertEqual([p['values'] for p in paints], [[1],[.8125],[0]])
                for paint in paints:
                    sep = paint['space']
                    self.assertEqual(sep[:2], ['Separation','Lake#20Blue'])
                    if space == 'lab':
                        self.assertEqual(sep[2], ['Lab', dict(WhitePoint=[.9642,1,.8249], Range=limits[2:])])
                    else:
                        self.assertEqual(sep[2], 'DeviceRGB')
                    func = reader.get(sep[3])
                    self.assertEqual((func['C0'],func['C1'],func['N']), (paper,ink,1))
                saved = self.read(reader.data)['document']
                self.assertEqual(saved['swatches'], doc['swatches'])
                self.assertEqual([i['content']['fill']['tint'] for i in saved['items']
                                  if i['content']['type'] == 'vector'], [1,.8125,0])

    def test_spot_alternates_reject_unrepresented_ranges_and_white_points(self):
        rgb = b'/DeviceRGB'
        lab = b'[/Lab << /WhitePoint [.9642 1 .8249] /Range [-128 127 -128 127] >>]'
        ramp = b'<< /FunctionType 2 /Domain [0 1] /C0 [1 1 1] /C1 [.25 .5 .75] /N 1 >>'
        physical = ramp.replace(b'[1 1 1]',b'[100 0 0]').replace(b'[.25 .5 .75]',b'[75 -25 40]')
        for base, function in [
            (rgb, ramp.replace(b'[1 1 1]', b'[0 1 1]')), (rgb, ramp.replace(b'.25',b'1.25')),
            (rgb, ramp.replace(b'/N 1',b'/N 2')), (rgb, physical), (lab, ramp),
            (lab, physical.replace(b'-25',b'-129')), (lab, physical.replace(b'40',b'128')),
            (lab, physical.replace(b'75',b'101')),
            (lab, physical.replace(b'/N 1', b'/N 1 /Range [0 1 0 1 0 1]')),
            (lab.replace(b'.9642',b'.95'),physical),
            (lab.replace(b'/Range',b'/BlackPoint [0 .1 0] /Range'),physical),
            (lab.replace(b'/Range [-128 127 -128 127]',b''),physical),
            (lab.replace(b'-128',b'-100'),physical),
        ]:
            with self.subTest(base=base, function=function):
                table = page_objects(b'/Ink cs 0 0 3 3 re f',
                                     resources=b'<< /ColorSpace << /Ink [/Separation /Lake '+base+b' 5 0 R] >> >>')
                table[5] = function
                error = self.read(pdf(table),1)
                self.assertEqual((error['code'],error['details']['object']), ('UNSUPPORTED',4))

    def test_rgb_shading_on_cmyk_sheet_is_independent_of_current_fill_space(self):
        from copy import deepcopy
        group = b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>'
        for state in (b'/ca .5', b'/op true', b'/BM /Multiply'):
            resources = b'<< /Shading << /G 5 0 R >> /ExtGState << /Style << '+state+b' >> >> >>'
            table = page_objects(b'0 .5 0 .125 k 0 0 48 40 re f /Style gs /G sh', fields=group, resources=resources)
            table[5] = (b'<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 48 0] /Extend [true true] '
                        b'/Function << /FunctionType 2 /Domain [0 1] /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>')
            if state != b'/ca .5':
                self.assertEqual(self.read(pdf(table),1)['code'], 'UNSUPPORTED')
                continue
            result = self.read(pdf(table))
            self.assertTrue(result['page']['device_rgb_in_cmyk_group'])
            doc = result['document']
            gradient, = [i for i in doc['items'] if 'stops' in i['content'].get('fill',{})]
            fill = deepcopy(gradient['content']['fill'])
            fill['stops'][1]['color'] = [0,255,0,255]
            edited = self.edit(doc,[dict(op='fill',id=gradient['id'],paint=fill)])
            reader = Pdf(self.invoke(dict(command='document.export', document=edited,format='pdf',
                                          pdf_options=result['page']['pdf_options'])))
            self.assertEqual(reader.pages[0]['Group']['CS'], 'DeviceCMYK')
            shade, = [o for o in reader.objects.values() if isinstance(o,dict) and 'ShadingType' in o]
            self.assertEqual((shade['ColorSpace'],reader.get(shade['Function'])['C1']), ('DeviceRGB',[0,1,0]))
            reopened = self.read(reader.data)['document']
            self.assertEqual(reopened['swatches'],doc['swatches'])
            new, = [i for i in reopened['items'] if 'stops' in i['content'].get('fill',{})]
            self.assertEqual(new['content']['fill']['stops'],fill['stops'])
            self.assertEqual(new['opacity'],.5)
            self.assertIsNone(new.get('parent'))
            from test_pdf_blends_cli import pymupdf
            if pymupdf:
                def render(data):
                    with pymupdf.open(stream=data,filetype='pdf') as page:
                        return page[0].get_pixmap(dpi=144,alpha=True).samples
                original = render(pdf(table))
                table[5] = table[5].replace(b'/C1 [0 0 1]',b'/C1 [0 1 0]')
                expected = render(pdf(table))
                self.assertNotEqual(original,expected)
                self.assertEqual(render(reader.data),expected)

    def test_print_fills_survive_edits_and_native_delivery(self):
        ramp = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [.25 .5 0 .125] /N 1 >>'
        plate = b'Ink#20#23#2F#C3#A9'
        objects = page_objects(
            b'/Process cs 0 0 2 2 re f q .25 .5 0 .125 k 2 0 2 2 re f '
            b'/Color cs 4 0 2 2 re f q .625 scn 6 0 2 2 re f Q 8 0 2 2 re f Q 10 0 2 2 re f',
            resources=b'<< /ColorSpace << /Process /DeviceCMYK /Color [/Separation /'+plate+b' /DeviceCMYK 5 0 R] >> >>',
            fields=b'/Group << /S /Transparency /CS /DeviceCMYK /I true /K false >>')
        objects[5] = ramp
        for function in (ramp, stream(b'{dup .25 mul exch dup .5 mul exch 0 exch .125 mul}',
                                      b'/FunctionType 4 /Domain [0 1] /Range [0 1 0 1 0 1 0 1]', compress=True)):
            with self.subTest(function=function[:30]):
                objects[5] = function
                result = self.read(pdf(objects))
                self.assertEqual(result['color_policy'], 'native_cmyk_and_spot_no_display_conversion')
                doc = result['document']
                self.assertEqual(doc['vector_canvas']['process_space'], 'cmyk')
                shapes = [i for i in doc['items'] if i['content']['type'] == 'vector']
                paints = [i['content']['fill'] for i in shapes]
                black, process, spot = (p['swatch'] for p in paints[:3])
                self.assertEqual([p['swatch'] for p in paints], [black, process, spot, spot, spot, black])
                self.assertEqual([p['tint'] for p in paints], [1, 1, 1, .625, 1, 1])
                values = dict(space='cmyk', components=[.25, .5, 0, .125])
                self.assertEqual(doc['swatches'][black]['definition']['color']['components'], [0, 0, 0, 1])
                self.assertEqual(doc['swatches'][process]['definition']['color'], values)
                self.assertEqual(doc['swatches'][spot]['definition']['alternate'], values)
                self.assertEqual(doc['swatches'][spot]['pdf_colorant'], 'Ink #/é')
                revised = self.edit(doc, [dict(op='fill', id=shapes[3]['id'], paint=dict(swatch=spot, tint=.375))])
                artifact = self.invoke(dict(command='document.export', format='pdf', document=revised,
                                            pdf_options=dict(color='native_inks')))
                self.assertEqual(artifact['swatches']['pages'][0]['spots'][0]['pdf_name'], 'Ink #/é')
                raw = base64.b64decode(artifact['data'])
                self.assertIn(b'/Separation /'+plate, raw)
                saved = self.read(raw)['document']
                self.assertEqual(saved['swatches'], doc['swatches'])
                self.assertEqual([i['content']['fill']['tint'] for i in saved['items']
                                  if i['content']['type'] == 'vector'], [1, 1, 1, .375, 1, 1])

    def test_native_path_overprint_inherits_modes_in_plain_forms_and_survives_edits(self):
        state = (b'/ExtGState << /Mode << /OPM 1 >> /Enable << /OP true >> '
                 b'/Zero << /OPM 0 >> /Off << /OP true /op false >> /On << /OP false /op true >> >>')
        colors = b'/ColorSpace << /Ink [/Separation /Marine /DeviceCMYK 5 0 R] >>'
        res = b'<< ' + state + b' ' + colors + b' /XObject << /Art 6 0 R >> >>'
        program = (b'0 1 0 0 k 0 0 20 16 re f q /Mode gs /Enable gs /Art Do Q '
                   b'/Ink cs .5 scn 12 0 4 4 re f')
        objects = page_objects(program, resources=res)
        objects[5] = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [1 .25 0 0] /N 1 >>'
        objects[6] = stream(b'1 0 0 0 k 0 0 4 4 re f /Zero gs 4 0 4 4 re f '
                            b'q /Off gs 8 0 4 4 re f Q /Mode gs /On gs /Ink cs .75 scn 12 0 4 4 re f',
                            b'/Subtype /Form /BBox [1 1 15 4] /Resources << '+state+b' '+colors+b' >>')
        def paths(doc):
            return [i for i in doc['items'] if i['content']['type']=='vector']
        def policies(doc):
            return [i['content']['fill'].get('overprint','knockout') for i in paths(doc)]
        doc = self.read(pdf(objects))['document']
        self.assertEqual(policies(doc), ['knockout','preserve_nonzero','preserve','knockout','preserve_nonzero','knockout'])
        path = paths(doc)[1]
        paint = dict(path['content']['fill'], overprint='knockout')
        changed = self.edit(doc, [dict(op='fill', id=path['id'], paint=paint)])
        result = self.invoke(dict(command='document.export', document=changed, format='pdf', pdf_options=dict(color='native_inks')))
        self.assertEqual(result['swatches']['pages'][0]['spots'][0]['pdf_name'], 'Marine')
        reopened = self.read(base64.b64decode(result['data']))['document']
        self.assertEqual(policies(reopened), policies(changed))
        self.assertEqual([i['content']['fill']['tint'] for i in paths(reopened)], [1,1,1,1,.75,.5])

    def test_explicit_process_plates_keep_zero_tints_and_unaddressed_inks(self):
        from test_vector_plates_cli import VectorPlateTests
        base = [.25, .375, .5, .75]
        fields = b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>'
        cases = [
            (b'/None', b'{pop 0 0 2 1 roll 0 3 1 roll 0 4 1 roll}', [.375], []),
            (b'/Black', b'{0 2 1 roll 0 3 1 roll 0 4 1 roll}', [0], [3]),
            (b'/Cyan /Yellow', b'{0 0 3 1 roll}', [.875, 0], [0, 2]),
            (b'/Cyan /Magenta /Black', b'{0 2 1 roll}', [.5, 0, .25], [0, 1, 3]),
            (b'/Cyan /Magenta /Yellow /Black', b'{}', [0, .5, .25, 0], [0, 1, 2, 3]),
        ]
        for names, projection, tints, addressed in cases:
            for mode in (0, 1):
                with self.subTest(names=names, mode=mode):
                    resources = (b'<< /ColorSpace << /P [/DeviceN ['+names+b'] /DeviceCMYK 5 0 R] >> '
                                 b'/ExtGState << /On << /op true /ca .5 /OPM %d >> >> >>' % mode)
                    program = (b'.25 .375 .5 .75 k 0 0 48 40 re f /On gs /P cs ' +
                               b' '.join(str(x).encode() for x in tints) + b' scn 0 0 24 40 re f')
                    obj = page_objects(program, resources=resources, fields=fields)
                    obj[5] = stream(projection, b'/FunctionType 4 /Domain ['+b'0 1 '*len(tints)+
                                    b'] /Range [0 1 0 1 0 1 0 1]', compress=True)
                    result = self.read(pdf(obj), as_placement=True)
                    doc = result['document']
                    path = [i for i in doc['items'] if i['content']['type'] == 'vector'][-1]
                    paint = path['content']['fill']
                    if addressed:
                        self.assertEqual(paint['overprint'], {'process_plates': [c in addressed for c in range(4)]})
                    else:
                        self.assertEqual(paint['overprint'], 'no_colorants')
                        self.assertEqual(paint['tint'], tints[0])
                    expected = base.copy()
                    for channel, tint in zip(addressed, tints):
                        expected[channel] = (expected[channel]+tint)/2
                    probe = VectorPlateTests.plates(self, doc, samples=[[2, 2]])['samples'][0]['ink_fractions']
                    for actual, target in zip(probe, expected, strict=True):
                        self.assertAlmostEqual(actual, target, places=5)
                    delivered = self.invoke(dict(command='document.export', format='pdf', document=doc,
                                                 pdf_options=result['page']['pdf_options']))
                    saved = self.read(base64.b64decode(delivered['data']))['document']
                    self.assertEqual([i['content']['fill']['overprint'] for i in saved['items']
                                      if i['content'].get('fill', {}).get('overprint')], [paint['overprint']])
                    if not addressed:
                        fill = next(i['content']['fill'] for i in saved['items']
                                    if i['content'].get('fill', {}).get('overprint') == 'no_colorants')
                        self.assertEqual(fill['tint'], tints[0])
                        fill['swatch'] = next(i['content']['fill']['swatch'] for i in saved['items']
                                              if i['content'].get('fill', {}).get('overprint') is None and 'fill' in i['content'])
                        self.assertEqual(self.invoke(dict(command='document.validate', document=saved), 1)['code'], 'INVALID_SWATCH')
                    obj[5] = stream(projection.replace(b'}', b' 0 mul}'), b'/FunctionType 4 /Domain ['+
                                    b'0 1 '*len(tints)+b'] /Range [0 1 0 1 0 1 0 1]')
                    self.assertEqual(self.read(pdf(obj), 1)['code'], 'UNSUPPORTED')
                    if len(tints) == 1:
                        obj[5] = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [0 0 0 1] /N 1 >>'
                        self.assertEqual(self.read(pdf(obj), 1)['code'], 'UNSUPPORTED')

    def test_nested_form_programs_reach_the_reader_depth_boundary(self):
        for depth in (32, 33):
            objects = page_objects(b'/Child Do', resources=b'<< /XObject << /Child 5 0 R >> >>')
            for i in range(5, 5+depth):
                fields = b'/Subtype /Form /BBox [0 0 48 40]'
                last = i == 4+depth
                if not last:
                    fields += b' /Resources << /XObject << /Child %d 0 R >> >>' % (i+1)
                objects[i] = stream(b'1 g 0 0 2 2 re f' if last else b'/Child Do', fields)
            if depth == 32:
                doc = self.read(pdf(objects))['document']
                self.assertEqual(len(doc['items']), 1)
            else:
                self.assertEqual(self.read(pdf(objects), 1)['code'], 'RESOURCE_LIMIT')

    def test_native_alpha_mask_keeps_the_colorless_operand_and_its_tint(self):
        for flag in (b'false', b'true'):
            objects = page_objects(b'/A gs 1 0 0 0 k 0 0 48 40 re f',
                                   resources=b'<< /ExtGState << /A << /SMask << /S /Alpha /G 6 0 R >> >> >> >>',
                                   fields=b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>')
            objects[5] = stream(b'{pop 0 0 2 1 roll 0 3 1 roll 0 4 1 roll}',
                                b'/FunctionType 4 /Domain [0 1] /Range [0 1 0 1 0 1 0 1]')
            objects[6] = stream(b'/G gs /P cs .375 scn 0 0 24 40 re f',
                                b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true /CS /DeviceCMYK >> '
                                b'/Resources << /ColorSpace << /P [/DeviceN [/None] /DeviceCMYK 5 0 R] >> '
                                b'/ExtGState << /G << /op '+flag+b' /ca .75 >> >> >>')
            if flag == b'false':
                err = self.read(pdf(objects),1)
                self.assertEqual((err['code'], err['details']['object']), ('UNSUPPORTED',6))
                self.assertIn('colorless shape',err['message'])
                continue
            imported = self.read(pdf(objects))
            def mask_fills(doc):
                sources = {i['id'] for i in doc['items'] if i['content']['type'] == 'mask_source'}
                return [i['content']['fill'] for i in doc['items'] if i.get('parent') in sources]
            paint, = mask_fills(imported['document'])
            self.assertEqual((paint['overprint'],paint['tint'],paint['opacity']), ('no_colorants',.375,.75))
            from test_vector_plates_cli import VectorPlateTests
            samples = VectorPlateTests.plates(self, imported['document'], samples=[[2,2],[36,2]])['samples']
            self.assertAlmostEqual(samples[0]['ink_fractions'][0], .75, places=5)
            self.assertEqual(samples[1]['ink_fractions'], [0,0,0,0])
            saved = imported
            copies = []
            for _ in range(4):
                artifact = self.invoke(dict(command='document.export', format='pdf', document=saved['document'],
                                            pdf_options=saved['page']['pdf_options']))
                data = base64.b64decode(artifact['data'])
                self.assertIn(b'[/None]', data)
                saved = self.read(data)
                retained, = [i['content']['fill'] for i in saved['document']['items']
                             if i['content'].get('fill', {}).get('overprint') == 'no_colorants']
                self.assertEqual(retained, paint)
                copies.append(data)
            self.assertEqual(copies[2:], [copies[1]] * 2)

    def test_unrepresented_overprint_is_refused_at_the_drawing_operation(self):
        active = b'/ExtGState << /On << /op true /OPM 1 >> >>'
        for state, paint in [(b'/op 1',b'0 g'),(b'/OPM 2',b'1 0 0 0 k'),
                             (b'/OP true',b'1 0 0 rg'),(b'/op true /ca .5',b'1 0 0 0 k'),
                             (b'/op true /BM /Multiply',b'1 0 0 0 k')]:
            with self.subTest(state=state, paint=paint):
                obj = page_objects(b'/G gs '+paint+b' 0 0 2 2 re f',resources=b'<< /ExtGState << /G << '+state+b' >> >> >>')
                err = self.read(pdf(obj),1)
                self.assertIn(err['code'], ('UNSUPPORTED','INVALID_PDF'))
                self.assertEqual(err['details']['object'],4)
        res = b'<< '+active+b' /XObject << /Art 5 0 R >> >>'
        group = b'/Subtype /Form /BBox [0 0 2 2] /Group << /S /Transparency /CS /DeviceCMYK /I true >>'
        for before, content, fields in [(b'/On gs ', b'1 0 0 0 k 0 0 2 2 re f', group),
                                        (b'', b'/On gs 1 0 0 0 k 0 0 2 2 re f', group),
                                        (b'/On gs ', bytes([128]), b'/Subtype /Image /Width 1 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceGray')]:
            obj = page_objects(before+b'/Art Do',resources=res)
            obj[5] = stream(content,fields)
            self.assertEqual(self.read(pdf(obj),1)['code'],'UNSUPPORTED')
        faded = res.replace(b'/On <<', b'/Fade << /ca .5 >> /On <<')
        obj = page_objects(b'/Fade gs /Art Do', resources=faded,
                           fields=b'/Group << /S /Transparency /CS /DeviceCMYK >>')
        obj[5] = stream(b'/On gs 1 0 0 0 k 0 0 2 2 re f', group.replace(b'/I true', b'/I false'))
        err = self.read(pdf(obj),1)
        self.assertEqual(err['code'],'UNSUPPORTED')
        self.assertIn('overprint',err['message'])
        self.assertEqual(err['details']['object'],5)

    def test_print_color_refusals_do_not_relabel_plates_or_approximate_tints(self):
        ramp = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [.25 .5 0 .125] /N 1 >>'
        calc = b'/FunctionType 4 /Domain [0 1] /Range [0 1 0 1 0 1 0 1]'
        resources = b'<< /ColorSpace << /P [/Separation /Violet /DeviceCMYK 5 0 R] >> >>'
        for bad in (ramp.replace(b'/N 1', b'/N 2'), ramp.replace(b'/Domain [0 1]', b'/Domain [0 .5]'),
                    ramp.replace(b'/C0 [0', b'/C0 [.1'), stream(b'{dup mul dup dup dup}', calc),
                    stream(b'{pop .2 .3 .4 .5}', calc), stream(b'{dup dup exch}', calc),
                    stream(b'{dup dup dup if}', calc), stream(b'{' + b' '*4096 + b'}', calc)):
            objects = page_objects(b'/P cs .5 scn 0 0 4 4 re f', resources=resources)
            objects[5] = bad
            err = self.read(pdf(objects), 1)
            self.assertIn(err['code'], ('UNSUPPORTED', 'RESOURCE_LIMIT'))
            self.assertEqual(err['details']['object'], 4)
        for name in (b'All', b'None', b'Cyan', b'Magenta', b'Yellow', b'Black', b'Bad#FF'):
            objects = page_objects(b'/P cs', resources=resources.replace(b'Violet', name))
            objects[5] = ramp
            self.assertEqual(self.read(pdf(objects), 1)['code'], 'UNSUPPORTED')
        other = b'/Q [/Separation /Violet /DeviceCMYK 6 0 R]'
        objects = page_objects(b'/P cs 0 0 1 1 re f /Q cs 1 0 1 1 re f',
                               resources=resources.replace(b' >> >>', b' '+other+b' >> >>'))
        objects[5] = objects[6] = ramp
        self.assertEqual(len(self.read(pdf(objects))['document']['swatches']), 1)
        objects[6] = ramp.replace(b'.25', b'.75')
        self.assertEqual(self.read(pdf(objects), 1)['code'], 'UNSUPPORTED')
        for body, extra in [(b'1 0 0 rg 2 0 1 1 re f', b''), (b'/G gs 1 0 0 0 k 2 0 1 1 re f', b''),
                            (b'', b'/Group << /S /Transparency /CS /DeviceRGB >>')]:
            objects = page_objects(b'0 1 0 0 k 0 0 1 1 re f '+body, fields=extra,
                                   resources=b'<< /ExtGState << /G << /ca .5 >> >> >>')
            self.assertEqual(self.read(pdf(objects), 1)['code'], 'UNSUPPORTED')
        objects = page_objects(b'/P cs 0 g 0 0 1 1 re f', resources=resources)
        objects[5] = ramp
        display = self.read(pdf(objects))
        self.assertNotIn('swatches', display['document'])
        self.assertEqual(display['color_policy'], 'caller_declared_encoded_srgb')

    def test_process_and_spot_fill_alpha_follow_the_page_blending_space(self):
        state = b'<< /G << /Type /ExtGState /ca .375 /CA .875 >> >>'
        res = b'<< /ExtGState '+state+b' /ColorSpace << /Ink [/Separation /Marine /DeviceCMYK 5 0 R] >> >>'
        program = (b'0 1 0 0 k 1 1 20 12 re f q /G gs /Ink cs .625 scn 2 2 8 9 re f '
                   b'1 0 0 0 k 4 4 9 8 re f Q 18 2 2 2 re f')
        group = b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>'
        ramp = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [1 .25 0 0] /N 1 >>'
        objects = page_objects(program, fields=group, resources=res)
        objects[5] = ramp
        opened = self.read(pdf(objects))['document']
        def fills(document):
            return [i['content']['fill'] for i in document['items'] if i['content']['type']=='vector']
        paints = fills(opened)
        self.assertEqual([p['opacity'] for p in paints], [1,.375,.375,1])
        self.assertEqual(paints[1]['tint'],.625)
        target = next(i for i in opened['items'] if i['content'].get('fill') == paints[1])
        revised = self.edit(opened,[dict(op='fill',id=target['id'],paint=dict(paints[1],opacity=.75))])
        output = self.invoke(dict(command='document.export',document=revised,format='pdf',
                                  pdf_options=dict(color='native_inks')))
        self.assertEqual(output['swatches']['pages'][0]['spots'][0]['pdf_name'],'Marine')
        reopened = self.read(base64.b64decode(output['data']))['document']
        self.assertEqual(fills(reopened),fills(revised))
        # A form's declaration does not establish the outer page blending space.
        objects = page_objects(b'/Artwork Do',resources=b'<< /XObject << /Artwork 6 0 R >> >>')
        objects[5] = ramp
        objects[6] = stream(program,b'/Subtype /Form /BBox [0 0 48 40] '+group+b' /Resources '+res)
        missing = self.read(pdf(objects),1)
        self.assertEqual(missing['code'],'UNSUPPORTED')
        self.assertEqual(missing['details']['object'],6)

    def test_native_form_opacity_stays_on_the_group_when_its_children_overlap(self):
        page_group = b'/Group << /S /Transparency /I true /CS /DeviceCMYK >>'
        resources = b'<< /XObject << /Art 5 0 R >> /ExtGState << /Fade << /ca .375 /CA .75 >> >> >>'
        inside = b'1 0 0 0 k 1 1 12 10 re f /Child gs 0 1 0 0 k 5 5 12 10 re f'
        program = b'0 0 1 0 k 0 0 40 30 re f q /Fade gs /Art Do Q 2 2 4 5 re f'
        for isolated in (True, False):
            with self.subTest(isolated=isolated):
                group = b'/I true /CS /DeviceCMYK' if isolated else b'/I false'
                fields = (b'/Subtype /Form /BBox [2 2 16 15] /Group << /S /Transparency '+group+
                          b' >> /Resources << /ExtGState << /Child << /ca .625 >> >> >>')
                objects = page_objects(program, fields=page_group, resources=resources)
                objects[5] = stream(inside, fields)
                doc = self.read(pdf(objects))['document']
                owner, = (item for item in doc['items'] if item['content']['type']=='group')
                self.assertEqual(owner['content']['isolated'], isolated)
                self.assertEqual(owner['opacity'], .375)
                self.assertIsNotNone(owner['clip'])
                children = [item for item in doc['items'] if item.get('parent')==owner['id']]
                self.assertEqual([i['content']['fill']['opacity'] for i in children], [1,.625])
                self.assertEqual(doc['items'][-1]['content']['fill']['opacity'], 1)
                revised = self.edit(doc,[dict(op='properties',id=owner['id'],opacity=.5)])
                output = self.invoke(dict(command='document.export',document=revised,format='pdf',
                                          pdf_options=dict(color='native_inks')))
                reopened = self.read(base64.b64decode(output['data']))['document']
                recovered, = (i for i in reopened['items'] if i['content']['type']=='group' and i['opacity']==.5)
                self.assertEqual(recovered['content']['isolated'], isolated)
                self.assertEqual([i['content']['fill']['opacity'] for i in reopened['items']
                                  if i['content']['type']=='vector'], [1,1,.625,1])
                objects[3] = page_objects(program,resources=resources)[3]
                self.assertEqual(self.read(pdf(objects),1)['code'], 'UNSUPPORTED')

    def test_unpainted_text_and_wrapped_content_preserve_editable_form_and_stream_location(self):
        resources = b'<< /Font << /Heading 7 0 R >> /XObject << /Box 6 0 R >> >>'
        objects = page_objects(b'', fields=b'/Trans 8 0 R', resources=resources)
        objects[3] = objects[3].replace(b'4 0 R', b'[4 0 R 5 0 R]')
        objects[7] = b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'
        objects[8] = b'<< >>'
        path = b'0.5 g 2 3 5 7 re f'
        plain = self.read(pdf(page_objects(path)))['document']
        objects[4] = stream(base64.a85encode(b'BT /Hea#64ing') + b'~>', b'/Filter /ASCII85Decode')
        objects[5] = stream(base64.a85encode(zlib.compress(b'12 Tf 14.4 TL ET /Box Do')) + b'~>',
                            b'/Filter [/ASCII85Decode /FlateDecode] /DecodeParms [null << >>]')
        objects[6] = stream(base64.a85encode(zlib.compress(path)) + b'~>',
                            b'/Subtype /Form /BBox [0 0 48 40] /Filter [/ASCII85Decode /FlateDecode]')
        result = self.read(pdf(objects))
        self.assertEqual(result['document']['items'], plain['items'])
        self.assertEqual(result['mapping'][-1], dict(item_id='pdf-1', object=6, generation=0,
                                                     decoded_byte_offset=path.index(b'f')))
        self.assertTrue(any('transition' in s for s in result['losses']))
        self.assertTrue(any('Unpainted' in s for s in result['losses']))
        objects[5] = stream(b'')
        for program in [b'BT /Missing 10 Tf ET', b'BT 1 Tf ET', b'BT /Heading 10 Tf ET BT (x) Tj ET',
                        b'BT 12 TL', b'BT BT ET ET', b'ET', b'BT 1 2 3 4 re f ET']:
            with self.subTest(program=program):
                objects[4] = stream(program)
                self.assertEqual(self.read(pdf(objects), 1)['details']['object'], 4)
        for transition in [b'/Trans null', b'/Trans << /S /Dissolve >>']:
            ok = transition.endswith(b'null')
            result = self.read(pdf(page_objects(path, fields=transition)), 0 if ok else 1)
            if ok:
                self.assertEqual(result['document'], plain)
            else:
                self.assertEqual(result['details']['object'], 3)

    def test_exported_rgb_blends_reopen_with_editable_colors_and_matching_pixels(self):
        original = self.invoke(dict(command='document.create', id='colors', kind='vector', width=24, height=16))
        original['resolution_ppi'] = 72
        back = self.rectangle('paper', None, 'vector', 0, 0, 24, 16, [143, 82, 173, 255])
        front = self.rectangle('ink', None, 'vector', 3, 4, 12, 8, [29, 168, 105, 255])
        original['items'] = [back, front]
        modes = ('multiply', 'screen', 'darken', 'lighten', 'color_burn', 'color_dodge',
                 'overlay', 'hard_light', 'soft_light', 'difference', 'exclusion',
                 'hue', 'saturation', 'color', 'luminosity')
        caps = self.invoke(dict(command='capabilities'))['pdf']['editable_import']
        self.assertEqual(len(caps['blend_modes']), len(modes) + 1)
        self.assertEqual(caps['indexed_fills']['entries'], 256)
        self.assertIn('ASCII85Decode+FlateDecode', caps['content_filters'])
        self.assertIn('ASCII85Decode+DCTDecode', caps['images']['filters'])
        for mode in modes:
            with self.subTest(mode=mode):
                front['blend'] = mode
                data = base64.b64decode(self.invoke(dict(command='document.export', document=original, format='pdf'))['data'])
                self.assertIn(b'/Indexed /DeviceRGB', data)
                result = self.read(data)
                doc = result['document']
                shapes = [i for i in doc['items'] if i['content']['type'] == 'vector']
                self.assertEqual([i['content']['fill'] for i in shapes],
                                 [back['content']['fill'], front['content']['fill']])
                by_id = {i['id']: i for i in doc['items']}
                foreground_group = by_id[shapes[1]['parent']]
                self.assertTrue(foreground_group['content']['isolated'])
                self.assertEqual(foreground_group['blend'], mode)
                self.assertEqual(shapes[1]['blend'], 'normal')
                self.assertEqual(self.rgba(doc), self.rgba(original))
                self.assertTrue(any('palette' in loss for loss in result['losses']))
                revised = self.edit(doc, [dict(op='fill', id=shapes[1]['id'], paint=[10, 13, 210, 255])])
                output = self.invoke(dict(command='document.export', document=revised, format='pdf'))
                reopened = self.read(base64.b64decode(output['data']))['document']
                self.assertEqual(self.rgba(reopened), self.rgba(revised))

    def test_indexed_fill_tables_and_saved_color_state(self):
        lookup = bytes([41, 92, 10, 13, 128, 255])
        for table in (b'<295C0A0D80FF>', br'(\)\\\n\r\200\377)', b'8 0 R', b'9 0 R', b'10 0 R'):
            with self.subTest(table=table):
                objects = page_objects(b'/P cs 0 0 1 1 re f q 1 scn 1 0 1 1 re f Q 2 0 1 1 re f '
                                       b'8 sc 3 0 1 1 re f /G cs .6 sc 4 0 1 1 re f',
                                       resources=b'<< /ColorSpace << /P 5 0 R /G [/Indexed /DeviceGray 1 <0F8>] >> >>')
                objects[5] = b'[/Indexed /DeviceRGB 1 ' + table + b']'
                objects[8] = stream(lookup, compress=True)
                objects[9] = b'<295c0a0d80ff>'
                objects[10] = stream(base64.a85encode(zlib.compress(lookup))+b'~>',
                                     b'/Filter [/ASCII85Decode /FlateDecode]')
                doc = self.read(pdf(objects))['document']
                self.assertEqual([i['content']['fill'] for i in doc['items']],
                                 [[41,92,10,255], [13,128,255,255], [41,92,10,255],
                                  [13,128,255,255], [128,128,128,255]])
        for palette in (b'[/Indexed /DeviceRGB 256 <>]', b'[/Indexed /DeviceRGB 1 <0102>]',
                        b'[/Indexed /DeviceCMYK 0 <00000000>]', b'[/Indexed /DeviceGray 1 9]'):
            objects = page_objects(b'/P cs 1 sc 0 0 48 40 re f', resources=b'<< /ColorSpace << /P '+palette+b' >> >>')
            self.assertEqual(self.read(pdf(objects), 1)['details']['object'], 4)
        objects = page_objects(b'/P cs 255 sc 0 0 48 40 re f', resources=b'<< /ColorSpace << /P [/Indexed /DeviceGray 255 5 0 R] >> >>')
        objects[5] = stream(bytes(range(256)))
        self.assertEqual(self.read(pdf(objects))['document']['items'][0]['content']['fill'], [255]*4)

    def test_transparency_form_owns_invocation_blend_and_alpha(self):
        resources = b'<< /ExtGState << /Mix << /BM /Multiply /ca .5 >> >> /XObject << /F 5 0 R >> >>'
        objects = page_objects(b'1 0 0 rg 0 0 48 40 re f q /Mix gs /F Do Q', resources=resources)
        body = b'0 1 0 rg 0 0 12 10 re f 0 0 1 rg 6 0 6 10 re f'
        fields = b'/Subtype /Form /BBox [0 0 48 40] /Group << /S /Transparency /I true >>'
        objects[5] = stream(body, fields)
        doc = self.read(pdf(objects))['document']
        group, = [i for i in doc['items'] if i['content']['type'] == 'group']
        self.assertEqual((group['blend'], group['opacity']), ('multiply', .5))
        children = [i for i in doc['items'] if i.get('parent') == group['id']]
        self.assertEqual(len(children), 2)
        self.assertTrue(all(i['blend'] == 'normal' for i in children))
        pixels = self.rgba(doc)
        for x in (2, 8):
            offset = 4 * (48 * 35 + x)
            self.assertIn(pixels[offset:offset+4], (bytes([127,0,0,255]), bytes([128,0,0,255])))
        objects[5] = stream(body, fields.replace(b'/I true', b'/I false'))
        error = self.read(pdf(objects), 1)
        self.assertEqual(error['code'], 'UNSUPPORTED')
        self.assertIn('object', error['details'])

    def test_burn_and_dodge_require_the_correct_endpoint_rules(self):
        for mode, back, front in [(b'ColorBurn', 1, 0), (b'ColorDodge', 0, 1)]:
            contents = f'{back} g 0 0 48 40 re f /G gs {front} g 0 0 48 40 re f'.encode()
            objects = page_objects(contents, resources=b'<< /ExtGState << /G << /BM /'+mode+b' >> >> >>')
            original = pdf(objects)
            self.assertEqual(self.read(original, 1)['code'], 'UNSUPPORTED')
            objects[1] = objects[1].replace(b'/Catalog', b'/Catalog /Version /2.0')
            for source in (pdf(objects), original.replace(b'%PDF-1.7', b'%PDF-2.0', 1)):
                doc = self.read(source)['document']
                self.assertEqual(self.rgba(doc), bytes([back*255]*3+[255]) * (48*40))

    def test_published_curves_opacity_and_an_edit_recover_all_samples(self):
        original = self.invoke(dict(command='document.create', id='paths', kind='vector', width=64, height=48))
        original['resolution_ppi'] = 72
        first = self.rectangle('rectangle', None, 'vector', 4, 8, 20, 18, [217,42,81,255])
        last = dict(id='curve', transform=[1,.25,-.5,1,25,7], content=dict(type='vector',fill=[24,145,212,128],
                    fill_rule='even_odd', geometry=dict(shape='path',commands=[dict(verb='move',to=[0,0]),
                    dict(verb='cubic',control1=[2,12],control2=[16,9],to=[15,2]),dict(verb='line',to=[10,18]),dict(verb='close')])))
        original['items'] = [first, last]
        data = base64.b64decode(self.invoke(dict(command='document.export', document=original, format='pdf'))['data'])
        result = self.read(data)
        doc = result['document']
        shapes = [i for i in doc['items'] if i['content']['type']=='vector']
        self.assertEqual(len(shapes), 2)
        self.assertEqual(shapes[1]['content']['geometry']['commands'][1],
                         dict(verb='cubic', control1=[21,19.5], control2=[36.5,20], to=[39,12.75]))
        self.assertEqual(shapes[1]['content']['fill_rule'], 'even_odd')
        self.assertEqual({m['item_id'] for m in result['mapping']}, {i['id'] for i in doc['items']})
        self.assertTrue(result['losses'])
        for scale in [1,2]:
            self.assertEqual(self.rgba(doc, scale), self.rgba(original, scale))
        edited = self.edit(doc,[dict(op='fill', id=shapes[1]['id'], paint=[200,63,12,240])])
        last['content']['fill'] = [200,63,12,240]
        self.assertEqual(self.rgba(edited,2), self.rgba(original,2))
        self.assertNotEqual(self.rgba(doc), self.rgba(edited))

    def test_independent_page_program_form_clips_resource_scope_and_stack(self):
        # Opaque blue paper and two fills inside one half-opacity isolated group.
        # Group opacity applies once across the overlap. Its BBox clips each side.
        objects = page_objects(b'0 0 1 rg 0 0 48 40 re f q /Fade gs 1 0 0 1 4 5 cm /A Do Q',
                               resources=b'<< /ExtGState << /Fade 6 0 R >> /XObject << /A 5 0 R >> >>')
        objects[5] = stream(b'1 0 0 rg -10 -10 40 40 re f 0 1 0 rg 10 0 20 10 re f',
                            b'/Type /XObject /Subtype /Form /BBox [0 0 20 10] /Resources << >> '
                            b'/Group << /S /Transparency /I true /CS /DeviceRGB >>', True)
        objects[6] = b'<< /ca .5 >>'
        result = self.read(pdf(objects))
        rgba = self.rgba(result['document'])
        pixel = lambda x,y: tuple(rgba[4*(48*y+x):4*(48*y+x+1)])
        self.assertEqual(pixel(2,30), (0,0,255,255))
        self.assertEqual(pixel(26,30), (0,0,255,255))
        for x, channels in [(7,(128,0,127)),(18,(0,128,127))]:
            self.assertTrue(all(abs(a-b)<=1 for a,b in zip(pixel(x,30),channels)),pixel(x,30))
        objects[4] = stream(b'q 4 4 6 8 re W n 0 g 0 0 48 40 re f Q 1 g 1 1 1 1 re f')
        clipped = self.rgba(self.read(pdf(objects))['document'])
        opaque = {(i%48,i//48) for i,x in enumerate(clipped[3::4]) if x}
        self.assertEqual(opaque, {(x,y) for x in range(4,10) for y in range(28,36)}|{(1,38)})

    def test_repeated_forms_charge_intermediate_and_final_filter_output(self):
        program = b' ' * (128*1024)
        compressed = zlib.compress(program, level=0)
        fields = b'/Subtype /Form /BBox [0 0 48 40] '
        objects = page_objects(b'/Box Do '*65, resources=b'<< /XObject << /Box 5 0 R >> >>')
        objects[5] = stream(compressed, fields+b'/Filter /FlateDecode')
        self.assertEqual(self.read(pdf(objects))['document']['items'], [])
        objects[5] = stream(base64.a85encode(compressed)+b'~>', fields+b'/Filter [/ASCII85Decode /FlateDecode]')
        error = self.read(pdf(objects), 1)
        self.assertEqual((error['code'], error['details']['object']), ('RESOURCE_LIMIT',5))

    def test_rotated_second_page_inherited_crop_units_and_content_array(self):
        objects=page_objects(b'BT')
        objects[2]=b'<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 /MediaBox [10 20 40 50] /Resources << >> >>'
        objects[5]=b'<< /Type /Page /Parent 2 0 R /CropBox [12 22 24 42] /Rotate 90 /UserUnit 2 /Contents 8 0 R >>'
        objects[6]=stream(b'q % joined state\n 0.25 g 12 22 m 16 22 l')
        objects[7]=stream(b'16 25 l 12 25 l h f Q',compress=True)
        objects[8]=b'[6 0 R 7 0 R]'
        data=pdf(objects)
        result=self.read(data,page_index=1)
        self.assertEqual(result['source']['pages'],2)
        self.assertEqual(result['page']['source_to_document'],[0,2,2,0,-44,-24])
        doc=result['document']
        self.assertEqual((doc['width'],doc['height']),(40,24))
        rgba=self.rgba(doc)
        self.assertEqual(sum(v!=0 for v in rgba[3::4]),6*8)
        self.assertEqual(rgba[:4],bytes([64,64,64,255]))
        self.assertEqual(result['mapping'][-1]['object'],7)
        self.assertEqual(self.read(data,1,page_index=2)['code'],'INVALID_REQUEST')

    def test_print_boxes_survive_an_edit_and_a_second_import_in_each_orientation(self):
        cases = [
            (0, [6.5,8,69.5,50], [2,4,72,56]),
            (90, [8,10.5,50,73.5], [4,8,56,78]),
            (180, [10.5,10,73.5,52], [8,4,78,56]),
            (270, [10,6.5,52,69.5], [4,2,56,72]),
        ]
        for rotation, trim, bleed in cases:
            with self.subTest(rotation=rotation):
                fields = (b'/CropBox [2 3 42 33] /UserUnit 2 /TrimBox [5.25 7 36.75 28] '
                          b'/BleedBox [3 5 38 31] /Rotate %d' % rotation)
                source = pdf(page_objects(b'.5 g 8 4 16 9 re f', fields=fields))
                doc = self.read(source)['document']
                edited = self.edit(doc, [dict(op='fill', id=doc['items'][0]['id'], paint=[255,0,0,255])])
                exported = self.invoke(dict(command='document.export', document=edited, format='pdf'))
                page = Pdf(exported).pages[0]
                self.assertEqual((page['TrimBox'], page['BleedBox']), (trim, bleed))
                self.assertEqual(page['MediaBox'], [0,0,60,80] if rotation % 180 else [0,0,80,60])
                self.assertEqual(exported['pages'][0]['bleed_box'], bleed)
                reopened = self.read(base64.b64decode(exported['data']))['document']
                self.assertEqual(reopened['vector_canvas'], doc['vector_canvas'])
                self.assertEqual(self.rgba(reopened), self.rgba(edited))

    def test_print_boxes_belong_to_the_sheet_and_outside_boxes_are_reported(self):
        source = pdf(page_objects(b'.5 g 8 4 16 9 re f', fields=(
            b'/CropBox [2 3 42 33] /TrimBox [4 5 20 21] /BleedBox [0 0 48 40]')))
        opened = self.read(source)
        sheet = opened['document']
        boxes = dict(trim=[2,12,18,28], bleed=[0,0,40,30])
        self.assertEqual(sheet['vector_canvas']['print_boxes'], boxes)
        self.assertTrue(any('page.boxes.bleed' in loss for loss in opened['losses']))
        placed = self.read(source, as_placement=True)
        self.assertNotIn('print_boxes', placed['document']['vector_canvas'])
        unit = dict(op='vector_canvas', action=dict(type='unit', unit='in'))
        self.assertEqual(self.edit(sheet, [unit])['vector_canvas']['print_boxes'], boxes)
        resized = dict(op='vector_canvas', action=dict(type='set', origin=[0,0], size=[8,10], unit='pt'))
        self.assertNotIn('print_boxes', self.edit(sheet, [resized])['vector_canvas'])
        board = boards.BoardCliTests.board(self, 'clip', 8, 10)
        sheet['items'].append(board)
        delivery = self.invoke(dict(command='document.export', document=sheet, format='pdf',
                                    pdf_options=dict(artboards=dict(type='ids', ids=['clip']))))
        self.assertEqual(Pdf(delivery).pages[0]['TrimBox'], [0,0,8,10])
        sheet['vector_canvas']['print_boxes']['trim'] = [1,1,1,2]
        error = self.invoke(dict(command='document.export', document=sheet, format='pdf'), 1)
        self.assertEqual(error['code'], 'INVALID_CANVAS')

    def test_refusals_identify_page_stream_and_decoded_offset(self):
        for suffix in [b'BT',b'/Missing Do',b'Q',b'1 2 m S',b'0 1 0 K',b'notAnOperator']:
            with self.subTest(suffix=suffix):
                data=pdf(page_objects(b'0 g 1 2 3 4 re f '+suffix))
                error=self.read(data,1)
                self.assertEqual(error['details']['page_index'],0)
                self.assertEqual(error['details']['object'],4)
                self.assertGreaterEqual(error['details']['decoded_byte_offset'],16)
        for fields in [b'/Annots [9 0 R]', b'/Rotate 45']:
            self.assertEqual(self.read(pdf(page_objects(b'', fields=fields)),1)['details']['object'],3)
        objects=page_objects(b'/Loop Do',resources=b'<< /XObject << /Loop 5 0 R >> >>')
        objects[5]=stream(b'/Loop Do',b'/Subtype /Form /BBox [0 0 5 5]')
        self.assertEqual(self.read(pdf(objects),1)['code'],'RESOURCE_LIMIT')

    def test_fractional_crop_persists_across_canvas_pixel_rounding(self):
        for use_form in (False, True):
            contents = b'0 0 4.5 5 re W n 0 0 4.5 5 re W n 0 g 0 0 48 40 re f'
            objects = page_objects(b'/A Do' if use_form else contents,
                                   fields=b'/CropBox [0 0 4.5 5]',
                                   resources=b'<< /XObject << /A 5 0 R >> >>' if use_form else b'<< >>')
            if use_form:
                objects[5] = stream(contents, b'/Subtype /Form /BBox [0 0 4.5 5]')
            doc = self.read(pdf(objects))['document']
            self.assertEqual(doc['vector_canvas']['size_px'], [4.5,5])
            pixels = self.rgba(doc)
            for y in range(5):
                self.assertEqual(pixels[4*5*y+3:4*5*(y+1):4], bytes([255]*4+[128]))
            self.assertEqual(self.rgba(doc,2)[3::4], bytes([255])*(9*10))
            placed = self.read(pdf(objects), as_placement=True)['document']
            self.assertEqual(self.rgba(placed), pixels)
            self.assertEqual(self.rgba(placed,2), self.rgba(doc,2))

    def test_reused_form_resolves_each_invocations_color_and_resources(self):
        objects = page_objects(b'q /A Do Q 1 0 0 1 12 0 cm /B Do',
                               resources=b'<< /XObject << /A 5 0 R /B 6 0 R >> >>')
        for object_id, state_id, color in [(5,8,b'1 0 0'), (6,9,b'0 0 1')]:
            fields = b'/Subtype /Form /BBox [0 0 10 10] /Resources << /ExtGState << /Fade %d 0 R >> /XObject << /Mark 7 0 R >> >>' % state_id
            objects[object_id] = stream(color+b' rg /Mark Do',fields)
        objects[7] = stream(b'/Fade gs 0 0 10 10 re f', b'/Subtype /Form /BBox [0 0 10 10]')
        objects[8], objects[9] = b'<< /ca .25 >>', b'<< /ca .75 >>'
        result = self.read(pdf(objects))
        pixels = self.rgba(result['document'])
        def at(x):
            i = 4*(48*36+x)
            return tuple(pixels[i:i+4])
        self.assertEqual(at(5), (255,0,0,64))
        self.assertEqual(at(16), (0,0,255,191))
        occurrences = [m for m in result['mapping'] if m['object']==7]
        self.assertEqual(len({m['item_id'] for m in occurrences}),2)

    def test_session_retry_undo_and_new_pdf_publication(self):
        data=pdf(page_objects(b'1 0 0 rg 1 2 3 4 re f'))
        result=self.read(data)
        original=result['document']
        item=result['mapping'][-1]['item_id']
        session=dict(session_root=str(self.source.parent/'sessions'),session_id='page')
        self.invoke(dict(command='session.create',request_id='open',document=original,**session))
        request=dict(command='session.apply',request_id='color',expected_revision=0,**session,
                     action=dict(type='edit',operations=[dict(op='fill',id=item,paint=[0,0,160,255])]))
        edited=self.invoke(request)['document']
        self.assertTrue(self.invoke(request)['replayed'])
        publish=dict(command='document.publish',document=edited,output=dict(
            output_root=str(self.source.parent),file_name='edited.pdf',format='pdf'))
        saved=Path(self.invoke(publish)['path']).read_bytes()
        self.assertEqual(self.invoke(publish,1)['code'],'OUTPUT_EXISTS')
        self.assertEqual(self.source.read_bytes(),data)
        again=self.invoke(dict(command='pdf.import',id='again',source_path=str(self.source.parent/'edited.pdf'),
                               color_policy='encoded_srgb'))['document']
        self.assertEqual(self.rgba(again),self.rgba(edited))
        undo=self.invoke(dict(command='session.apply',request_id='undo',expected_revision=1,
                              action=dict(type='undo'),**session))['document']
        self.assertEqual(self.rgba(undo),self.rgba(original))
        self.assertNotEqual(self.rgba(undo),self.rgba(edited))
        self.assertEqual((self.source.parent/'edited.pdf').read_bytes(),saved)

    def test_cli_and_mcp_reopen_the_same_workspace_file(self):
        result=self.read(pdf(page_objects(b'1 0 0 rg 1 2 3 4 re f')))
        with closing(Client(('--tools','essentials'),workspace=self.source.parent)) as client:
            client.initialize()
            schema=client.success('schema.lookup',name='pdf.import')['schema']
            self.assertIn('color_policy',schema['required'])
            response=client.tool('run',command='pdf.import',arguments=dict(id='reopened',source_path=self.source.name,color_policy='encoded_srgb'))
            self.assertFalse(response['isError'],response)
            self.assertEqual(response['structuredContent']['result'],result)
