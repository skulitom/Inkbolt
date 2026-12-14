# Agent discovery

For named SVG changes, start the source build with
`inkbolt --workspace "$PWD" mcp --tools edit`. This focused catalog offers
`inkbolt_svg_edit`, `inkbolt_session_history` and `inkbolt_session_receipt`.
Other modes keep their existing tools. Pass the relative input path and a
bare output stem. The first call saves the source at revision 0 and the
edit at 1. Use the saved number as `expected_revision` in place of the
source path when revising. The engine checks untargeted item records,
reopens the input and output revisions and hashes both files against the
publication receipts. Moving a group can also move its children visually.
Review the preview and any reported import or export losses.

See the generated [limit reference](LIMITS.md) for centralized resource ceilings.

In v0.84.0 and current source builds, `inkbolt mcp --tools essentials` starts
an agent with ten tools within a 24 KiB tool-array budget, including focused
lookup and the complete dispatcher. The v0.82.0 release uses `--tools core`,
which lists twenty-one everyday tools plus `inkbolt_run` within 96 KiB.
`inkbolt mcp` and `--tools full` retain the full per-command catalog. All modes
use the same typed executor, editing semantics, output envelopes, images,
cancellation and session receipts. Catalog mode changes discovery only. Use the
separate [response mode](AGENT_RESPONSES.md) to shorten durable session replies
and [paged inspection/preview format](AGENT_INSPECTION.md) for focused reads.

Essentials directly lists `session.create`, `session.apply`,
`document.inspect.page`, `document.preview`, `document.check`, `session.publish`,
`asset.import`, `font.import`, `schema.lookup` and `inkbolt_run`. Create a blank
document, choose a preset or import artwork through the dispatcher before saving
it as a session. Other operations, including dry runs, receipts and history,
remain reachable through that same dispatcher.

Essentials defers larger `action`, `options` and `output` trees. Their
`x-inkbolt-schema` supplies a command name and working `select`; use those exact
values with `schema.lookup`. Required top-level fields, scalar choices, defaults
and full pinned-document/file alternatives remain visible. Generated titles and
repeated dialect annotations are omitted; the [MCP tool specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#tool)
defaults these schemas to JSON Schema 2020-12. Workspace path rules
appear once per tool. In five-attempt comparisons with the core catalog, median
token use fell on layout edits and rose on text repair. [Catalog evaluation](BENCHMARK_ESSENTIALS.md)

The core catalog covers document creation, inspection, object queries, edits and previews; session creation, reads, edits, dry runs, checked proposals, receipts, history, comparisons and publication; image/font import; and focused schema lookup. Specialist commands remain available through `inkbolt_run`:

```json
{"name":"inkbolt_run","arguments":{"command":"document.export","arguments":{"document":"<snapshot object>","format":"svg"}}}
```

The inner arguments are ordinary engine fields without `command`. Optional `response_format` belongs to the outer arguments. The dispatcher is conservatively annotated as potentially mutating; individual commands retain their actual effects. Unknown commands, recursive dispatch, unexpected fields and malformed nested arguments fail before execution. It cannot bypass revision checks, resource validation, locks, retries or create-only publication.

All catalogs retain deterministic eight-tool pagination. The smaller catalogs
start with `inkbolt_schema_lookup` and `inkbolt_run`, so their first page provides
access to every command and its arguments. Remaining compact tools and the full
catalog use alphabetical name order. Capabilities report the compact entry
points in `agent_discovery.mcp_compact_first_tools`.

Cursors belong to their catalog mode and order version. Compact cursors now use
`inkbolt-tools-core-v2:`; essentials uses `inkbolt-tools-essentials-v1:`.
Cross-mode and old compact cursors fail explicitly rather than resuming
at a different tool. Full-catalog cursors are unchanged. Treat cursors as opaque
and begin discovery without one on a new connection. Discovery mode and order
are fixed for the lifetime of the process; no environment variable silently
changes an existing client.

## Linked graphics

Use `{"command":"schema.lookup","name":"handoff.quickstart"}` for a working
two-frame raster example. It builds frames from visible layers, sets their
individual holds and exports a saved revision for a video timeline. Adapt
the pixels, dimensions and timings to your artwork. The reply also shows
which part of the export to keep for a later revision. [Graphics handoff](HANDOFF.md)

## Named SVG edits

Source builds expose `svg.edit` through `inkbolt_run` in essentials and core,
or directly as `inkbolt_svg_edit` in full. In a workspace with the
[example SVG](SVG_EDIT_EXAMPLE.md), pass these arguments to `inkbolt_run`.

```json
{"command":"svg.edit","arguments":{"source_path":"diagram.svg","session_id":"poster","request_id":"move","edits":[{"target":"badge","move_by":[6,3]}],"out":"revised"}}
```

MCP includes a bounded PNG. Set `inline_preview` to false to skip it.
To revise, replace `source_path` with `expected_revision` from the response,
choose a new request ID and output stem and supply the next edits.
Use `svg.import` for explicit font bindings, image resources, the full
source mapping or ambiguous names. See [import limits](SVG_IMPORT.md).

## Vector quickstart

For a new vector graphic, request the following from a source build.

```json
{"command":"schema.lookup","name":"vector.quickstart"}
```

The reply contains the editable postcard and its PNG request, a font import,
an editable text item, session creation and snapshot publication. Copy the
parts you need. Supply your own font and license paths if you add a label.
Save the assembled document in a session, then use its ID and revision to
publish the snapshot and PNG. Each publication needs a fresh output filename.
Reading the examples leaves the workspace untouched.

For an existing SVG, use
`{"command":"schema.lookup","name":"svg.quickstart"}` through the CLI and MCP.
The `svg.import` lookup links to it. The guide includes a two-shape fixture
and a Python script that finds one path by its source ID, moves it and
publishes both formats from the saved revision. The same example runs with
the v0.86.0 download. [Move one object in an SVG](SVG_EDIT_EXAMPLE.md)

To place a PDF page or EPS drawing on builds from `ac75a9b`, request
`{"command":"schema.lookup","name":"page.quickstart"}`. Both import schemas
link to the guide. It shows how to move the clipped frame onto a larger
sheet and publish the editable document and PDF.
[Place a drawing on a new sheet](PAGE_PLACEMENT_EXAMPLE.md)

## Screen artwork

Version 0.85 includes a guide to saving an editable screen
graphic and a transparent PNG. Request
`{"command":"schema.lookup","name":"screen.quickstart"}`. The reply includes a
256 × 256 beacon example and a short Python function that shows how to assemble
four ordinary JSON requests. Choose a screen size, editable items, source
metadata and two unused filenames. A client in any language can issue the
requests shown in the function.

The first request creates the preset. The second attaches the artwork to its
artboard and saves an editable snapshot. The final two preflight and publish
the PNG using the saved filename and its SHA-256. The preset supplies the
color, transparency and metadata-stripping settings. If PNG delivery fails
after the snapshot was saved, that source is available for review or retry.
[Versioned screen presets](PRESETS.md#screen-artwork) · [Example function](../examples/publish_screen.py)

## Place an image

For a composition that starts with an image, request the image quickstart.

```json
{"command":"schema.lookup","name":"image.quickstart"}
```

Run the returned `import_image` request with your own source path. Copy
`result.asset` into `save_session.document.assets.photo` and use its width
and height for the image item. Use the same dimensions for the canvas to fit
the original. The descriptor pins the pixels by SHA-256. You can move or
resize the placed layer while both the original file and the stored image
retain their contents. Set the item's `locked` field when you want to prevent
those edits. Add any other items, save the session, and publish the desired
revision using the returned snapshot and PNG requests.

## Focused schemas

Use `operation.fields` to find edits by a case-sensitive substring of their
name or an exact top-level input name. For example, `select:"stroke"`
finds the `stroke`, `vector`, brush and outline edits. To change the width
of an existing pen, send `{"op":"stroke","id":"outline","width":2}` using
the actual item ID. The width follows the pen’s existing scaling setting.
In v0.86.0 and v0.87.0, `operation.fields` searches edit names only. Use
`vector` there, retaining the existing geometry, fill, fill rule and stroke
and changing only `stroke.width`.

```json
{"command":"schema.lookup","name":"operation.fields","select":"mask"}
```

Each key in `operations` is an `op` value. Its entry lists the edit's required
and optional inputs. Omit `select` to list every edit. A search with no matches
returns an empty object in `operations`. To get an input's type, allowed values
or nested structure, look up the matching edit by name.

If you know which edit you need, request its operation by name. For example,
this returns the inputs for cloning a patch, including the sampling and
transform fields.

```json
{"command":"schema.lookup","name":"operation","select":"retouch"}
```

Use `story/Slot` for one linked text frame's layout fields,
`selection_shape/field:boundary/polygon` for polygon points, or
`mask_from_selection` to turn an existing selection into a mask. Each is
a `select` value for the same request.

In an MCP client that reads `structuredContent`, set
`response_format:"structured"` in the arguments to `inkbolt_schema_lookup`.
On 0.85.1 the retouch lookup above returned the same schema in 2,182
bytes of tool-result JSON, compared with 4,263 using the default format.
[Measured schema lookups](BENCHMARK_RESULTS.md#a-focused-lookup-during-local-image-repair)

One lookup shows the inputs for a family of commands.

```json
{"command":"schema.lookup","name":"command.fields","select":"session"}
```

This example lists each session command with its required and optional fields.
Use the part before the first dot in a command name to select a family, such
as `job`, `document` or `handoff`. Omit `select` for all commands. With an
active workspace, the field lists reflect its default roots. For a field's
type, allowed values and nested inputs, look up its command with
`select:"field:NAME"`.

For a single command, set `select` to its full name, such as
`document.publish`. The reply contains just that command's required and
optional inputs for the current workspace. Use `field:schema` to select the
`schema` command alone when its name is also a family. A bare `schema` still
includes `schema.lookup`.

With a workspace selected, the compact JSON CLI response is 799 bytes for
`job`, 1,999 bytes for `session` and 9,287 bytes for all 96 commands,
including the response envelope and excluding the trailing newline.

For CLI discovery, `inkbolt --help` (or `-h`) returns one successful JSON envelope
with compact usage, request examples and the focused lookup path. It does not
read stdin or execute those examples. `--workspace ABSOLUTE_DIRECTORY` may precede
the help flag, with the usual existing-directory validation. Capabilities report
the supported flags in `agent_discovery.cli_help_arguments`.

CLI help includes `workspace_defaults`. These paths are
relative to a workspace explicitly selected with `--workspace`; help never
selects or creates one. Image and font `store_root` defaults appear separately
as `image_store_root` and `font_store_root` in this description.

The schema index's `example_queries` lists focused examples for font import,
session creation and review, an empty document, text content, and operations
for editing text, moving items, combining shapes and changing a fill.
Those lookups include `example` beside the schema or outline, with
`kind`, `value`, `requires` and `usage`. Each complete example is bounded to 2 KiB.
`schema_bytes` continues to measure only the validation schema. Nested routes
to the same selected type return the same example. Discovery never executes it.

Request examples need the declared workspace, original input files and unused
or existing session IDs. Content and operation examples are fragments with
explicit font/item prerequisites. Bind the imported font descriptor in
`document.fonts` and use that ID in the text style. A text operation replaces
the complete frame: copy the existing frame and change only intended fields
when repairing artwork. These examples cover a focused subset; they do not
imply every operation has a recipe or establish model-efficiency gains.

To save an editable file, use the [snapshot publication example](AGENT_WORKSPACE.md#snapshot-file-input).

`schema.lookup` is a read-only CLI/library/MCP command. The original argument-free `schema` command still returns the complete engine schema unchanged in shape.

```json
{"command":"schema.lookup","name":"index"}
{"command":"schema.lookup","name":"document.create"}
{"command":"schema.lookup","name":"operation"}
{"command":"schema.lookup","name":"operation","select":"transform"}
{"command":"schema.lookup","name":"operation","select":"reorder"}
{"command":"schema.lookup","name":"document.edit","select":"Operation","full":true}
{"command":"schema.lookup","name":"document.publish","select":"field:output/field:format"}
{"command":"schema.lookup","name":"document.preview","select":"field:options/field:focus"}
{"command":"schema.lookup","name":"session.apply","select":"edit"}
{"command":"schema.lookup","name":"session.apply","select":"Action/edit"}
{"command":"schema.lookup","name":"session.apply","select":"Action/edit/Operation/transform"}
```

`name` accepts any engine command or a shared type alias: `document`, `operation`, `action`, `item`, `content`, `geometry`, `paint`, `resources`. Command schemas describe the shared JSON interface without the command tag; they do not include MCP-specific text presentation fields. Top-level snapshot arguments include pinned saved-revision and hashed-file alternatives, and supported session commands, `document.create` and `document.edit` include `response_mode`. Stateless compact output returns a [reopenable snapshot file](AGENT_RESPONSES.md#keep-a-stateless-edit-as-a-snapshot-file). A configured workspace adjusts defaultable roots before outlines and sizes are calculated; see [workspaces and references](AGENT_WORKSPACE.md). The transfer operation exposes the same three source choices through `schema.lookup` with `name:"operation"` and `select:"transfer"`. The legacy typed Rust request schema keeps its inline document fields.

Results report `detail`, `name`, `select` and the serialized `schema_bytes`. Schemas through 12 KiB return `detail:"full"` and `schema`, including every referenced definition. Larger schemas return `detail:"outline"`, fields, tagged variants and reachable definition names. An outline is not a validation schema. `full:true` always requests the complete selected schema. The index is already complete and rejects `select` and `full:true`.

`select` chooses a public field (`field:output`), a variant (such as `transform`) or a
reachable definition. Use the listed name or write `definition:NAME` explicitly.
For example, `name:"document.export", select:"definition:ExportFormat"` returns
the available file formats. Use `select:"field:pdf_options"` for PDF settings
regardless of their generated type name. The [pen-edit trials](PAGE_PLACEMENT.md#looking-up-export-settings-during-the-same-edit)
report actual lookup traffic. For a named type, its exact root name can start the selector when `agent_discovery.schema_type_root_selector` is true.
For example, `name:"document", select:"Document"` returns the document
outline, and `Document/field:width` selects its width. Separate components with
`/` to follow nested selections.
Each outline variant supplies its complete next `select` value; keep the same
`name`. For example, the `Action` outline under `session.apply` advertises
`Action/edit`. Its operation can then be selected with
`Action/edit/Operation/transform`. Definition names remain directly selectable
from the named root. Shared aliases such as `action` and `operation` remain
available; generated definition names come from the current schema.

Source builds after v0.84.0 support field selectors and input summaries.
The ordinary `document.publish` lookup shows three alternatives on its
`document` field. Pass the inline snapshot, a saved revision with `session_id`
and `revision`, or a file with `file_path` and its lowercase hex `sha256`.
The saved revision also requires `session_root` outside a workspace.
The same reply shows the `output` object's required inputs and format choices
under `object_inputs`. Object summaries stop after one level.
Each outline field supplies its `select` path. A field path can follow a
referenced object, including an optional object with a single non-null shape,
or continue into a tagged variant such as `field:action/edit`. An untagged
union with several object shapes lists its alternatives. Use `full:true` on
the field for all constraints, including nullability, defaults and definitions.

Once a field is selected, an exact nested field name can omit the repeated
`field:` prefix. For example, `document.export` accepts
`field:pdf_options/color`, and `session.publish` accepts
`field:output/pdf_options/color`. Returned child paths use the full spelling.
Use the explicit field selector when a nested name also identifies a variant.

An exact variant tag can select the value of a direct field. For example,
`session.apply` with `select:"edit"` gives the same schema and navigable child
paths as `field:action/edit`. This shorthand works when exactly one direct
field owns the tag. A variant or definition at the current level takes
precedence. If the tag also names a property or matches multiple fields,
use an explicit field path. Case corrections still require the caller to
choose the suggested spelling.

Unknown names/selectors still return `SCHEMA_NOT_FOUND` without echoing unknown
text. Error `details.field` identifies `name` or `select`, and
`details.schema_lookup` is a complete working request for the available choices.
An unambiguous case correction or nested variant can also produce
`details.suggested_lookup`; the caller decides whether to use it. Ambiguous
variants are never chosen automatically. Empty components and definitions not
reachable from the current selection fail. Names and entire selector paths are
limited to 128 UTF-8 bytes. Selection and error recovery never execute edits.

Every JSON CLI request needs a top-level string `command`. If it is missing
or has the wrong type, or the name is unknown, the error includes a ready-to-run command index query
in `details.schema_lookup`. This works with or without `--workspace`.

`reorder.index` is the final zero-based position among items with the same parent,
including the moved item; root items are siblings. For two children, valid indexes
are 0 and 1 regardless of their offsets in `document.items`. Reorder preserves
parentage and does not prescribe the flat array's global storage order. The focused
operation schema explains this scope, and an out-of-range error reports the sibling
count. Inspect parent IDs and sibling order before choosing the index.

Compact listings defer large document, operation, item, content, geometry and paint definitions. Their descriptions and `x-inkbolt-schema` annotations identify the lookup. Deferred paint accepts both solid RGBA arrays and paint objects. These intentionally abbreviated listings do not replace runtime validation: the shared Rust request types still reject unsupported semantics and unknown fields.

## Measurement and evidence

`python tools/measure_discovery.py` reports catalog and focused-schema sizes from an existing local build. It records executable and source fingerprints, source changes during measurement, request counts and elapsed discovery time. Use `--output <new-external-file.json>` to retain a create-only report outside the repository. It never builds, edits documents or awards checkpoint credit. Matching source identity across a run does not prove that a supplied executable was compiled from those sources; record the build separately.

The 9 October 2026 planning probe of the previous local build measured 68 tools over nine pages, 2,769,677 catalog wire bytes, 85,548 capability-response bytes and 165,107 full-schema-response bytes. This is a historical observation, not evidence of agent task success or an independently reproducible old-build benchmark.

`tests/agent_discovery.rs` checks the compact byte budget, reachability, reference closure, outline/selection behavior and advertised-command agreement. `tests/test_agent_discovery.py` exercises independent CLI/MCP processes, direct/routed pixel results, invalid inputs, durable replay, stale revisions, undo and create-only publication. Existing MCP tests continue to cover protocol framing, duplicate keys and cancellation. Real model-driven task benchmarks remain separate work in [agent readiness](AGENT_READINESS.md).
