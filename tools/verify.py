"""Fast, resumable checks; --thorough reruns the complete verification suite.

Quick runs have a 180-second wall-clock budget, reuse only identical passing
inputs, and report unfinished checks with exit 2. They never award feature credit.
Use --only for Python modules or methods, --rust for a Rust filter across
targets, or --rust-lib for a library unit test filter.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import unittest
import uuid

# Also support existing callers that load this script by absolute file path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_inputs import digest, environment_identity, fingerprints, snapshot
from verify_process import run
from verify_case import case_module
import verify_impact

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, '-X', 'utf8']
EXE = ROOT / 'target/debug' / ('inkbolt.exe' if os.name == 'nt' else 'inkbolt')
RUST_FILTER_PREFIXES = ('rust:', 'rust-lib:')


def file_hash(path):
    if not path.is_file():
        return None
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def state_directory(root):
    git = subprocess.check_output(['git', 'rev-parse', '--absolute-git-dir'], cwd=root, text=True).strip()
    return Path(git) / 'inkbolt-verify'


class Lease:
    """One verifier per checkout; OS locks are automatically released on death."""
    def __init__(self, path):
        self.file = path.open('a+b')
        self.file.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                self.file.close()
                raise RuntimeError('Another verifier owns this checkout') from None
        else:
            import fcntl
            try:
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.file.close()
                raise RuntimeError('Another verifier owns this checkout') from None

    def close(self):
        self.file.close()


def load_state(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if (data.get('version') == 1 and isinstance(data.get('checks'), dict)
                and all(isinstance(n, str) and isinstance(row, dict) for n, row in data['checks'].items())
                and isinstance(data.get('files', {}), dict)):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    return dict(version=1, checks={})


def reusable(previous, fingerprint):
    return previous.get('status') == 'passed' and previous.get('fingerprint') == fingerprint


def checked_result(row, expected=None, rust=False):
    """A zero exit without complete test accounting is a harness failure."""
    if row['status'] != 'passed':
        return row
    if expected is not None:
        output = row['output'].replace('\r\n', '\n')
        counts = re.findall(r'^Ran (\d+) tests? in ', output, re.MULTILINE)
        if len(counts) != 1 or int(counts[0]) != expected or expected <= 0:
            return dict(row, status='failed', reason=f'Incomplete Python accounting (expected {expected})')
        row['tests'] = expected
        skipped = re.search(r'^OK \(.*?skipped=(\d+).*?\)$', output, re.MULTILINE)
        row['skipped'] = int(skipped[1]) if skipped else 0
        if row['skipped'] > expected:
            return dict(row, status='failed', reason='Invalid Python skip accounting')
        row['skip_reasons'] = re.findall(r"^.*? \.\.\. skipped (.+)$", output, re.MULTILINE)
    if rust:
        counts = re.findall(r'^test result: ok\. (\d+) passed;', row['output'], re.MULTILINE)
        if not counts or sum(map(int, counts)) == 0:
            return dict(row, status='failed', reason='No passing Rust test evidence')
        row['tests'] = sum(map(int, counts))
    return row


def python_counts(modules):
    directory = ROOT / 'tests'
    loader = unittest.TestLoader()
    suite = loader.discover(str(directory), pattern='test_*.py')
    if loader.errors:
        raise RuntimeError('\n'.join(loader.errors))
    # A package can contribute tests to several filename patterns. A module's
    # load_tests hook or import-level SkipTest also needs normal discovery.
    packages = any((path / '__init__.py').is_file() for path in directory.iterdir() if path.is_dir())
    counts = {}
    for name in modules:
        module = sys.modules.get(name)
        counter = unittest.TestLoader()
        if packages or module is None or getattr(module, 'load_tests', None) is not None:
            tests = counter.discover(str(directory), pattern=name + '.py')
        else:
            tests = counter.loadTestsFromModule(module, pattern=name + '.py')
        if counter.errors:
            raise RuntimeError('\n'.join(counter.errors))
        counts[name] = tests.countTestCases()
    if sum(counts.values()) != suite.countTestCases() or any(n <= 0 for n in counts.values()):
        raise RuntimeError('Incomplete Python module discovery')
    return counts


def select(args, modules, history):
    available = set(modules) | {'rust', 'fmt', 'clippy', 'build', 'guard'}
    def known(name):
        return name in available or case_module(name) in available
    if args.last_failed:
        names = {n for n, row in history.items() if row.get('status') == 'failed'}
        if not names:
            raise ValueError('No unresolved failures; run the default check to resume pending work')
        # A fixed compiler or guard still has to run the focused tests it blocked.
        names.update(test for name in tuple(names) for test in history[name].get('blocked_tests', ()))
        unknown = {n for n in names if not known(n) and not n.startswith(RUST_FILTER_PREFIXES)}
        if unknown:
            raise ValueError('Failed checks no longer exist: ' + ', '.join(sorted(unknown)))
        # A fresh module pass also resolves older failed methods in that module.
        names = {n for n in names if case_module(n) not in names}
    elif args.only:
        names = {n.strip().removesuffix('.py') for n in args.only.split(',') if n.strip()}
        unknown = {n for n in names if not known(n)}
        if unknown or not names:
            raise ValueError('Unknown or empty checks: ' + ', '.join(sorted(unknown)))
    elif args.rust or args.rust_lib:
        names = set()
    else:
        names = set(modules) | {'rust'}
    if args.rust:
        names.add('rust:' + args.rust)
    if args.rust_lib:
        names.add('rust-lib:' + args.rust_lib)
    return names


def parent_check(name):
    return 'rust' if name.startswith(RUST_FILTER_PREFIXES) else case_module(name)


def is_rust_check(name):
    return name == 'rust' or name.startswith(RUST_FILTER_PREFIXES)


def test_key(keys, name, binary):
    if is_rust_check(name):
        return digest([keys['rust'], name])
    module = case_module(name)
    if module:
        return digest([keys[module], binary, name])
    return digest([keys[name], binary])


def positive_seconds(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else None


def duration_hint(row):
    """A completed duration or a retained lower bound, never a fast failure."""
    hint = positive_seconds(row.get('duration_hint_seconds'))
    if hint is None and row.get('status') in ('passed', 'deferred'):
        hint = positive_seconds(row.get('seconds'))
    return hint


def retain_duration(row, previous):
    """Pending/failing results must not erase the last useful timing evidence."""
    hint = duration_hint(previous)
    measured = positive_seconds(row.get('seconds'))
    if row['status'] == 'passed' and measured is not None:
        hint = measured
    elif row['status'] == 'deferred' and measured is not None:
        hint = max(hint or 0, measured)
    if hint is not None:
        row['duration_hint_seconds'] = hint


def schedule(names, worker, jobs, deadline, previous, changed, impact=()):
    """Give quick feedback on changed fixtures and reserve time for long checks."""
    def priority(name):
        old = previous.get(name, {})
        direct = name.startswith('test_') and f'tests/{case_module(name) or name}.py' in changed
        seconds = duration_hint(old) or (90 if is_rust_check(name) or name == 'test_jobs' else 5)
        failed = old.get('status') == 'failed'
        if deadline is not None:
            return (not failed, not direct, (case_module(name) or name) not in impact, -seconds, name)
        return (-seconds, not failed, not direct, name)
    pending = sorted(names, key=priority)
    # With only one unchecked stage, a forecast reserve cannot free a worker
    # for other work. The worker still enforces the actual deadline.
    reserve = 1.1 if len(pending) > 1 else 1.0
    result = {}
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        running = {}
        while pending or running:
            while pending and len(running) < jobs:
                name = pending.pop(0)
                remaining = None if deadline is None else deadline - time.monotonic()
                estimate = duration_hint(previous.get(name, {}))
                if remaining is not None and remaining <= 0:
                    result[name] = dict(status='deferred', seconds=0, exit_code=None,
                                        reason='Quick budget exhausted before launch')
                elif remaining is not None and estimate is not None and estimate * reserve > remaining:
                    reason = ('Saved duration plus 10% reserve exceeds remaining quick budget'
                              if reserve > 1 else 'Saved duration exceeds remaining quick budget')
                    result[name] = dict(status='deferred', seconds=0, exit_code=None,
                                        reason=reason,
                                        duration_hint_seconds=estimate, remaining_seconds=max(0, remaining))
                    print(f'{name}: pending without launch (estimated {estimate:.1f}s; {remaining:.1f}s left)', flush=True)
                else:
                    running[pool.submit(worker, name)] = name
            if running:
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in done:
                    name = running.pop(future)
                    result[name] = future.result()
                    print(f"{name}: {result[name]['status']} ({result[name]['seconds']:.1f}s)", flush=True)
    return result


def python_checks(jobs, log_dir=None):
    """Run every Python module in isolation, optionally retaining release evidence."""
    modules = sorted(p.stem for p in (ROOT / 'tests').glob('test_*.py'))
    counts = python_counts(modules)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=False)
    def worker(name):
        argv = PY + ['-m', 'unittest', 'discover', '-s', 'tests', '-p', name + '.py', '-v']
        row = checked_result(run(argv, ROOT, separate_stderr=True), counts[name])
        if log_dir is not None:
            (log_dir / (name + '.log')).write_text(row.pop('output'), encoding='utf8')
        return row
    rows = schedule(modules, worker, jobs, None, {}, set())
    failures = [name for name, row in rows.items() if row['status'] != 'passed']
    if log_dir is not None:
        report = dict(expected=counts, checks=rows, failed=failures)
        (log_dir / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
    if failures or sum(row.get('tests', 0) for row in rows.values()) != sum(counts.values()):
        raise RuntimeError('Python verification failed: ' + ', '.join(failures))
    skipped = sum(row.get('skipped', 0) for row in rows.values())
    if skipped:
        print(f'{sum(counts.values()) - skipped} Python tests passed; {skipped} explicitly skipped across {len(modules)} isolated modules.')
    else:
        print(f'All {sum(counts.values())} Python tests passed across {len(modules)} isolated modules.')


def execute(args):
    started = time.monotonic()
    deadline = None if args.thorough else started + args.budget
    state = state_directory(ROOT)
    state.mkdir(exist_ok=True)
    lease = Lease(state / 'lock')
    # Codex supplies a different correlation ID for each shell call. Remove it
    # before discovery and subprocess launch so identical runs see identical
    # inputs. Keep the other environment checks in place.
    call_id = os.environ.pop('CODEX_TOOL_CALL_ID', None)
    try:
        return verify(args, state, started, deadline)
    finally:
        if call_id is not None:
            os.environ['CODEX_TOOL_CALL_ID'] = call_id
        lease.close()


def verify(args, state, started, deadline):
    # A legacy Windows pipe may not encode a failing fixture's Unicode text.
    # Preserve the stream's chosen encoding, escape only unrepresentable console
    # characters, and keep complete UTF-8 logs plus the failure/retry report.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    print('Planning checks from current file contents and previous results...', flush=True)
    guard_policy = dict(mode='public_structural' if args.public else 'private',
                        private_policy='not_evaluated' if args.public else 'required')
    if args.public:
        print('Public structural guard only; private_policy: not_evaluated.', flush=True)
    baseline = snapshot(ROOT)
    environment = environment_identity(ROOT)
    modules = sorted(p.stem for p in (ROOT / 'tests').glob('test_*.py'))
    if args.measure_impact:
        chosen = set(args.only.split(',')) if args.only else set(modules)
        if not chosen.issubset(modules):
            raise ValueError('Coverage measurement accepts complete, discovered Python module names')
        return verify_impact.measure(ROOT, state, chosen, python_counts(modules), baseline, args.public,
                                     run=run, checked_result=checked_result, snapshot=snapshot, file_hash=file_hash)
    cache = load_state(state / 'state.json')
    history = cache['checks']
    names = select(args, modules, history)
    selected_modules = {case_module(name) or name for name in names if name.startswith('test_')}
    keys = fingerprints(ROOT, baseline, environment, selected_modules)
    selected = names | {'guard', 'fmt', 'clippy', 'build'}
    excluded = sorted((set(modules) | {'rust'}) - names)
    changed = {p for p in baseline.keys() | cache.get('files', {}).keys() if baseline.get(p) != cache.get('files', {}).get(p)}
    if not cache.get('files'):
        changed = set()  # A first run has no meaningful edit-priority baseline.
    before_exe = file_hash(EXE)
    automatic = not (args.thorough or args.only or args.rust or args.rust_lib or args.last_failed)
    impact = verify_impact.likely_modules(ROOT, state, baseline) if automatic else {}
    impact = {name: paths for name, paths in impact.items() if name in names}
    if impact:
        print('Prioritizing measured Rust coverage in ' + ', '.join(impact) + '.', flush=True)
    if args.list:
        build_current = (before_exe is not None and before_exe == cache.get('executable')
                         and reusable(history.get('build', {}), keys['build']))
        for name in sorted(selected):
            fingerprint = keys.get(name, keys['rust'])
            if name.startswith(('test_', 'rust')):
                fingerprint = test_key(keys, name, before_exe)
            old = history.get(name, {})
            status = 'reusable' if not (args.thorough or args.force) and name != 'guard' and reusable(old, fingerprint) else 'run'
            if status == 'reusable' and name.startswith('test_') and not build_current:
                status = 'reusable if rebuilt executable matches'
            print(f'{status}: {name}')
        print(f'{len(excluded)} checks outside requested scope. No checks executed.')
        return 0
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:8]
    directory = state / 'runs' / run_id
    directory.mkdir(parents=True)
    rows = {}
    retained_engine = None
    counts = None
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    def command(name, argv, fingerprint, expected=None, rust=False, force=False):
        old = history.get(name, {})
        if not (args.thorough or args.force or force) and reusable(old, fingerprint):
            return dict(old, status='reused', seconds=0)
        timeout = None if deadline is None else deadline - time.monotonic()
        if timeout is not None and timeout <= 0:
            return dict(status='deferred', seconds=0, exit_code=None,
                        reason='Quick budget exhausted before launch')
        try:
            row = checked_result(run(argv, ROOT, timeout, env, separate_stderr=expected is not None), expected, rust)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            row = dict(status='failed', seconds=0, exit_code=None, output=str(error), reason='Check launcher failed')
        log = directory / (re.sub(r'[^a-zA-Z0-9_.-]', '_', name)[:80] + '-' + digest(name)[:8] + '.log')
        log.write_text(row.pop('output'), encoding='utf-8')
        row.update(fingerprint=fingerprint, command=argv, log=str(log))
        if row['status'] == 'failed':
            print(log.read_text(encoding='utf-8')[-12000:], flush=True)
        return row
    clippy = ['cargo', 'clippy', '--locked', '--all-targets', '--', '-D', 'warnings']
    work = names - {'guard', 'fmt', 'clippy', 'build'}
    parallel_lint = (not args.thorough and args.jobs > 1 and bool(work)
                     and all(name.startswith('test_') for name in work)
                     and (args.force or not reusable(history.get('clippy', {}), keys['clippy'])))
    prerequisites = [('guard', PY + ['tools/check_repo.py'] + (['--public'] if args.public else [])),
                     ('fmt', ['cargo', 'fmt', '--check']), ('build', ['cargo', 'build', '--locked'])]
    if not parallel_lint:
        prerequisites.append(('clippy', clippy))

    def stage(name, argv):
        # The guard always runs against current bytes. A missing or changed
        # executable must also be rebuilt before any test can take a copy.
        row = command(name, argv, keys.get(name, digest(baseline)),
                      force=name == 'guard' or (name == 'build' and (before_exe is None or before_exe != cache.get('executable'))))
        print(f"{name}: {row['status']} ({row['seconds']:.1f}s)", flush=True)
        return row

    for name, argv in prerequisites:
        rows[name] = stage(name, argv)
        if rows[name]['status'] not in ('passed', 'reused'):
            if rows[name]['status'] == 'failed' and (args.only or args.rust or args.rust_lib or args.last_failed):
                prior = history.get(name, {}).get('blocked_tests', ())
                rows[name]['blocked_tests'] = sorted(set(prior) | work)
            break
    binary = file_hash(EXE)
    if all(rows.get(n, {}).get('status') in ('passed', 'reused') for n, _ in prerequisites):
        if binary is None:
            raise RuntimeError('Build did not produce the expected debug executable')
        engine_copy = directory / EXE.name
        shutil.copy2(EXE, engine_copy)
        env['INKBOLT_EXE'] = str(engine_copy)
        counts = python_counts(modules)
        def worker(name):
            fingerprint = test_key(keys, name, binary)
            if is_rust_check(name):
                argv = ['cargo', 'test', '--locked']
                target, _, selector = name.partition(':')
                if target == 'rust-lib':
                    argv.append('--lib')
                if selector:
                    argv.append(selector)
                return command(name, argv, fingerprint, rust=True)
            if case_module(name):
                return command(name, PY + ['tools/verify_case.py', name], fingerprint, expected=1)
            return command(name, PY + ['-m', 'unittest', 'discover', '-s', 'tests', '-p', name + '.py', '-v'],
                           fingerprint, expected=counts[name])
        # Reuse before scheduling: an expired budget must never turn a valid
        # unchanged pass into a deferred check and erase its reusable evidence.
        if not (args.thorough or args.force):
            for name in sorted(work):
                fingerprint = test_key(keys, name, binary)
                if reusable(history.get(name, {}), fingerprint):
                    rows[name] = dict(history[name], status='reused', seconds=0)
            reused_count = len(work & rows.keys())
            if reused_count:
                print(f'Reusing {reused_count} checks with identical passing inputs.', flush=True)
            work -= rows.keys()
        # Explicit force permits a new timing measurement, still under the hard
        # quick deadline. Thorough mode has no deadline and never defers by hint.
        def run_tests(jobs):
            return schedule(work, worker, jobs, deadline, {} if args.force else history, changed, impact)

        if parallel_lint:
            # Python workers use the copied executable. Clippy can inspect the
            # build concurrently without another Cargo command taking its lock.
            with ThreadPoolExecutor(max_workers=1) as pool:
                lint = pool.submit(stage, 'clippy', clippy)
                rows.update(run_tests(args.jobs - 1))
                rows['clippy'] = lint.result()
        else:
            rows.update(run_tests(args.jobs))
        # Job containment has stopped this run's workers; remove only our copy.
        try:
            engine_copy.unlink()
        except PermissionError:
            # A scanner can briefly retain a handle after every owned process
            # exits. Preserve the evidence instead of losing completed passes.
            retained_engine = str(engine_copy)
    for name in selected - rows.keys():
        rows[name] = dict(status='deferred', seconds=0, reason='Prerequisite did not pass')
    for name, row in rows.items():
        if row['status'] != 'reused':
            retain_duration(row, history.get(name, {}))
    stable = snapshot(ROOT) == baseline and file_hash(EXE) == binary and environment_identity(ROOT) == environment
    # Only a fresh covering suite retires an older failed selector. Retain its
    # original log and record which suite superseded it.
    fresh_suites = {name for name, row in rows.items()
                    if stable and row['status'] == 'passed' and row.get('tests', 0) > 0}
    superseded = sorted(name for name, row in history.items()
                        if name not in rows and row.get('status') == 'failed'
                        and parent_check(name) in fresh_suites)
    failures = sorted(n for n, row in rows.items() if row['status'] == 'failed')
    deferred = sorted(n for n, row in rows.items() if row['status'] == 'deferred')
    code = 1 if failures or not stable else 2 if deferred else 0
    report = dict(version=1, mode='thorough' if args.thorough else 'quick', seconds=time.monotonic() - started,
                  repository_guard=guard_policy, measured_rust_coverage=impact,
                  budget_seconds=None if args.thorough else args.budget, inputs_unchanged=stable,
                  input_fingerprint=digest(baseline), environment=environment, executable=binary,
                  checks=rows, failed=failures, deferred=deferred, outside_scope=excluded,
                  superseded_rust_filters=[n for n in superseded if n.startswith(RUST_FILTER_PREFIXES)],
                  superseded_python_cases=[n for n in superseded if case_module(n)],
                  retained_engine_copy=retained_engine,
                  python_modules_discovered=len(modules), python_tests_discovered=sum(counts.values()) if counts else None,
                  python_tests_executed=sum(row.get('tests', 0) - row.get('skipped', 0) for name, row in rows.items() if name.startswith('test_') and row['status'] == 'passed'),
                  python_tests_skipped=sum(row.get('skipped', 0) for name, row in rows.items() if name.startswith('test_') and row['status'] == 'passed'),
                  complete_suite=args.thorough and code == 0, exit_code=code)
    report_path = directory / 'report.json'
    report_path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    if args.report:
        output = args.report.resolve()
        if output.is_relative_to(ROOT) and not output.is_relative_to(state):
            raise ValueError('Keep generated reports outside the checkout')
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report_path.read_text(encoding='utf-8'), encoding='utf-8')
    # Completed independent stages survive another stage exhausting its budget.
    if stable:
        for name in superseded:
            parent = parent_check(name)
            history[name] = dict(history[name], status='superseded', previous_status='failed',
                                 superseded_by=dict(check=parent, fingerprint=rows[parent]['fingerprint'],
                                                    log=rows[parent]['log']))
        for name, row in rows.items():
            if row['status'] == 'reused':
                continue
            if row['status'] == 'deferred':
                old_status = history.get(name, {}).get('status')
                # A failure survives until a real pass. A check never launched
                # cannot invalidate a completed pass for its original inputs.
                if old_status == 'failed' or (old_status == 'passed' and 'command' not in row):
                    continue
            history[name] = row
        for name in failures:
            parent = parent_check(name)
            if parent and history.get(parent, {}).get('status') == 'passed':
                del history[parent]
        # A failed module can invalidate an earlier passing case. A case that
        # also passed freshly in this run has its own independent evidence.
        failed_modules = set(failures).intersection(modules)
        if failed_modules:
            for case, old in list(history.items()):
                if (case_module(case) in failed_modules and old.get('status') == 'passed'
                        and rows.get(case, {}).get('status') != 'passed'):
                    del history[case]
    else:
        history = {}
    verified_binary = binary if rows['build']['status'] in ('passed', 'reused') else cache.get('executable')
    updated = dict(version=1, files=baseline if stable else {}, checks=history, executable=verified_binary,
                   latest_report=str(report_path))
    temporary = state / (run_id + '.tmp')
    temporary.write_text(json.dumps(updated, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, state / 'state.json')
    print(f"{report['mode'].capitalize()} check: {sum(r['status'] == 'passed' for r in rows.values())} passed, "
          f"{sum(r['status'] == 'reused' for r in rows.values())} reused, {len(failures)} failed, {len(deferred)} pending, "
          f"{len(excluded)} outside scope; {report['seconds']:.1f}s.\nReport: {report_path}", flush=True)
    if not stable:
        print('Inputs changed during verification; no results accepted.', flush=True)
    if report['python_tests_skipped']:
        print(f"Python tests: {report['python_tests_executed']} executed, {report['python_tests_skipped']} explicitly skipped; reasons are retained in the report.", flush=True)
    if deferred:
        print('Budget/prerequisite left checks pending. Rerun to resume, select --only/--rust, or use --thorough.', flush=True)
    if not args.thorough:
        print('Quick feedback only; use --thorough for milestone or completion evidence.', flush=True)
    return code


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--thorough', action='store_true', help='Rerun every check without cache reuse or the quick budget')
    parser.add_argument('--measure-impact', action='store_true', help='Measure native functions exercised by Python modules for quick-test scheduling (optional one-time setup)')
    parser.add_argument('--public', action='store_true', help='Use the explicit public structural guard for clones/CI; private policy is not evaluated')
    parser.add_argument('--jobs', type=int, choices=range(1, 9),
                        help='Concurrent stages (default: up to 4, or 6 for quick Windows runs with 12+ logical CPUs)')
    parser.add_argument('--budget', type=float, default=180, help='Total quick-run seconds, including builds (default: 180)')
    parser.add_argument('--only', help='Comma-separated Python modules, module.TestClass.test_method selectors, or rust')
    rust = parser.add_mutually_exclusive_group()
    rust.add_argument('--rust', help='Run a Rust test filter across targets')
    rust.add_argument('--rust-lib', help='Run a Rust test filter in the library unit-test target')
    parser.add_argument('--last-failed', action='store_true', help='Rerun unresolved failures, preserving unrelated pending checks')
    parser.add_argument('--force', action='store_true', help='Rerun selected quick checks even with identical passing inputs')
    parser.add_argument('--list', action='store_true', help='Explain selection/reuse without executing checks')
    parser.add_argument('--report', type=Path, help='Also write the JSON run report to an external path')
    args = parser.parse_args(argv)
    if args.jobs is None:
        cpus = getattr(os, 'process_cpu_count', os.cpu_count)() or 2
        quick_windows = sys.platform == 'win32' and not args.thorough and cpus >= 12
        args.jobs = 6 if quick_windows else min(4, cpus)
    if args.budget <= 0 or not args.budget < float('inf'):
        parser.error('--budget must be finite and positive')
    rust_filter = args.rust if args.rust is not None else args.rust_lib
    if rust_filter is not None and (not rust_filter.strip() or rust_filter.startswith('-')):
        parser.error('Rust selectors require a non-option test filter')
    if args.thorough and (args.only or rust_filter or args.last_failed or args.force or args.budget != 180):
        parser.error('--thorough always runs every check; selection/cache/budget options are quick-only')
    if args.measure_impact and (args.thorough or rust_filter or args.last_failed or args.force or args.list or args.report or args.budget != 180):
        parser.error('--measure-impact accepts --only with whole module names and the applicable guard mode')
    if args.last_failed and (args.only or rust_filter):
        parser.error('--last-failed cannot be combined with another selector')
    return args


if __name__ == '__main__':
    try:
        raise SystemExit(execute(parse_args()))
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f'Verification failed: {error}') from error
