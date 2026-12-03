"""Exercise both page formats through imports, editable transfers and history."""
from contextlib import closing
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from advertised_limits import capabilities
from native_vector_fixture import pdf
from pdf_reader import Pdf
from synthetic_eps import eps
import test_boards_cli
from test_cli import EXE, ROOT
from test_mcp import Client
from test_pdf_import import page_objects, stream


class PagePlacement(unittest.TestCase):
    invoke = test_boards_cli.BoardCliTests.invoke
    rectangle = test_boards_cli.BoardCliTests.rectangle

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def sources(self):
        objects = page_objects(b'')
        objects[2] = objects[2].replace(b'3 0 R]', b'3 0 R 5 0 R]').replace(b'/Count 1', b'/Count 2')
        objects[5] = b'<< /Type /Page /Parent 2 0 R /CropBox [3 2 13 8] /Contents 6 0 R >>'
        objects[6] = stream(b'0 0 20 10 re 1 0 0 rg f 4 3 5 3 re 0 1 0 rg f')
        return {
            'pdf': (pdf(objects), dict(as_placement=True, page_index=1)),
            'eps': (eps(b'1 0 0 setrgbcolor 0 0 20 10 rectfill\n'
                        b'0 1 0 setrgbcolor 4 3 5 3 rectfill showpage', b'3 2 13 8'), {}),
        }

    def pixels(self, document, scale=1):
        return bytes.fromhex(self.invoke(dict(command='document.render', document=document, scale=scale))['data'])

    def expected(self, origins):
        image = bytearray([0, 0, 255, 255] * (36 * 18))
        for left, top in origins:
            for y in range(6):
                for x in range(10):
                    at = 4 * ((top + y) * 36 + left + x)
                    image[at:at+4] = (bytes([0, 255, 0, 255]) if 1 <= x < 6 and 2 <= y < 5
                                      else bytes([255, 0, 0, 255]))
        return image

    def test_importers_discover_and_execute_the_page_quickstart(self):
        query = dict(command='schema.lookup', name='index')
        lookup = self.invoke(query)['page_quickstart']
        guide = self.invoke(lookup)
        self.assertEqual(guide['guide'], (ROOT/'docs/PAGE_PLACEMENT_EXAMPLE.md').read_text(encoding='utf-8'))
        self.assertLess(len(json.dumps(guide).encode()), 4096)
        for fields in ({'select': 'page'}, {'full': True}):
            self.assertEqual(self.invoke(dict(lookup, **fields), 1)['code'], 'INVALID_REQUEST')
        with closing(Client(('--tools', 'essentials'), workspace=self.folder)) as client:
            client.initialize()
            self.assertEqual(client.success('schema.lookup', name=lookup['name']), guide)
            for name in ('pdf.import', 'eps.import'):
                self.assertEqual(client.success('schema.lookup', name=name)['page_quickstart'], lookup)
                self.assertEqual(self.invoke(dict(query, name=name, full=True))['page_quickstart'], lookup)
        self.assertEqual(list(self.folder.iterdir()), [])
        script, pdf_import = [part.split('```', 1)[0] for part in guide['guide'].split('```python\n')[1:]]
        env = dict(os.environ, PATH=os.pathsep.join([str(EXE.resolve().parent), os.environ['PATH']]))
        for fmt, (data, _) in self.sources().items():
            with self.subTest(fmt=fmt):
                folder = self.folder / fmt
                folder.mkdir()
                source = folder / ('illustration.eps' if fmt == 'eps' else 'report.pdf')
                source.write_bytes(data)
                code = script
                if fmt == 'pdf':
                    code = script[:script.index('opened = call(')] + pdf_import + script[script.index('document = opened'):]
                subprocess.run([sys.executable, '-c', code], cwd=folder, env=env,
                               check=True, capture_output=True, timeout=30)
                sheet = json.loads((folder/'sheet.json').read_bytes())
                pinned, = (folder/'.inkbolt/snapshots').glob('*.json')
                self.assertEqual(hashlib.sha256(pinned.read_bytes()).hexdigest(), pinned.stem)
                self.assertEqual(json.loads(pinned.read_bytes()), sheet)
                self.assertEqual((sheet['width'], sheet['height']), (120, 90))
                frame, = [i for i in sheet['items'] if i['content']['type'] == 'frame']
                self.assertEqual(frame['transform'], [1, 0, 0, 1, 12, 9])
                expected = bytearray(120 * 90 * 4)
                for y in range(6):
                    for x in range(10):
                        at = 4 * ((9 + y) * 120 + 12 + x)
                        expected[at:at+4] = (bytes([0, 255, 0, 255]) if 1 <= x < 6 and 2 <= y < 5
                                             else bytes([255, 0, 0, 255]))
                self.assertEqual(self.pixels(sheet), expected)
                delivery = self.invoke(dict(command='pdf.import', id='proof', source_path=str(folder/'sheet.pdf'),
                                            color_policy='encoded_srgb'))
                self.assertEqual(self.pixels(delivery['document']), expected)
                self.assertEqual(source.read_bytes(), data)

    def test_two_independent_clipped_placements_and_undo_in_both_formats(self):
        dest = self.invoke(dict(command='document.create', id='sheet', kind='vector', width=36, height=18))
        dest['resolution_ppi'] = 72
        dest['items'] = [self.rectangle('paper', None, 'vector', 0, 0, 36, 18, [0, 0, 255, 255])]
        with closing(Client(('--tools', 'essentials'), workspace=self.folder)) as client:
            client.initialize()
            for fmt, (data, options) in self.sources().items():
                with self.subTest(fmt=fmt):
                    path = self.folder / ('art.' + fmt)
                    path.write_bytes(data)
                    args = dict(id='art', source_path=path.name, color_policy='encoded_srgb', **options)
                    response = client.tool('run', command=fmt+'.import', arguments=args)
                    self.assertFalse(response['isError'], response)
                    opened = response['structuredContent']['result']
                    self.assertEqual(opened, self.invoke(dict(command=fmt+'.import', **{**args, 'source_path':str(path)})))
                    self.assertEqual(opened['source']['sha256'], hashlib.sha256(data).hexdigest())
                    self.assertEqual(opened['placement']['size_pt'], [10, 6])
                    source = opened['document']
                    root = opened['placement']['item_id']
                    self.assertEqual([i['id'] for i in source['items'] if not i.get('parent')], [root])
                    session = dict(session_root=str(self.folder/'sessions'), session_id=fmt)
                    self.invoke(dict(command='session.create', document=dest, request_id='open', **session))
                    ops = []
                    def move(prefix, x, y):
                        return dict(op='transform', id=prefix+'-'+root, matrix=[1,0,0,1,x,y])
                    for prefix, x, y in [('first', 3, 3), ('second', 20, 9)]:
                        ops.extend([dict(op='transfer', transfer=dict(source=source, ids=[root], prefix=prefix)),
                                    move(prefix, x, y)])
                    def apply(request_id, revision, action):
                        return dict(command='session.apply', request_id=request_id, expected_revision=revision,
                                    action=action, **session)
                    placed = self.invoke(apply('place', 0, dict(type='edit', operations=ops)))['document']
                    self.assertEqual(self.pixels(placed), self.expected([(3,3),(20,9)]))
                    shift = apply('move', 1, dict(type='edit', operations=[move('first', 6, 5)]))
                    edited = self.invoke(shift)['document']
                    self.assertTrue(self.invoke(shift)['replayed'])
                    self.assertEqual(self.pixels(edited), self.expected([(6,5),(20,9)]))
                    self.assertEqual(placed['items'][0], edited['items'][0])
                    restored = self.invoke(apply('undo', 2, dict(type='undo')))['document']
                    self.assertEqual(self.pixels(restored), self.pixels(placed))
                    self.assertEqual(path.read_bytes(), data)

    def test_eps_curves_holes_state_and_fractional_bounds(self):
        path = self.folder / 'fractional.eps'
        program = (b'%%Page: one 1\n1 0 0 setrgbcolor gsave 2 1 translate\n'
                   b'2 1 scale .5 setgray newpath 0 0 moveto 0 2 1 4 2 4 curveto '
                   b'2 0 lineto closepath 1 1 moveto 1 2 lineto 1.5 2 lineto closepath eofill\n'
                   b'grestore 3 3 1 1 rectfill showpage\n%%Trailer')
        path.write_bytes(eps(program, b'-1 -2 11 10', b'%%HiResBoundingBox: -.5 -1.25 10 9.5\n'))
        result = self.invoke(dict(command='eps.import', source_path=str(path), id='art', color_policy='encoded_srgb'))
        self.assertEqual(result['placement']['size_pt'], [10.5,10.75])
        items = result['document']['items']
        self.assertEqual(items[0]['content']['frame']['logical_size'], [10.5,10.75])
        curve = items[1]['content']
        self.assertEqual(curve['fill_rule'], 'even_odd')
        self.assertEqual(curve['geometry']['commands'][1], dict(verb='cubic', control1=[2.5,6.5], control2=[4.5,4.5], to=[6.5,4.5]))
        self.assertEqual(curve['fill']['rgba'], [.5,.5,.5,1])
        self.assertEqual(items[2]['content']['fill']['rgba'], [1,0,0,1])

    def test_eps_relative_paths_and_rotation_use_the_source_current_point(self):
        import math
        path = self.folder / 'turn.eps'
        def open_program(program):
            path.write_bytes(eps(program, b'0 0 48 40'))
            return self.invoke(dict(command='eps.import', source_path=str(path), id='art',
                                    color_policy='encoded_srgb'))['document']

        prefix = b'gsave 29 5 translate -270 rotate 2 1 scale '
        relative = open_program(prefix + b'2 3 moveto 7 0 rlineto 1 1 1 4 -3 4 rcurveto '
                                b'closepath 1 4 rlineto 1 1 rlineto closepath '
                                b'9 1 rmoveto 2 -1 rlineto 0 3 rlineto closepath eofill '
                                b'grestore 1 2 3 4 rectfill')
        absolute = open_program(prefix + b'2 3 moveto 9 3 lineto 10 4 10 7 6 7 curveto '
                                b'closepath 2 3 moveto 3 7 lineto 4 8 lineto closepath '
                                b'11 4 moveto 13 3 lineto 13 6 lineto closepath eofill '
                                b'grestore 1 2 3 4 rectfill')
        self.assertEqual(relative, absolute)
        self.assertEqual(self.pixels(relative, 2), self.pixels(absolute, 2))
        curves = relative['items'][1]['content']['geometry']['commands']
        self.assertEqual(curves[0]['to'], [26,31])
        self.assertEqual(curves[2], dict(verb='cubic', control1=[25,15], control2=[22,15], to=[22,23]))
        self.assertEqual(relative['items'][2]['content']['geometry']['commands'][0]['to'], [1,38])
        oblique = open_program(b'10 5 translate 30 rotate 4 0 moveto 2 1 rlineto 0 1 rlineto fill')
        x, y = oblique['items'][1]['content']['geometry']['commands'][1]['to']
        self.assertAlmostEqual(x, 10 + 3 * math.sqrt(3) - .5)
        self.assertAlmostEqual(y, 35 - 3 - math.sqrt(3)/2)

    def test_eps_stroke_keeps_the_affine_pen_and_a_single_editable_centerline(self):
        path = self.folder / 'strokes.eps'
        data = eps(b'gsave 2 1 scale 1 0 0 setrgbcolor 3 6 moveto 6 0 rlineto '
                   b'-4 setlinewidth 2 setlinecap 2 setlinejoin 7 setmiterlimit stroke grestore '
                   b'1 18.5 moveto 4 18.5 lineto stroke', b'0 0 24 20')
        path.write_bytes(data)
        result = self.invoke(dict(command='eps.import', source_path=str(path), id='lines', color_policy='encoded_srgb'))
        doc = result['document']
        frame, red, black = doc['items']
        self.assertTrue(frame['content']['frame']['pdf_pass_through'])
        self.assertEqual(result['page']['pdf_options'], {'color':'native_inks_ungrouped'})
        self.assertEqual(red['parent'], frame['id'])
        self.assertEqual(red['transform'], [2,0,0,-1,0,20])
        art = red['content']
        self.assertEqual(art['geometry']['commands'], [dict(verb='move', to=[3,6]), dict(verb='line', to=[9,6])])
        self.assertIsNone(art.get('fill'))
        def settings(stroke):
            return [stroke[k] for k in ('width','cap','join','miter_limit')]
        self.assertEqual(settings(art['stroke']), [4,'square','bevel',7])
        self.assertEqual(settings(black['content']['stroke']), [1,'butt','miter',10])
        updated = self.invoke(dict(command='document.edit', document=doc, expected_revision=0, operations=[
            dict(op='stroke', id=red['id'], width=2)
        ]))['document']
        for document, (left, right, top, bottom) in ((doc,(2,22,12,16)), (updated,(4,20,13,15))):
            delivery = self.invoke(dict(command='document.export', document=document, format='pdf',
                                        pdf_options=result['page']['pdf_options']))
            self.assertNotIn('Group', Pdf(delivery).pages[0])
            placed_pdf = self.folder / 'delivered.pdf'
            placed_pdf.write_bytes(base64.b64decode(delivery['data']))
            reopened = self.invoke(dict(command='pdf.import', id='lines', source_path=str(placed_pdf),
                                        color_policy='encoded_srgb'))
            self.assertEqual(reopened['page']['pdf_options'], result['page']['pdf_options'])
            pens = [i for i in reopened['document']['items'] if i['content'].get('stroke')]
            self.assertEqual([i['content']['stroke']['width'] for i in pens],
                             [document['items'][1]['content']['stroke']['width'], 1])
            self.assertEqual(pens[0]['content']['geometry'], art['geometry'])
            self.assertEqual(pens[0]['transform'], red['transform'])
            raster = self.pixels(document)
            for y in range(20):
                for x in range(24):
                    expected = ((255,0,0,255) if left <= x < right and top <= y < bottom else
                                (0,0,0,255) if y == 1 and 1 <= x < 4 else (0,0,0,0))
                    at = 4 * (24*y + x)
                    self.assertEqual(tuple(raster[at:at+4]), expected, (x,y))
        self.assertEqual(path.read_bytes(), data)

    def test_eps_saved_path_restores_paint_pen_and_relative_current_point(self):
        path = self.folder / 'fill-and-line.eps'
        path.write_bytes(eps(b'2 setlinewidth 2 2 moveto 6 0 rlineto 0 4 rlineto '
                             b'gsave 1 0 0 setrgbcolor fill 7 setlinewidth 1 1 moveto '
                             b'grestore -6 0 rlineto closepath stroke'))
        result = self.invoke(dict(command='eps.import', source_path=str(path), id='art', color_policy='encoded_srgb'))
        _, face, border = result['document']['items']
        self.assertEqual(face['content']['fill']['rgba'], [1,0,0,1])
        self.assertEqual(border['content']['stroke']['width'], 2)
        self.assertEqual(border['content']['stroke']['color']['rgba'], [0,0,0,1])
        self.assertEqual(border['content']['geometry']['commands'][-2:], [dict(verb='line', to=[2,6]), dict(verb='close')])
        self.assertEqual(len(result['mapping']), 2)

    def test_eps_rectangle_operators_keep_or_clear_the_current_path(self):
        path = self.folder / 'rectangles.eps'
        request = dict(command='eps.import', source_path=str(path), id='rect', color_policy='encoded_srgb')
        start = b'1 2 moveto 5 2 lineto '
        rects = b'0 0 1 setrgbcolor 2 3 2 3 rectfill 1 setlinewidth 10 9 -3 -2 rectstroke '
        clipped = b'gsave 10 9 -8 -6 rectclip '
        finish = b'1 0 0 setrgbcolor 0 0 16 12 rectfill grestore 0 setgray 0 4 rlineto closepath fill'
        path.write_bytes(eps(start + rects + clipped + b'stroke ' + finish))
        first = self.invoke(request)
        frame, blue, border, clip, red, face = first['document']['items']
        self.assertEqual([it['parent'] for it in (blue, border, clip, red, face)],
                         [frame['id'], frame['id'], frame['id'], clip['id'], frame['id']])
        self.assertEqual(face['content']['geometry']['commands'][2], dict(verb='line', to=[5,6]))
        self.assertEqual(clip['clip']['fill_rule'], 'nonzero')
        self.assertEqual(blue['content']['fill']['rgba'], [0,0,1,1])
        self.assertEqual(border['content']['stroke']['width'], 1)
        self.assertIn('rectclip', capabilities()['eps']['operators'])
        # An independently constructed path names all rectangle corners and
        # explicitly saves the original current path around each paint.
        manual = (b'gsave newpath 2 3 moveto 4 3 lineto 4 6 lineto 2 6 lineto closepath '
                  b'0 0 1 setrgbcolor fill grestore '
                  b'gsave newpath 10 9 moveto 7 9 lineto 7 7 lineto 10 7 lineto closepath '
                  b'0 0 1 setrgbcolor 1 setlinewidth stroke grestore '
                  b'gsave newpath 10 9 moveto 2 9 lineto 2 3 lineto 10 3 lineto closepath clip newpath ')
        path.write_bytes(eps(start + manual + finish))
        self.assertEqual(self.invoke(request)['document'], first['document'])
        path.write_bytes(eps(start + b'2 3 8 6 rectclip 1 1 rlineto'))
        self.assertEqual(self.invoke(request, 1)['code'], 'INVALID_EPS')
        path.write_bytes(eps(b'[1 2 4 5] rectclip'))
        self.assertEqual(self.invoke(request, 1)['code'], 'UNSUPPORTED')

    def test_eps_nested_clip_rules_restore_the_parent_and_keep_the_path(self):
        path = self.folder / 'nested.eps'
        outer = b'2 2 moveto 14 2 lineto 14 10 lineto 2 10 lineto closepath '
        inner = b'6 4 moveto 10 4 lineto 10 8 lineto 6 8 lineto closepath '
        for rule, operator in [('nonzero', b'clip'), ('even_odd', b'eoclip')]:
            data = eps(b'gsave ' + outer + inner + operator +
                       b' 0 0 1 setrgbcolor fill\n'  # clip leaves both contours current
                       b'gsave 1 0 moveto 8 0 lineto 8 12 lineto 1 12 lineto clip newpath '
                       b'1 0 translate 1 0 0 setrgbcolor -1 0 16 12 rectfill grestore\n'
                       b'0 1 0 setrgbcolor 11 3 5 2 rectfill grestore 0 0 2 2 rectfill')
            path.write_bytes(data)
            opened = self.invoke(dict(command='eps.import', source_path=str(path),
                                      id='art', color_policy='encoded_srgb'))
            frame, border, blue, band, red, green, black = opened['document']['items']
            self.assertEqual([item['parent'] for item in (border,blue,band,red,green,black)],
                             [frame['id'],border['id'],border['id'],band['id'],border['id'],frame['id']])
            self.assertEqual(border['clip']['fill_rule'], rule)
            self.assertEqual(border['clip']['geometry'], blue['content']['geometry'])
            self.assertEqual(band['clip']['geometry']['commands'][-1]['verb'], 'line')
            self.assertEqual([v['item_id'] for v in opened['mapping']],
                             [v['id'] for v in (border,blue,band,red,green,black)])
            expected = bytearray()
            for y in reversed(range(12)):
                for x in range(16):
                    color = (0,0,0,255) if x < 2 and y < 2 else (0,0,0,0)
                    if (2 <= x < 14 and 2 <= y < 10
                            and not (operator == b'eoclip' and 6 <= x < 10 and 4 <= y < 8)):
                        color = ((255,0,0,255) if x < 8 else
                                 (0,255,0,255) if x >= 11 and 3 <= y < 5 else (0,0,255,255))
                    expected.extend(color)
            self.assertEqual(self.pixels(opened['document']), expected)
            self.assertEqual(path.read_bytes(), data)

    def test_eps_clip_before_process_paint_and_clip_limits(self):
        path = self.folder / 'ink.eps'
        request = dict(command='eps.import', source_path=str(path), id='press', color_policy='encoded_srgb')
        outline = b'2 2 moveto 14 2 lineto 14 10 lineto 2 10 lineto closepath '
        path.write_bytes(eps(outline + b'clip newpath 1 0 0 0 setcmykcolor 0 0 16 12 rectfill'))
        opened = self.invoke(request)
        self.assertEqual(opened['color_policy'], 'native_cmyk_no_display_conversion')
        doc = opened['document']
        frame, group, paint = doc['items']
        self.assertEqual(paint['parent'], group['id'])
        self.assertEqual(group['parent'], frame['id'])
        swatch = doc['swatches'][paint['content']['fill']['swatch']]
        self.assertEqual(swatch['definition']['color']['components'], [1,0,0,0])
        self.invoke(dict(command='document.export', document=doc, format='pdf',
                         pdf_options=opened['page']['pdf_options']))
        depth = capabilities()['limits']['hierarchy_depth']
        path.write_bytes(eps((outline + b'clip newpath\n') * (depth - 1) + b'0 0 16 12 rectfill'))
        self.assertEqual(len(self.invoke(request)['document']['items']), depth + 1)
        path.write_bytes(eps((outline + b'clip newpath\n') * depth + b'0 0 16 12 rectfill'))
        failure = self.invoke(request, 1)
        self.assertEqual(failure['code'], 'RESOURCE_LIMIT')
        self.assertIn('line', failure['details'])
        for program in (b'clip', b'4 4 moveto eoclip', b'1 1 moveto 2 2 moveto 3 3 lineto clip',
                        b'initclip', b'cliprestore'):
            data = eps(program)
            path.write_bytes(data)
            self.assertEqual(self.invoke(request, 1)['code'], 'UNSUPPORTED')
            self.assertEqual(path.read_bytes(), data)

    def test_eps_saved_path_copy_budget_counts_repeated_saves(self):
        path = self.folder / 'copies.eps'
        budget = capabilities()['resource_profiles']['standard']['geometry_commands']
        request = dict(command='eps.import', source_path=str(path), id='art', color_policy='encoded_srgb')
        for extra in (0,1):
            lines = b'1 1 lineto\n' * (budget // 4 - 1 + extra)
            path.write_bytes(eps(b'0 0 moveto\n' + lines + b'gsave grestore\n' * 4 + b'newpath 0 0 2 2 rectfill'))
            if extra:
                self.assertEqual(self.invoke(request, 1)['code'], 'RESOURCE_LIMIT')
            else:
                self.assertEqual(len(self.invoke(request)['mapping']), 1)

    def test_eps_rectstroke_shares_the_process_ink_with_filled_artwork(self):
        path = self.folder / 'press-lines.eps'
        path.write_bytes(eps(b'1 0 .5 0 setcmykcolor 2 setlinewidth 1 setlinejoin '
                             b'2 2 8 6 rectstroke 4 4 2 2 rectfill'))
        doc = self.invoke(dict(command='eps.import', source_path=str(path), id='press', color_policy='encoded_srgb'))['document']
        _, outline, patch = doc['items']
        stroke = outline['content']['stroke']
        self.assertEqual(stroke['join'], 'round')
        self.assertEqual(outline['content']['geometry']['commands'][-1], dict(verb='close'))
        self.assertEqual(stroke['color']['swatch'], patch['content']['fill']['swatch'])
        self.assertEqual(doc['swatches'][stroke['color']['swatch']]['definition']['color']['components'], [1,0,.5,0])
        exported = self.invoke(dict(command='document.export', document=doc, format='pdf', pdf_options=dict(color='native_inks')))
        self.assertTrue(base64.b64decode(exported['data'], validate=True).startswith(b'%PDF-'))

    def test_eps_dash_state_survives_scope_width_edit_and_pdf_exchange(self):
        path = self.folder / 'pattern.eps'
        source = eps(b'.25 .5 .75 setrgbcolor 2 setlinewidth [5 % intervals in user space\n'
                     b' 2 1]-2.5 setdash 1 4 moveto 28 4 lineto stroke\n'
                     b'gsave 2 1 scale [0 3 2 2]1 setdash 1 setlinecap 1 6 12 6 rectstroke grestore\n'
                     b'1 16 moveto 26 16 lineto stroke []0 setdash 1 18 moveto 26 18 lineto stroke',
                     b'0 0 32 20')
        path.write_bytes(source)
        opened = self.invoke(dict(command='eps.import', id='pattern', source_path=str(path),
                                  color_policy='encoded_srgb'))
        options = opened['page']['pdf_options']
        self.assertEqual(options, dict(color='native_inks_ungrouped', editable_dashes=True))
        self.assertEqual(opened['placement']['pdf_option_overrides'], {'editable_dashes': True})
        def paths(doc):
            return [i for i in doc['items'] if i['content'].get('stroke')]
        lines = paths(opened['document'])
        recurrent = dict(array=[5,2,1], offset=-2.5)
        self.assertEqual([i['content']['stroke'].get('dash') for i in lines],
                         [recurrent, dict(array=[0,3,2,2], offset=1), recurrent, None])
        self.assertEqual(lines[1]['transform'], [2,0,0,-1,0,20])
        self.assertEqual(lines[1]['content']['geometry']['commands'][-1], dict(verb='close'))
        drawing = self.invoke(dict(command='document.edit', document=opened['document'], expected_revision=0,
                                   operations=[dict(op='stroke', id=lines[0]['id'], width=4)]))['document']
        output = self.invoke(dict(command='document.export', document=drawing, format='pdf', pdf_options=options))
        self.assertEqual(output['pdf']['editable_dashed_pens'], 3)
        delivered = self.folder / 'delivery.pdf'
        delivered.write_bytes(base64.b64decode(output['data'], validate=True))
        saved = self.invoke(dict(command='pdf.import', id='again', source_path=str(delivered),
                                 color_policy='encoded_srgb'))
        for before, after in zip(paths(drawing), paths(saved['document']), strict=True):
            self.assertEqual(before['content']['geometry'], after['content']['geometry'])
            for key in ('width', 'cap', 'join', 'miter_limit', 'dash'):
                self.assertEqual(before['content']['stroke'].get(key), after['content']['stroke'].get(key))
        self.assertEqual(path.read_bytes(), source)

    def test_eps_dash_spacing_and_phase_match_visible_pixels_after_width_edit(self):
        path = self.folder / 'line.eps'
        path.write_bytes(eps(b'1 0 0 setrgbcolor 2 setlinewidth [4 2] -1 setdash '
                             b'2 6 moveto 22 6 lineto stroke', b'0 0 24 12'))
        opened = self.invoke(dict(command='eps.import', id='line', source_path=str(path),
                                  color_policy='encoded_srgb'))['document']
        line, = [item for item in opened['items'] if item['content'].get('stroke')]
        edited = self.invoke(dict(command='document.edit', document=opened, expected_revision=0,
                                  operations=[dict(op='stroke', id=line['id'], width=4)]))['document']
        for doc, half_width in ((opened, 1), (edited, 2)):
            expected = bytearray()
            for y in range(12):
                for x in range(24):
                    painted = (2 <= x < 22 and (x-3) % 6 < 4 and 6-half_width <= y < 6+half_width)
                    expected.extend(bytes([255,0,0,255]) if painted else bytes(4))
            self.assertEqual(self.pixels(doc), bytes(expected))

    def test_eps_dash_grammar_bounds_and_unused_settings(self):
        path = self.folder / 'dash.eps'
        request = dict(command='eps.import', id='dash', source_path=str(path), color_policy='encoded_srgb')
        limit = capabilities()['eps']['dash']['intervals']
        for program in (b'[1', b'1]', b'[[1]] 0 setdash', b'[1] setdash', b'0 [1] setdash',
                        b'[1] 0 2 setdash', b'[1] 0 setgray', b'[1 dup] 0 setdash',
                        b'[0 0] 0 setdash', b'[-1 2] 0 setdash', b'[' + b'1 '*(limit+1) + b']0 setdash'):
            with self.subTest(program=program):
                data = eps(program)
                path.write_bytes(data)
                err = self.invoke(request, 1)
                self.assertIn('line', err['details'])
                self.assertNotIn('document', err)
                self.assertEqual(path.read_bytes(), data)
        for program in (b'[' + b'1 '*limit + b']0 setdash 0 0 1 1 rectfill',
                        b'[3 4]1 setdash []0 setdash 1 1 4 4 rectstroke'):
            path.write_bytes(eps(program))
            result = self.invoke(request)
            self.assertNotIn('editable_dashes', result['page']['pdf_options'])
            self.assertNotIn('pdf_option_overrides', result['placement'])

    def test_rotated_print_page_keeps_its_named_ink_on_transfer(self):
        objects = page_objects(b'/Ink cs .5 scn 3 2 10 6 re f',
                               fields=b'/CropBox [3 2 13 8] /Rotate 90 /UserUnit 2',
                               resources=b'<< /ColorSpace << /Ink [/Separation /Marine /DeviceCMYK 5 0 R] >> >>')
        objects[5] = b'<< /FunctionType 2 /Domain [0 1] /C0 [0 0 0 0] /C1 [1 .25 0 0] /N 1 >>'
        path = self.folder/'plate.pdf'
        data = pdf(objects)
        path.write_bytes(data)
        opened = self.invoke(dict(command='pdf.import', id='plate', source_path=str(path),
                                  as_placement=True, color_policy='encoded_srgb'))
        self.assertEqual(opened['placement']['size_pt'], [12,20])
        root = opened['placement']['item_id']
        sheet = self.invoke(dict(command='document.create', id='sheet', kind='vector', width=48, height=48))
        sheet['resolution_ppi'] = 72
        ops = [dict(op='transfer', transfer=dict(source=opened['document'], ids=[root], prefix='fig')),
               dict(op='transform', id='fig-'+root, matrix=[1,0,0,1,6,8])]
        document = self.invoke(dict(command='document.edit', document=sheet, expected_revision=0, operations=ops))['document']
        exported = self.invoke(dict(command='document.export', format='pdf', document=document,
                                    pdf_options=dict(color='native_inks')))
        self.assertEqual(exported['swatches']['pages'][0]['spots'][0]['pdf_name'], 'Marine')
        self.assertEqual(path.read_bytes(), data)

    def test_placed_cmyk_page_uses_its_form_box_for_an_axis_aligned_crop(self):
        group = b'/Group << /S /Transparency /CS /DeviceCMYK /I true >>'
        def imported(name, paint, fields, placement=False):
            path = self.folder / (name + '.pdf')
            path.write_bytes(pdf(page_objects(paint, fields=fields)))
            return self.invoke(dict(command='pdf.import', id=name, source_path=str(path),
                                    as_placement=placement, color_policy='encoded_srgb'))

        figure = imported('figure', b'0 1 0 0 k 0 0 48 40 re f',
                          group + b' /CropBox [3 2 13 8]', True)
        sheet = imported('sheet', b'1 0 0 0 k 0 0 48 40 re f', group)
        root = figure['placement']['item_id']
        transfer = dict(op='transfer', transfer=dict(source=figure['document'], ids=[root], prefix='art'))
        for matrix, bounds in [([1.25,0,0,1,4,8], [4,8,16.5,14]),
                               ([0,-1,1,0,-2,13], [0,3,4,13]),
                               ([1,.25,0,1,4,8], None)]:
            with self.subTest(matrix=matrix):
                move = dict(op='transform', id='art-' + root, matrix=matrix)
                placed = self.invoke(dict(command='document.edit', document=sheet['document'],
                                          expected_revision=0, operations=[transfer, move]))['document']
                artifact = self.invoke(dict(command='document.export', document=placed, format='pdf',
                                            pdf_options=sheet['page']['pdf_options']))
                output = Pdf(artifact)
                groups = [(obj['BBox'], output.streams[key]) for key, obj in output.objects.items()
                          if isinstance(obj, dict) and obj.get('Subtype') == 'Form'
                          and obj.get('Group', {}).get('CS') == 'DeviceCMYK']
                if bounds:
                    cropped, = [data for box, data in groups if box == bounds]
                    self.assertNotIn(b'W n', cropped)
                    delivery = self.folder / 'delivery.pdf'
                    delivery.write_bytes(output.data)
                    reopened = self.invoke(dict(command='pdf.import', id='again', source_path=str(delivery),
                                                color_policy='encoded_srgb'))
                    owner, = [item for item in reopened['document']['items']
                              if (item.get('clip') or {}).get('pdf_form_box')]
                    self.assertEqual(owner['pdf_device_blending_space'], 'cmyk')
                    returned = Pdf(self.invoke(dict(command='document.export', document=reopened['document'],
                                                    format='pdf', pdf_options=reopened['page']['pdf_options'])))
                    boxes = [obj['BBox'] for obj in returned.objects.values()
                             if isinstance(obj, dict) and obj.get('Subtype') == 'Form']
                    self.assertIn(bounds, boxes)
                    frame_clip = dict(geometry=dict(shape='rect', x=1, y=1, width=2, height=2),
                                      fill_rule='even_odd')
                    clipped = self.invoke(dict(command='document.edit', document=placed,
                                               expected_revision=placed['revision'],
                                               operations=[dict(op='clip', id='art-' + root, clip=frame_clip)]))
                    both = Pdf(self.invoke(dict(command='document.export', document=clipped['document'],
                                                format='pdf', pdf_options=sheet['page']['pdf_options'])))
                    frame, = [both.streams[key] for key, obj in both.objects.items()
                              if isinstance(obj, dict) and obj.get('BBox') == bounds]
                    self.assertIn(b'W* n', frame)
                else:
                    self.assertTrue(any(box == [0,0,48,40] and b'W n' in data for box, data in groups))

    def test_eps_process_inks_remain_editable_after_placement_and_pdf_export(self):
        path = self.folder / 'press.eps'
        data = eps(b'1 0 0 setrgbcolor .25 .5 0 .125 setcmykcolor 0 0 4 3 rectfill\n'
                   b'gsave -1 0 2 1 setcmykcolor 4 0 4 3 rectfill grestore\n'
                   b'8 0 4 3 rectfill 1 setgray')
        path.write_bytes(data)
        opened = self.invoke(dict(command='eps.import', source_path=str(path), id='press', color_policy='encoded_srgb'))
        doc = opened['document']
        self.assertEqual(opened['color_policy'], 'native_cmyk_no_display_conversion')
        self.assertEqual(doc['vector_canvas']['process_space'], 'cmyk')
        def inks(document):
            return [document['swatches'][i['content']['fill']['swatch']]['definition']['color']
                    for i in document['items'] if i['content']['type'] == 'vector']
        process = dict(space='cmyk', components=[.25,.5,0,.125])
        black_yellow = dict(space='cmyk', components=[0,0,1,1])
        self.assertEqual(inks(doc), [process, black_yellow, process])
        self.assertEqual(len(doc['swatches']), 2)
        self.assertEqual(self.invoke(dict(command='document.render', document=doc), 1)['code'], 'SWATCH_PREVIEW_REQUIRED')
        root = opened['placement']['item_id']
        sheet = self.invoke(dict(command='document.create', id='sheet', kind='vector', width=32, height=20))
        sheet['resolution_ppi'] = 72
        operations = [dict(op='transfer', transfer=dict(source=doc, ids=[root], prefix='press')),
                      dict(op='transform', id='press-'+root, matrix=[1,0,0,1,3,2])]
        placed = self.invoke(dict(command='document.edit', document=sheet, expected_revision=0, operations=operations))['document']
        first = next(i['content']['fill']['swatch'] for i in placed['items'] if i['content']['type']=='vector')
        revised = dict(space='cmyk', components=[1,0,.5,0])
        updated = self.invoke(dict(command='document.edit', document=placed, expected_revision=placed['revision'], operations=[
            dict(op='swatch', id=first, swatch=dict(name='Revised ink', definition=dict(type='process', color=revised)))
        ]))['document']
        exported = self.invoke(dict(command='document.export', document=updated, format='pdf', pdf_options=dict(color='native_inks')))
        delivered = self.folder / 'press.pdf'
        delivered.write_bytes(base64.b64decode(exported['data'], validate=True))
        reopened = self.invoke(dict(command='pdf.import', id='returned', source_path=str(delivered), color_policy='encoded_srgb'))
        self.assertEqual(inks(reopened['document']), [revised, black_yellow, revised])
        self.assertEqual(path.read_bytes(), data)

    def test_eps_counts_distinct_painted_process_colors_at_the_swatch_limit(self):
        count = capabilities()['swatches']['max_swatches']
        path = self.folder / 'inks.eps'
        fills = [f'{n/count} 0 0 0 setcmykcolor 0 0 1 1 rectfill'.encode() for n in range(count)]
        repeated = b'-0 0 0 0 setcmykcolor 0 0 1 1 rectfill'
        unused = b'1 1 1 1 setcmykcolor'
        path.write_bytes(eps(b'\n'.join([*fills, repeated, unused])))
        request = dict(command='eps.import', id='ink', source_path=str(path),
                       color_policy='encoded_srgb', resource_profile='large_vector')
        self.assertEqual(len(self.invoke(request)['document']['swatches']), count)
        path.write_bytes(eps(b'\n'.join([*fills, unused, b'0 0 1 1 rectfill'])))
        self.assertEqual(self.invoke(request, 1)['code'], 'RESOURCE_LIMIT')

    def test_eps_refuses_unrepresented_content_and_malformed_inputs_without_output(self):
        path = self.folder/'source.eps'
        cases = [eps(b'0 setlinewidth 0 0 moveto 1 1 lineto stroke'), eps(b'/f { fill } def'),
                 eps(b'1.5 setlinecap'), eps(b'3 setlinejoin'), eps(b'.9 setmiterlimit'),
                 eps(b'1.0 setlinecap'), eps(b'1e0 setlinejoin'),
                 eps(b'17 setmiterlimit 0 0 3 3 rectstroke'), eps(b'[0 0] 0 setdash'),
                 eps(b'2 setlinecap 1 1 moveto 3 1 lineto 4 4 moveto 4 4 4 4 4 4 curveto stroke'),
                 eps(b'%%BeginDocument: nested\n0 0 1 1 rectfill\n%%EndDocument'),
                 eps(b'0 0 moveto 1 1 lineto gsave fill grestore'), eps(b'gsave'), eps(b'1 2'),
                 eps(b'1 2 rmoveto'), eps(b'0 0 moveto newpath 1 2 rlineto'),
                 eps(b'1 1 3 4 rectfill 1 2 3 4 5 6 rcurveto'), eps(b'0 0 moveto 30 rotate'),
                 eps(b'1 0 0 setcmykcolor'), eps(b'0 0 0 1 setcmykcolor 0 0 1 1 rectfill 0 setgray 1 1 1 1 rectfill'),
                 eps(b'0 0 1 setrgbcolor 0 0 1 1 rectfill 1 0 0 0 setcmykcolor 1 1 1 1 rectfill'),
                 eps(b'showpage 2 2 1 1 rectfill'), eps(b'grestore'), eps(b'1e999 2 moveto fill'),
                 eps(b'%%Trailer\n1 2 3 4 rectfill'), eps(b'%%Page: first 1\n%%Page: second 2'),
                 eps(b'', extra=b'%%HiResBoundingBox: -1 0 16 12\n'), eps(b'', bounds=b'(atend)'),
                 eps(b'', extra=b'%%BoundingBox: 0 0 16 12\n'), eps(b'')+b'0 0 1 1 rectfill\n',
                 eps(b'').replace(b'EPSF-3.0',b'EPSF-2.0'), eps(b'\x00')]
        for data in cases:
            with self.subTest(case=data[-65:]):
                path.write_bytes(data)
                error = self.invoke(dict(command='eps.import', id='art', source_path=str(path), color_policy='encoded_srgb'),1)
                self.assertIn(error['code'], ('INVALID_EPS','UNSUPPORTED','RESOURCE_LIMIT'))
                self.assertEqual(path.read_bytes(), data)
        self.assertEqual(list(self.folder.iterdir()), [path])
