# Compact responses

In v0.84.0, a successful full `session.receipt` reply contains the saved
receipt in `result.receipt`. Source builds after v0.84.0 can emit the
selected result directly with `--result-only`.
For example, `inkbolt --workspace "$PWD" --result-only recover.json` writes the
result of the request directly to stdout. On failure, stdout is empty and
stderr carries the usual JSON error object. Check the exit status before
saving the result. The option also works with requests on stdin. Set
`response_mode` in the request to choose the result. Current source builds
also accept `receipt_only` for `session.receipt`.

For a dry run whose full result belongs on disk, supply `review_output`.
The reply carries the proposal for the commit, a change summary and the
hash of the complete review file. [Saved review example](SESSION_PROPOSALS.md#save-the-review-to-a-file)

See the generated [limit reference](LIMITS.md) for centralized resource ceilings.

Set `response_mode:"compact"` on `session.create`, `session.continue`, `session.read`, `session.apply`, `session.apply_proposal` or `session.receipt` to avoid receiving the entire saved document on each call. CLI and MCP use the same projection. Omission or `response_mode:"full"` retains the original full response.

```json
{"command":"session.apply","session_id":"poster","expected_revision":3,"request_id":"move-title","action":{"type":"edit","operations":[{"op":"transform","id":"title","matrix":[1,0,0,1,12,0],"space":"world"}]},"response_mode":"compact"}
```

With a workspace, the session root defaults as usual. Without one, supply `session_root`. Discover each operation's exact fields with `schema.lookup` before constructing edits.

Schema outlines include executable `select` paths for nested variants. A failed
lookup returns `error.details.field` and a working `details.schema_lookup`
request; `details.suggested_lookup` appears only for an unambiguous alternative.
These read-only discovery responses are independent of session response mode.
See [focused schemas](AGENT_DISCOVERY.md#focused-schemas).

Compact responses include:

- `document_ref`, with the exact historical document revision and session root; use it directly in a later render, inspect, edit or publish request.
- `document_summary`, with identity, kind, integer canvas dimensions and item/asset/font counts. Full logical canvas details remain in the referenced document.
- Original current-head fields, resource bindings and replay flag when provided by the command. These are distinct from the historical revision in `document_ref`.
- For receipt-bearing results, `receipt_summary` with original identity/state fields and `change_count`, plus `receipt_ref` containing the arguments for `session.receipt`.
- For reads, history depths and `snapshot_count`. `omitted` explicitly lists the full fields left out.

The original document, detailed receipt changes and named snapshot list remain stored. Request a full session read/receipt when those details are needed. Reading a named snapshot returns a reference to its saved revision even after the head advances. Compact results never point silently to the current head.

Response mode is presentation only. It is removed before typed execution and durable fingerprinting. A full request can be retried as compact, or vice versa, with the same request ID. Committed creation/edit retries return the original receipt even with a newly expired deadline; new writes still fail before publication when cancelled or expired. Invalid modes and unsupported command/mode combinations reject before any mutation.

The target is at most 8 KiB for ordinary compact result JSON. Long explicit resource paths can exceed that target; the adapter does not turn an already committed success into a size-limit error. The current implementation reduces returned bytes, while the engine still materializes its internal full result. It does not claim reduced storage or peak memory.

Catalog mode (`--tools essentials|core|full`) is independent of response mode. MCP `response_format` chooses JSON, Markdown or the explicit preview transport; `response_mode` belongs to the engine arguments, including the inner `arguments` of `inkbolt_run`. See [paged inspection and preview transport](AGENT_INSPECTION.md) for bounded selected records and PNG payload references.

`tests/test_compact_responses.py` checks a 65,536-pixel saved document, the 8 KiB ordinary receipt target, recovery of every original pixel, CLI/MCP parity, mixed-mode retries, historical references after later edits, named snapshots and rejection before mutation. `tests/session_retries.rs` checks expired creation retries and rejects optional nonfinite Rust values that would otherwise serialize like missing values. Default full responses continue through the existing suite. See [workspaces and input references](AGENT_WORKSPACE.md) and the [readiness plan](AGENT_READINESS.md).

`python tools/measure_responses.py` records CLI receipt sizes and actual MCP JSON-RPC line sizes for all four response formats. Original pixel and snapshot fixtures must reconstruct the CLI results exactly, and each PNG's wire occurrence count is reported. Source/executable fingerprints bind the report; an older build's unsupported format is retained explicitly. `--output <new-external-report.json>` writes a create-only external report. These are response-volume measurements, not autonomous task success, token usage or peak memory. See [MCP payload references](AGENT_INSPECTION.md) for default JSON compatibility and the optional `structured` format.

Continuation responses retain the checked `lineage` object in compact and full modes. Ordinary sessions return null provenance. Parent backup paths remain data; result projection never traverses them. See [linked history](SESSION_LINEAGE.md).

## Recover a detailed receipt without loading the artwork into the client

On current source builds, ask for `response_mode:"receipt_only"` when you know
the request ID. The result is the original receipt object with its revision,
state hash and all changes. It can be saved directly with the CLI's
`--result-only` flag. A missing request ID returns `REQUEST_NOT_FOUND`.

```json
{"command":"session.receipt","session_id":"study","request_id":"edit-8","response_mode":"receipt_only"}
```

On v0.84.0, a full `session.receipt` lookup returns both the
original receipt and its document in one call. For a large document, use a
compact lookup first. Read `receipt_summary.revision` from the result, then
request a single history entry starting just before that revision. For
revision 8 in session `study`, send these two requests.

```json
{"command":"session.receipt","session_id":"study","request_id":"edit-8","response_mode":"compact"}
```

```json
{"command":"session.history","session_id":"study","after_revision":7,"limit":1}
```

Use the first entry in `result.entries` after checking its request ID and
revision. For revision zero, omit `after_revision`. If you already know the
revision, the history request alone returns the detailed receipt.

On Inkbolt 0.84.0, a 256-rectangle document with eight saved moves returned
73,389 bytes for the final full lookup on Windows. The two requests above
returned 1,515 bytes combined, including all changes. On native Arch Linux
under WSL2 the same comparison was 73,301 versus 1,339 bytes. The one-entry
page itself was 431 bytes on both hosts. The full and paged receipts matched
the saved originals for revisions 0, 4 and 8 at 1, 32 and 256 rectangles on
each host. With one rectangle, the full lookup took fewer bytes and one call.

## Keep a stateless edit as a snapshot file

On source builds after v0.88.1, pass `response_mode:"compact"` to
`document.create` or `document.edit` in a workspace. Inkbolt saves the
editable JSON in `.inkbolt/snapshots/<sha256>.json`. Pass the returned
`document_ref` directly to the next edit, render, transfer or publication.

```json
{"command":"document.create","id":"poster","kind":"vector","width":640,"height":480,"response_mode":"compact"}
```

For example, use the reference returned above to add a group.

```python
request = {
    "command": "document.edit",
    "document": created["document_ref"],
    "expected_revision": created["revision"],
    "operations": [{"op": "add", "item": {"id": "artwork", "content": {"type": "group"}}}],
    "response_mode": "compact",
}
```

The result includes the new revision, canvas and item counts, snapshot byte
length and an ordered change list with each operation's index, action and
item ID. If the list reaches the ordinary 8 KiB response budget,
`changes_truncated` is true and `change_count` gives the total. The saved
snapshot includes every edit. Request full output to obtain per-operation
details. Files contain the artwork. Supply any external asset and font roots
to subsequent calls, or use the same workspace defaults.

To choose the directory, supply `snapshot_root` on creation or editing.
This selects compact output by default and requires an existing directory.
Outside a workspace the path must be absolute. With neither output option
the commands return the original inline result. A repeated edit checks the
existing file's content before returning its reference. An occupied digest
filename with different content returns `SOURCE_MISMATCH`. A snapshot must
fit the 16 MiB expanded input budget for reopening.

For one 256 × 256 raster edit, the Windows CLI's full result occupied
524,739 bytes and its compact result occupied 617 bytes. Linux reopened
the file with its SHA-256 and a workspace-relative path, moved the pixel
layer and saved revision 2. Windows reopened that file and reproduced all
65,536 expected pixels. Both earlier snapshot hashes were also verified.
