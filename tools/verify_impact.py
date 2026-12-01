"""Native source coverage used to order quick checks. It never supplies a pass."""
from collections import defaultdict
from difflib import SequenceMatcher
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


MAP = 'test-impact-v1.json.gz'


def likely_modules(root, state, files):
    """Intersect old-side changed lines with functions each fixture exercised."""
    try:
        with gzip.open(state / MAP, 'rt', encoding='utf-8') as stream:
            measured = json.load(stream)
        matches = defaultdict(set)
        for name, source in measured['sources'].items():
            if not name.startswith('src/') or not name.endswith('.rs'):
                continue
            digest = files.get(name, '<missing>')
            if digest == source['digest']:
                continue
            current = [] if digest == '<missing>' else (root / name).read_text(encoding='utf-8').splitlines()
            old = source['text'].splitlines()
            spans = source['spans']
            for op, start, end, _, _ in SequenceMatcher(None, old, current).get_opcodes():
                if op == 'equal':
                    continue
                # A pure insertion lies between two old lines. Consider both.
                first, last = (start, start + 1) if start == end else (start + 1, end)
                for low, high, modules in spans:
                    if low <= last and first <= high:
                        for module in modules:
                            matches[module].add(name)
        return {name: sorted(paths) for name, paths in sorted(matches.items())}
    except (OSError, EOFError, ValueError, TypeError, KeyError, AttributeError):
        # Missing or unreadable local measurements cannot stop verification.
        return {}


def function_spans(export, root, sources):
    """LLVM region tuples identify their file at index 5 and code kind at 7."""
    covered = set()
    for unit in export['data']:
        for function in unit['functions']:
            if not function['count']:
                continue
            for index, filename in enumerate(function['filenames']):
                path = Path(filename)
                if not path.is_relative_to(root):
                    continue
                name = path.relative_to(root).as_posix()
                if name not in sources:
                    continue
                regions = [r for r in function['regions'] if r[5] == index and r[7] == 0]
                if regions:
                    covered.add((name, min(r[0] for r in regions), max(r[2] for r in regions)))
    return covered


def measure(root, state, modules, counts, files, public, *, run, checked_result, snapshot, file_hash):
    """Collect passing native fixtures using a separate instrumented Cargo target."""
    subprocess.run([sys.executable, 'tools/check_repo.py', *(['--public'] if public else [])], cwd=root, check=True)
    sources = {p for p in files if p.startswith('src/') and p.endswith('.rs') and files[p] != '<missing>'}
    host = next(line.removeprefix('host: ') for line in
                subprocess.check_output(['rustc', '-vV'], cwd=root, text=True).splitlines() if line.startswith('host: '))
    sysroot = subprocess.check_output(['rustc', '--print', 'sysroot'], cwd=root, text=True).strip()
    suffix = '.exe' if os.name == 'nt' else ''
    llvm = Path(sysroot) / 'lib/rustlib' / host / 'bin'
    cov, merge = [llvm / (name + suffix) for name in ('llvm-cov', 'llvm-profdata')]
    if not (cov.is_file() and merge.is_file()):
        raise ValueError('Install the matching compiler tools with rustup component add llvm-tools-preview')
    target = state / 'impact-build'
    target.mkdir(exist_ok=True)
    env = dict(os.environ, LLVM_PROFILE_FILE=str(target / 'build-%4m.profraw'))
    if 'CARGO_ENCODED_RUSTFLAGS' in env:
        flags = list(filter(None, env['CARGO_ENCODED_RUSTFLAGS'].split(chr(31))))
        env['CARGO_ENCODED_RUSTFLAGS'] = chr(31).join([*flags, '-C', 'instrument-coverage'])
    else:
        env['RUSTFLAGS'] = (env.get('RUSTFLAGS', '') + ' -C instrument-coverage').strip()
    subprocess.run(['cargo', 'build', '--locked', '--bin', 'inkbolt', '--target', host, '--target-dir', str(target)],
                   cwd=root, env=env, check=True)
    engine = target / host / 'debug' / ('inkbolt' + suffix)
    env.update(INKBOLT_EXE=str(engine), PYTHONDONTWRITEBYTECODE='1')
    covered = defaultdict(lambda: defaultdict(list))
    with_profiles = []
    with TemporaryDirectory(prefix='measure-', dir=state) as directory:
        work = Path(directory)
        # An LLVM response file avoids the native Windows command-line length limit.
        source_list = work / 'sources.rsp'
        source_list.write_text('\n'.join('"' + name + '"' for name in sorted(sources)), encoding='utf-8')
        for name in sorted(modules):
            with TemporaryDirectory(dir=work) as lane:
                output = Path(lane)
                child_env = dict(env, LLVM_PROFILE_FILE=str(output / 'engine-%4m.profraw'))
                args = [sys.executable, '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-p', name + '.py', '-v']
                row = checked_result(run(args, root, env=child_env, separate_stderr=True), counts[name])
                if row['status'] != 'passed':
                    raise RuntimeError(f"{name} failed during coverage collection:\n{row['output'][-12000:]}")
                profiles = sorted(output.glob('*.profraw'))
                if not profiles:
                    print(f'{name}: no native profile', flush=True)
                    continue
                merged = output / 'merged.profdata'
                subprocess.run([merge, 'merge', '--sparse', '-o', merged, *profiles], cwd=root, check=True)
                data = subprocess.check_output([cov, 'export', engine, '-instr-profile=' + str(merged),
                                                '-skip-expansions', '--sources', '@' + str(source_list)], cwd=root)
                spans = function_spans(json.loads(data), root, sources)
                if spans:
                    with_profiles.append(name)
                for path, low, high in spans:
                    covered[path][low, high].append(name)
                print(f'{name}: {len(spans)} native function spans, {row["skipped"]} skipped tests', flush=True)
        record = dict(engine=file_hash(engine), modules=sorted(modules), with_native_coverage=with_profiles, sources={
            p: dict(digest=files[p], text=(root / p).read_text(encoding='utf-8'),
                    spans=[[lo, hi, sorted(names)] for (lo, hi), names in sorted(ranges.items())])
            for p, ranges in sorted(covered.items())})
        if snapshot(root) != files:
            raise ValueError('Inputs changed during coverage collection. Previous measurements retained.')
        with gzip.open(work / MAP, 'wt', encoding='utf-8') as stream:
            json.dump(record, stream, separators=(',', ':'))
        os.replace(work / MAP, state / MAP)
    print(f'Collected native coverage for {len(with_profiles)} of {len(modules)} modules in {len(covered)} Rust files. Stored at {state / MAP}.')
    return 0
