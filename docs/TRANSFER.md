# Transfer artwork between documents

The [limit reference](LIMITS.md) and `capabilities.document_transfer` report the
prefix and generated item-ID bounds used by validation and naming. A readable
prefixed ID uses the shared identifier limit; longer IDs retain the existing
hash-suffix fallback. Numeric bounds and collision behavior are unchanged.

The atomic `transfer` edit copies selected source subtrees into the destination snapshot, including the ancestor containers and transitive references needed to keep them structurally valid. It supports ordinary vector and raster document contents within their existing kind constraints. Both source and destination inputs remain unchanged; the returned document is the result. The same operation is available through CLI edits, MCP and durable session batches.

```json
{
  "op": "transfer",
  "transfer": {
    "source": {"...": "complete source snapshot"},
    "ids": ["library-layer"],
    "prefix": "imported",
    "parent": null,
    "verify_resources": false
  }
}
```

Use the generated request schema for a complete typed snapshot. `ids` contains 1..256 distinct existing source IDs. Selecting both an ancestor and a descendant copies that subtree only once. The source is validated before traversal, including inactive variant rows and reusable definitions. Unsupported cross-kind content fails normal document validation; it is never rasterized or converted implicitly.

## Place artwork from a saved source

In the JSON CLI or MCP, use the source session ID and revision in
`transfer.source`. This example copies a placed page from revision 0 of
the `library` session in the selected workspace. The receiving document
gets a new item with ID `figure-placed-page`.

```json
{"op":"transfer","transfer":{"source":{"session_id":"library","revision":0},"ids":["placed-page"],"prefix":"figure"}}
```

The same edit can read a published snapshot. Set `source` to an object
with `file_path` and the SHA-256 from its publication receipt. The source
file and session use the [workspace path rules](AGENT_WORKSPACE.md).
Opening a reference copies the same artwork as sending that snapshot inline.
A dry run, proposal application and same-ID retry can use different forms
for the same snapshot. A later source revision requires an explicit pin.
If a source is unavailable after a committed edit, retrieve its original
receipt with `session.receipt`.

A transfer retains the source's item and resource descriptors. Its
`verify_resources` option checks the destination's asset and font stores.
Each resolved source counts toward the normal expanded-request byte limit.

On Windows and Linux, one dry run placed a selected PDF page and an EPS frame.
Its compact JSON request used 9,507 bytes with inline sources, 507 bytes with
two saved revisions, or 641 bytes with two hashed files. These counts cover
the edit request after saving the sources. All three forms yielded the same
proposal. Both hosts reproduced the original sheet byte for byte after the
source sessions advanced.

### Finding the transfer operation in an editing task

A Windows trial compared `de9a373` with `eac9bec`, using Codex CLI 0.160.0
and caller-selected Luna at medium reasoning effort. Each attempt started
with the same three session files. The prompt asked for two visible historical
frames, separately editable on a single saved sheet, plus a native-ink PDF.
Five pairs alternated which build ran first. The judge checked both source
libraries, the destination revision, artwork, positions, paper and color
profile, reproducibility from that revision and rendered pixels in three
readers at 72, 144 and 288 dpi.

| Result | Earlier build | Pinned transfer available |
| --- | ---: | ---: |
| Complete deliveries | 0/5 | 2/5 |
| Attempts using the transfer operation | 0/5 | 0/5 |
| Attempts requesting a revision number as a snapshot name or value | 4/5 | 5/5 |
| Median engine calls / failed calls | 32 / 6 | 18 / 4 |
| Median engine request / response bytes | 2,129 / 43,793 | 1,036 / 54,251 |
| Median client tokens, including cached input | 279,464 | 298,532 |
| Median time | 96.7 s | 67.4 s |

The two successful attempts copied individual items and swatches. Both PDFs
matched all nine reader comparisons and exported identically from the saved
revision. All ten attempts preserved both input library files. The medians
include failures. No attempt requested the transfer schema, so these results
do not measure a model saving tokens by using pinned transfers. Inference
call counts were unavailable. The retained comparison has SHA-256
`ba70425886549ece24c1d0bc7cf8d0e1d2c964fd6f08c1978b8580d3661bbc5b`.

Five subsequent attempts on `bd6d2ff` used the same prompt, model, client
and three library and sheet files. The session read schema and numeric-name
error now explain historical references and where to find the transfer
operation. All five attempts queried its schema. Four applied a transfer
with a saved source. Two put the transfers and moves in one revision and
delivered the correct PDF, with exact pixels in all nine reader checks
per delivery. Two split the work across revisions and one stopped before
committing artwork. All five preserved the library files.

Complete workflows remained at 2/5. Median engine calls rose from 18 to 23,
median input/output traffic from 1,036/54,251 to 2,351/99,311 bytes, and
median tokens from 298,532 to 417,390. Median time rose from 67.4 to 87.5
seconds. The follow-up ran after the first batch. The evidence shows agents
found the operation, while the W5 correctness and efficiency gate remains
open. The retained follow-up comparison has SHA-256
`248d96b51698cd01f6e3b66c787304bbb41089c951cdc56fddb533b84e15ca7a`.


## Identity and hierarchy

Every copied item retains its name, content and settings. Duplicate names are allowed; IDs identify objects. Copied IDs are `prefix-source_id`. The prefix uses 1..32 valid ID characters. If that combination would exceed 128 characters, the suffix becomes the lowercase SHA-256 of the source ID. Any collision with an existing or generated destination ID fails the whole batch with `ID_CONFLICT`; existing objects are never replaced. Image and font dictionaries use separate namespaces and the same mapping rule.

Selected subtrees keep source sibling order. Only their ancestor containers are added, without unrelated siblings, unless a dependency requires them. Closure includes component definitions, nested component replacement content, mask sources, clipped-layer bases and bound-adjustment bases. All copied parent/reference IDs and component override keys are remapped together. Receipts report the complete maps and any source IDs included as context rather than explicitly owned selections.

Ordinary copied roots append at the destination top level or beneath the optional `parent`. The parent's inverse world matrix adjusts those root transforms to retain source world coordinates. Resource definitions remain top-level, retain definition coordinates and keep sharing among the transferred placements. Each transfer creates independent definitions; editing one imported copy does not edit another transfer or its source. Existing dependency locks and reference validation prevent deleting definitions or overridden children while references remain. Removing a complete independent hierarchy is an ordinary atomic edit.

Source locks do not prevent a read-only copy and are retained in the result. A locked destination parent, ancestor or dependent instance prevents transfer into that container. Source and destination coordinate, item, path, resource, nesting and snapshot limits still apply; an inverse placement that cannot fit stored coordinates fails explicitly.

## Resources and document context

For a sheet with repeated copies of a PDF page, set `reuse_spot_plates: true`
inside `transfer` on the second and subsequent copies. Inkbolt shares a spot
when both swatches declare the same `pdf_colorant` and their full-strength
alternate definitions match, including the profile and conversion settings.
The destination keeps its plate label. Each placement keeps its own path
tints and tint swatches. The receipt's `swatch_ids` identifies the shared
destination swatch. Editing that swatch's alternate updates every placement
that prints on the plate. A conflicting alternate fails the batch. The
default transfer continues to require independent resource definitions.

Only image/font descriptors used by the copied content are imported, including text style ranges and nested component replacement content. Unused source dictionaries and inactive source dataset references are not imported. Original image identities, crops, font faces, provenance and license identities persist. Embedded image bytes stay embedded; stored bytes remain in their content-addressed external stores. This edit performs no file copying or publication.

By default `verify_resources:false` has the same structural contract as ordinary snapshot edits. To verify imported external bytes before accepting the transfer, set it to true and supply the destination edit's `asset_root` and `font_root` (or the session's stored bindings). Missing, corrupt or differently bound bytes fail with the new destination resource ID. The caller must use stores containing the required immutable blobs; existing import commands can prepare stores from explicitly provided original files. Render/export always performs its normal resource checks. No system-font fallback, path guessing or network access occurs.

Source-selected variant values are copied as ordinary editable values. Dataset definitions, captured base values, canvas settings, pixel selection, channels and resolution stay with the source. Destination datasets and canvas state remain unchanged. The receipt names the source's selected dataset and discloses these boundaries. Full variant-library transfer is separate from artwork transfer.

Global source light directions are pinned as explicit local azimuths on copied shared-light shadow effects, including hidden effects and reusable definitions. The destination's global light stays unchanged. Later destination global-light edits therefore do not unexpectedly alter these imported directions; effects remain editable.

The destination viewport, backdrop and parent appearance govern compositing. Copying a selection cannot promise the appearance contributed by omitted siblings, a different background, canvas edges, or a destination parent's clips and opacity. Source hierarchy and coordinates are preserved, including linked/unlinked masks and editable artboard guides. Independent artboard export keeps its established local-viewport contract.

## Receipts, persistence and verification

Each edit receipt includes source document ID/revision, a SHA-256 of its typed JSON serialized with sorted object keys, selected IDs, included context, item/asset/font maps, pinned light bindings and resource-verification status. It contains no runtime resource paths. The source hash identifies the supplied normalized snapshot, rather than the formatting of an original JSON file.

Edits remain all-or-nothing, with expected-revision checks and cooperative batch cancellation. Session history retains the copied document and complete change receipt; undo/redo and safe retries use the existing durable contract. Request and snapshot byte limits remain unchanged. An oversized transfer fails explicitly rather than dropping artwork.

`tests/test_transfer_cli.py` verifies exact nested-layer pixels, duplicate names, independent rational affine placement, reference closure and remapping, masks/artboards, original font/image bytes, resource and ID conflicts, safe deletion, dependency locks, variants, lighting, limits and persistent MCP history. `examples/transfer_workflow.py` publishes an original reusable icon library and two independent placements, then edits one imported mark while preserving the source.

The destination keeps its `output_profile` when artwork moves between documents. An isolated group or placed PDF frame can carry its own `pdf_blending_profile`. Transfer copies that profile with the item so translucent artwork can retain its local blending space on a different sheet. Image import provenance and source-profile hashes remain attached to copied asset descriptors.
