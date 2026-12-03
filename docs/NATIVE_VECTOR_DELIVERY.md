# Editable native vector delivery

Use `format:"native_vector"` with `document.export`, ordinary create-only
publication, pinned saved references or background export jobs. For example,
pass this output object to `document.publish` in an existing workspace:

```json
{"file_name":"drawing.vector","format":"native_vector","scale":1}
```

The artifact is original editable text data with a project-owned header, an
empty prolog and explicit layer, path and artboard records. It has no embedded
snapshot or preview substitute. No program is executed and no external resource
is loaded. This is a native editing format, not a general PostScript/EPS export.
`vector.import` accepts the resulting text independently of its file extension.
See [native import](NATIVE_VECTOR_IMPORT.md) for its separate admission rules.

## Admitted document

Delivery requires an encoded-sRGB vector document with explicit, flat, normal,
fully opaque isolated layers. Each layer must contain at least one path.
Visibility and locks remain separate on layers and paths; normal path opacity
is preserved. Empty layers fail because the verified text consumer discards
them. Nested containers and root paths have no implicit restructuring.

Paths have one open or closed contour, nonzero winding and straight or cubic
segments. A fill and a stroke can be used separately or together. Both use
opaque solid eight-bit RGB. Width, cap, join, miter limit, dash lengths and
signed dash offset stay editable on the same path. Rectangles and
polygons expand to editable paths. Layer and object transforms are baked into
point controls without changing the source document. Other primitives retain
different approximation contracts and require explicit conversion beforehand.

For a stroked path, physical unit conversion and uniform scaling also scale
width, dash lengths and phase. Rotation, reflection and translation preserve the
pen. Shear and unequal axis scales on the combined placement fail, as do a
document-scaled pen, a brush, a width profile, arrowheads, custom curve
tolerance, a miter limit of one or a nonempty all-zero dash pattern.

Scene artboards are independent views over the same layer tree. Their names,
rectangles and lock fields are retained, with project-generated distinct UUIDs.
They require zero bleed, no guides and no background. Owned-subtree frames are
unsupported. A document without artboards receives one `Canvas` view matching
its logical viewport. Single-artboard publication selectors are unsupported;
deliver the complete native document.

Names must be nonempty printable ASCII. Layer/artboard strings and path-name
identities use their respective encodings. Spaces, literal underscores,
delimiters, backslashes and initial digits retain their distinction. Ambiguous
identity spellings such as a name consisting of ` x41 ` fail explicitly rather
than changing the name. Duplicate path labels are retained independently of
object IDs. Import generates new engine IDs; keep the snapshot for original IDs.

Resources, text, gradients, masks, clipping, effects, filters, nonnormal blends,
fill opacity, process inks/profiles, selections, channels and variant state are
not admitted. Hidden objects receive the same validation as visible ones.
Descriptive metadata requires an explicit `metadata_policy:{"mode":"strip"}`
when it would otherwise be embedded. No metadata envelope is hidden in the file.

## Units and limits

Source pixels map to points by `72 / resolution_ppi`, with the vertical axis
reversed. The receipt reports this matrix, source resolution, counts, data hash,
implicit-artboard status and losses. Reimport uses 72 pixels per inch and an
origin at the artboard union. Compare physical dimensions and placed controls
when source resolution differs; raw pixel dimensions are not equivalent.

Scale must be 1. Every delivered control/corner is bounded to an absolute 16,383
points, and artboard dimensions and their union have the same size budget.
Output is bounded to 16 MiB and passes the reader's syntax, item and per-path
budgets before it can be published. These are admission limits, not a claim
that every large production scene has completed external fidelity testing.
Cancellation and existing publication, retry and history contracts still apply.

## Verification and remaining scope

Original generated fixtures independently inspect emitted controls, physical
transforms, names and UUIDs; compare every pixel of integer artboards; reject
unsupported states; and exercise CLI/MCP, saved references, durable receipts
and background jobs. Controlled native open/save/reopen comparisons preserve
structure and native pixels, with exact engine pixels after reimport at the
same physical resolution. The build identities, original sources and detailed
external comparisons remain private under the research policy.

The stroke fixtures cover six combinations of paint and closure, including an
open cubic that returns to its start. Independent rectangle arithmetic checks
every pixel at 1× and 3×, including the painted seam of a closed path and the
exposed ends of an open path. A horizontal dashed line has a pixel-by-pixel
reference before and after a width edit and native reimport.

On Windows and Linux, four open/closed stroked drawings produced identical
bytes through 20 further native deliveries after the first export. Twelve
fill-only inputs produced identical import results and native output to
v0.88.1. For 18 curved drawings at two scales, every Inkbolt pixel matched
before and after native exchange and across hosts (552,960 pixels per host).
Two independent PDF renderers produced some different pixels on equivalent
curved dashes, including with the dash period written out in full. This
comparison used independently authored PDF pages as visual references.
External-editor save/reopen fidelity for strokes still needs verification.
External antialiasing, color management and opacity quantization can differ.
Matching controls do not establish cross-application pixel equality. Retain
source documents, snapshots and loss receipts. The original basic
layer/path/artboard requirement is [independently verified](NATIVE_VECTOR_ACCEPTANCE.md),
including exact pixels for its original opaque rectangular fixture. Empty
delivery layers, broader geometry, complex text/effects/links and complete
extended interchange acceptance remain open.
