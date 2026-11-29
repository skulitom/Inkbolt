"""Check candidate or indexed material; this is not proof of copyright provenance."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_SUFFIXES = {".rs", ".py", ".md", ".json", ".toml", ".lock"}
ALLOWED_NAMES = {"LICENSE", ".gitignore", ".gitattributes"}
ALLOWED_PATHS = {".github/workflows/ci.yml"}
# Release automation, reviewed by exact path like ci.yml: the release and registry workflows and the MCPB
# bundle's Node scripts.
ALLOWED_PATHS |= {".github/workflows/release.yml", ".github/workflows/publish-registry.yml"}
ALLOWED_PATHS |= {f"mcpb/{name}.mjs" for name in ("archive", "build", "mcp-client", "mcpb.test", "verify", "zip")}
PRIVATE_PARTS = {
    "vendor", "decompiled", "decompilation", "disassembly", "research-private",
    "private-research", "captures", "ghidra-projects", "audit-private", "research", "audits", "private",
}
MAX_BYTES = 1024 * 1024

# Only these reviewed first-line declarations may contain the private word
# that occurs in the standard JPEG APP14 identifier and EPS 3.0 header.
FORMAT_DECLARATIONS = {
    "src/sample_import/jpeg/framing.rs": "09265eb6e2c9081b98b5cf08fa3adb0b18ab3627d05745a27961ca6d7d1dc089",
    "tests/synthetic_jpeg.py": "33cca6a7e0c68332b024bd1efda0c959417599964b97b90eac9f08f1983bdd50",
    "src/eps_import.rs": "818ab6c39bc0963e2c70b73bb88f83b095d019d12307e23083aab622a380ff59",
    "tests/synthetic_eps.py": "42ca9fd1ec3a4300befb1b25bfe5e62fe06e03c39691b06479b7ef96a258c883",
}


def git(root, *args, input_data=None, allowed=(0,)):
    result = subprocess.run(["git", *args], cwd=root, input=input_data, capture_output=True)
    if result.returncode not in allowed:
        raise ValueError("Git material check failed: " + result.stderr.decode("utf-8", "replace").strip())
    return result.stdout


def local_patterns(root):
    path = Path(git(root, "rev-parse", "--git-path", "private-content-policy.json").decode().strip())
    if not path.is_absolute():
        path = root / path
    if not path.exists():
        raise ValueError("Required Git-private content policy is missing.")
    data = json.loads(path.read_text(encoding="utf-8"))
    patterns = data["patterns"]
    if not isinstance(patterns, list) or not patterns or any(not isinstance(p, str) or not p for p in patterns):
        raise ValueError("Invalid Git-private content policy.")
    return [re.compile(p, re.IGNORECASE) for p in patterns]


def inspect_file(name, content, patterns):
    issues = []
    path = Path(name)
    if (path.suffix.lower() not in ALLOWED_SUFFIXES and path.name not in ALLOWED_NAMES
            and path.as_posix() not in ALLOWED_PATHS):
        issues.append(f"Unreviewed file type: {name}")
    if PRIVATE_PARTS & {p.lower() for p in path.parts}:
        issues.append(f"Excluded material directory: {name}")
    if len(content) > MAX_BYTES or b"\0" in content:
        issues.append(f"Binary or oversized material: {name}")
        return issues
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        issues.append(f"Non-UTF-8 material: {name}")
        return issues
    if any(pattern.search(name) for pattern in patterns):
        issues.append(f"Private content restriction in path: {name}")
    for number, line in enumerate(text.splitlines(), 1):
        active = patterns
        if number == 1 and name in FORMAT_DECLARATIONS:
            if hashlib.sha256(line.encode()).hexdigest() == FORMAT_DECLARATIONS[name]:
                literal = line.split('"')[1]
                word = literal.split('-')[1] if literal.startswith('%!PS-') else literal
                active = [pattern for pattern in patterns if pattern.pattern.casefold() != word.casefold()]
        if any(pattern.search(line) for pattern in active):
            # Do not print private text into public verification output.
            issues.append(f"Private content restriction: {name}:{number}")
    return issues


def check_repository(root=ROOT, staged=False, *, public=False):
    if public and staged:
        raise ValueError("Public structural checks cannot replace the private staged guard.")
    root = Path(root).resolve()
    patterns = [] if public else local_patterns(root)
    issues = []
    files = {}
    if staged:
        entries = []
        for record in git(root, "ls-files", "--stage", "-z").split(b"\0"):
            if not record:
                continue
            metadata, raw_name = record.split(b"\t", 1)
            mode, oid, stage = metadata.decode().split()
            name = raw_name.decode("utf-8")
            if stage != "0" or mode not in {"100644", "100755"}:
                issues.append(f"Unexpected index entry: {name}")
                continue
            entries.append((name, oid))
        # One metadata request and one bounded blob batch replace two Git
        # launches per file. Inspect actual index objects, never working bytes.
        request = "".join(oid + "\n" for _, oid in entries).encode("ascii")
        metadata = git(root, "cat-file", "--batch-check", input_data=request).splitlines() if entries else []
        if len(metadata) != len(entries):
            raise ValueError("Incomplete indexed object metadata")
        accepted = []
        for (name, oid), row in zip(entries, metadata):
            fields = row.decode("ascii").split()
            if len(fields) != 3 or fields[:2] != [oid, "blob"]:
                raise ValueError("Invalid indexed object metadata")
            size = int(fields[2])
            if size > MAX_BYTES:
                issues.append(f"Binary or oversized material: {name}")
                continue
            accepted.append((name, oid, size))
        # Bound each captured batch even if the index contains many large files.
        for start in range(0, len(accepted), 16):
            batch = accepted[start:start + 16]
            stream = io.BytesIO(git(root, "cat-file", "--batch", input_data="".join(oid + "\n" for _, oid, _ in batch).encode("ascii")))
            for name, oid, size in batch:
                if stream.readline() != f"{oid} blob {size}\n".encode("ascii"):
                    raise ValueError("Invalid indexed blob header")
                content = stream.read(size)
                if len(content) != size or stream.read(1) != b"\n":
                    raise ValueError("Incomplete indexed blob")
                files[name] = content
            if stream.read(1):
                raise ValueError("Unexpected indexed blob data")
    else:
        names = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z").decode("utf-8").split("\0")
        for name in sorted(set(names) - {""}):
            path = root / name
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                issues.append(f"Unexpected file type: {name}")
                continue
            if path.stat().st_size > MAX_BYTES:
                issues.append(f"Binary or oversized material: {name}")
                continue
            files[name] = path.read_bytes()
    if files:
        ignored = git(root, "check-ignore", "--no-index", "--stdin", "-z",
                      input_data=("\0".join(files) + "\0").encode("utf-8"), allowed=(0, 1))
        for name in ignored.decode("utf-8").split("\0"):
            if name:
                issues.append(f"Ignored material present in commit candidates: {name}")
    for name, content in files.items():
        issues.extend(inspect_file(name, content, patterns))
    return sorted(set(issues)), len(files)


def main(argv=None, *, root=ROOT):
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="Inspect actual index bytes, including forced additions")
    mode.add_argument("--public", action="store_true", help="Check public structure only; never evaluates private policy or authorizes a commit")
    args = parser.parse_args(argv)
    count = None
    try:
        issues, count = check_repository(root, staged=args.staged, public=args.public)
    except (ValueError, KeyError, OSError, re.error) as error:
        if not args.public:
            raise SystemExit(f"Repository material check failed: {error}") from error
        issues = [f"Repository material check failed: {error}"]
    if args.public:
        print(json.dumps(dict(ok=not issues, mode="public_structural", scope="candidate",
                              private_policy="not_evaluated", checked_files=count, issues=issues)))
        return int(bool(issues))
    if issues:
        raise SystemExit("\n".join(issues))
    scope = "indexed files" if args.staged else "candidate files"
    print(f"Repository material check passed ({count} {scope}; private material excluded).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
