"""Verification must be fast without turning missing or stale checks into passes."""
from contextlib import redirect_stdout, redirect_stderr
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import gzip
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import verify
import verify_inputs as inputs
import verify_impact as impact
import verify_process as process


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='inkbolt-verify-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_python_counts_keep_imported_cases_custom_discovery_and_skipped_modules(self):
        names = ['test_count_origin', 'test_count_imported', 'test_count_hook', 'test_count_skip']
        self.write('tests/test_count_origin.py', 'import unittest\nclass Sample(unittest.TestCase):\n    def test_first(self): pass\n')
        self.write('tests/test_count_imported.py', 'from test_count_origin import Sample\n')
        self.write('tests/test_count_hook.py', 'from test_count_origin import Sample\npatterns=[]\n'
                   'def load_tests(loader, tests, pattern):\n    patterns.append(pattern)\n    return tests\n')
        self.write('tests/test_count_skip.py', 'import unittest\nraise unittest.SkipTest("unavailable fixture")\n')
        with patch.object(verify, 'ROOT', self.root), patch.object(sys, 'path', sys.path.copy()):
            try:
                self.assertEqual(verify.python_counts(names), dict.fromkeys(names, 1))
                self.assertEqual(sys.modules[names[2]].patterns, ['test_*.py','test_count_hook.py'])
                # A test package can contribute another module matching the same filename.
                self.write('tests/count_package/__init__.py', '')
                self.write('tests/count_package/test_count_origin.py', 'from test_count_origin import Sample\n')
                counts = verify.python_counts(names)
                self.assertEqual(counts, {**dict.fromkeys(names, 1), 'test_count_origin': 2})
            finally:
                for name in [*names, 'count_package', 'count_package.test_count_origin']:
                    sys.modules.pop(name, None)

    def test_installed_suite_retains_subprocess_results_skips_and_failures(self):
        module = 'test_installed_release_sample'
        self.write(f'tests/{module}.py',
                   "import os, unittest\n"
                   "class Installed(unittest.TestCase):\n"
                   "    def test_selected_binary(self):\n"
                   "        self.assertEqual(os.environ['INKBOLT_EXE'], 'selected-binary')\n"
                   "    @unittest.skip('platform-specific sample')\n"
                   "    def test_platform(self): pass\n")
        with patch.object(verify, 'ROOT', self.root), patch.object(verify, 'python_counts', return_value={module: 2}):
            for selected in ('selected-binary', 'wrong-binary'):
                logs = self.root / selected
                with patch.dict(os.environ, INKBOLT_EXE=selected), redirect_stdout(io.StringIO()):
                    if selected == 'selected-binary':
                        verify.python_checks(1, logs)
                    else:
                        with self.assertRaisesRegex(RuntimeError, module):
                            verify.python_checks(1, logs)
                report = json.loads((logs / 'report.json').read_text(encoding='utf8'))
                self.assertEqual(report['expected'], {module: 2})
                self.assertIn('platform-specific sample', (logs / f'{module}.log').read_text(encoding='utf8'))
                if selected == 'selected-binary':
                    self.assertEqual(report['failed'], [])
                    self.assertEqual(report['checks'][module]['skipped'], 1)
                else:
                    self.assertEqual(report['failed'], [module])

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def files(self):
        return {p.relative_to(self.root).as_posix(): verify.file_hash(p) for p in self.root.rglob('*') if p.is_file()}

    def test_focused_graph_reads_only_reachable_modules_and_keeps_full_fingerprints(self):
        self.write('tests/test_pen.py', 'import shared')
        self.write('tests/shared.py', 'from nested import value')
        self.write('tests/nested.py', "value = 'palette.json'")
        self.write('examples/palette.json', '[]')
        self.write('tests/test_dynamic.py', "import importlib\nimportlib.import_module(variable)")
        self.write('tests/test_other.py', 'value = 1')
        files = self.files()
        names = ['test_pen', 'test_dynamic', 'test_other']
        full = inputs.dependency_graph(self.root, files)
        for name in names:
            target = f'tests/{name}.py'
            focused = inputs.dependency_graph(self.root, files, roots=[target])
            self.assertEqual(inputs.python_closure(self.root, target, files, focused),
                             inputs.python_closure(self.root, target, files, full))
            if name == 'test_pen':
                self.assertEqual(set(focused), {target, 'tests/shared.py', 'tests/nested.py'})
            if name == 'test_dynamic':
                self.assertEqual(inputs.python_closure(self.root, target, files, focused), set(files))
        all_keys = inputs.fingerprints(self.root, files, 'env', names)
        pen_keys = inputs.fingerprints(self.root, files, 'env', ['test_pen'])
        self.assertEqual(pen_keys, {k: v for k, v in all_keys.items() if k in pen_keys})
        self.assertEqual(set(pen_keys), {'test_pen', 'build', 'fmt', 'clippy', 'rust'})

    def test_transitive_helpers_rust_additions_removals_and_environment_invalidate(self):
        self.write('src/lib.rs', 'original')
        self.write('Cargo.lock', 'locked')
        self.write('README.md', 'explanation')
        self.write('tests/test_one.py', 'from helper import value')
        self.write('tests/helper.py', 'from nested import value')
        self.write('tests/nested.py', 'value=1')
        self.write('tests/test_two.py', 'value=1')
        names = ['test_one', 'test_two']
        def keys(env='one'):
            return inputs.fingerprints(self.root, self.files(), env, names)
        before = keys()
        self.write('tests/nested.py', 'value=2')
        after = keys()
        self.assertNotEqual(before['test_one'], after['test_one'])
        self.assertEqual(before['test_two'], after['test_two'])
        self.assertEqual(before['rust'], after['rust'])
        self.write('README.md', 'new explanation')
        self.assertEqual(after, keys())
        self.write('src/added.rs', 'new behavior')
        changed = keys()
        self.assertTrue(all(after[n] != changed[n] for n in after))
        (self.root / 'src/added.rs').unlink()
        self.assertEqual(after, keys())
        self.assertTrue(all(after[n] != keys('different-environment')[n] for n in after))
        (self.root / 'tests/nested.py').unlink()
        self.assertNotEqual(after['test_one'], keys()['test_one'])

    def test_dynamic_imports_unknown_syntax_and_literal_files_fall_back_safely(self):
        self.write('tests/test_one.py', "import importlib\nm=importlib.import_module('dynamic')")
        self.write('tests/dynamic.py', 'value=1')
        self.write('examples/input.json', '{}')
        files = self.files()
        self.assertEqual(inputs.python_closure(self.root, 'tests/test_one.py', files), set(files))
        self.write('tests/test_one.py', "path=ROOT/'examples'/'input.json'")
        self.assertIn('examples/input.json', inputs.python_closure(self.root, 'tests/test_one.py', self.files()))
        self.write('tests/test_one.py', 'invalid Python !')
        self.assertEqual(inputs.python_closure(self.root, 'tests/test_one.py', self.files()), set(self.files()))
        self.write('tools/helper.py', 'value=1')
        self.write('tests/test_one.py', 'from tools.helper import value')
        self.assertIn('tools/helper.py', inputs.python_closure(self.root, 'tests/test_one.py', self.files()))
        self.write('tests/test_one.py', 'import importlib.util\nspec=importlib.util.spec_from_file_location("helper", ROOT/"tools/helper.py")')
        closure = inputs.python_closure(self.root, 'tests/test_one.py', self.files())
        self.assertIn('tools/helper.py', closure)
        self.assertNotIn('examples/input.json', closure)
        self.write('tests/test_one.py', "files=list(store.glob('*.rgba8'))")
        self.assertEqual(inputs.python_closure(self.root, 'tests/test_one.py', self.files()), {'tests/test_one.py'})
        self.write('examples/fixture.rgba8', 'fixture')
        self.assertIn('examples/fixture.rgba8', inputs.python_closure(self.root, 'tests/test_one.py', self.files()))

    def test_examples_and_workflows_bind_their_readers_and_the_rebuilt_executable(self):
        self.write('examples/sample.py', 'from example_helper import v')
        self.write('examples/example_helper.py', 'v=1')
        self.write('tests/test_literal.py', "path=ROOT/'examples/sample.py'")
        self.write('.github/workflows/ci.yml', 'name: first')
        self.write('tests/test_script.py', "path=ROOT/'examples'/script_name")
        self.write('tests/test_ci.py', "path=ROOT/'.github/workflows/ci.yml'")
        self.write('tests/test_other.py', 'v=1')
        names = ['test_script', 'test_literal', 'test_ci', 'test_other']
        def keys():
            return inputs.fingerprints(self.root, self.files(), 'env', names)
        before = keys()
        self.write('examples/example_helper.py', 'v=2')
        example = keys()
        self.assertNotEqual(before['build'], example['build'])
        self.assertNotEqual(before['test_script'], example['test_script'])
        self.assertNotEqual(before['test_literal'], example['test_literal'])
        self.assertEqual(before['test_ci'], example['test_ci'])
        self.assertEqual(verify.test_key(before, 'test_other', 'same'),
                         verify.test_key(example, 'test_other', 'same'))
        self.assertNotEqual(verify.test_key(before, 'test_other', 'old binary'),
                            verify.test_key(example, 'test_other', 'new binary'))
        self.write('.github/workflows/ci.yml', 'name: second')
        workflow = keys()
        self.assertNotEqual(example['test_ci'], workflow['test_ci'])
        self.assertEqual(example['test_other'], workflow['test_other'])
        (self.root/'examples/sample.py').unlink()
        self.assertNotEqual(workflow['test_script'], keys()['test_script'])

    def test_generated_limits_reference_invalidates_compiled_tests(self):
        self.write('src/limits.rs', 'include_str!("../docs/LIMITS.md")')
        self.write('docs/LIMITS.md', 'original reference')
        self.write('tests/test_one.py', "reference=ROOT/'docs/LIMITS.md'")
        self.write('tests/test_two.py', 'value=1')
        names = ['test_one', 'test_two']
        before = inputs.fingerprints(self.root, self.files(), 'same', names)
        self.write('docs/LIMITS.md', 'changed reference')
        after = inputs.fingerprints(self.root, self.files(), 'same', names)
        self.assertEqual({n for n in before if before[n] != after[n]},
                         {'build', 'fmt', 'clippy', 'rust', 'test_one'})
        (self.root/'docs/LIMITS.md').unlink()
        missing = inputs.fingerprints(self.root, self.files(), 'same', names)
        self.assertNotEqual(after['rust'], missing['rust'])

    def test_embedded_guides_invalidate_build_and_engine_callers(self):
        self.write('tests/test_one.py', 'value=1')
        for guide in ('docs/SVG_EDIT_EXAMPLE.md', 'docs/PAGE_PLACEMENT_EXAMPLE.md'):
            with self.subTest(guide=guide):
                self.write(guide, 'first guide')
                before = inputs.fingerprints(self.root, self.files(), 'same', ['test_one'])
                self.write(guide, 'updated guide')
                after = inputs.fingerprints(self.root, self.files(), 'same', ['test_one'])
                self.assertEqual({name for name in before if before[name] != after[name]},
                                 {'build', 'fmt', 'clippy', 'rust', 'test_one'})

    def test_failed_deferred_and_different_inputs_never_reuse(self):
        for status in ('failed', 'deferred', 'reused'):
            self.assertFalse(verify.reusable(dict(status=status, fingerprint='same'), 'same'))
        self.assertFalse(verify.reusable(dict(status='passed', fingerprint='old'), 'new'))
        self.assertTrue(verify.reusable(dict(status='passed', fingerprint='same'), 'same'))

    def test_real_helper_boundaries_keep_report_edits_out_of_rendering_checks(self):
        root=verify.ROOT
        files=inputs.snapshot(root)
        modules=sorted(p.stem for p in (root/'tests').glob('test_*.py'))
        before=inputs.fingerprints(root,files,'fixture-environment',modules)
        changed=dict(files);changed['docs/IMPLEMENTATION.md']='original-doc-change'
        after=inputs.fingerprints(root,changed,'fixture-environment',modules)
        affected={name for name in before if before[name]!=after[name]}
        self.assertEqual(affected,{
            'test_implementation_registry','test_repo_guard','test_verification',
            'test_verification_runner','test_workload_gates','test_wide_workload_gates',
            'test_agent_benchmark','test_agent_benchmark_handoff',
            'test_agent_benchmark_photo','test_agent_benchmark_recovery','test_benchmark_recovery_external','test_benchmark_handoff_external',
            'test_benchmark_driver',  # Captures complete external trial workspaces.
            'test_receipt_recovery_models',  # Uses captured CLI traffic and the withheld creation reply.
            'test_benchmark_stores',  # Snapshots complete generated resource/receipt folders.
            'test_benchmark_icons','test_benchmark_large_layout',  # Exercise that capture lifecycle.
            'test_benchmark_svg','test_benchmark_palette','test_benchmark_flow','test_benchmark_typography','test_benchmark_mask','test_benchmark_retouch','test_benchmark_photo','test_benchmark_mixed','test_benchmark_variants','test_benchmark_screen','test_benchmark_print','test_benchmark_resources','test_benchmark_repair','test_benchmark_retry','test_benchmark_conflict',
            'test_wsl_verification',  # The WSL snapshot binds the whole candidate.
            'test_scale_workloads',  # External decoder worker identity and import discovery.
            'test_layered_native',  # Snapshots complete generated native resource folders.
            'test_benchmark_photo_large',  # Separate capture identity and generated native stores.
        })
        # The standalone artifact judges read their own task prompts and helpers.
        # A change to scoring must still run the judge and its capture tests.
        graph = inputs.dependency_graph(root, files)
        for task, regular, judge in [
                ('large_layout', 'test_benchmark_large_layout', 'test_benchmark_large_layout_judge'),
                ('screen', 'test_benchmark_screen', 'test_benchmark_screen_judge'),
                ('typography', 'test_benchmark_typography', 'test_benchmark_typography_judge'),
                ('variants', 'test_benchmark_variants', 'test_benchmark_variants_judge'),
                ('recovery', 'test_agent_benchmark_recovery', 'test_benchmark_recovery_judge')]:
            closure = inputs.python_closure(root, 'tests/' + judge + '.py', files, graph)
            self.assertIn('tools/benchmark_' + task + '.py', closure)
            self.assertNotIn('tools/benchmark_driver.py', closure)
            self.assertNotIn('docs/DEVELOPMENT_STATUS.md', closure)
            capture = inputs.python_closure(root, 'tests/' + regular + '.py', files, graph)
            self.assertIn('tools/benchmark_' + task + '.py', capture)
            self.assertIn('tools/benchmark_driver.py', capture)
        # Refactoring must still invalidate actual shared helper consumers and
        # must not weaken the conservative Rust/unknown-input boundary.
        changed=dict(files);changed['tools/workload_cases.py']='original-helper-change'
        after=inputs.fingerprints(root,changed,'fixture-environment',modules)
        for name in ['test_workload_measurement','test_native_locality','test_large_raster',
                     'test_tiled_filters','test_tiled_effects','test_native_retouch']:
            self.assertNotEqual(before[name],after[name],name)
        changed=dict(files);changed['tests/test_affine_inverse_cli.py']='original-evidence-change'
        after=inputs.fingerprints(root,changed,'fixture-environment',modules)
        self.assertNotEqual(before['test_implementation_registry'],after['test_implementation_registry'])
        changed=dict(files);changed['src/geometry.rs']='original-engine-change'
        after=inputs.fingerprints(root,changed,'fixture-environment',modules)
        self.assertTrue(all(before[name]!=after[name] for name in before))

    def test_default_workers_respect_host_and_explicit_selection(self):
        for platform, cpus, quick, thorough in (
                ('win32', 32, 6, 4), ('win32', 12, 6, 4), ('win32', 8, 4, 4),
                ('win32', 2, 2, 2), ('linux', 16, 4, 4), ('darwin', None, 2, 2)):
            with self.subTest(platform=platform, cpus=cpus), patch.object(sys, 'platform', platform), \
                    patch.object(os, 'process_cpu_count', return_value=cpus, create=True):
                self.assertEqual(verify.parse_args([]).jobs, quick)
                self.assertEqual(verify.parse_args(['--thorough']).jobs, thorough)
                self.assertEqual(verify.parse_args(['--jobs', '1']).jobs, 1)
                self.assertEqual(verify.parse_args(['--thorough', '--jobs', '8']).jobs, 8)

    def test_selection_errors_thorough_conflicts_and_zero_test_runs_fail(self):
        with redirect_stderr(io.StringIO()):
            for args in (['--thorough', '--only', 'test_one'], ['--thorough', '--rust', 'missing'],
                         ['--thorough', '--rust-lib', 'unit'], ['--last-failed', '--rust-lib', 'unit'],
                         ['--rust-lib', 'unit', '--rust', 'unit'], ['--rust-lib=--help'], ['--rust-lib', ''],
                         ['--budget', 'nan'], ['--budget', '0'], ['--last-failed', '--only', 'test_one']):
                with self.assertRaises(SystemExit): verify.parse_args(args)
        args = verify.parse_args(['--only', 'test_typo'])
        with self.assertRaises(ValueError): verify.select(args, ['test_one'], {})
        selected = verify.select(verify.parse_args(['--last-failed']), ['test_one', 'test_two'],
                                 dict(test_one=dict(status='failed'), test_two=dict(status='deferred')))
        self.assertEqual(selected, {'test_one'})
        base = dict(status='passed', output='', seconds=0, exit_code=0)
        for output in ('', 'Ran 0 tests in 0.0s\nOK', 'Ran 2 tests in 0.0s\nOK'):
            self.assertEqual(verify.checked_result(dict(base, output=output), expected=1)['status'], 'failed')
        self.assertEqual(verify.checked_result(dict(base, output='test result: ok. 0 passed;'), rust=True)['status'], 'failed')
        self.assertEqual(verify.checked_result(dict(base, output='Ran 1 test in 0.0s\nOK'), expected=1)['tests'], 1)

    def test_timeout_stops_owned_descendants_and_retains_failure_output(self):
        heartbeat = self.root / 'heartbeat.txt'
        child = self.write('child.py', "import sys,time\nwith open(sys.argv[1],'ab',buffering=0) as f:\n while True:\n  f.write(b'.')\n  time.sleep(.02)\n")
        parent = self.write('parent.py', "import subprocess,sys,time\nsubprocess.Popen([sys.executable,'-S',sys.argv[1],sys.argv[2]])\nprint('owned-start',flush=True)\ntime.sleep(60)\n")
        real_wait = subprocess.Popen.wait
        armed_at = None
        def wait_after_first_heartbeat(owned, timeout=None):
            nonlocal armed_at
            if armed_at is None and timeout is not None:
                setup_deadline = time.monotonic() + 10
                while not heartbeat.exists() and owned.poll() is None and time.monotonic() < setup_deadline:
                    time.sleep(.01)
                armed_at = time.monotonic()
            return real_wait(owned, timeout=timeout)

        # An actual timeout must terminate a live descendant. Startup of the
        # fixture can take longer than that timeout on a loaded worker.
        with patch.object(subprocess.Popen, 'wait', wait_after_first_heartbeat):
            row = process.run([sys.executable, '-S', str(parent), str(child), str(heartbeat)], self.root,
                              timeout=.25, observe_memory=True)
        self.assertEqual(row['status'], 'deferred')
        self.assertIn('owned-start', row['output'])
        self.assertIsNotNone(armed_at)
        self.assertLess(time.monotonic() - armed_at, 5)
        before = heartbeat.read_bytes()
        self.assertTrue(before)
        time.sleep(.15)
        self.assertEqual(heartbeat.read_bytes(), before)
        self.assertEqual(row['memory']['available'], os.name == 'nt', row['memory'])
        # The ordinary entry point also enforces its deadline during startup.
        started = time.monotonic()
        unarmed = process.run([sys.executable, '-S', '-c', 'import time; time.sleep(60)'], self.root, timeout=.25)
        self.assertEqual(unarmed['status'], 'deferred')
        self.assertLess(time.monotonic() - started, 5)
        failed = process.run([sys.executable, '-S', '-c', "print('test-error');raise SystemExit(7)"],
                             self.root, timeout=20)
        self.assertEqual((failed['status'], failed['exit_code']), ('failed', 7))
        self.assertIn('test-error', failed['output'])
        self.assertNotIn('memory', failed)

    def test_darwin_group_probe_denied_with_live_then_zombie_members(self):
        tables = [b' 89 Z\n 89 S+\n 12 R\n', b' 89 Z+\n 12 R\n']
        with (patch.object(process.sys, 'platform', 'darwin'),
              patch.object(process.os, 'killpg', side_effect=PermissionError, create=True),
              patch.object(process.subprocess, 'check_output', side_effect=tables) as ps):
            process.wait_for_group_exit(89)
            self.assertEqual(ps.call_count, 2)

    @unittest.skipUnless(sys.platform.startswith('linux') or sys.platform == 'darwin', 'POSIX process-group states')
    def test_group_cleanup_waits_for_live_members_and_accepts_unreaped_exit(self):
        with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.buffer.read(1)'],
                              start_new_session=True, stdin=subprocess.PIPE) as child:
            with ThreadPoolExecutor(max_workers=1) as pool:
                done = pool.submit(process.wait_for_group_exit, child.pid)
                try:
                    with self.assertRaises(FutureTimeout):
                        done.result(timeout=.1)
                finally:
                    child.stdin.close()
                # Do not reap the child until the group wait has returned.
                done.result(timeout=2)

    def test_python_workload_runs_its_site_startup_once(self):
        self.write('sitecustomize.py',
                   "import os\nwith open('started.txt', 'a') as f: print(os.getpid(), file=f)\n")
        env = dict(os.environ, PYTHONPATH=str(self.root))
        row = process.run([sys.executable, '-c', 'import os; print(os.getpid())'],
                          self.root, timeout=20, env=env)
        self.assertEqual(row['status'], 'passed', row)
        self.assertEqual((self.root / 'started.txt').read_text().splitlines(),
                         [row['output'].strip()])

    def test_optional_memory_distinguishes_unavailable_from_zero_and_preserves_default_results(self):
        command = [sys.executable, '-S', '-c', "print('completed')"]
        ordinary = process.run(command, self.root, timeout=5)
        self.assertEqual(set(ordinary), {'status','seconds','output','exit_code'})
        observed = process.run(command, self.root, timeout=5, observe_memory=True)
        self.assertEqual(observed['status'], 'passed')
        memory = observed['memory']
        self.assertEqual(memory['scope'], process.MEMORY_SCOPE)
        self.assertEqual(memory['available'], os.name == 'nt')
        if os.name == 'nt':
            self.assertEqual(memory['method'], process.MEMORY_METHOD)
            self.assertGreater(memory['peak_process_commit_bytes'], 0)
            self.assertGreater(memory['peak_job_commit_bytes'], 0)
        else:
            self.assertIsNone(memory['peak_process_commit_bytes'])
            self.assertIsNone(memory['peak_job_commit_bytes'])
            self.assertIn('unavailable', memory['reason'])
        deferred = process.run(command, self.root, timeout=0, observe_memory=True)
        self.assertEqual(deferred['status'], 'deferred')
        self.assertFalse(deferred['memory']['available'])
        self.assertIsNone(deferred['memory']['peak_process_commit_bytes'])

    @unittest.skipUnless(os.name == 'nt', 'Windows Job Object commit-memory counters')
    def test_job_memory_retains_short_lived_descendant_peaks_on_success_and_failure(self):
        child = self.write('allocate.py', "data=bytearray(64*1024*1024)\nfor i in range(0,len(data),4096): data[i]=1\nprint('allocated',len(data),flush=True)\n")
        parent = self.write('parent.py', 'import subprocess,sys\nsubprocess.run([sys.executable,sys.argv[1]],check=True)\nprint("child-exited",flush=True)\nraise SystemExit(int(sys.argv[2]))\n')
        for code in (0,7):
            with self.subTest(code=code):
                row = process.run([sys.executable,str(parent),str(child),str(code)], self.root,
                                  timeout=10, observe_memory=True)
                self.assertEqual(row['exit_code'], code)
                self.assertEqual(row['status'], 'passed' if code==0 else 'failed')
                self.assertIn('child-exited', row['output'])
                self.assertTrue(row['memory']['available'], row)
                self.assertGreaterEqual(row['memory']['peak_process_commit_bytes'], 64*1024*1024)
                self.assertGreaterEqual(row['memory']['peak_job_commit_bytes'], 64*1024*1024)

    @unittest.skipUnless(os.name == 'nt', 'Windows Job Object commit-memory counters')
    def test_job_memory_query_failure_and_incomplete_cleanup_are_explicit(self):
        job = process.WindowsJob()
        try:
            empty = job.memory()
            self.assertFalse(empty['available'])
            self.assertIsNone(empty['peak_process_commit_bytes'])
            with patch.object(job.api, 'QueryInformationJobObject', return_value=False):
                failed = job.memory()
                self.assertFalse(failed['available'])
                self.assertIn('query failed', failed['reason'])
                incomplete = job.close(observe_memory=True)
                self.assertFalse(incomplete['available'])
                self.assertIn('cleanup', incomplete['reason'])
            self.assertIsNone(job.handle)
        finally:
            job.close()

    def test_explicit_platform_skips_are_not_counted_as_executed_tests(self):
        output = "test_job ... skipped 'Engine capabilities.jobs.supported_here is false'\nRan 2 tests in 0.1s\nOK (skipped=1)\n"
        row = verify.checked_result(dict(status='passed', output=output), expected=2)
        self.assertEqual(row['tests'], 2)
        self.assertEqual(row['skipped'], 1)
        self.assertEqual(row['skip_reasons'], ["'Engine capabilities.jobs.supported_here is false'"])
        windows = verify.checked_result(dict(status='passed', output=output.replace('\n', '\r\n')), expected=2)
        self.assertEqual(windows['skipped'], 1)
        self.assertEqual(windows['skip_reasons'], row['skip_reasons'])
        broken = verify.checked_result(dict(status='passed', output=output.replace('skipped=1', 'skipped=3')), expected=2)
        self.assertEqual(broken['status'], 'failed')

    def test_normal_completion_also_stops_owned_background_workers(self):
        child = self.write('child.py', 'import time\ntime.sleep(60)\n')
        parent = self.write('parent.py', "import subprocess,sys\nsubprocess.Popen([sys.executable,'-S',sys.argv[1]])\n")
        row = process.run([sys.executable, '-S', str(parent), str(child)], self.root, timeout=3)
        self.assertEqual(row['status'], 'passed')
        self.assertLess(row['seconds'], 3)

    @unittest.skipUnless(os.name == 'nt', 'Windows terminated-process directory handles')
    def test_timeout_releases_descendant_working_directories_before_returning(self):
        command = "import subprocess,sys,time;[subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']) for _ in range(3)];time.sleep(60)"
        for index in range(8):
            directory = self.root / ('cancelled-' + str(index)); directory.mkdir()
            row = process.run([sys.executable, '-c', command], directory, timeout=.2, observe_memory=True)
            self.assertEqual(row['status'], 'deferred')
            self.assertTrue(row['memory']['available'], row)
            directory.rmdir()  # No retry or grace sleep may hide an owned handle leak.

    def test_scheduler_does_not_launch_pending_checks_after_deadline(self):
        with redirect_stdout(io.StringIO()):
            result = verify.schedule(['one', 'two'], lambda n: self.fail(n), 2, time.monotonic() - 1, {}, set())
        self.assertEqual({v['status'] for v in result.values()}, {'deferred'})

    def test_quick_window_reports_failures_and_edited_fixtures_before_unrelated_work(self):
        previous = dict(test_long=dict(status='passed', seconds=100),
                        test_edited=dict(status='passed', seconds=9),
                        test_retry=dict(status='failed', duration_hint_seconds=3))
        for deadline, expected in (
            (214, ['test_retry', 'test_edited']),
            (None, ['test_long', 'test_edited', 'test_retry']),
        ):
            with self.subTest(deadline=deadline):
                clock = [100]
                launched = []
                def worker(name):
                    launched.append(name)
                    seconds = verify.duration_hint(previous[name])
                    clock[0] += seconds
                    return dict(status='passed', seconds=seconds)
                with patch.object(verify.time, 'monotonic', side_effect=lambda: clock[0]), redirect_stdout(io.StringIO()):
                    rows = verify.schedule(previous, worker, 1, deadline, previous, {'tests/test_edited.py'})
                self.assertEqual(launched, expected)
                self.assertTrue(all(rows[name]['status'] == 'passed' for name in expected))
                if deadline is not None:
                    self.assertEqual(rows['test_long']['status'], 'deferred')

    def test_measured_functions_prioritize_only_matching_current_source_ranges(self):
        source = self.write('src/brush.rs', 'before\nfirst\nmid\nsecond\nend\n')
        original = source.read_text()
        digest = verify.file_hash(source)
        name = 'src/brush.rs'
        record = dict(sources={name: dict(digest=digest, text=original,
                                          spans=[[2, 2, ['test_first']], [4, 4, ['test_second']]])})
        with gzip.open(self.root / impact.MAP, 'wt', encoding='utf-8') as stream:
            json.dump(record, stream)
        def matches():
            return impact.likely_modules(self.root, self.root, {name: verify.file_hash(source) or '<missing>'})
        self.assertEqual(matches(), {})
        source.write_text(original.replace('second', 'corrected'))
        self.assertEqual(matches(), {'test_second': [name]})
        source.write_text(original.replace('first', 'inserted\nfirst'))
        self.assertEqual(matches(), {'test_first': [name]})
        source.unlink()
        self.assertEqual(matches(), {'test_first': [name], 'test_second': [name]})
        self.assertEqual(impact.likely_modules(self.root, self.root, {}), matches())
        (self.root / impact.MAP).write_bytes(b'incomplete')
        self.assertEqual(matches(), {})

    def test_source_coverage_reorders_quick_work_without_dropping_any_checks(self):
        previous = {name: dict(status='passed', seconds=seconds) for name, seconds in
                    [('test_other', 20), ('test_hit', 5), ('test_edited', 4), ('test_retry', 3)]}
        previous['test_retry'].update(status='failed', duration_hint_seconds=3)
        def order(deadline):
            launched = []
            def worker(name):
                launched.append(name)
                return dict(status='passed', seconds=1)
            with redirect_stdout(io.StringIO()):
                rows = verify.schedule(previous, worker, 1, deadline, previous, {'tests/test_edited.py'}, {'test_hit'})
            self.assertEqual(set(rows), set(previous))
            return launched
        self.assertEqual(order(time.monotonic() + 100), ['test_retry', 'test_edited', 'test_hit', 'test_other'])
        self.assertEqual(order(None), ['test_other', 'test_hit', 'test_edited', 'test_retry'])

    def test_scheduler_skips_known_overrun_but_runs_fitting_and_unknown_checks(self):
        launched = []
        def worker(name):
            launched.append(name)
            return dict(status='passed', seconds=1)
        previous = dict(long=dict(status='passed', seconds=10),
                        short=dict(status='passed', seconds=2))
        with patch.object(verify.time, 'monotonic', return_value=100), redirect_stdout(io.StringIO()):
            rows = verify.schedule(['long', 'short', 'unknown'], worker, 2, 110, previous, set())
        self.assertCountEqual(launched, ['short', 'unknown'])
        self.assertEqual(rows['long']['status'], 'deferred')
        self.assertEqual(rows['long']['seconds'], 0)
        self.assertEqual(rows['long']['remaining_seconds'], 10)
        self.assertIn('10% reserve', rows['long']['reason'])
        # Thorough mode runs everything, regardless of the saved estimate.
        launched.clear()
        with redirect_stdout(io.StringIO()):
            rows = verify.schedule(['long', 'short', 'unknown'], worker, 2, None, previous, set())
        self.assertCountEqual(launched, ['long', 'short', 'unknown'])
        self.assertTrue(all(row['status'] == 'passed' for row in rows.values()))

    def test_scheduler_rechecks_remaining_budget_after_a_worker_finishes(self):
        now = [100]
        launched = []
        def worker(name):
            launched.append(name)
            now[0] += 6 if name == 'first' else 1
            return dict(status='passed', seconds=1)
        previous = {name: dict(status='passed', seconds=seconds)
                    for name, seconds in [('first', 6), ('second', 5), ('short', 1)]}
        with patch.object(verify.time, 'monotonic', side_effect=lambda: now[0]), redirect_stdout(io.StringIO()):
            rows = verify.schedule(previous, worker, 1, 110, previous, set())
        self.assertEqual(launched, ['first', 'short'])
        self.assertEqual(rows['second']['remaining_seconds'], 4)
        self.assertEqual(rows['second']['status'], 'deferred')

    def test_lone_remaining_check_can_use_its_whole_quick_window(self):
        previous = {'screen': dict(status='deferred', seconds=0, duration_hint_seconds=153)}
        for remaining, should_launch in ((167, True), (152, False)):
            with self.subTest(remaining=remaining):
                launched = []
                def worker(name):
                    launched.append(name)
                    return dict(status='passed', seconds=153)
                with patch.object(verify.time, 'monotonic', return_value=100), redirect_stdout(io.StringIO()):
                    rows = verify.schedule(['screen'], worker, 4, 100 + remaining, previous, set())
                self.assertEqual(launched, ['screen'] if should_launch else [])
                self.assertEqual(rows['screen']['status'], 'passed' if should_launch else 'deferred')

    def test_duration_evidence_survives_deferral_and_failure_without_becoming_a_pass(self):
        previous = dict(status='passed', seconds=100)
        for status, seconds, expected in [('deferred', 0, 100), ('deferred', 120, 120), ('failed', 1, 120)]:
            row = dict(status=status, seconds=seconds)
            verify.retain_duration(row, previous)
            self.assertEqual(verify.duration_hint(row), expected)
            self.assertEqual(row['status'], status)
            previous = row
        fresh = dict(status='passed', seconds=5)
        verify.retain_duration(fresh, previous)
        self.assertEqual(verify.duration_hint(fresh), 5)
        self.assertIsNone(verify.duration_hint(dict(status='failed', seconds=1)))
        for invalid in [None, -1, 0, True, '120', float('nan'), float('inf')]:
            self.assertIsNone(verify.duration_hint(dict(status='passed', seconds=invalid)))

    def test_checkout_lease_blocks_second_verifier_and_releases(self):
        path = self.root / 'lease'
        lease = verify.Lease(path)
        try:
            with self.assertRaises(RuntimeError): verify.Lease(path)
        finally:
            lease.close()
        again = verify.Lease(path)
        again.close()

    def mini_run(self, args, fake, state, stdout=None, deadline=None):
        def launch(argv, root, timeout, env, *, separate_stderr):
            self.assertEqual(separate_stderr, '-m' in argv or 'tools/verify_case.py' in argv)
            return fake(argv, root, timeout, env)

        with patch.object(verify, 'ROOT', self.root), patch.object(verify, 'EXE', self.root/'engine.exe'), \
             patch.object(verify, 'environment_identity', return_value='test-environment'), \
             patch.object(verify, 'snapshot', side_effect=lambda r: {p:v for p,v in self.files().items() if not p.startswith('state/')}), \
             patch.object(verify, 'python_counts', return_value={'test_one': 1, 'test_two': 1}), \
             patch.object(verify, 'run', side_effect=launch), redirect_stdout(stdout if stdout is not None else io.StringIO()):
            started = time.monotonic()
            return verify.verify(verify.parse_args(args), state, started, deadline)

    def test_shell_call_ids_leave_child_inputs_and_cache_keys_identical(self):
        def observe(*args):
            values = subprocess.check_output(
                [sys.executable, '-c', 'import os,json; print(json.dumps([os.getenv("CODEX_TOOL_CALL_ID"),os.getenv("INKBOLT_TEST_INPUT")]))'],
                text=True)
            self.assertEqual(json.loads(values), [None, os.environ['INKBOLT_TEST_INPUT']])
            with patch.object(inputs.subprocess, 'check_output', return_value=b'fixture toolchain'):
                return inputs.environment_identity(self.root)
        keys = []
        with patch.object(verify, 'state_directory', return_value=self.root/'state'), patch.object(verify, 'verify', side_effect=observe):
            for call_id, setting in [('first', 'a'), ('second', 'a'), ('third', 'b')]:
                with patch.dict(os.environ, CODEX_TOOL_CALL_ID=call_id, INKBOLT_TEST_INPUT=setting):
                    keys.append(verify.execute(verify.parse_args(['--list'])))
                    self.assertEqual(os.environ['CODEX_TOOL_CALL_ID'], call_id)
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], keys[2])

    def test_python_case_cache_and_retry_keep_module_evidence_separate(self):
        for name in ('one', 'two'):
            self.write(f'tests/test_{name}.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state = self.root / 'state'
        state.mkdir()
        case = 'test_one.Drawing.test_cut'
        bad = set()
        def fake(argv, *args):
            name = ''
            if 'tools/verify_case.py' in argv:
                name = argv[-1]
            elif '-p' in argv:
                name = argv[argv.index('-p') + 1][:-3]
            failed = name in bad
            return dict(status='failed' if failed else 'passed', exit_code=int(failed),
                        seconds=.01, output='Ran 1 test in 0.01s\nOK\n')
        def run(args, code=0):
            self.assertEqual(self.mini_run(args, fake, state), code)
            saved = verify.load_state(state / 'state.json')
            return saved['checks'], json.loads(Path(saved['latest_report']).read_bytes())

        history, report = run(['--only', case])
        self.assertEqual(report['python_tests_executed'], 1)
        self.assertIn('test_one', report['outside_scope'])
        self.assertNotIn('test_one', history)
        _, report = run(['--only', case])
        self.assertEqual(report['checks'][case]['status'], 'reused')
        history, report = run(['--only', 'test_one'])
        self.assertEqual(report['checks']['test_one']['status'], 'passed')
        bad.add(case)
        history, _ = run(['--only', case, '--force'], 1)
        self.assertNotIn('test_one', history)
        _, report = run(['--last-failed'], 1)
        self.assertEqual(report['failed'], [case])
        history, report = run(['--only', 'test_one'])
        self.assertEqual(report['superseded_python_cases'], [case])
        self.assertEqual(history[case]['superseded_by']['check'], 'test_one')
        self.assertEqual(history[case]['status'], 'superseded')
        bad.clear()
        run(['--only', case])
        bad.add('test_one')
        history, _ = run(['--only', 'test_one', '--force'], 1)
        self.assertNotIn(case, history)
        history, report = run(['--only', case])
        self.assertEqual(report['checks'][case]['status'], 'passed')
        self.assertEqual(history['test_one']['status'], 'failed')

    def test_retry_after_failed_build_runs_the_blocked_focused_checks(self):
        for name in ('one', 'two'):
            self.write(f'tests/test_{name}.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state = self.root/'state'
        state.mkdir()
        case = 'test_one.Drawing.test_cut'
        fail_build = True
        def fake(argv, *args):
            if argv[:2] == ['cargo', 'build'] and fail_build:
                return dict(status='failed', seconds=.01, exit_code=1, output='compile failed')
            output = ('test result: ok. 1 passed; 0 failed\n' if argv[:2] == ['cargo', 'test']
                      else 'Ran 1 test in 0.01s\nOK\n')
            return dict(status='passed', seconds=.01, exit_code=0, output=output)
        def report():
            return json.loads(Path(verify.load_state(state/'state.json')['latest_report']).read_bytes())
        self.assertEqual(self.mini_run(['--only', case, '--rust-lib', 'edges'], fake, state), 1)
        self.assertEqual(set(report()['checks']['build']['blocked_tests']), {case, 'rust-lib:edges'})
        self.assertEqual(self.mini_run(['--last-failed'], fake, state), 1)
        fail_build = False
        self.assertEqual(self.mini_run(['--last-failed'], fake, state), 0)
        repaired = report()
        self.assertEqual(repaired['checks'][case]['status'], 'passed')
        self.assertEqual(repaired['checks']['rust-lib:edges']['tests'], 1)
        self.assertIn('test_two', repaired['outside_scope'])
        self.assertEqual(repaired['deferred'], [])

    def test_forecast_deferral_keeps_unresolved_failure_and_force_refreshes_timing(self):
        for name in ('one', 'two'): self.write(f'tests/test_{name}.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state = self.root/'state'; state.mkdir()
        commands = []
        def fake(argv, *args):
            commands.append(argv)
            return dict(status='passed', seconds=.01, exit_code=0,
                        output='Ran 1 test in 0.01s\nOK\n')
        self.assertEqual(self.mini_run(['--only', 'test_two'], fake, state), 0)
        saved = verify.load_state(state/'state.json')
        saved['checks']['test_two'].update(status='failed', seconds=.01, duration_hint_seconds=100)
        (state/'state.json').write_text(json.dumps(saved), encoding='utf-8')
        commands.clear()
        self.assertEqual(self.mini_run(['--last-failed'], fake, state, deadline=time.monotonic()+30), 2)
        self.assertEqual(len(commands), 1)  # Only the mandatory guard ran.
        saved = verify.load_state(state/'state.json')
        report = json.loads(Path(saved['latest_report']).read_text(encoding='utf-8'))
        self.assertEqual(report['deferred'], ['test_two'])
        self.assertEqual(saved['checks']['test_two']['status'], 'failed')
        self.assertEqual(saved['checks']['test_two']['duration_hint_seconds'], 100)
        commands.clear()
        self.assertEqual(self.mini_run(['--last-failed', '--force'], fake, state, deadline=time.monotonic()+30), 0)
        saved = verify.load_state(state/'state.json')
        self.assertEqual(saved['checks']['test_two']['status'], 'passed')
        self.assertEqual(saved['checks']['test_two']['duration_hint_seconds'], .01)
        self.assertEqual(sum('test_two.py' in command for command in commands), 1)

    def test_unlaunched_check_retains_only_the_original_inputs_pass(self):
        self.write('engine.exe', 'test-binary')
        self.write('tests/test_two.py', 'value=1')
        state = self.root / 'state'
        state.mkdir()
        launches = []
        def fake(argv, *args):
            if 'test_two.py' in argv:
                launches.append(argv)
            return dict(status='passed', seconds=90 if 'test_two.py' in argv else .01,
                        exit_code=0, output='Ran 1 test in 0.01s\nOK\n')
        args = ['--only', 'test_two']
        self.assertEqual(self.mini_run(args, fake, state), 0)
        original = verify.load_state(state/'state.json')['checks']['test_two']
        self.write('tests/test_two.py', 'value=2')
        for _ in range(2):
            self.assertEqual(self.mini_run(args, fake, state, deadline=time.monotonic()+10), 2)
            saved = verify.load_state(state/'state.json')
            report = json.loads(Path(saved['latest_report']).read_text(encoding='utf-8'))
            self.assertEqual(report['deferred'], ['test_two'])
            self.assertEqual(saved['checks']['test_two'], original)
        self.write('tests/test_two.py', 'value=1')
        self.assertEqual(self.mini_run(args, fake, state), 0)
        self.assertEqual(len(launches), 1)
        self.write('tests/test_two.py', 'value=2')
        self.assertEqual(self.mini_run(args, fake, state), 0)
        self.assertEqual(len(launches), 2)

    def test_interrupted_execution_and_unverified_binary_cannot_reuse_a_pass(self):
        self.write('engine.exe', 'original')
        self.write('tests/test_two.py', 'value=1')
        state = self.root / 'state'
        state.mkdir()
        calls = []
        interrupt = None
        def fake(argv, *args):
            calls.append(argv)
            if interrupt and interrupt in argv:
                return dict(status='deferred', seconds=.1, exit_code=None, output='')
            return dict(status='passed', seconds=.01, exit_code=0, output='Ran 1 test in 0.01s\nOK\n')
        args = ['--only', 'test_two']
        self.assertEqual(self.mini_run(args, fake, state), 0)
        original = verify.load_state(state/'state.json')['executable']
        interrupt = 'test_two.py'
        self.assertEqual(self.mini_run(args+['--force'], fake, state), 2)
        self.assertEqual(verify.load_state(state/'state.json')['checks']['test_two']['status'], 'deferred')
        interrupt = None
        calls.clear()
        self.assertEqual(self.mini_run(args, fake, state), 0)
        self.assertTrue(any('test_two.py' in argv for argv in calls))
        self.write('engine.exe', 'replacement')
        self.assertEqual(self.mini_run(args, fake, state, deadline=time.monotonic()-1), 2)
        self.assertEqual(verify.load_state(state/'state.json')['executable'], original)
        calls.clear()
        self.assertEqual(self.mini_run(args, fake, state), 0)
        self.assertIn(['cargo','build','--locked'], calls)

    def test_public_guard_is_reported_and_cannot_satisfy_next_private_run(self):
        self.write('tests/test_one.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state = self.root/'state'; state.mkdir()
        commands = []
        def fake(argv, *args):
            commands.append(argv)
            private = 'tools/check_repo.py' in argv and '--public' not in argv
            return dict(status='failed' if private else 'passed', seconds=.01,
                        exit_code=int(private), output='Missing private policy' if private else 'Ran 1 test in 0.01s\nOK\n')
        self.assertEqual(self.mini_run(['--public','--only','test_one'], fake, state), 0)
        saved = verify.load_state(state/'state.json')
        report = json.loads(Path(saved['latest_report']).read_text(encoding='utf-8'))
        self.assertEqual(report['repository_guard'], dict(mode='public_structural', private_policy='not_evaluated'))
        self.assertIn('--public', report['checks']['guard']['command'])
        commands.clear()
        self.assertEqual(self.mini_run(['--only','test_one'], fake, state), 1)
        self.assertEqual(commands, [verify.PY+['tools/check_repo.py']])
        saved = verify.load_state(state/'state.json')
        report = json.loads(Path(saved['latest_report']).read_text(encoding='utf-8'))
        self.assertEqual(report['repository_guard'], dict(mode='private', private_policy='required'))
        self.assertEqual(report['failed'], ['guard'])
        self.assertEqual(report['deferred'], ['build','clippy','fmt','test_one'])

    def test_unicode_failure_on_legacy_pipe_keeps_exact_log_report_and_retry(self):
        for name in ('one', 'two'):self.write(f'tests/test_{name}.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state=self.root/'state';state.mkdir()
        failed=[True];commands=[];text='Original fixture \u0394 \U0001f3a8 failed'
        def fake(argv,*args):
            commands.append(argv)
            output='test result: ok. 2 passed; 0 failed;' if argv[:2]==['cargo','test'] else 'Ran 1 test in 0.01s\nOK\n'
            bad=failed[0] and 'test_two.py' in argv
            return dict(status='failed' if bad else 'passed',seconds=.01,exit_code=int(bad),output=text if bad else output)
        buffer=io.BytesIO();stream=io.TextIOWrapper(buffer,encoding='cp1252',errors='strict')
        self.addCleanup(stream.close)
        self.assertEqual(self.mini_run([],fake,state,stream),1)
        stream.flush();console=buffer.getvalue().decode('cp1252')
        self.assertIn('\\u0394 \\U0001f3a8',console)
        saved=verify.load_state(state/'state.json');report=json.loads(Path(saved['latest_report']).read_text())
        self.assertEqual(report['failed'],['test_two'])
        self.assertEqual(Path(report['checks']['test_two']['log']).read_text(encoding='utf-8'),text)
        self.assertEqual(saved['checks']['test_two']['status'],'failed')
        failed[0]=False;commands.clear()
        self.assertEqual(self.mini_run(['--last-failed'],fake,state,stream),0)
        self.assertEqual(len(commands),2)

    def test_resume_failure_selection_and_thorough_never_reuse(self):
        self.write('tests/test_one.py', 'value=1')
        self.write('tests/test_two.py', 'value=2')
        self.write('src/lib.rs', 'original')
        self.write('engine.exe', 'test-binary')
        state = self.root / 'state'; state.mkdir()
        commands = []
        fail = [True]
        def fake(argv, *a):
            commands.append(argv)
            output = 'Ran 1 test in 0.01s\nOK\n'
            if argv[:2] == ['cargo', 'test']: output = 'test result: ok. 2 passed; 0 failed;'
            status = 'failed' if 'test_two.py' in argv and fail[0] else 'passed'
            return dict(status=status, seconds=.01, output=output, exit_code=int(status == 'failed'))
        self.assertEqual(self.mini_run([], fake, state), 1)
        fail[0] = False; commands.clear()
        self.assertEqual(self.mini_run(['--last-failed'], fake, state), 0)
        self.assertEqual(len(commands), 2)  # guard + failed module, no Rust rerun
        commands.clear()
        self.assertEqual(self.mini_run([], fake, state), 0)
        self.assertEqual(len(commands), 1)  # guard always runs
        commands.clear()
        self.assertEqual(self.mini_run(['--thorough'], fake, state), 0)
        self.assertEqual(len(commands), 7)
        record = json.loads(Path(verify.load_state(state/'state.json')['latest_report']).read_text())
        self.assertTrue(record['complete_suite'])
        self.assertTrue(all(r['status'] == 'passed' for r in record['checks'].values()))

    def test_library_rust_filter_limits_cargo_target_and_retains_scope_on_retries(self):
        self.write('tests/test_one.py', 'value=1')
        self.write('src/lib.rs', 'original')
        self.write('engine.exe', 'test-binary')
        state = self.root / 'state'
        state.mkdir()
        launched = []
        def fake(argv, *args):
            if argv[:2] == ['cargo', 'test']:
                launched.append(argv)
                # Only an integration test matches the second filter.
                count = int(argv[-1] != 'integration_only' or '--lib' not in argv)
                output = f'test result: ok. {count} passed; 0 failed;'
            else:
                output = 'Ran 1 test in 0.01s\nOK\n'
            return dict(status='passed', seconds=.01, exit_code=0, output=output)
        library = ['cargo', 'test', '--locked', '--lib']
        all_targets = ['cargo', 'test', '--locked']
        for flag, prefix in [('--rust-lib', library), ('--rust', all_targets)]:
            self.assertEqual(self.mini_run([flag, 'module::unit', '--only', 'test_one'], fake, state), 0)
            self.assertEqual(launched.pop(), prefix + ['module::unit'])
            self.assertEqual(self.mini_run([flag, 'module::unit'], fake, state), 0)
            self.assertEqual(launched, [])
        self.assertEqual(self.mini_run(['--rust-lib', 'integration_only'], fake, state), 1)
        self.assertEqual(self.mini_run(['--rust', 'integration_only'], fake, state), 0)
        self.assertEqual(self.mini_run(['--last-failed'], fake, state), 1)
        self.assertEqual(launched[-1], library + ['integration_only'])
        self.assertEqual(self.mini_run(['--thorough'], fake, state), 0)
        report = json.loads(Path(verify.load_state(state/'state.json')['latest_report']).read_text())
        self.assertEqual(report['superseded_rust_filters'], ['rust-lib:integration_only'])
        self.assertEqual(launched[-1], all_targets)

    def test_fresh_unfiltered_rust_pass_retires_stale_retry_filters_without_claiming_they_passed(self):
        for name in ('one', 'two'): self.write(f'tests/test_{name}.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state=self.root/'state';state.mkdir()
        commands=[];python_fails=[True]
        def fake(argv,*args):
            commands.append(argv)
            rust=argv[:2]==['cargo','test']
            count=0 if rust and 'obsolete-filter' in argv else 2
            output=f'test result: ok. {count} passed; 0 failed;' if rust else 'Ran 1 test in 0.01s\nOK\n'
            bad=python_fails[0] and 'test_two.py' in argv
            return dict(status='failed' if bad else 'passed',seconds=.01,exit_code=int(bad),output=output)
        self.assertEqual(self.mini_run(['--rust','obsolete-filter'],fake,state),1)
        old=verify.load_state(state/'state.json')['checks']['rust:obsolete-filter']
        self.assertEqual(old['reason'],'No passing Rust test evidence')
        self.assertEqual(self.mini_run([],fake,state),1)  # Rust passes; independent Python failure remains.
        saved=verify.load_state(state/'state.json')
        retired=saved['checks']['rust:obsolete-filter']
        self.assertEqual(retired['status'],'superseded')
        self.assertEqual(retired['previous_status'],'failed')
        self.assertEqual(retired['log'],old['log'])
        self.assertTrue(Path(retired['log']).exists())
        self.assertFalse(verify.reusable(retired,retired['fingerprint']))
        self.assertEqual(retired['superseded_by']['log'],saved['checks']['rust']['log'])
        report=json.loads(Path(saved['latest_report']).read_text())
        self.assertEqual(report['superseded_rust_filters'],['rust:obsolete-filter'])
        self.assertEqual(report['failed'],['test_two'])
        python_fails[0]=False;commands.clear()
        self.assertEqual(self.mini_run(['--last-failed'],fake,state),0)
        self.assertFalse(any(command[:2]==['cargo','test'] for command in commands))
        self.assertTrue(any('test_two.py' in command for command in commands))

    def test_failed_partial_or_simultaneous_rust_checks_cannot_retire_a_failed_filter(self):
        self.write('tests/test_one.py','value=1');self.write('engine.exe','test-binary')
        state=self.root/'state';state.mkdir()
        fail_full=[True]
        def fake(argv,*args):
            rust=argv[:2]==['cargo','test']
            missing=rust and 'obsolete-filter' in argv
            bad=rust and len(argv)==3 and fail_full[0]
            output=f'test result: ok. {0 if missing else 2} passed; 0 failed;' if rust else 'Ran 1 test in 0.01s\nOK\n'
            return dict(status='failed' if bad else 'passed',seconds=.01,exit_code=int(bad),output=output)
        self.assertEqual(self.mini_run(['--rust','obsolete-filter'],fake,state),1)
        for args,code in [(['--only','rust'],1),(['--rust','current-filter'],0),
                          (['--only','rust','--rust','obsolete-filter'],1)]:
            with self.subTest(args=args):
                if '--rust' in args: fail_full[0]=False
                self.assertEqual(self.mini_run(args,fake,state),code)
                saved=verify.load_state(state/'state.json')
                self.assertEqual(saved['checks']['rust:obsolete-filter']['status'],'failed')
                report=json.loads(Path(saved['latest_report']).read_text())
                self.assertEqual(report['superseded_rust_filters'],[])

    def test_source_changes_during_run_discard_all_reuse(self):
        for n in ('one', 'two'): self.write(f'tests/test_{n}.py', 'value=1')
        source = self.write('src/lib.rs', 'original')
        self.write('engine.exe', 'test-binary')
        state = self.root/'state'; state.mkdir()
        def fake(argv, *a):
            source.write_text('changed')
            return dict(status='passed', seconds=.01, exit_code=0, output='Ran 1 test in 0.01s\nOK\n')
        self.assertEqual(self.mini_run(['--only', 'test_one'], fake, state), 1)
        self.assertEqual(verify.load_state(state/'state.json')['checks'], {})

    def test_selected_python_tests_overlap_clippy_and_keep_their_pass_after_a_lint_timeout(self):
        self.write('tests/test_one.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state = self.root / 'state'
        state.mkdir()
        lint_started, test_started = Event(), Event()
        commands = []
        def fake(argv, root, timeout, env):
            commands.append(argv)
            if argv[:2] == ['cargo', 'clippy'] and not lint_started.is_set():
                lint_started.set()
                self.assertTrue(test_started.wait(5))
                return dict(status='deferred', seconds=.01, exit_code=None, output='unfinished lint')
            if 'test_one.py' in argv:
                self.assertTrue(lint_started.wait(5))
                self.assertEqual(Path(env['INKBOLT_EXE']).read_text(), 'test-binary')
                test_started.set()
            return dict(status='passed', seconds=.01, exit_code=0, output='Ran 1 test in 0.01s\nOK\n')

        args = ['--only', 'test_one', '--jobs', '2']
        self.assertEqual(self.mini_run(args, fake, state), 2)
        saved = verify.load_state(state / 'state.json')
        report = json.loads(Path(saved['latest_report']).read_text())
        self.assertEqual(report['deferred'], ['clippy'])
        self.assertEqual(report['checks']['test_one']['status'], 'passed')
        commands.clear()
        self.assertEqual(self.mini_run(args, fake, state), 0)
        self.assertEqual(len(commands), 2)
        self.assertTrue(any(cmd[:2] == ['cargo', 'clippy'] for cmd in commands))

    def test_failed_lint_stops_single_worker_rust_and_thorough_test_runs(self):
        self.write('tests/test_one.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        for i, args in enumerate((['--only','test_one','--jobs','1'],
                                  ['--only','test_one,rust','--jobs','2'], ['--thorough','--jobs','2'])):
            with self.subTest(args=args):
                state = self.root / 'state' / str(i)
                state.mkdir(parents=True)
                def fake(argv, *unused):
                    self.assertNotIn('test_one.py', argv)
                    self.assertNotEqual(argv[:2], ['cargo','test'])
                    lint = argv[:2] == ['cargo','clippy']
                    return dict(status='failed' if lint else 'passed', seconds=.01, exit_code=int(lint), output='')
                self.assertEqual(self.mini_run(args, fake, state), 1)

    def test_budget_resume_and_locked_copy_preserve_finished_checks(self):
        for n in ('one', 'two'): self.write(f'tests/test_{n}.py', 'value=1')
        self.write('src/lib.rs', 'original')
        self.write('engine.exe', 'test-binary')
        state = self.root/'state'; state.mkdir()
        deferred = [True]; commands = []
        def fake(argv, *a):
            commands.append(argv)
            if 'test_two.py' in argv and deferred[0]:
                return dict(status='deferred', seconds=.01, exit_code=None, output='partial test output')
            output = 'test result: ok. 2 passed; 0 failed;' if argv[:2] == ['cargo', 'test'] else 'Ran 1 test in 0.01s\nOK\n'
            return dict(status='passed', seconds=.01, exit_code=0, output=output)
        unlink = Path.unlink
        def locked(path, *args, **kwargs):
            if path.name == 'engine.exe' and 'runs' in path.parts:
                raise PermissionError('Transient owned-copy lock')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', locked):
            self.assertEqual(self.mini_run([], fake, state), 2)
        record = json.loads(Path(verify.load_state(state/'state.json')['latest_report']).read_text())
        self.assertEqual(record['deferred'], ['test_two'])
        self.assertTrue(Path(record['retained_engine_copy']).exists())
        self.assertFalse(record['complete_suite'])
        # The next window can expire before scheduling. Already completed
        # checks must remain reusable instead of becoming new pending work.
        schedule = verify.schedule
        with patch.object(verify, 'schedule', side_effect=lambda names, worker, jobs, deadline, previous, changed, impact:
                          schedule(names, worker, jobs, time.monotonic() - 1, previous, changed, impact)):
            self.assertEqual(self.mini_run([], fake, state), 2)
        saved = verify.load_state(state/'state.json')
        record = json.loads(Path(saved['latest_report']).read_text())
        self.assertEqual(record['checks']['test_one']['status'], 'reused')
        self.assertEqual(saved['checks']['test_one']['status'], 'passed')
        deferred[0] = False; commands.clear()
        self.assertEqual(self.mini_run([], fake, state), 0)
        self.assertEqual(len(commands), 2)

    def test_launcher_error_is_a_failed_check_with_saved_report(self):
        self.write('tests/test_one.py', 'value=1')
        self.write('tests/test_two.py', 'value=1')
        self.write('engine.exe', 'test-binary')
        state = self.root/'state'; state.mkdir()
        def broken(*a): raise OSError('Synthetic launcher failure')
        self.assertEqual(self.mini_run([], broken, state), 1)
        record = json.loads(Path(verify.load_state(state/'state.json')['latest_report']).read_text())
        self.assertEqual(record['failed'], ['guard'])
        self.assertEqual(record['checks']['guard']['reason'], 'Check launcher failed')


if __name__ == '__main__':
    unittest.main()
