# Workspaces and saved revisions

The optional durable output receipt store defaults `receipt_root` to `.inkbolt/publications`. Prepared recovery checks saved output and staging paths against the selected workspace before file access. Receipt inspection returns saved path data without following it. See [publication receipts](PUBLICATION_RECEIPTS.md).

CLI and MCP accept an optional explicit workspace. Put the flag before the request file or `mcp`:

```powershell
inkbolt --workspace C:\Work\Graphics request.json
inkbolt --workspace C:\Work\Graphics mcp --tools core
```

The directory must already exist and be absolute. Starting a process, inspecting capabilities and looking up schemas do not create folders. The working directory and environment do not silently select a workspace. Existing commands without the flag retain their explicit-root behavior. `capabilities.workspace` reports the selected canonical root and defaults; `capabilities.agent_inputs` describes the shared JSON interface.

When a client starts a new CLI process for each request, configure the executable
and workspace together. Pass the same argument array to every invocation. This
Python example reads the active workspace and looks up the receipt command in it.

```python
import json
import subprocess
from pathlib import Path

inkbolt = ["inkbolt", "--workspace", str(Path.cwd().resolve())]
for request in ({"command": "capabilities"}, {"command": "schema.lookup", "name": "session.receipt"}):
    reply = subprocess.run(inkbolt, input=json.dumps(request), text=True,
                           capture_output=True, check=True)
    result = json.loads(reply.stdout)["result"]
    print(result["workspace"] if request["command"] == "capabilities" else result["name"])
```

| Omitted runtime root | Default relative to workspace |
| --- | --- |
| `session_root` | `.inkbolt/sessions` |
| `snapshot_root` for compact document creation and editing | `.inkbolt/snapshots` |
| `asset_root`, image/sequence `store_root` | `.inkbolt/assets` |
| `font_root`, font-import `store_root` | `.inkbolt/fonts` |
| `output_root` | `.` |

Current source builds expose these defaults, including publication and job
stores, through `inkbolt --help` as `workspace_defaults`. Help requires no
workspace and performs no filesystem writes; the paths apply only after an
explicit workspace selection. `schema.lookup` examples list their workspace,
source-file and resource prerequisites; see [discovery](AGENT_DISCOVERY.md).

Explicit runtime paths can be relative to that workspace or absolute inside it. This includes request files, source images, fonts, licenses, profile sources, sequence-frame sources, linked-object roots, recipes and cancellation markers. Output names retain their existing validation and create-only publication rules. Output directories must still exist when required by the publication command; store commands create their own directories. Explicit `null` retains optional-root semantics, rather than selecting a default. Required non-null roots still reject `null`.

For SVG images, `images.source_root` may also be workspace-relative, but must be
supplied explicitly for local sources. It is never inferred from the SVG source
path or the default asset store. See [SVG placed images](SVG_IMPORT.md#placed-images).

Path checks reject parent traversal, alternate streams, drive-relative paths and outside absolute paths. On Windows only local disk paths are accepted. Existing links and junctions resolve before the containment check; missing leaves are checked through their nearest existing ancestor. Metadata, document contents and arbitrary descriptive strings are not interpreted as paths. This is a checked argument convention, not an OS sandbox or protection against hostile concurrent filesystem replacement. The process retains the launching user's permissions.

## Start a session with imported artwork

Keep the full import reply in your script. Pass `result.document` directly to
`session.create` so the session opens with the actual item IDs, masks and
resources. This example opens the first physical page of `artwork.pdf` in
the current workspace with `inkbolt` on your PATH. It prints a small reference you can reuse in later calls.

```python
import json
import subprocess
from pathlib import Path

cli = ["inkbolt", "--workspace", str(Path.cwd().resolve())]

def call(command, **args):
    run = subprocess.run(cli, input=json.dumps({"command": command, **args}),
                         capture_output=True, text=True, encoding="utf-8")
    reply = json.loads(run.stdout)
    if not reply["ok"]:
        raise RuntimeError(reply["error"])
    return reply["result"]

page = call("pdf.import", id="artwork", source_path="artwork.pdf",
            page_index=0, color_policy="encoded_srgb")
session = call("session.create", session_id="artwork", request_id="open-page",
               document=page["document"], response_mode="compact")
print(json.dumps(session["document_ref"]))
```

For a different physical page, change `page_index` and use a new session ID.
Use the reference’s `revision` as `expected_revision` in `session.apply`.
Send each edit as `action={"type": "edit", "operations": [...]}`. Publish
the returned revision twice to deliver an editable snapshot and a PDF. For
the PDF, pass `page["page"].get("pdf_options", {})` inside `output` to retain
the importer's print settings. [Snapshot publication request](../examples/publish-snapshot.json)

## Saved document input

A top-level `document`, `before` or `after` argument that normally takes a full snapshot can instead take an exact committed session revision:

```json
{"command":"document.render","document":{"session_id":"poster","revision":3}}
```

Outside a workspace, include `session_root` in the reference. Inside a workspace it is optional and uses the session default; explicit roots follow the same path rules. The reference accepts only `session_id`, `revision` and `session_root`. Revision is required, cannot be a moving head, and must have been committed. A supplied `session_root` must be a string, not `null`.

The engine captures and checks the revision's immutable state and receipt in one read transaction, then releases the database before rendering or further work. Future revisions fail with `REVISION_NOT_FOUND`; damaged saved content fails explicitly. Neither lookup nor a snapshot edit changes the source session. To commit edits use `session.apply` with its existing expected revision and durable request ID. A `document.edit` against a reference returns a proposed snapshot exactly as it does for inline input.

Saved asset/font bindings, including `null`, are inherited by commands with resource arguments. Explicit request fields take precedence, then saved bindings, then workspace defaults for still-omitted fields. Comparisons inherit each side separately. Resource-consuming session operations also check stored bindings; a workspace cannot publish through an old outside root or restore outside bindings with undo. A resource-rebinding action can explicitly repair them. Read-only history and receipt recovery remain available, and committed retries are recovered before cancellation checks as before.

Top-level snapshot arguments accept both reference forms. In JSON CLI and MCP
edits after v0.88.1, `transfer.source` also accepts a saved revision or a hashed
snapshot file. The transfer copies the selected items and resource descriptors.
The destination supplies the asset and font roots used to verify or render them.
See [placing from a saved source](TRANSFER.md#place-artwork-from-a-saved-source).

Sessions still depend on their external resource stores; a reference is not a backup. A retried request containing a reference must still resolve its source revision; durable receipt lookup is available if that source is no longer present.

## Snapshot file input

`document.export` returns encoded data in its reply. To save a file, use
`document.publish`. Put `format`, `file_name` and any `pdf_options` inside
`output`. A rejected export with file destination fields points to the
publication schema. Creating the file requires a separate publication request.

To save an editable JSON file, copy the [publication request](../examples/publish-snapshot.json)
into your workspace. Replace its `document` value with the `document_ref` for
the saved revision you want and choose a new output filename. Run
`inkbolt --workspace "$PWD" publish-snapshot.json` from that workspace.
Inkbolt writes the snapshot to disk. The CLI response gives its path and
SHA-256. Pass those values to a subsequent command to reopen that exact file.

```json
{"command":"document.inspect","document":{"file_path":"editable.json","sha256":"<64 lowercase hexadecimal characters from the publication receipt>"}}
```

Both fields are required, with no extras. `file_path` follows workspace path rules; without a workspace it must be absolute. The file is read once with a 16 MiB bound. Its exact bytes must match the supplied hash before parsing. Changed bytes return `SOURCE_MISMATCH`; malformed JSON, duplicate keys, response envelopes and files containing another reference fail with `INVALID_DOCUMENT_FILE`. References never recursively open other files. The expanded request retains its separate 16 MiB limit, including both sides of a comparison.

The file contains an ordinary editable snapshot and does not inherit a session's resource bindings. Supply resource roots explicitly or use workspace defaults. Read, inspect, edit and compare calls preserve the input file; edits return a new snapshot. For a reference you can immediately reuse, request [compact snapshot output](AGENT_RESPONSES.md#keep-a-stateless-edit-as-a-snapshot-file). For a named delivery, publish to a new filename. A file reference does not authorize replacement of an existing output. To recover a committed session creation after the source file changes or disappears, use `session.receipt` rather than changing the pin on the original request ID.

## Interface and verification

Both CLI and MCP use `request::execute` for JSON preparation, followed by the shared typed executor. Rust callers can use that JSON API with `Workspace` and `Control`, or continue using the unchanged inline-snapshot `Request` API. Request bytes and the expanded request are each bounded to 16 MiB. Cancellation/deadline context covers preparation and execution; database lock waits remain bounded. MCP preparation runs on the engine worker so the protocol reader can process ping and cancellation while a reference is being read.

Command schemas from `schema.lookup` and both MCP catalogs describe the reference alternatives. Workspace lookups remove defaultable roots from required fields and report sizes after adjustment. Shared `document` type lookup and the legacy `schema` command still describe the inline Rust snapshot contract. Compact catalogs remain within their 96 KiB budget. With no output options, results use their original full shapes. [Compact responses](AGENT_RESPONSES.md) return saved session or file references.

`tests/test_agent_workspace.py` checks real CLI/MCP behavior: canonical defaults, no writes during discovery, historical pixels, independent comparison, create-only output, actual image/font stores, explicit root compatibility, strict reference failures, metadata preservation, link escapes, damaged revisions, resource-history rollback/repair and cancellation. `tests/test_document_files.py` checks independent byte hashes, file round trips, original pixels, source preservation, malformed/changed/recursive inputs, explicit resource roots, combined expansion limits and durable creation retries. This is scripted contract evidence, not a model-driven task benchmark. See [agent readiness](AGENT_READINESS.md) for remaining gates.

Durable export commands default `job_root` to `.inkbolt/jobs`. Queues retain the original workspace boundary and exact worker build; saved resource/output paths are checked before use. The worker executable may be outside the document workspace and must be trusted Inkbolt code. See [JOBS.md](JOBS.md).
