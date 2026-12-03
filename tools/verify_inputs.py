"""Conservative content fingerprints; no coverage heuristic can waive a check."""
import ast
from fnmatch import fnmatchcase
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def snapshot(root):
    names = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard', '-z'], cwd=root).decode('utf-8').split('\0')
    result = {}
    for name in sorted(set(names) - {''}):
        path = root / name
        if path.is_symlink():
            result[name] = 'symlink:' + os.readlink(path)
        elif path.is_file():
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            result[name] = '<missing>'
    return result


def dependency_graph(root, files, *, roots=None):
    """Index every candidate name, then parse the Python files reachable from roots."""
    modules, references, graph = {}, {}, {}
    basenames = {name: Path(name).name for name in files}
    for name, basename in basenames.items():
        references.setdefault(name, set()).add(name)
        references.setdefault(basename, set()).add(name)
        if name.startswith(('tests/', 'tools/', 'examples/')) and name.endswith('.py'):
            modules.setdefault(Path(name).stem, set()).add(name)
    directories = {'examples': 'examples/', '.github': '.github/',
                   'workflows': '.github/workflows/', '.github/workflows': '.github/workflows/'}
    members = {alias: {name for name in files if name.startswith(prefix)} for alias, prefix in directories.items()}

    @cache
    def imported(module):
        parts = module.split('.')
        # Package imports must not silently drop dependencies. Select the
        # package's Python files as well as ambiguous flat module matches.
        matches = set(modules.get(parts[0], ()))
        prefixes = tuple(base + parts[0] + '/' for base in ('', 'tests/', 'tools/', 'examples/'))
        matches.update(p for p in files if p.startswith(prefixes) and p.endswith('.py'))
        return matches

    @cache
    def matching_files(pattern):
        return {path for path, basename in basenames.items()
                if fnmatchcase(path, pattern) or fnmatchcase(basename, pattern)}

    pending = list(files if roots is None else roots)
    while pending:
        name = pending.pop()
        if name in graph or not name.endswith('.py') or files.get(name, '<missing>') == '<missing>':
            continue
        try:
            source = (root / name).read_text(encoding='utf-8-sig')
            tree = ast.parse(source)
        except (OSError, SyntaxError):
            graph[name] = None
            continue
        if 'ls-files' in source:
            graph[name] = None
            continue
        # A fixed ROOT / 'examples' / 'file.json' reads one known file. A
        # directory used by itself or with a dynamic child can read any member.
        fixed_dirs = set()
        edges, unknown, file_loaders = set(), False, 0
        for node in ast.walk(tree):
            if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
                    and isinstance(node.left, ast.BinOp) and isinstance(node.left.op, ast.Div)
                    and isinstance(node.left.right, ast.Constant) and isinstance(node.right, ast.Constant)
                    and isinstance(node.right.value, str)):
                directory = node.left.right
                prefix = directories.get(directory.value)
                if prefix and prefix + node.right.value in files:
                    fixed_dirs.add(directory)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    edges.update(imported(alias.name))
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    edges.update(files)  # Unclassified relative package import.
                elif node.module:
                    edges.update(imported(node.module))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value.replace('\\', '/')
                # Includes split ROOT / 'examples' / 'file.json' expressions.
                edges.update(references.get(value, ()))
                if value in members and node not in fixed_dirs:
                    edges.update(members[value])
            elif isinstance(node, ast.Call):
                function = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else ''
                if function in ('glob', 'rglob'):
                    if not node.args or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                        unknown = True
                    else:
                        # A fixture enumerating generated *.rgba8 files does
                        # not import every Python module. Bind all candidate
                        # files matching the pattern, regardless of directory;
                        # newly matching files also change this fingerprint.
                        edges.update(matching_files(node.args[0].value))
                elif function == 'spec_from_file_location':
                    file_loaders += 1
                    literals = [v.value for v in ast.walk(node.args[1]) if isinstance(v, ast.Constant) and isinstance(v.value, str)] if len(node.args) > 1 else []
                    matched = {p for value in literals for p in references.get(value.replace('\\', '/'), ()) if p.endswith('.py')}
                    if matched:
                        edges.update(matched)
                    else:
                        unknown = True
                elif function == '__import__':
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        edges.update(imported(node.args[0].value))
                    else:
                        unknown = True
                elif function == 'import_module':
                    unknown = True
        if 'importlib' in source and not file_loaders:
            unknown = True
        graph[name] = None if unknown else edges
        if roots is not None and not unknown:
            pending.extend(edges - graph.keys())
    return graph


def python_closure(root, start, files, graph=None):
    """Transitive imports/literal files; unknown dynamic dependencies use all inputs."""
    graph = dependency_graph(root, files, roots=[start]) if graph is None else graph
    pending, seen = [start], set()
    while pending:
        name = pending.pop()
        if name in seen or name not in files:
            continue
        seen.add(name)
        edges = graph.get(name, set())
        if edges is None:
            return set(files)
        pending.extend(edges)
    return seen


def fingerprints(root, files, environment, modules):
    infrastructure = {p for p in files if p.startswith('tools/verify')}
    # Recheck Cargo inputs even when an example might only be used at runtime.
    engine = {p for p in files if not p.startswith(('tests/', 'tools/')) and not p.endswith('.md')}
    # These runnable guides are embedded in CLI and MCP discovery replies.
    engine |= files.keys() & {'docs/SVG_EDIT_EXAMPLE.md', 'docs/PAGE_PLACEMENT_EXAMPLE.md'}
    rust = engine | {p for p in files if p.startswith('tests/') and p.endswith('.rs')}
    # The limit unit test embeds this generated reference with include_str!.
    # Its bytes must invalidate Cargo checks even when no Rust file changed.
    rust |= {p for p in files if p == 'docs/LIMITS.md'}
    def key(name, selected):
        return digest([name, environment, {p: files[p] for p in sorted(selected | infrastructure)}])
    result = {name: key(name, rust) for name in ('build', 'fmt', 'clippy', 'rust')}
    # The rebuilt executable is part of every Python test key. If Cargo embeds
    # a changed example, the new binary invalidates all of those keys. An
    # external script or hosted workflow only invalidates fixtures that use it.
    fixture_inputs = {p for p in engine if (
        p.startswith('examples/') and p.endswith(('.json', '.py'))
        or p.startswith('.github/workflows/') and p.endswith(('.yaml', '.yml'))
    )}
    python_engine = engine - fixture_inputs
    module_paths = {name: f'tests/{name}.py' for name in modules}
    graph = dependency_graph(root, files, roots=module_paths.values())
    for name, path in module_paths.items():
        result[name] = key(name, python_engine | python_closure(root, path, files, graph))
    return result


def environment_identity(root):
    versions = {}
    for command in (['rustc', '-vV'], ['cargo', '--version']):
        versions[command[0]] = subprocess.check_output(command, cwd=root, timeout=10).decode('utf-8').strip()
    # Hash values rather than storing environment secrets in the run record.
    # The copied executable is a verifier-internal input, keyed separately.
    environment = {k: v for k, v in os.environ.items() if k != 'INKBOLT_EXE'}
    return digest([sys.executable, sys.version, sys.platform, versions, environment, str(root)])
