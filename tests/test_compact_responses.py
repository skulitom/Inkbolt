"""Compact results retain recoverable state and leave durable retry identity unchanged."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

import test_agent_workspace as workspace
from test_mcp import Client


class CompactResponseTests(unittest.TestCase):
    setUp = workspace.AgentWorkspaceTests.setUp
    cli = workspace.AgentWorkspaceTests.cli
    document = workspace.AgentWorkspaceTests.document
    save = workspace.AgentWorkspaceTests.save
    ref = workspace.AgentWorkspaceTests.ref

    def test_stateless_references_chain_between_cli_and_mcp(self):
        create = dict(id='study', kind='raster', width=256, height=256)
        full = self.cli('document.create', **create)
        self.assertFalse((self.root / '.inkbolt').exists())
        first = self.cli('document.create', **create, response_mode='compact')
        ref = first['document_ref']
        file = Path(ref['file_path'])
        self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), ref['sha256'])
        self.assertEqual(json.loads(file.read_bytes()), full)
        self.assertEqual((first['revision'], first['changes']), (0, []))
        pixels = '153281ff' * 65536
        item = dict(id='layer', content=dict(type='raster', width=256, height=256, rgba_hex=pixels))
        edit = dict(document=ref, expected_revision=0, operations=[dict(op='add', item=item)])
        with closing(Client(('--tools', 'core'), workspace=self.root)) as client:
            client.initialize()
            advertised = {tool['name']: tool for tool in workspace.catalog(client)}
            for name in ['inkbolt_document_create', 'inkbolt_document_edit']:
                self.assertFalse(advertised[name]['annotations']['readOnlyHint'])
                self.assertIn('snapshot_root', advertised[name]['inputSchema']['properties'])
            updated = client.success('document.edit', **edit, response_mode='compact')
            self.assertEqual(client.tool('run', command='document.validate', arguments=dict(document=updated['document_ref']))['structuredContent']['result'],
                             self.cli('document.edit', **edit)['document'])
        self.assertEqual((updated['from_revision'], updated['revision']), (0, 1))
        self.assertEqual(updated['change_count'], 1)
        self.assertEqual(updated['changes'][0]['id'], 'layer')
        self.assertFalse(updated['changes_truncated'])
        self.assertLessEqual(len(json.dumps(updated).encode()), 8192)
        self.assertGreater(updated['snapshot_bytes'], len(pixels))
        self.assertEqual(self.cli('document.render', document=updated['document_ref'])['data'], pixels)
        self.assertEqual(self.cli('document.validate', document=ref), full)
        self.assertFalse((self.root / '.inkbolt/sessions').exists())

    def test_stateless_retries_share_exact_files_and_reject_changed_bytes(self):
        args = dict(id='study', kind='vector', width=3, height=4, snapshot_root=str(self.root))
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.cli('document.create', scoped=False, **args), range(4)))
        self.assertEqual(results, [results[0]] * 4)
        path = Path(results[0]['document_ref']['file_path'])
        stat = path.stat()
        scoped = self.cli('document.create', **args)
        self.assertEqual(scoped['document_ref']['sha256'], results[0]['document_ref']['sha256'])
        self.assertTrue(Path(scoped['document_ref']['file_path']).samefile(path))
        self.assertEqual(path.stat().st_mtime_ns, stat.st_mtime_ns)
        self.assertEqual(list(self.root.iterdir()), [path])
        saved = bytearray(path.read_bytes())
        saved[0] ^= 1
        path.write_bytes(saved)
        self.cli('document.create', **args, error='SOURCE_MISMATCH')
        self.assertEqual(path.read_bytes(), saved)

    def test_stateless_invalid_outputs_and_failed_edits_leave_no_snapshot(self):
        create = dict(id='study', kind='vector', width=4, height=4)
        self.cli('document.create', scoped=False, **create, response_mode='compact', error='INVALID_REQUEST')
        self.cli('document.create', scoped=False, **create, snapshot_root='relative', error='INVALID_PATH')
        self.cli('document.create', **create, snapshot_root='missing', error='IO_ERROR')
        self.cli('document.create', **create, snapshot_root='.', response_mode='full', error='INVALID_REQUEST')
        self.cli('document.create', **create, snapshot_root=None, error='INVALID_REQUEST')
        self.cli('document.create', **create, snapshot_root='..', error='INVALID_PATH')
        doc = self.document()
        self.cli('document.validate', document=doc, snapshot_root='.', error='INVALID_REQUEST')
        ops = [dict(op='remove', id='absent')]
        self.cli('document.edit', document=doc, expected_revision=1, operations=ops,
                 response_mode='compact', error='REVISION_CONFLICT')
        self.cli('document.edit', document=doc, expected_revision=0, operations=ops,
                 response_mode='compact', control=dict(timeout_ms=0), error='TIMEOUT')
        self.assertEqual(list(self.root.iterdir()), [])

    def test_stateless_receipt_bounds_long_change_lists_and_keeps_all_edits(self):
        rows = ['shape-' + 'a' * 110 + str(index) for index in range(64)]
        ops = [dict(op='add', item=dict(id=name, content=dict(type='group'))) for name in rows]
        receipt = self.cli('document.edit', document=self.document(), expected_revision=0,
                           operations=ops, snapshot_root='.')
        self.assertEqual(receipt['change_count'], len(ops))
        self.assertTrue(receipt['changes_truncated'])
        self.assertLessEqual(len(json.dumps(receipt, separators=(',', ':')).encode()), 8192)
        self.assertEqual([c['id'] for c in receipt['changes']], rows[:len(receipt['changes'])])
        saved = self.cli('document.validate', document=receipt['document_ref'])
        self.assertEqual([item['id'] for item in saved['items']], rows)

    def test_large_snapshot_is_recoverable_with_small_receipts(self):
        doc = self.cli('document.create', id='pixels', kind='raster', width=256, height=256)
        pixels = bytes([17, 55, 142, 255] * (256 * 256)).hex()
        doc['items'] = [dict(id='paint', content=dict(type='raster', width=256, height=256, rgba_hex=pixels))]
        full = self.save(doc)
        compact = self.save(doc, response_mode='compact', control=dict(timeout_ms=0))
        encoded = json.dumps(compact, separators=(',', ':')).encode()
        self.assertLessEqual(len(encoded), 8192)
        self.assertGreater(len(json.dumps(full).encode()), 512 * 1024)
        self.assertNotIn(b'rgba_hex', encoded)
        self.assertNotIn('document', compact)
        self.assertEqual(compact['omitted'], ['document', 'receipt.changes'])
        self.assertTrue(compact['replayed'])
        self.assertEqual(compact['document_summary']['item_count'], 1)
        self.assertEqual(compact['document_ref']['revision'], 0)
        self.assertEqual(self.cli('document.render', document=compact['document_ref'])['data'], pixels)
        recovered = self.cli('session.receipt', **compact['receipt_ref'], response_mode='full')
        self.assertEqual(recovered['receipt'], full['receipt'])
        self.assertEqual(recovered['document'], full['document'])
        help_reply = subprocess.run([str(workspace.EXE), '--help'], check=True, capture_output=True, timeout=20)
        lookup = json.loads(help_reply.stdout)['result']['responses']['saved_receipt']
        lookup.update(session_id='work', request_id='create')
        detailed = self.cli(**lookup)
        self.assertEqual(detailed, full['receipt'])
        self.assertLess(len(json.dumps(detailed).encode()), 8192)
        read = self.cli('session.read', session_id='work', response_mode='compact')
        self.assertEqual(read['document_ref'], compact['document_ref'])
        self.assertEqual(read['snapshot_count'], 0)
        self.assertEqual(self.cli('session.read', session_id='work', response_mode='full'),
                         self.cli('session.read', session_id='work'))

    def test_cli_mcp_retry_and_named_snapshot_keep_historical_revision(self):
        self.save(response_mode='compact')
        item = dict(id='square', content=dict(type='vector', geometry=dict(shape='rect', x=0, y=0, width=2, height=2), fill=[5, 75, 155, 255]))
        arguments = dict(session_id='work', request_id='add', expected_revision=0,
                         action=dict(type='edit', operations=[dict(op='add', item=item)]))
        first = self.cli('session.apply', **arguments, response_mode='compact')
        self.cli('session.apply', session_id='work', request_id='remove', expected_revision=1,
                 action=dict(type='edit', operations=[dict(op='remove', id='square')]), response_mode='full')
        with closing(Client(('--tools', 'core'), workspace=self.root)) as c:
            c.initialize()
            packet = c.tool('session.apply', **arguments, response_mode='compact')
            self.assertLessEqual(len(json.dumps(packet, separators=(',', ':')).encode()), 8192)
            retry = packet['structuredContent']['result']
            self.assertTrue(retry['replayed'])
            self.assertEqual(retry['current_revision'], 2)
            self.assertEqual(retry['document_ref']['revision'], 1)
            self.assertEqual(retry['receipt_summary'], first['receipt_summary'])
            self.assertEqual(retry['receipt_summary']['change_count'], 1)
            receipt = c.tool('run', command='session.receipt', arguments=dict(**retry['receipt_ref'], response_mode='compact'))['structuredContent']['result']
            self.assertEqual(receipt, retry)
            detailed = c.success('session.receipt', **retry['receipt_ref'], response_mode='receipt_only')
            original = self.cli('session.receipt', **retry['receipt_ref'])['receipt']
            self.assertEqual(detailed, original)
            self.assertEqual((detailed['revision'], len(detailed['changes'])), (1, 1))
            source = self.root / 'recover.json'
            source.write_text(json.dumps(dict(command='session.receipt', **retry['receipt_ref'],
                                              response_mode='compact')), encoding='utf-8')
            flag = self.cli('capabilities')['agent_discovery']['cli_result_only_argument']
            for args, payload in [([flag, '--workspace', str(self.root), source.name], b''),
                                  (['--workspace', str(self.root), flag], source.read_bytes())]:
                raw = subprocess.run([str(workspace.EXE), *args], input=payload, capture_output=True, timeout=20)
                self.assertEqual((raw.returncode, raw.stderr), (0, b''))
                self.assertEqual(json.loads(raw.stdout), receipt)
            self.assertEqual(c.success('document.render', document=retry['document_ref'])['data'], bytes([5, 75, 155, 255] * 4).hex())
            current = c.success('session.read', session_id='work', response_mode='compact')
            self.assertEqual(c.success('document.render', document=current['document_ref'])['data'], bytes(16).hex())
            c.success('session.apply', session_id='work', request_id='snapshot', expected_revision=2,
                      action=dict(type='snapshot', name='empty'), response_mode='compact')
            c.success('session.apply', **dict(arguments, request_id='new-add', expected_revision=3), response_mode='compact')
            read = c.success('session.read', session_id='work', snapshot='empty', response_mode='compact')
            self.assertEqual(read['document_ref']['revision'], 3)
            self.assertEqual(read['current_revision'], 4)
            self.assertEqual(read['snapshot_count'], 1)
            self.assertEqual(c.success('document.render', document=read['document_ref'])['data'], bytes(16).hex())
        self.assertEqual(self.cli('session.read', session_id='work')['current_revision'], 4)

    def test_result_only_errors_leave_stdout_empty_and_keep_structured_details(self):
        payload = json.dumps(dict(command='session.create', session_id='work', request_id='new',
                                  document=self.document())).encode()
        for args, request, code in [
            ([], b'{', 'INVALID_REQUEST'),
            (['missing.json'], b'', 'IO_ERROR'),
            ([], b'{"command":"session.receipt","session_id":"work","request_id":"x"}', 'SESSION_NOT_FOUND'),
            (['--result-only'], payload, 'INVALID_REQUEST'),
            (['mcp', '--tools', 'core'], b'', 'INVALID_REQUEST'),
        ]:
            with self.subTest(args=args, code=code):
                proc = subprocess.run([str(workspace.EXE), '--result-only', '--workspace', str(self.root), *args],
                                      input=request, capture_output=True, timeout=20)
                self.assertEqual((proc.returncode, proc.stdout), (1, b''))
                failure = json.loads(proc.stderr)
                self.assertFalse(failure['ok'])
                self.assertEqual(failure['error']['code'], code)
        self.assertFalse((self.root / '.inkbolt').exists())

    def test_invalid_or_unsupported_response_policy_fails_before_mutation(self):
        doc = self.document()
        for mode in [None, True, 'brief', 'receipt_only', {'type': 'compact'}]:
            self.cli('session.create', session_id='work', request_id='create', document=doc, response_mode=mode, error='INVALID_REQUEST')
        self.cli('document.publish', document=doc, output=dict(file_name='absent.json', format='snapshot'),
                 response_mode='compact', error='INVALID_REQUEST')
        self.assertFalse((self.root / '.inkbolt').exists())
        self.assertFalse((self.root / 'absent.json').exists())
        self.save()
        self.cli('session.apply', session_id='work', request_id='bad', expected_revision=0,
                 action=dict(type='snapshot', name='absent'), response_mode='brief', error='INVALID_REQUEST')
        self.assertEqual(self.cli('session.read', session_id='work')['current_revision'], 0)
        self.cli('session.receipt', session_id='work', request_id='bad', error='REQUEST_NOT_FOUND')
        self.cli('session.receipt', session_id='work', request_id='bad', response_mode='receipt_only', error='REQUEST_NOT_FOUND')


if __name__ == '__main__':
    unittest.main()
