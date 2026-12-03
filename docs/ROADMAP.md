# Roadmap and verified scope

[FIX_PLAN.md](../FIX_PLAN.md) is the primary development plan and takes priority
over all earlier plans, including this roadmap. Use the notes below as supporting
scope and implementation history; resolve planning conflicts in favor of FIX_PLAN.md.

**The engine registry has verified 164 of 167 checkpoints (98.20%).**

Large vector canvases now support bounded overview images without full-size
pixel allocations. Original 10,000/20,000-point square cases, a 5,000-object
overview and independent text/image/mask/coordinate checks cover this review
path. The original resource checkpoint is now independently verified; the wider scale
gate remains in progress. See the [resource acceptance](VECTOR_RESOURCE_ACCEPTANCE.md)
and [large vector documents](LARGE_VECTOR.md).

The original basic native vector requirement is now independently verified:
the original layers, paths and artboard survive native import, editable delivery,
native save/reopen and reimport, with exact structure and every pixel checked
against the original fixture and an independent calculation. See
[the acceptance audit](NATIVE_VECTOR_ACCEPTANCE.md).

Native import and delivery now preserve ordinary editable strokes on open and
closed paths. External-editor stroke fidelity remains part of the extended
checkpoint. See the [native delivery contract](NATIVE_VECTOR_DELIVERY.md).

The [curved Boolean checkpoint](DEVELOPMENT_STATUS.md#curved-boolean-checkpoint-evidence)
now covers editable curves, shared edges, self-intersections and disconnected
regions under the declared precision policy. The three remaining checkpoints
cover native vector interchange, page interchange and layered raster interchange.
All 167 original acceptance criteria remain unchanged. The separate [agent-readiness plan](AGENT_READINESS.md)
still requires its remaining scale, model-trial, comparison and final workflow
evidence; the engine percentage does not measure completion of that goal.

An explicit [editable point-text import](LAYERED_TEXT_IMPORT.md) now reconstructs
the admitted local/global authoring subset with pinned fonts, retained baselines,
groups, masks and nested sources. Source-defined named styles now resolve within
the declared subset; unmapped native tables and inheritance still fail; the original extended raster checkpoint is unchanged.

## Earlier implementation milestones

The notes below retain their original milestone counts and limitations.
[features.json](features.json) and the current feature contracts govern present
status; historical counts are not the current total.

Native vector import now maps an admitted editable stream into flat layers,
closed line/cubic RGB paths and shared artboards, preserving visibility, locks
and opacity. Explicit color interpretation, strict compression/framing checks
and source-preserving failures bound this subset. Original editable-text
[native delivery](NATIVE_VECTOR_DELIVERY.md) now supports the declared subset
through CLI/MCP, pinned publication and durable jobs, with native save/reopen
structure and pixel comparisons. Empty layers, broader semantics and both
original interchange checkpoints remain unfinished. See
[the import contract](NATIVE_VECTOR_IMPORT.md); the registry remains 161/167.

Shared scene artboards now retain one editable vector layer tree across multiple
views, with independent placement, bleed, saved history and image/SVG/PDF
delivery. Existing owned-subtree artboards retain their behavior. This removes a
model limitation for native interchange; complete native import/delivery
and both original interchange checkpoints remain open. See
[scene artboards](SCENE_ARTBOARDS.md).

Shared point placement now bounds arithmetic after matrix construction, recovering
small residuals from cancelling products without changing source coordinates.
Independent rational placement, visible geometry and 5,000-object checks cover
the change. This advances the remaining precision audit; it does not complete the
original resource checkpoint or change the six-checkpoint acceptance criteria.

Tiled rendering now covers detail, local creative and spatial filter families,
preserving global noise, mosaic, row-parity and field coordinates across tile and
codec-strip boundaries. Full normal replacement avoids redundant blend work;
rank scratch remains charged under unchanged memory/work limits. Independent
native-depth and two-megapixel edit/history checks extend the scale evidence.
Nonlocal/wrapped filtering, broader production compositions and complete A5
acceptance remain open; the six original engine checkpoints are unchanged.

Native PNG import now decodes Adam7 pass rows directly into final block buffers.
Exact coverage checks preserve every sample across all seven passes, with no
separate complete decoded or normalized frame. PNG sample imports also require
the zlib checksum before publication. Independent filtered-stream fixtures cover
all channel/depth combinations, transparency, empty passes and late failures.
Encoded input and unfinished blocks remain resident; broader A5 scale acceptance
and all six original unfinished checkpoints remain open.

Curve combinations now preserve rational crossing points whose positions along
the source cubic are quadratic irrationals. Exact controls and comparisons across
two quadratic fields retain small loops, shared junctions and source geometry;
independent radical-area and inverse-coordinate checks verify the results.
Proven unsupported tangencies with irrational world coordinates fail promptly.
General fixed algebraic junctions remain unfinished, so the six original
checkpoints and 161/167 registry remain unchanged.

Certified curve combinations now locate rational contacts between general cubic
pairs, align shared quadratic projections, and preserve non-dyadic nodes and
cusps. Independent filled-region and area checks cover all four combinations,
source subdivision, reversal and affine placement. Irrational fixed contacts
and broader deformation certificates remain open; the advanced boolean
checkpoint stays in progress and the registry remains 161/167.

Native text import requirements now accept explicit content-pinned font choices
and verify their retained licenses and exact face names. Global story references
take precedence over stale local font caches. This completes the font-selection
diagnostic contract; editable layout reconstruction and source font identity
remain unproven, and the six original checkpoints remain open.

Native character diagnostics now reconcile explicit type-1 fill/stroke values
and baseline codes. Global kerning and decoration modes remain distinct from
legacy local flags; unknown paint data is reported without interpretation.
Color conversion, decoration geometry, inheritance and editable text import
remain open. The six original checkpoints are unchanged.

Native paragraph diagnostics now reconcile explicit alignment, indentation,
spacing, hyphenation and observed composition controls across local caches and
global stories. Missing values remain unknown, and the differently encoded
legacy hyphen limit stays separate. This supplies reconstruction requirements;
complete paragraph semantics and editable incoming text remain unfinished.

Retained character scaling and baseline shifts now provide the geometry controls
needed for incoming native text reconstruction. Shared shaping, metrics, paths,
linked stories and outlines retain these values; explicit native delivery maps
them with tracking compensation. Full style/paragraph mapping and incoming
editable text remain open; the six original checkpoints are unchanged.

Ordinary frames now have explicit [first-baseline controls](FIRST_BASELINE.md),
using pinned font metrics or fixed offsets without changing the frame clip.
This prepares the geometry mapping required by editable native text import;
global style reconciliation and the import contract remain unfinished.

Incoming text diagnostics now include the selected global story's authoritative
characters, run/font references and comparison with the local record. Story
indices are independent of layer order. Independent frame references now expose
bounded point/rectangle geometry, frame transforms and first-baseline controls;
unsupported paths and broken references fail explicitly. Structural agreement does not establish
editable style or layout reconstruction; incoming text remains unsupported and
the original six checkpoints remain open. Character diagnostics now compare
explicit known controls across independently partitioned runs, report stale or
missing local values and expose global-only feature switches. Unmapped style
and paragraph semantics, pinned font binding and reconstruction remain open.

The [agent task benchmark](AGENT_BENCHMARK.md) now has twenty independently
judged scripted CLI/MCP adapters within the unchanged twenty-task inventory.
Release identity, exact traffic and per-task measurements are retained; missing
adapters and failures prevent complete-suite acceptance. Linked text, mixed-script
typography, masked effects, inherited layouts and profiled native-ink print pages
now have complete declared task oracles. Output cancellation and supervisor
interruption/restart retain pinned pixels, one publication and complete owned
process accounting. A two-megapixel synthetic photographic fixture checks a
reviewed native clone patch, complete 16-bit output/history, unchanged resources
and a fixed 256 MiB engine commit budget. Linked animated graphics verify an
explicit saved Cutbolt revision, unchanged historical deliveries, decoded
alpha/color/timing and consumer process-tree memory. Actual
model trials and matched Cutbolt comparisons remain required. The engine registry
stays at 161/167.

Versioned typed document presets and a reviewed-edit/publication example now
package common screen/social and physical-page workflows. Explicit dimensions,
alpha/color choices, exact physical trim, bleed units and create-only delivery
share existing engine contracts. This advances A7; the complete benchmark,
platform gates and six original engine checkpoints remain required.

The agent-readiness handoff work now has a versioned still/sequence manifest,
explicit clock/alpha/end policies, source and file identities, complete-file
inspection and a runnable source-revision workflow. This advances A7 without
awarding any of the six remaining engine checkpoints or implying model-task
acceptance; see [the handoff contract](HANDOFF.md).

Affine determinant decisions now preserve the existing exact binary64 cutoff
under product cancellation. Inverses use bounded ordinary coefficients or an
exact rational fallback with checked rounding. Independent boundary and saved
history tests cover this fix; arbitrary inverse composition and sampling still
require the complete resource/precision review.

Parent-relative editing now certifies complete transform expressions, including
anchors, reparenting and scalar/artwork mask placement. Independent rational
fixtures cover previously rejected valid edits, visible retained artwork and
durable history. Transfers, clips, mask/artboard placement, path points, layout
moves, dimensions, preview maps and SVG coordinate conversions now share ordered
forward/inverse expression evaluation. Independent rational and visible export
fixtures cover the additional cancellation fixes. Input normalization, world
recomposition and final sampling remain part of the full resource/precision audit;
these fixes do not complete the original checkpoint.

Deep transform hierarchies now use a bounded-error ordinary path and exact
composition when large nearly inverse matrices make that necessary. Independent
rational and pixel fixtures include a 5,000-object shared hierarchy, bounded
cache overflow and durable revisions. Transform and inspection reuse stays within
one immutable calculation. This improves the resource/precision workstream;
the complete original checkpoint audit and overall agent-readiness gates remain
required, with the verified registry still at 161/167.

Retained vector preparation now preserves cancellation through certified warps,
dimensional profiles and recursive validation. Oversized dimensional profiles can
fail as soon as an exact nonredundant-vertex bound proves the existing edge budget
is exceeded. Collinear subdivisions, accepted geometry, history and publication
contracts are preserved. This improves bounded work and routine feedback; the
complete resource/extreme-scale acceptance review and the original six open
checkpoints remain required.

The accepted [agent-readiness plan](AGENT_READINESS.md) tracks interface efficiency, operational recovery, practical workloads and benchmark evidence separately. Compact discovery and focused schemas add no credit to the 167 original engine checkpoints.

Opt-in [native block documents](NATIVE_SAMPLE_STORAGE.md) now retain multi-megapixel PNG/TIFF sources, exact local patch edits, native clone/heal retouch and all four pixel-brush modes with bounded local storage and pure patches, review proposals and durable history. [Tiled evaluation](RENDER_QUALITY.md) supports full-size screen/social/print PNG and native-depth TIFF strips for the declared composition subset, including bounded filters, shadows, strokes and overlays. Noninterlaced PNG import decodes rows and native TIFF import decodes bands of strips or tiles into native blocks without complete decoded/native frame copies. Encoded sources and unique pending blocks remain resident; TIFF chunk-band size is defined by the source and can span a complete frame. Wider filter coverage, streaming decoding for remaining formats, remaining native operators, representative production compositions and complete measured scale acceptance remain open. The original total remains **161/167**.

Current-placement stroke refinement now preserves small curves enlarged by transforms and shares evaluated geometry across raster output, expansion and outlined delivery. Saved controls and history remain intact; generated geometry limits remain enforced. This finishes the current precision fix without completing the broader resource acceptance criterion. The verified total remains **161/167 (96.41%)**; six original checkpoints remain open.

Regional vector evaluation now admits the original sparse 5,000-object preview without increasing work or memory ceilings. Output-space coverage removes premature control rounding across fills, strokes, images and masks. Rational geometry and complete pixel fixtures cover these changes; the resource checkpoint still requires its complete acceptance review and earns no new credit yet. The total remains **161/167 (96.41%)**.

Large-vector storage and workflows now have an explicit persisted profile for 8192 items, 131072 aggregate commands and 8 MiB snapshots. Independent 5000-object and 20000-point fixtures exercise source retention and delivery. Extreme-scale accuracy and complete resource verification remain required; the total stays **161/167 (96.41%)**. See [LARGE_VECTOR.md](LARGE_VECTOR.md).

Authored scalar mask interchange now preserves gray8 sources, separate bounds, linking, enable state, byte density and constant empty fields for pixel layers and normal/pass-through folders. Native input and return fixtures verify structure, controls and visible samples. Nonzero native feather, derived/combined masks and all other extended interchange criteria remain required; the overall total stays **161/167 (96.41%)**.

Embedded layered import offers explicit engine reconstruction and independent-copy sharing. Explicit native-reconstruction export delivers independently retained editable sources. Source snapshots and affine placement remain separate from preview caches, with source identities and losses in receipts. Bounded text delivery now preserves point/paragraph text, character ranges and external font references under an explicit native-layout policy; receiving font bytes and layout can differ. Incoming text still receives structural refusal diagnostics only. Editable import, global story semantics, wider native fidelity and broader structures remain required; these bounded units add no checkpoint credit. See [LAYERED.md](LAYERED.md).

Native layered exchange maps nested normal/pass-through folders to explicit parent references, validates balanced boundaries and keeps empty groups without manufacturing pixels. Native import/export, declared loss receipts and durable agent workflows share this contract. Extended interchange remains partial and uncredited; larger axes, remaining mask controls, text and full embedded-object exchange are still required.

Extended layered interchange is in progress. Version-two containers share the ordinary pixel-layer codec, with bounded 64-bit section/channel lengths and 32-bit row tables. Thin canvases can cross the standard 30,000-axis limit through 32,768. Larger engine axes, remaining mask/group controls, text and full embedded-object exchange remain required; the total stays **161/167 (96.41%)**.

Basic native layered pixel interchange is independently verified at **161/167 (96.41%)**. Original layer pixels, names, order, visibility, bounds, density and composite pixels survive native application round trips. Explicit profile conversion, strict metadata admission and durable agent publication preserve the declared subset. Six original checkpoints remain, including extended native layered structures, masks, text, groups and embedded objects. See [LAYERED.md](LAYERED.md).

Extended vector colour management is independently verified. Explicit device conversions and retained profiled swatches connect edits, previews, native plate conversion and exact PDF profile embedding. Shared output association, supplied gamut diagnostics and v4 reference-medium connections have complete numerical, persistence and delivery evidence against the unchanged criterion. Six original checkpoints remain. See [DEVICE_COLOR.md](DEVICE_COLOR.md).

Extended vector canvas handling is verified: nonzero origins, fractional viewport/artboard sizes, exact physical unit conversion and explicit RGB/CMYK page semantics survive source-preserving edits, exports and durable undo. See [VECTOR_CANVAS.md](VECTOR_CANVAS.md). Extended vector colour management is verified separately below; all six remaining criteria stay required.

Extended vector print preparation is verified: native separations, colour conversion, flattened delivery and physical marks now include explicit retained HDR views, declared source contexts and process-colour adjustment layers. Preserve all original checkpoint requirements and measured consumer limitations. Continue the remaining curved-boolean, colour, interchange, page and resource requirements listed in [IMPLEMENTATION.md](IMPLEMENTATION.md).

Named-ink recipes now retain grayscale sources, curves and masks through snapshots/history, with exact scalar plates and DeviceN PDF delivery. Combined calibrated process/spot pages and profile-supplied gamut diagnostics now cover the full pixel prepress criterion; see [COMBINED_PREPRESS.md](COMBINED_PREPRESS.md). Broader vector colour remains required; native prepress is covered by VECTOR_PLATES.md. See [INK_RECIPES.md](INK_RECIPES.md).

Profile-driven CMYK image pages now combine bounded conversion, explicit matte, sample density, physical page boxes and source-preserving publication. Colourimetric intents are supported; perceptual reference-medium mapping and broader vector colour remain separate work. See [PRINT_CMYK.md](PRINT_CMYK.md).

Additional image exchange now implements BMP/TGA pixels and explicit TIFF alpha plus exact-palette GIF stills/sequences. Independent pixel/format readers, original compression and alpha fixtures, metadata/profile policies and durable agent history cover the unchanged extended image criterion. See [EXTENDED_IMAGE_IO.md](EXTENDED_IMAGE_IO.md).

Extended raw development retains exact sensor bytes and editable lens/noise/detail controls, with strict versioned sidecars, pinned source reopening and durable undo. Independent rational maps/convolution, source-byte identity, actual delivery and agent-history checks cover the unchanged criterion. See [RAW_EDITING.md](RAW_EDITING.md).

Basic raw development now processes explicitly calibrated Bayer sensor buffers through white balance, camera conversion and exposure into native float or encoded output. Independent rational/decimal fixtures and actual delivery checks cover the unchanged criterion. Camera containers remain unsupported; retained advanced controls are described below. See [RAW.md](RAW.md).

Extended pixel paths now retain curved compound operations, per-leaf winding, editable component handles and independent vector masks through snapshots and agent history. Independent vertical area integrals, analytic self-intersections and affine checks verify the unchanged criterion. General flattened vector booleans remain required. See [COMPOUND_REGIONS.md](COMPOUND_REGIONS.md).

Extended pixel colour management now distinguishes exact source-profile assignment from native conversion, with four explicit intents, source/destination table selection, absolute media-white scaling and linear/encoded compositing. Independent colour equations and retained-source agent history cover the unchanged criterion. See [SAMPLE_PROFILES.md](SAMPLE_PROFILES.md).

Representative creative filter families now include local twist, relief, high pass, minimum/maximum, tone fold, edge ink, directional rank, seeded procedural texture and scanline repair. Independent numerical, edge, order, context and source/history checks cover the unchanged extended criterion. See [CREATIVE_FILTERS.md](CREATIVE_FILTERS.md).

All four local assistance checkpoints are verified: original ordered vector layout, exact seeded pixel selection, local removal, self-guided denoise and explicit upscale reconstruction. Model prerequisites, repeated network-denied execution and source/history preservation are verified. The total is 159/167 (95.21%); 8 unchanged checkpoints remain. See [ASSISTANCE.md](ASSISTANCE.md) and [PIXEL_ASSISTANCE.md](PIXEL_ASSISTANCE.md).

Both dimensional vector checkpoints are verified: retained extrusion/rotation, concave and compound profiles, explicit cameras, built-in lighting, editable face expansion and offline execution. Independent inverse rays and actual SVG/PDF parsing verify geometry, visibility and lighting; a capability-free Windows process proves repeatable offline output. See [VOLUMES.md](VOLUMES.md).

Extended vector appearance is verified: multiple fills/strokes over retained source geometry, ordered vector/raster effects, editable expansion, explicit baking and undo. Independent arithmetic and delivery-path checks cover the criterion; external preview rounding exceptions are retained. See [APPEARANCE.md](APPEARANCE.md).

Both sequence checkpoints are verified: ordered image/APNG exchange, dimensions and alpha, exact durations, source-retaining layer/frame conversion and actual Cutbolt still handoff with explicit losses. See [SEQUENCES.md](SEQUENCES.md).

Basic vector print preparation is verified across ordered native ink pages, declared trim and asymmetric bleed, physical sizes, spot channels and all three overprint policies. Independent media and trim-cropped page checks exercise these semantics together. See [PREPRESS.md](PREPRESS.md).

The extended paragraph checkpoint now combines independently verified linked-frame overflow, columns, spacing, rule-driven visible hyphens, structural lists and persistence. Generated hyphens and markers retain explicit provenance without rewriting source. Named paints, tint dependencies, locks, native PDF inks and independent display-color baking also integrate with stories. See [STORIES.md](STORIES.md).

Retained editable objects now have an implementation for raster parents, including vector/raster source snapshots, explicit source resolution, source reopening, independent copies, pinned link refresh and missing-link diagnostics. Independent source-byte, transform/blend, exported-pixel, resource, link-lifecycle and agent-history evidence covers both unchanged object criteria. External native document interoperability remains a separate unchanged requirement. See [OBJECTS.md](OBJECTS.md).

Scene-linear HDR storage, source-preserving import and grading, signed compositing/reconstruction, full-precision measurement, native float TIFF and explicit display views have independent source-range, numerical, codec and agent-history evidence covering the unchanged extended-precision acceptance. See [HDR.md](HDR.md).

Native-depth PNG/TIFF import and explicit depth/grayscale conversion now have retained-source, endpoint, byte-order, transparency and history checks. These contracts join the independently verified HDR path to complete the unchanged extended-precision criterion. See [SAMPLES.md](SAMPLES.md).

Basic pixel depths now have a retained typed-grid path for RGB/grayscale at 8/16/normalized-float32 precision, native rectangular edits and explicit-depth TIFF export. Native-depth import and explicit conversion now have a foundation described above. Preserve verified precision while extending native high-depth brush/mask application and the remaining color/interchange requirements. See [SAMPLES.md](SAMPLES.md).

Native PDF ink delivery now retains spot identities, exact tints, CMYK/Lab declarations and per-paint overprint, with explicit spot/process classification and structural separation diagnostics. Independent ink-channel, overlap, declaration and agent-history checks cover the extended named-color criterion. Profile-driven conversion, proofing and plate delivery are covered by PRINT_CMYK.md, COMBINED_PREPRESS.md and VECTOR_PLATES.md. See [INK_DELIVERY.md](INK_DELIVERY.md).

Basic named-color resources now retain RGB/gray/CMYK/Lab process declarations, spot identities and nested tints exactly through snapshots and history. Shared recoloring, independent palette transfer and explicit preview baking are implemented. Display previews do not satisfy native ink or prepress requirements; explicit native PDF delivery and its remaining validation are described above. See [SWATCHES.md](SWATCHES.md).

Extended alignment now supports rotated geometry bounds, certified signed contour area and authored boundary lengths, physical-unit dimensions and frozen-reference snapping to points, grids, items and oblique frame guides. Numerical, cancellation, source-retention and agent-history boundaries are explicit; see [DIMENSIONS.md](DIMENSIONS.md). Filled-union geometry and painted coverage retain their separate contracts.

Extended rasterization and pixel delivery now expose shared antialiasing, explicit resolution, premultiplied sample averaging, output profiles and effect bounds without source mutation. Image quality/compression, ordered artboards, density and repeatable create-only output have direct numerical and independent decoder coverage; see [RENDER_QUALITY.md](RENDER_QUALITY.md). Extreme-scale/resource accuracy and non-RGB precision remain separate requirements.

Basic coordinate fidelity now has explicit binary64 transport contracts and independent snapshot/SVG evidence for negative/fractional coordinates, cubic handles, nested transforms, clips, gradients, normalization, repeat exchange and durable edits. Extended extreme-scale accuracy remains required; explicit antialias controls are described above. See [COORDINATE_PRECISION.md](COORDINATE_PRECISION.md).

Extended pixel-layer editing now retains source pixels and alpha through explicit opaque-background promotion, source restoration and ordinary-layer conversion. Removal, locks, independent duplicate edits, clipping/masks/effects, canvas bounds, history and image/page delivery share independently checked contracts. See [BACKGROUNDS.md](BACKGROUNDS.md). Higher precision and broader interchange remain separate unchanged requirements.

Both pixel-deformation criteria now have original implementation and independent evidence: perspective control grids, editable triangular meshes, weighted joint hierarchies, unique inverse sampling, clipping, seam-free coverage, repeatable export and retained source pixels. Folded or ill-conditioned maps fail explicitly. Higher-depth and broader reconstruction remain separate requirements. See [PIXEL_WARPS.md](PIXEL_WARPS.md).

Basic and extended vector deformation now support retained source geometry, editable perspective/envelope controls, nonlinear nested stacks, projective/curved grids and expansion with exact rational error certificates. Independent point-system, tensor-surface, segment-bound, persistence and external delivery evidence covers both unchanged criteria. Pixel deformation remains in scope separately. See [WARPS.md](WARPS.md).

Extended repeats now support editable brick, pointy/flat hexagonal, radial/open-arc and mirrored layouts, separate motif/layout transforms, preserved winding/holes, coincident-edge coverage and ordinary compound-vector expansion. Independent lattice, pixel/seam, persistence and external delivery evidence covers the unchanged criterion. See [REPEATS.md](REPEATS.md).

Editable object interpolation now retains fixed counts and original endpoint shapes/colors with curved spines, tangent or fixed orientation, independent sequence/traversal reversal, unequal contour/segment topology, explicit correspondence and seam control. Snapshots and durable history retain the specification; expansion and SVG deliver ordinary vector steps. Both unchanged interpolation criteria have independent numerical, persistence and delivery coverage. See [INTERPOLATION.md](INTERPOLATION.md).

Structured vector brushes now retain original rigid motifs along paths with variable width, editable spacing/phase, uniformly fitted center spacing, custom endpoints/corners, compound contours and object/document scaling. Shared filled outlines support rendering, SVG and atomic expansion while snapshots retain the brush. Analytic, numerical, persistence and external-delivery evidence covers the unchanged brush criterion. See [VECTOR_BRUSHES.md](VECTOR_BRUSHES.md).

Updated 8 October 2026. The full scope is 167 implemented-and-verified checkpoints, tracked in [features.json](features.json) and the generated [implementation report](IMPLEMENTATION.md). Audit scores are not implementation scores. Partial checkpoints earn no fractional credit.

| Milestone | Status | Acceptance |
| --- | --- | --- |
| Foundation | Implemented | Library and CLI create/validate both empty document kinds; schema, structured failures and limits tested |
| Publication boundary | Configured locally | External private root; required local policy; indexed-byte guard; negative publication tests |
| Research readiness | Private workstream | Exact target builds, original fixtures, bounded questions, source hashes, tool settings and retained evidence |
| Vector core | In progress | Editable rounded rectangles/polygons/stars, compound winding, selected anchor/handle edits, split/join/reverse, type/bounds discovery, solid fills/strokes, affine transforms, groups, named layers, geometric clips, editable grayscale masks with reversible controls and independent transforms, and alignment implemented; linear/radial/freeform gradients and basic repeating motifs implemented; placed images and crops implemented; certified curve simplification implemented; rectangle/polygon booleans implemented; advanced curved booleans and broader geometry remain |
| Raster core | In progress | Bounded RGBA8 layers, replacement fills, editable gradient/pattern fill layers, ordered dithering and 26 shared color blend modes, content fill, seeded dissolve and editable shadow/stroke/overlay effects implemented; immutable PNG/JPEG/TIFF assets and affine nearest/bilinear transforms implemented; shared reversible mask controls, pixel selection geometry/set operations/refinement, selection-to-mask creation and native pixel application implemented; reversible tone/color adjustment layers, bounded lookups and gradient maps with stable clipping references and weighted composite measurements implemented; saved channels, component calculations and image-guided region/edge selections implemented; nonprinting paths, cubic path selections and copied vector masks implemented; stable layer-clipping groups and pass-through group opacity/masks implemented; crop, anchored canvas extent, nearest/bilinear/area/bicubic/Lanczos3 scene scaling and resolution-only edits implemented; mutable tiles, depth and broader operators remain; reversible box/Gaussian/directional/radial/surface filters with ordered masks/blending now operate on viewport composites |
| Sessions | Implemented within declared bounds | Durable atomic edits, conflicts, retry receipts, grouped history/snapshots, interruption recovery, semantic comparisons and revision-scoped publication |
| Agent adapter | Implemented within declared bounds | MCP stdio exposes all shared commands; handshake, discovery, strict schemas, cancellation, protocol tests and independent Inspector checks |
| Previews and exports | In progress | PNG/JPEG/TIFF outputs with optional explicit RGB ICC conversion/embedding, SVG/snapshot outputs, editable bounded SVG import, numerical previews, semantic/pixel comparisons and create-only publication; broader formats remain |
| Typography and artboards | In progress | Pinned local fonts, editable text/ranges/layout, glyph inspection/outlines and named artboards with nested frames, guides, bleed and independent/ranged exports implemented; full typography remains |
| Broader interoperability | In progress | Editable bounded SVG geometry/style, gradient, clip and explicitly font-bound single-line text import with source-byte receipts, independent geometry/pixel checks and explicit unsupported semantics; editable shared artwork masks and extended SVG exchange now have independent evidence within their declared contracts; broader SVG elements and other document interchange remain |
| Advanced editing | In progress | Pixel selections, basic path operations and editable tone layers implemented; certified simplification implemented; additional color models/intents, broader filters, brushes and broader non-destructive workflows remain |

Prioritize agent-generated diagrams, icons, layouts, image edits and exports:

1. Complete the core editing contracts: stable identity, inspectable geometry, safe batches and original vector/pixel examples. Hierarchy, geometric clipping, alignment, parametric shapes and revision-scoped object/anchor discovery are now implemented with explicit limits. Preserve exact split and explicit join/reverse behavior alongside certified simplification with exact deviation bounds and preserved compound-path topology. Preserve verified rectangle/polygon combinations with exact polynomial coincidence and within-operand subdivision invariance, and certified curve-to-chord topology for supported contacts, with rational endpoint, line and repeated graph contacts, while completing general algebraic parameter/contact isolation.
2. Artboards now organize the text/paint/image core into independently exported graphics and variations. Preserve the verified nested-frame, guide, bleed, duplication and range contracts while extending full typography, threading and language coverage.
3. Durable sessions now provide grouped undo/redo, named snapshots, conflict checks, safe retries and interruption recovery. Semantic diffs, create-only export publication and MCP stdio now expose these contracts to agents. Preserve one engine contract for CLI, library and agent adapter.
4. Preserve the verified pixel selection, basic refinement and mask creation/application contracts. Reusable work paths now retain editable geometry while deriving pixel selections and independent vector-mask copies; retained curved combinations now preserve handles and winding; certified flattened vector booleans remain subject to the algebraic contact gap. Tone/color operators, masked/clipped adjustment layers, lookup tables, gradient maps, editable masked blur/detail stacks, seeded texture, displacement/offset/mosaic filters and exact weighted histograms/samples are now implemented. Saved alpha/ink channels, exact component calculations and deterministic color-range/connected/edge selection now support reusable regions. Preserve layer-retaining crop/extent, nearest/bilinear/area/bicubic/Lanczos3 scene scaling and resolution-only edits with independently verified higher-order and footprint-aware resampling. Extend pixel precision, profile-managed color, broader filters and brushes using independent numerical fixtures and bounded resources.
5. Implement the complete interchange, typography, deformation, prepress, raw, assistance, dimensional and sequence requirements in the registry. High-cost or late work remains in the denominator.

Raster blending now includes distinct content fill versus overall opacity, independent layer effects and deterministic local-cell dissolve with all 26 color modes. Vector knockout now retains independent child footprints through isolated/pass-through nesting, masks, fill/opacity and all 26 blend families. Extended layer effects now support saved global lighting with local overrides, independent stack scaling, non-monotone coverage contours and shared gradient/pattern colors, with source-preserving persistence and resource limits.

Shared components may satisfy multiple distinct acceptance criteria, but every credited checkpoint needs direct evidence. A feature with only a subset implemented remains in progress. Do not replace full criteria with the easiest subset to test. Physical tablet/driver integration is excluded; programmatic brush dynamics and structured brush geometry remain included.

Accounts, activation, cloud services, marketplaces, telemetry and GUI replication are outside the initial product scope. Underlying editing operations, local assistance and document interoperability remain in scope.

Advanced vector strokes now include dash phase, caps, joins, miter limits, editable width profiles, five arrowhead shapes and atomic expansion into filled paths. Independent geometry, periodic/curve, crossing/reversal, appearance, mask/artboard, SVG and durable-history checks cover the complete stroke criterion. Shared f64 outline evaluation and bounded repeated-copy/scan work define the implementation. See [STROKES.md](STROKES.md).

Reusable vector components now support shared source edits, local style/content variants, nested placements, source replacement and independent unlinking. Exact rectangle pixels, affine bounds, explicit scene comparisons, masks, resource locks, artboard publication and durable sessions verify both instance checkpoints. Preserve these contracts while extending broader typography, geometry and raster operations. See [COMPONENTS.md](COMPONENTS.md).

Vector and raster dataset variants now map typed source values to editable text, image references, visibility, transforms and appearance subsets. Parent/child rows, independent selections, base restoration, baking, resource diagnostics and durable history are implemented with exact pixel and source-preservation evidence. Both basic and extended variant criteria are covered; broader chart-specific geometry, typography and interchange remain separate requirements. See [VARIANTS.md](VARIANTS.md).

Extended vector transforms now have explicit object/document stroke-scaling policies, with rational composition/inverse/pivot checks and independent fixed-width pixels through hierarchy, reflected/sheared paths, shared masks, components and artboards. Expanded outlines freeze current appearance; unsupported resource-definition expansion fails explicitly. See [TRANSFORMS.md](TRANSFORMS.md).

Extended vector layers now include duplicate names, nested hierarchy, stable IDs, cross-document transfer with complete ancestor/reference closure, and safe reference deletion. Exact independent pixels, affine bounds, resource bytes, locks, collisions, variants and durable MCP history verify the layer criterion. See [TRANSFER.md](TRANSFER.md).

Basic raster image interchange now round-trips PNG/TIFF losslessly and JPEG within declared fixture tolerances, with independent decoder evidence, explicit alpha/color policies, source preservation, artboard exports and create-only publication. Extended image metadata/profile/depth/interchange requirements remain in scope. See [IMAGE_IO.md](IMAGE_IO.md).

Basic vector/raster color profiles now declare RGB input/output profiles, convert tagged original charts, preserve alpha and exact profile bytes, and persist output association through snapshots and history. Independent transfer equations, original matrix/lookup profiles and LittleCMS comparisons verify conversion. Native source assignment/conversion, four intents and high-depth RGB samples are implemented. Non-RGB working modes and complete vector colour semantics remain required; pixel proof and profile-supplied gamut diagnostics are covered by COMBINED_PREPRESS.md. See [COLOR_PROFILES.md](COLOR_PROFILES.md).

Document/object notes, tags and descriptions now persist with public/private separation, path-free image/font/license manifests and reproducible provenance. PNG/JPEG/TIFF/SVG delivery and optional sanitized snapshots apply explicit public/strip policies without changing source artwork, color profiles or format-rounded density. Recognized descriptions recover through image receipts and mapped SVG IDs; malformed metadata fails before publication. Broader metadata dialects and automatic EXIF orientation remain in the image-interchange scope. See [METADATA.md](METADATA.md).

Both vector color-mesh criteria now have complete original implementation and independent evidence: persistent four-corner fields, editable interior positions/colors/alpha, smooth shared derivatives, unique inverse checks and bounded interchange losses. SVG delivers sampled paint with explicit limits; snapshots retain editing state. Curved outer boundaries and folding displacement maps are explicitly unsupported, and separate deformation/interchange criteria remain unchanged. See [MESHES.md](MESHES.md).

Both vector path-text criteria now have direct original implementation and independent evidence: editable straight/curved/closed baselines, offsets, flipped traversal, kerning, overflow, character/path edits and matching outlined delivery. The same placement engine also works in raster documents; full typography criteria remain required, including script itemization, fallback, variable/OpenType controls and broader fidelity. See [PATH_TEXT.md](PATH_TEXT.md).

Vector tracing now converts original binary or color/alpha grids to ordinary editable paths, preserving classified corners and holes with explicit threshold, palette and noise controls. Independent exhaustive topology, analytic fixtures and delivery checks cover both tracing criteria. The contour guarantee is exact to classified pixel cells; smooth curve fitting is not implied. See [TRACING.md](TRACING.md).

Deterministic pixel brushes now cover integrated circular hardness, distance-based spacing, programmatic size/opacity, anchored textures, seeded scatter, erasing, frozen-surface smudge and reservoir mixing. Explicit native coordinates, selection sampling, source-preserving atomic edits, history and numerical/resource limits support agent image edits without hardware. Both brush criteria have direct independent numerical and delivery evidence; larger mutable tiles/high-depth and other remaining criteria are unchanged. See [PIXEL_BRUSHES.md](PIXEL_BRUSHES.md).

Basic retouching now clones and heals original native-pixel regions with frozen sources, affine sampling, explicit borders, independent linear-system evidence, measured seams and preserved inputs. Extended patch/fill/move and edge-sensitive correction are covered by the separate repair operation described below. See [RETOUCH.md](RETOUCH.md).

Extended retouching now supports translated clone/heal patches, content-sensitive exemplar fill/move and guided edge correction, with explicit numerical quality gates and independent reconstruction evidence. Exact original periodic textures, a smooth-chart error bound, frozen-object moves, thin-edge recovery and rejection tests cover the unchanged criterion. Arbitrary semantic photograph reconstruction is not claimed. See [REPAIR.md](REPAIR.md).

Basic vector/raster typography now shapes Unicode script runs with deterministic pinned-font fallback, joining context, combining marks, language-specific substitutions and source-preserving delivery. Independent original-font glyph, metric, pixel, dependency and history checks cover both basic criteria. Variation axes, explicit OpenType controls and mixed-direction paragraphs now have implementations described below; full typography/interchange boundaries remain required. See [UNICODE_TEXT.md](UNICODE_TEXT.md).

Extended raster typography now retains explicit per-font axis settings and OpenType features, with coherent shaping/advance/outline/path behavior, transforms, font diagnostics, editable snapshots and persistent history. Original two-axis and feature-table fixtures provide independent equations and delivery evidence. Extended vector typography now includes independently parsed and rendered PDF glyph outlines with explicit editing/search/font boundaries. See [FONT_CONTROLS.md](FONT_CONTROLS.md).

Mixed-direction paragraphs now retain Unicode 16 resolution across wrapping, directional controls, logical edits, start/end alignment, joining, numeric subruns and mirrored punctuation. Complete official bidi suites and original glyph fixtures verify reading order and shaping separately. Snapshot/SVG/image/PDF delivery now has independent fidelity evidence, completing the extended vector typography checkpoint. See [BIDI_TEXT.md](BIDI_TEXT.md).

Basic page exchange now exports ordered artboards as independently parsed PDF pages with correct physical sizes, content bounds and asymmetric bleed. Native paths and glyph outlines preserve appearance within the explicit [PDF contract](PDF.md). The extended page criterion remains required: font embedding, encapsulated-page input and editable reimport remain required; native spots are now delivered by the named-ink work above.

Managed colour integration now supplies explicit per-paint RGB/gray/CMYK or D50 Lab encodings, assignment/conversion, four rendering intents, v4 reference-medium connections, supplied gamut diagnostics and exact profile embedding. Document RGB output association calibrates native PDF page/group blending; print exports select their own output condition and intent. Native and flattened print separation support all four intents, with independent colourimetric physical observation. The unchanged extended vector colour criterion is verified; the full total is 161/167. Independent evidence includes exact equations, source/history retention, external profile and PDF consumers, and actual agent-interface workflows. See [DEVICE_COLOR.md](DEVICE_COLOR.md).
