"""Observed missing-field repairs, bounded hints and unchanged execution contracts."""
from contextlib import closing
import copy
import json
import subprocess
import unittest

import test_agent_workspace as workspace
import test_session_proposals as proposals
from test_mcp import Client


class RequestDiagnosticTests(unittest.TestCase):
    setUp = workspace.AgentWorkspaceTests.setUp
    cli = workspace.AgentWorkspaceTests.cli
    document = workspace.AgentWorkspaceTests.document
    save = workspace.AgentWorkspaceTests.save
    files = proposals.SessionProposalTests.files

    def test_commandless_request_returns_an_executable_index_in_both_cli_modes(self):
        for scoped in (False, True):
            options = ['--workspace', str(self.root)] if scoped else []
            for value in ({'name':'schema.lookup', 'select':'index'},
                          {'command':{'private':'discarded'}}):
                proc = subprocess.run([str(workspace.EXE), *options], input=json.dumps(value).encode(),
                                      capture_output=True, timeout=20)
                self.assertEqual((proc.returncode, proc.stderr), (1, b''))
                error = json.loads(proc.stdout)['error']
                self.assertEqual(error['code'], 'INVALID_REQUEST')
                self.assertEqual(error['details']['reason'], 'command_name_required')
                self.assertNotIn('discarded', json.dumps(error))
                index = self.cli(**error['details']['schema_lookup'], scoped=scoped)
                self.assertIn('pdf.import', index['commands'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_unknown_command_returns_an_executable_index_in_both_cli_modes(self):
        for scoped in (False, True):
            for name in ('help', 'import', 'unknown-private-value' * 2000):
                error = self.cli(command=name, scoped=scoped, error='INVALID_REQUEST')
                self.assertNotIn(name, json.dumps(error))
                self.assertEqual(error['details']['reason'], 'unknown_command')
                index = self.cli(**error['details']['schema_lookup'], scoped=scoped)
                self.assertIn('pdf.import', index['commands'])
        self.assertEqual(list(self.root.iterdir()), [])

    def assert_hint(self, request, field, select=None, *, scoped=False):
        error = self.cli(**request, scoped=scoped, error='INVALID_REQUEST')
        self.assertEqual(error['details']['reason'], 'missing_field')
        self.assertEqual(error['details']['field'], field)
        self.assertIn(field, error['message'])
        query = dict(command='schema.lookup', name=request['command'])
        if select:
            query['select'] = select
        self.assertEqual(error['details']['schema_lookup'], query)
        help_result = self.cli(**query, scoped=scoped)
        self.assertIn(help_result['detail'], ('full', 'outline'))
        if help_result['detail'] == 'full':
            schema = help_result['schema']
            if field in schema.get('properties', {}):
                self.assertEqual(error['details']['expected']['type'], schema['properties'][field]['type'])
        return error

    def test_observed_missing_fields_have_executable_focused_help_and_no_writes(self):
        cases = [
            (dict(command='sample.import', source_path='original.png', id='photo', storage={}),
             'store_root', 'NativeStore'),
            (dict(command='session.receipt', session_id='work', request_id='move'),
             'session_root', None),
            (dict(command='session.history', session_root=str(self.root/'missing'), session_id='work'),
             'limit', None),
        ]
        with closing(Client(('--tools', 'core'))) as client, closing(Client()) as full:
            client.initialize()
            full.initialize()
            for request, field, select in cases:
                with self.subTest(command=request['command']):
                    error = self.assert_hint(request, field, select)
                    routed = client.tool('run', command=request['command'],
                                         arguments={k:v for k,v in request.items() if k!='command'})
                    self.assertEqual(routed['structuredContent']['error'], error)
                    direct = full.tool(request['command'], **{k:v for k,v in request.items() if k!='command'})
                    self.assertEqual(direct['structuredContent']['error'], error)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_fixing_the_field_works_and_workspace_defaults_are_preserved(self):
        self.save()
        receipt_request = dict(command='session.receipt', session_id='work', request_id='create')
        self.assert_hint(receipt_request, 'session_root')
        explicit = self.cli(**receipt_request, scoped=False, session_root=str(self.root/'.inkbolt/sessions'))
        default = self.cli(**receipt_request)
        self.assertEqual(default, explicit)
        history = dict(command='session.history', session_id='work')
        self.assert_hint(history, 'limit', scoped=True)
        history['limit'] = 2
        self.assertEqual(self.cli(**history)['entries'][0]['request_id'], 'create')

    def test_invalid_edit_keeps_head_files_and_request_id_available(self):
        self.save()
        request = dict(command='session.apply', session_id='work', request_id='edit',
                       expected_revision=0, action=dict(type='edit'))
        before = self.files()
        self.assert_hint(request, 'operations', 'Action', scoped=True)
        self.assertEqual(self.files(), before)
        self.cli('session.receipt', session_id='work', request_id='edit', error='REQUEST_NOT_FOUND')
        repaired = copy.deepcopy(request)
        repaired['action']['operations'] = [dict(op='add_svg', svg='<rect width="1" height="1"/>')]
        result = self.cli(**repaired)
        self.assertFalse(result['replayed'])
        self.assertTrue(self.cli(**repaired)['replayed'])

    def test_unknown_fields_values_and_commands_are_not_reflected_or_guessed(self):
        secret = 'untrusted-private-value-'*2000
        cases = [
            dict(command='session.receipt', session_root=str(self.root), session_id='work', request_id='move', **{secret: 1}),
            dict(command='session.receipt', session_root=secret, session_id=[], request_id='move'),
            dict(command=secret),
            dict(command='sample.import', source_path='original.png', id='photo', storage={'missing field `store_root`': 1}),
        ]
        limit = self.cli('capabilities')['request_diagnostics']['maximum_error_bytes']
        for request in cases:
            with self.subTest(command=str(request['command'])[:40]):
                error = self.cli(**request, scoped=False, error='INVALID_REQUEST')
                encoded = json.dumps(error, separators=(',', ':'), ensure_ascii=False).encode()
                self.assertLessEqual(len(encoded), limit)
                self.assertNotIn(b'untrusted-private-value', encoded)
                self.assertNotIn('field', error['details'])
                query = error['details']['schema_lookup']
                self.assertTrue(self.cli(**query, scoped=False))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_ambiguous_field_owner_uses_the_command_query_without_guessing_a_path(self):
        request = dict(command='session.apply', session_root=str(self.root), session_id='work',
                       request_id='missing-id', expected_revision=0,
                       action=dict(type='edit', operations=[dict(op='remove')]))
        error = self.assert_hint(request, 'id')
        self.assertNotIn('path', error['details'])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_file_destinations_on_export_point_to_create_only_publication(self):
        doc = self.document()
        outputs = [
            {'format': 'snapshot', 'file_name': 'editable.json'},
            {'format': 'pdf', 'file_name': 'proof.pdf', 'pdf_options': {'color': 'native_inks'}},
        ]
        with closing(Client(('--tools', 'core'))) as client:
            client.initialize()
            for output in outputs:
                for scoped in (False, True):
                    for destination in (output, {'output': output}):
                        args = {'document': doc, 'format': output['format'], **destination}
                        error = self.cli('document.export', **args, scoped=scoped, error='INVALID_REQUEST')
                        self.assertEqual(error['details']['reason'], 'export_file_destination')
                        self.assertNotIn(output['file_name'], json.dumps(error))
                        self.assertEqual(error['details']['schema_lookup'],
                                         dict(command='schema.lookup', name='document.publish', select='field:output'))
                        self.assertTrue(self.cli(**error['details']['schema_lookup'], scoped=scoped))
                        routed = client.tool('run', command='document.export', arguments=args)
                        self.assertEqual(routed['structuredContent']['error'], error)
        self.assertEqual(list(self.root.iterdir()), [])
        for output in outputs:
            self.cli('document.publish', document=doc, output=output)
            saved = (self.root / output['file_name']).read_bytes()
            self.assertTrue(saved)
            self.cli('document.publish', document=doc, output=output, error='OUTPUT_EXISTS')
            self.assertEqual((self.root / output['file_name']).read_bytes(), saved)

    def test_cmyk_working_space_points_to_vector_process_setting(self):
        doc = self.document()
        doc['vector_canvas'] = dict(origin_px=[0, 0], size_px=[2, 2], process_space='cmyk')
        doc['color_space'] = 'cmyk'
        for scoped in (False, True):
            error = self.cli('document.validate', document=doc, scoped=scoped, error='INVALID_REQUEST')
            self.assertEqual(error['details']['reason'], 'invalid_working_space')
            self.assertEqual(error['details']['field'], 'color_space')
            self.assertIn('vector_canvas.process_space', error['message'])
            help_result = self.cli(**error['details']['schema_lookup'], scoped=scoped)
            self.assertEqual(error['details']['expected']['enum'], help_result['schema']['enum'])
        with closing(Client(('--tools', 'core'))) as client:
            client.initialize()
            rejected = client.tool('run', command='document.validate', arguments={'document': doc})
            self.assertEqual(rejected['structuredContent']['error'], error)
        self.cli('document.validate', document=doc | {'color_space': 'srgb'})
        for other in (doc | {'color_space': 'unknown'}, doc | {'color_space':'srgb', 'kind':'cmyk'}):
            error = self.cli('document.validate', document=other, error='INVALID_REQUEST')
            self.assertEqual(error['details']['reason'], 'invalid_arguments')
        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
