"""Check the short SVG workflow with separate clients and independently read exports."""
import base64
from contextlib import closing
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree

from test_cli import EXE, ROOT
from test_editing_cli import png_pixels
from test_mcp import Client


ART = b'''<svg xmlns="http://www.w3.org/2000/svg" width="48" height="32">
  <g transform="translate(3,2)">
    <path id="badge" d="M4 3H12V8H4Z" fill="#1765ab"/>
    <rect id="stop" x="30" y="2" width="5" height="4" fill="#ca4232"/>
  </g>
</svg>'''
BLUE = [23, 101, 171, 255]
CYAN = [40, 170, 255, 255]


class SvgEditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'diagram.svg'
        self.source.write_bytes(ART)
        self.move = dict(command='svg.edit', source_path='diagram.svg', session_id='poster',
                         request_id='move', edits=[dict(target='badge', move_by=[6, 3])], out='revised')
        self.colour = dict(command='svg.edit', expected_revision=1, session_id='poster',
                           request_id='colour', edits=[dict(target='badge', fill=CYAN)], out='cyan')

    def cli(self, request, error=None):
        call = subprocess.run([EXE, '--workspace', self.root], input=json.dumps(request).encode(),
                              capture_output=True, timeout=25)
        self.assertEqual(call.stderr, b'')
        reply = json.loads(call.stdout)
        self.assertEqual(call.returncode, int(error is not None), reply)
        if error:
            self.assertEqual(reply['error']['code'], error, reply)
            return reply['error']
        return reply['result']

    def check_pixels(self, data, colour):
        width, height, pixels, _ = png_pixels(data)
        self.assertEqual((width, height), (48, 32))
        wanted = bytearray(width * height * 4)
        for x, y, w, h, rgba in [(13, 8, 8, 5, colour), (33, 4, 5, 4, [202, 66, 50, 255])]:
            for row in range(y, y+h):
                offset = 4 * (row * width + x)
                wanted[offset:offset+4*w] = bytes(rgba) * w
        self.assertEqual(pixels, wanted)

    def pair(self, result, colour):
        self.assertEqual(self.source.read_bytes(), ART)
        proof = result['verified']
        self.assertEqual(proof['svg'], dict(parsed=True, vector_elements=2, image_elements=0))
        self.assertEqual(proof['png'], dict(parsed=True, size=[48, 32], rgba8=True, has_transparency=True))
        self.assertEqual(proof['reopened_revisions'], [result['revision']-1, result['revision']])
        self.assertGreaterEqual(proof['untargeted_items_unchanged'], 1)
        self.assertEqual(proof['items'], proof['untargeted_items_unchanged'] + 1)
        for ext in ['svg', 'png']:
            self.assertEqual(proof[ext+'_sha256'], hashlib.sha256(Path(result[ext]).read_bytes()).hexdigest())
        self.check_pixels(Path(result['png']).read_bytes(), colour)
        xml = ElementTree.parse(result['svg'])
        self.assertFalse(xml.findall('.//{*}image'))
        shapes = [e for e in xml.iter() if e.tag.split('}')[-1] in ('rect', 'path')]
        self.assertEqual(len(shapes), 2)
        self.assertTrue(any(e.get('d') for e in shapes))

    def test_short_cli_and_rootless_json(self):
        def local(args, request=None, ok=True):
            p = subprocess.run([EXE, *args], input=json.dumps(request).encode(), cwd=self.root,
                               capture_output=True, timeout=20)
            r = json.loads(p.stdout)
            self.assertEqual((p.returncode, r['ok']), (int(not ok), ok), r)
            return r.get('result', r.get('error'))
        first = ['svg','art','--from','diagram.svg','--move','badge','6','3','--out','new']
        second = ['svg','art','--rev','1','--fill','badge','28AAff','--out','blue']
        self.assertEqual(local(first[:-3]+['NaN','--out','new'], ok=False)['code'], 'INVALID_REQUEST')
        self.pair(local(first), BLUE)
        self.assertEqual(local(second[:-3]+['0ab','--out','bad'],ok=False)['code'],'INVALID_REQUEST')
        self.pair(local(second), CYAN)
        again = local(first[:-1]+['republished'])
        self.assertTrue(again['replayed'])
        self.assertEqual((again['revision'],again['current_revision']), (1,2))
        self.pair(again, BLUE)
        self.assertEqual(local(second[:-3]+['ffffff','--out','conflict'],ok=False)['code'],'REVISION_CONFLICT')
        self.pair(local([], self.move), BLUE)
        self.pair(local([], self.colour), CYAN)
        self.assertEqual(local([],dict(self.move, session_root=str(self.root)),ok=False)['code'],'INVALID_REQUEST')

    def test_documented_requests(self):
        doc = (ROOT / 'docs/SVG_EDIT_EXAMPLE.md').read_text(encoding='utf-8')
        self.assertEqual(doc.split('```svg\n')[1].split('```')[0].strip().encode(), ART)
        requests = [json.loads(block.split('```')[0]) for block in doc.split('```json\n')[1:]]
        self.assertEqual(requests, [self.move, self.colour])
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        self.assertIn(json.dumps(self.move, separators=(',', ':')), readme)
        for request, colour in zip(requests, [BLUE, CYAN]):
            self.pair(self.cli(request), colour)

    def test_help_import_followup_retry_undo_and_conflict(self):
        help_json = json.loads(subprocess.check_output([EXE, '--help']))['result']
        self.assertEqual(help_json['svg_edit']['request'], self.move)
        schema = self.cli(dict(command='schema.lookup', name='svg.edit'))
        self.assertEqual(schema['example']['value'], self.move)
        a = self.cli(self.move)
        self.assertEqual(a['revision'], 1)
        self.assertFalse(a['replayed'])
        self.assertEqual(a['import']['source']['sha256'], hashlib.sha256(ART).hexdigest())
        self.assertTrue(a['import']['losses'])
        self.pair(a, BLUE)
        b = self.cli(dict(self.colour, expect_size=[48, 32]))
        self.assertEqual(b['revision'], 2)
        self.pair(b, CYAN)
        replay = self.cli(self.move)
        self.assertTrue(replay['replayed'])
        self.assertEqual((replay['revision'], replay['current_revision']), (1, 2))
        self.assertIn('expected_revision', replay['warning'])
        self.pair(replay, BLUE)
        self.cli(dict(self.colour, edits=[dict(target='stop', fill=BLUE)]), 'REQUEST_ID_REUSED')
        self.cli(dict(self.colour, request_id='old', out='old'), 'REVISION_CONFLICT')
        self.assertFalse((self.root / 'old.svg').exists())
        undone = self.cli(dict(command='session.apply', session_id='poster', expected_revision=2,
                               request_id='undo', action=dict(type='undo')))
        self.assertEqual(undone['current_revision'], 3)
        preview = self.cli(dict(command='document.preview', document=undone['document'], options={}))
        self.check_pixels(base64.b64decode(preview['artifact']['data']), BLUE)
        self.pair(b, CYAN)

    def test_help_guides_a_second_client_through_recovery(self):
        help_json = json.loads(subprocess.check_output([EXE, '--help']))['result']['svg_edit']
        self.pair(self.cli(help_json['request']), BLUE)
        self.pair(self.cli(help_json['revise']), [255, 128, 0, 255])
        self.pair(self.cli(help_json['request']), BLUE)

    def test_preflight_errors_leave_no_session_or_outputs(self):
        for fields, code in [
            (dict(expect_size=[1, 1]), 'SIZE_MISMATCH'),
            (dict(edits=[dict(target='missing', fill=BLUE)]), 'ITEM_NOT_FOUND'),
            (dict(edits=[dict(target='badge')]), 'INVALID_REQUEST'),
            (dict(edits=[dict(target='badge', move_by=[6, 3]), dict(target='missing', fill=BLUE)]), 'ITEM_NOT_FOUND'),
            (dict(out='diagram'), 'OUTPUT_EXISTS'),
            (dict(out='../problem'), 'INVALID_REQUEST'),
            (dict(source_path='../diagram.svg'), 'INVALID_PATH'),
            (dict(expected_revision=1), 'INVALID_REQUEST'),
        ]:
            with self.subTest(fields=fields):
                self.cli(dict(self.move, **fields), code)
        self.assertEqual(list(self.root.iterdir()), [self.source])
        (self.root / 'revised.png').write_bytes(b'keep')
        self.cli(self.move, 'OUTPUT_EXISTS')
        self.assertFalse((self.root / 'revised.svg').exists())
        self.assertFalse((self.root / '.inkbolt').exists())
        self.assertEqual((self.root / 'revised.png').read_bytes(), b'keep')
        self.assertEqual(self.source.read_bytes(), ART)

    def test_stale_output_and_same_edit_fresh_names(self):
        first = self.cli(self.move)
        path = Path(first['png'])
        tampered = b'x' * path.stat().st_size
        path.write_bytes(tampered)
        error = self.cli(self.move, 'OUTPUT_CHANGED')
        self.assertTrue(error['details']['edit_committed'])
        self.assertEqual(error['details']['revision'], 1)
        recovered = self.cli(dict(self.move, out='replacement'))
        self.assertTrue(recovered['replayed'])
        self.assertEqual(recovered['current_revision'], 1)
        self.pair(recovered, BLUE)
        self.assertEqual(path.read_bytes(), tampered)
        self.source.write_bytes(ART.replace(b'#1765ab', b'#000000'))
        self.cli(dict(self.move, out='modified'), 'SESSION_EXISTS')
        self.assertFalse((self.root / 'modified.svg').exists())

    def test_titles_batch_and_missing_delivery(self):
        title = ART.replace(b'fill="#1765ab"/>', b'fill="#1765ab"><title>City</title></path>')
        self.source.write_bytes(title)
        self.cli(self.move, 'ITEM_NOT_FOUND')
        change = dict(self.move, edits=[dict(target='City', fill=CYAN, move_by=[6, 3])])
        for name, request in [(b'City', change), (b'badge', self.move)]:
            self.source.write_bytes(title.replace(b'fill="#ca4232"/>',
                b'fill="#ca4232"><title>' + name + b'</title></rect>'))
            self.cli(request, 'AMBIGUOUS_TARGET')
            self.assertEqual(list(self.root.iterdir()), [self.source])
        self.source.write_bytes(title)
        a = self.cli(change)
        self.check_pixels(Path(a['png']).read_bytes(), CYAN)
        Path(a['svg']).unlink()
        self.cli(change, 'OUTPUT_CHANGED')
        b = self.cli(dict(change, out='fresh'))
        self.assertTrue(b['replayed'])
        self.assertEqual(b['current_revision'], 1)
        self.check_pixels(Path(b['png']).read_bytes(), CYAN)
        self.assertEqual(self.source.read_bytes(), title)

    def test_mcp_routed_and_direct_return_one_checked_preview(self):
        args = {k: v for k, v in self.move.items() if k != 'command'}
        for mode in ['edit', 'essentials', 'core', 'full']:
            with self.subTest(mode=mode), closing(Client(('--tools', mode), workspace=self.root)) as client:
                client.initialize()
                if mode == 'edit':
                    tools = client.rpc('tools/list')['result']['tools']
                    self.assertEqual({t['name'] for t in tools},
                                     {'inkbolt_svg_edit', 'inkbolt_session_history', 'inkbolt_session_receipt'})
                    self.assertNotIn('result', client.rpc('tools/call', {
                        'name':'inkbolt_run','arguments':dict(command='session.history',arguments={})}))
                    self.assertLess(len(json.dumps(tools).encode()), 16384)
                    props = next(t for t in tools if t["name"] == "inkbolt_svg_edit")["inputSchema"]["properties"]
                    self.assertNotIn('session_root', props)
                    self.assertTrue(props['inline_preview']['default'])
                    for field, kind in [('move_by', 'number'), ('fill', 'integer')]:
                        spec = props['edits']['items']['properties'][field]
                        self.assertEqual((spec['type'], spec['items']['type']), ('array', kind))
                packet = (client.tool('svg.edit', **args) if mode in ['edit', 'full']
                          else client.tool('run', command='svg.edit', arguments=args))
                self.assertFalse(packet['isError'], packet)
                result = packet['structuredContent']['result']
                images = [p for p in packet['content'] if p['type'] == 'image']
                self.assertEqual(len(images), 1)
                self.check_pixels(base64.b64decode(images[0]['data']), BLUE)
                self.assertEqual(json.dumps(packet).count(images[0]['data']), 1)
                self.pair(result, BLUE)
        with closing(Client(('--tools', 'essentials'), workspace=self.root)) as client:
            client.initialize()
            change = dict(self.colour, inline_preview=False)
            packet = client.tool('run', command=change.pop('command'), arguments=change)
            self.assertFalse(packet['isError'], packet)
            result = packet['structuredContent']['result']
            self.assertNotIn('preview', result)
            self.pair(result, CYAN)
