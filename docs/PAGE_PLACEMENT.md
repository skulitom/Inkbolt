# Place a PDF page or EPS drawing

A page can travel between documents as one editable frame. The frame clips
its children to the source bounds. Move, rotate or duplicate the frame by
its item ID, or edit an individual path inside it. These requests are
available in v0.86.0.

Open the second page of a PDF or the single drawing in an EPS file. Paths
are relative to the CLI or MCP workspace.

```json
{"command":"pdf.import","id":"figure","source_path":"report.pdf","page_index":1,"color_policy":"encoded_srgb","as_placement":true}
```

```json
{"command":"eps.import","id":"figure","source_path":"illustration.eps","color_policy":"encoded_srgb"}
```

Both results return the editable `document`, `source.sha256`,
`placement.item_id` and `placement.size_pt`. For a PDF the crop is the
intersection of the crop and media boxes after page rotation and physical
unit scaling. Embedded images and explicitly bound fonts follow the
[PDF import contract](PDF.md#reopen-a-page-for-editing).

## Placing the frame

### Start a new sheet from the imported frame

Resize the imported document with `vector_canvas`, then move
`placement.item_id` with `transform`. The frame already contains the clip and
its editable artwork. Source builds from `ac75a9b` provide a runnable
`page.quickstart` schema lookup. It publishes the snapshot and PDF from
the same saved edit.
[Place a drawing on a new sheet](PAGE_PLACEMENT_EXAMPLE.md)

On the v0.88.1 download, run the edit with its default full response and
use `edited["document"]` as the document for both publications. The Windows
and Linux downloads reproduced identical snapshots and PDFs for a
two-color EPS and the second page of a PDF with this version of the example.

### Add the frame to an existing sheet

In a destination session, submit the following two operations in one edit.
This Python example assumes `opened` is the import result. The existing
destination session uses 72 pixels per inch. The top-left corner will be at
`(24, 18)` in destination coordinates. Import has already converted PDF or
EPS coordinates into a frame with its origin at the top left and y increasing
downward. Use the requested x and y directly for the translation.

```python
root = opened["placement"]["item_id"]
operations = [
    {"op": "transfer", "transfer": {
        "source": opened["document"], "ids": [root], "prefix": "figure"
    }},
    {"op": "transform", "id": "figure-" + root, "matrix": [1, 0, 0, 1, 24, 18]},
]
```

If the imported page is already saved, supply its `document_ref` as
`transfer.source` in the same operation. The frame ID still comes from
the import receipt. [Place artwork from a saved source](TRANSFER.md#place-artwork-from-a-saved-source)

For another copy, transfer the same root with a new prefix. On source builds
after v0.86.0, a page with a named printing plate can share that plate across
copies. Set `reuse_spot_plates` to `true` inside the transfer and edit each
copy's tint on its own path. The [transfer guide](TRANSFER.md#resources-and-document-context)
describes how the destination matches plates.

On source builds after v0.86.0, a frame imported from a PDF with an RGB ICC
page blending profile carries that profile to its destination. Export the
destination sheet with its native-ink PDF options to retain the translucent
overlap inside the frame. A working-sRGB raster preview can differ there.
[Profiled frame transfer and reader comparisons](PDF.md#reopening-earlier-print-proofs)

In a two-page PDF where both pages display the navigation label “1”,
`page_index: 1` placed the second page beside a bounded EPS drawing on
Windows. Linux opened the saved document, changed the PDF foreground
from Multiply to Difference and moved the EPS frame. Windows reproduced
the revised PDF byte for byte. MuPDF, Poppler and Ghostscript matched all
pixels of the selected page at 72, 144 and 288 dpi for both revisions.
The EPS drawing stayed inside its moved bounds and both source files
retained their original hashes.
[Editing calibrated blends](PDF.md#edit-a-blend-on-a-calibrated-rgb-page)

A registration frame retains its centerlines and tints on every destination
plate. For standalone PDF export, use the source's `page.pdf_options`. After
transfer, start with the receiving sheet's options. On source builds after
v0.88.1, a dashed figure supplies `placement.pdf_option_overrides` to keep
its pens editable. Other figures can omit this field.

```python
pdf_options = sheet["page"].get("pdf_options", {}).copy()
pdf_options.update(figure["placement"].get("pdf_option_overrides", {}))
```

Pass `pdf_options` to the destination's PDF export. A test placed an ungrouped
dashed registration path on a grouped CMYK sheet, moved it, changed its width
and reopened the result. At 72, 144 and 288 dpi, all 24 Windows RGB and all 72
Linux RGB and process-plate comparisons matched the reference sheets.

A source page without a blending group paints through its clip onto the sheet. An
isolated form with an explicit DeviceRGB or DeviceCMYK blending space
retains that space. [Editing registration marks](PDF.md#editing-registration-marks)

On a native-ink sheet, an axis-aligned DeviceCMYK or calibrated RGB frame
can use the PDF form's bounding box for its crop. An additional clip applied
by the editor still cuts the artwork inside that box. When Inkbolt reopens
the delivered sheet, `clip.pdf_form_box` identifies the original boundary on the isolated
group. Oblique frames and sheets that require knockout or external backdrop
processing use a geometric clipping path.

[CMYK frame placement and recovery trials](#moving-a-cmyk-frame-on-a-spot-ink-sheet)

To preserve the physical size at a different destination resolution, use
`destination_ppi / 72` for both diagonal scale factors. A later move needs
only the copied root ID and its new transform. The saved revision contains
the artwork and the original source file is read only during import.
Transferred text retains its font and license identities. The destination
needs the verified font store to render it.
[Transfer and resource bindings](TRANSFER.md) · [Session edits and retries](SESSIONS.md)

## EPS drawing subset

The importer reads single-page plain ASCII EPS 3.0 with an integer
`%%BoundingBox` in the header. An optional `%%HiResBoundingBox` inside that
box sets the exact fractional size. The frame's origin is the upper-left
corner of the selected box. EPS y coordinates increase upwards. Import
records the matrix from source coordinates to the frame, and the source
line that painted each recovered path.

| Artwork | Supported operators |
| --- | --- |
| Paths | `newpath`, `moveto`, `lineto`, `curveto`, `closepath`. Source builds after v0.86.0 also read `rmoveto`, `rlineto` and `rcurveto` |
| Internal clipping | Source builds after v0.88.1 accept `clip` (nonzero winding), `eoclip` (even-odd winding) and four-number `rectclip` |
| Fills | `fill`, `eofill`, `rectfill`, `setgray`, `setrgbcolor`. Source builds after v0.86.0 also read `setcmykcolor` on process-only drawings |
| Strokes | Source builds from `6e6f541` read `stroke`, four-number `rectstroke`, `setlinewidth`, `setlinecap`, `setlinejoin` and `setmiterlimit`. Source builds after v0.88.1 also accept literal `setdash` patterns |
| Placement and state | `translate`, `scale`, `gsave`, `grestore` between paths. Source builds after v0.86.0 also read `rotate` in degrees and save or restore a current path |
| Page ending | One optional `showpage` after balanced artwork |

Operands are literal numbers or, for `setdash`, a literal array and numeric offset. Curves retain their control points. Fractional
gray and RGB values survive as native paint. The receipt lists the source
information retained only in the EPS file. Procedure definitions, binary
previews, external resources, clip resets, images and
text receive an explicit refusal. [Format description](https://www.loc.gov/preservation/digital/formats/fdd/fdd000246.shtml)

Relative offsets are measured from the current point in EPS coordinates.
All three offsets of a relative cubic use the same starting point.
`closepath` returns the current point to the beginning of that subpath.
A rotated, scaled drawing using these operators recovered the same paths
as a separately authored drawing in sheet coordinates. Ghostscript 9.55
rendered both EPS originals and the Windows and Linux PDF exports identically
at 72, 144 and 288 dpi.

### Edit a clip inside the frame

`clip` and `eoclip` keep subsequent artwork inside the current path. Each
operator creates a group with an editable `clip` and a source line in
`mapping`. Successive clips intersect. A `gsave` / `grestore` pair lets
paint after the restore use the earlier clip. The EPS path remains current
after clipping. Use `newpath` to start a different outline, or `stroke` to
draw the existing open centerline inside the clip.

For example, this program clips an orange fill to a triangle. A later
drawing operation after `grestore` can paint anywhere in the placed frame.

```postscript
gsave
2 2 moveto 14 2 lineto 8 10 lineto closepath clip newpath
1 0.5 0 setrgbcolor 0 0 16 12 rectfill
grestore
```

An empty clip path or a contour with no drawable segment receives a refusal.
Clip groups share the document hierarchy budget with the placement frame.
Saved paths and clip copies share the importer's geometry-command budget.
The clip group, its children and the outer frame can each be edited by ID.

Windows and Linux produced identical PDFs for five EPS drawings covering both
winding rules, a moved inner clip, a clipped stroke and process-color artwork.
Ghostscript matched the source EPS in all 24 RGB comparisons and all 12 process
plate comparisons at 72, 144 and 288 dpi. The RGB checks used antialiasing
both on and off.

### Edit a line inside the frame

Source builds from `6e6f541` import a stroke with its centerline, width, cap, join and miter limit.
The item transform places both the path and the pen. For example, scaling
a frame twice as wide also doubles the thickness of its vertical strokes.
A four-number `rectstroke` remains a closed centerline. Stroke color can
share a process swatch with a fill in the same drawing.

On builds from `83a7b6f`, use `{"op":"stroke","id":"outline","width":2}` with the imported item's ID
to change only its pen width in source units. The supported absolute widths are
0.001 through 1024 and miter limits are 1 through 16. Device hairlines
and square-capped paths containing a point-only subpath receive an
explicit refusal. The sequence `gsave fill grestore stroke` preserves both
paints. The active path and current point return with the saved graphics
state. Copies of saved path commands share one geometry-command budget per
import. Coordinate changes require an empty path. On source builds after v0.88.1,
four-number `rectfill` and `rectstroke` paint their rectangles and preserve a
partly drawn path, including its current point. Four-number `rectclip`
intersects the current clip with its rectangle and clears the current path.
A surrounding `gsave` and `grestore` restores both the path and clip.

Five original EPS drawings exercised a partly drawn path, signed rectangle
sizes, nested or rotated crops and a zero-width crop. The Windows and Linux
builds exported byte-identical PDFs. Ghostscript compared each EPS
with its delivered PDF at 72, 144 and 288 dpi. All 24 RGB renders and all
12 process-plate renders matched on each host.

On an unprofiled page with normal blending, PDF delivery keeps simple opaque
RGB paths and full-tint process CMYK paths as stroke operators. For a
standalone EPS drawing, pass `page.pdf_options` from the import receipt
to `document.export`. This keeps the frame clip and lets its artwork paint
directly onto the page, as it does in EPS. After transferring the drawing
to another sheet, apply its `placement.pdf_option_overrides` to the destination
sheet's PDF options when that field is present. Reopen the
delivered page with `pdf.import` to edit the width, cap, join or centerline
again. A dash setting such as `[6 2 1] -1.5 setdash` retains its lengths and
phase in the pen's local coordinates. Both `stroke` and `rectstroke` use the
current setting. `gsave` and `grestore` save and restore it along with the
path. `[] 0 setdash` restores a solid line. A nonempty array requires at
least one positive length and accepts up to 64 intervals. Gradient pens,
brushes and document-scaled pens use filled outlines. [Language reference, setdash](https://pdfa.org/norm-refs/PLRM.pdf#page=680)

A process-color drawing and an RGB drawing each retained three dashed paths
and a solid line. Windows and Linux produced identical PDFs on import, after a
width edit, after six cycles of reopening and export, and after moving the
edited frame onto a larger sheet. At 72, 144 and 288 dpi, Ghostscript matched
the original and edited EPS references in all 192 RGB and process-plate
comparisons across the two builds. MuPDF and Poppler matched independent
PDF references in the other 96 comparisons.

Windows and WSL Linux produced byte-identical PDFs for eight drawings,
including a changed width, a scaled placement, cubic curves and a process
CMYK border. Reopening recovered all 16 pens. Ghostscript compared each
export to the original EPS at 72, 144 and 288 dpi, including RGB with and
without antialiasing and all four CMYK plates. All 54 comparisons matched
pixel for pixel, and all 54 matched again after reopening and exporting.
The previous outline delivery matched 23 of the same 54 comparisons.

### Agent trials on editing a delivered pen

The printer supplied a 24 × 20 point EPS with three pens. Each agent had to
change the red pen to 2 source points, deliver `first.pdf`, reopen that PDF,
change the blue pen to 4 points and deliver `final.pdf` and an editable
`final.json`. The black pen, all centerlines and transforms, and the page size
had to survive both edits. Each row is one fresh Windows session with the
same brief, fixture, Codex CLI 0.160.0 and medium reasoning.

| Build | Runtime model | Checks passed | Native calls (failed) | Native reply bytes | Client time |
| --- | --- | ---: | ---: | ---: | ---: |
| `a34c142` · full vector edit | GPT-6 Luna | 2/6 | 15 (4) | 40,177 | 57 s |
| `a34c142` · full vector edit | GPT-6.1 Sol | 6/6 | 21 (0) | 67,124 | 103 s |
| `f15ab16` · search by input name | GPT-6 Luna | 2/6 | 22 (5) | 186,871 | 69 s |
| `f15ab16` · search by input name | GPT-6.1 Sol | 6/6 | 21 (1) | 56,138 | 98 s |
| `83a7b6f` · direct width edit | GPT-6 Luna | 6/6 | 29 (5) | 173,699 | 137 s |
| `83a7b6f` · direct width edit | GPT-6.1 Sol | 6/6 | 22 (0) | 58,071 | 97 s |

Luna imported the EPS in its first two runs and stopped before delivery.
Both agents used `stroke` in the third pair. For each completed workflow,
the judge checked the unchanged source, actual imports of the EPS and first
PDF, editable pens in both deliveries and the final snapshot. Ghostscript
matched both PDFs to independently drawn EPS revisions in all 12 RGB
comparisons at 72, 144 and 288 dpi, with antialiasing on and off. WSL Linux
reproduced each completed final PDF byte for byte from the Windows snapshot.

#### Looking up export settings during the same edit

Two further pairs used the same EPS, task checks, reader and client settings.
The later build accepts `definition:NAME` for a reachable definition in a
schema outline. Replaying Luna’s earlier request for `definition:Options9`
under `document.export` returned the complete selected schema in 6,280 bytes.
Its request for the unlisted `definition:PdfOptions` received the exact
`field:pdf_options` lookup, whose reply was 6,360 bytes. The full export
schema was 95,258 bytes in this CLI replay without a workspace.

| Source build | Runtime model | Checks passed | Native calls (failed) | Native reply bytes | Client time |
| --- | --- | ---: | ---: | ---: | ---: |
| `ed63971` | GPT-6 Luna | 6/6 | 22 (1) | 162,573 | 125 s |
| `ed63971` | GPT-6.1 Sol | 6/6 | 22 (0) | 59,416 | 84 s |
| `08c2674` | GPT-6 Luna | 6/6 | 24 (3) | 294,648 | 117 s |
| `08c2674` | GPT-6.1 Sol | 6/6 | 23 (0) | 57,659 | 83 s |

All four sessions delivered both revisions. Every pair of PDFs matched the
independent EPS references in all 12 renders, and Linux reproduced each final
PDF from its snapshot. Luna fetched the full export schema on both builds. On
`08c2674` it also tried the unlisted `definition:PrintOptions` and fetched the
full edit schema. Sol used focused lookups on both builds. These single trials
establish that the edit remained achievable. Their traffic results were mixed.

#### Moving the imported frame onto a new sheet

On Windows build `6017c68`, five fresh sessions received a process-color EPS
and a brief to place it at (8, 7) on a 64 × 56 point sheet. Each had to widen
three open paths, keep the closed pen intact and deliver a snapshot and an
ungrouped PDF with editable dashes. Five further sessions received the same
brief and fixture with a short placement guide available in the workspace.
Both batches used the same caller-selected Luna model, medium reasoning
and Codex CLI 0.160.0.

| Available instructions | Complete sheets | Median engine calls | Median reply bytes | Median client tokens | Median time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordinary CLI discovery | 2/5 | 26 | 81,220 | 242,475 | 81 s |
| CLI and placement guide in workspace | 5/5 | 6 | 19,209 | 70,841 | 36 s |

Two sessions in the first batch stopped after importing. A third delivered
the four correct pens, but moving a second frame and reparenting the first
kept the artwork at its old position. The guide shows how to move the
existing frame ID directly. Every complete sheet retained its source hash,
clipped artwork and editable PDF pens. Two independent PDF readers matched
the snapshot and delivery to the reference pixels at 72, 144 and 288 dpi.
All four process plates at all three resolutions also matched the source
EPS reference for each complete sheet. Token counts include client input
and output. Medians include all five attempts in each batch.

Build `ac75a9b` made the guide discoverable from the CLI help, the schema
index and both import schemas. Five new CLI sessions received the original
brief and fixture with no separate guide file. All five found the guide and
delivered both files. The essentials, core and full MCP tool lists were
byte-identical to the previous build. Each import-schema reply grew by 71
bytes, and the requested CLI guide reply occupied 2,939 bytes.

| Transport and client instructions | Opened guide | Complete sheets | Median engine calls | Median reply bytes | Median client tokens | Median time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CLI, discover locally | 5/5 | 5/5 | 10 | 22,834 | 143,250 | 55 s |
| MCP essentials, discover locally | 1/5 | 3/5 | 21 | 245,970 | 452,798 | 55 s |
| MCP essentials, instructions mention `page.quickstart` | 5/5 | 4/5 | 16 | 100,286 | 294,994 | 44 s |

Each MCP attempt used the actual stdio server for the engine calls. Its byte
count measures the client-recorded MCP reply JSON. In the unaided batch,
one attempt published an empty sheet and stopped. Another placed the artwork
two points too low. Moving that frame from (8, 9) to (8, 7) restored all 24
reader and plate comparisons.

In the batch that named the guide, one attempt made the requested edit but
copied a 4-point pen as 10 points into both publication requests. The current
example saves the edit with `response_mode:"compact"` and passes its
`document_ref` to both publications. [Place a drawing on a new sheet](PAGE_PLACEMENT_EXAMPLE.md)

Replaying the recorded edit and two publications on Windows and Linux
reproduced the 10-point pen. Using the saved reference produced the
requested 4-point pen in the snapshot and the PDF on both systems. The PDFs
matched across platforms. The recorded deliveries matched 12 of 48 RGB and
plate comparisons against the intended drawing. The pinned deliveries
matched all 48. The three Windows MCP calls used 4,280 bytes of arguments
with the reference, down from 9,456 bytes with the copied artwork.

On `9dd3e8a`, five new MCP sessions received the same task and client
instructions naming the guide. All five opened it and delivered both files.
Four passed the same hash-bound reference to both publications. One supplied
the full correct document. The snapshots and PDFs matched all 60 RGB reader
comparisons and all 120 process-plate comparisons. The medians were 15
MCP calls, 113,175 reply bytes, 291,285 client tokens and 49 seconds.
Median peak committed memory for the Windows process tree, including the
launcher and client, was 113.7 MiB.

### CMYK fills

A drawing painted entirely in CMYK gets one editable process swatch for
each distinct combination of cyan, magenta, yellow and black. When composing
a print sheet, keep `document.color_space` at `srgb` and set
`document.vector_canvas.process_space` to `cmyk`. The import
receipt returns `native_cmyk_no_display_conversion`. Components outside
zero to one are clipped to that range. Moving the frame preserves the
swatches. Edit a swatch to change every path using it, then export PDF with
`pdf_options.color` set to `native_inks`. For a screen preview, supply a
display conversion or a `preview_srgb` value. A drawing that paints both
display colors and CMYK returns a line-specific refusal. Unused color
settings do not affect the result. [Native ink delivery](PDF.md#editing-process-and-spot-fills)

Windows and Linux produced identical snapshots and PDFs for the original
frame, two copies on a print sheet, a move and a swatch edit on one copy.
Against independently drawn sheets at 72, 144 and 288 dpi, MuPDF matched
all 48 process-plate comparisons at every sample. Ghostscript matched all
60, including a direct comparison with the original EPS.

## Placement measurements

An original two-page PDF and an ASCII EPS represented the same 16 × 12 point
figure. The second PDF page contained two colored paths and a nonzero crop.
On both hosts, two copies were placed on a 64 × 40 point blue sheet. One copy
was rotated 90 degrees, doubled in size and cropped by the sheet. Moving the
other copy preserved that placement. The six snapshots and six exported PDFs
were byte-identical between Windows and Linux.

At scales 1, 2 and 4, each host also rendered 12 native images of the two
sheets. All 215,040 RGBA pixels per host matched the independently calculated
coverage and colors. A separate rotated PDF retained its named spot plate
after transfer and translation.

MuPDF 1.29.0 and Ghostscript 9.55.0 each matched all 18 raster comparisons
at 72, 144 and 288 dpi. These covered each source, the two-copy sheet and the
sheet after the move. Ghostscript also read the original EPS directly.
At 72, 144 and 288 dpi, Poppler 26.11.0 produced identical pixels for the
PDF and EPS workflows. Against directly drawn rectangles, it differed along
edges by up to 32 of 255 per channel. At 72 dpi this affected five pixels
on the figure and 19 on each sheet.

Separate controls reproduced the clipping and group isolation of each
source. The PDF shapes extend past the crop and the EPS shapes end at its
edge. Across the figure and both sheets at 72, 96, 144, 288 and 300 dpi,
Poppler matched every pixel in all 30 comparisons with the corresponding
independently authored control. At 96 and 300 dpi the two source geometries
rasterized differently along their boundaries. On the moved sheet at 300 dpi
this affected 265 pixels, with a largest channel difference of 244 of 255.

## Agent trials on Windows

Two fresh Codex CLI 0.160.0 sessions used the same v0.86.0 Git installation,
prompt and files. Each model had one attempt with medium reasoning. Both used
local CLI discovery to import the second PDF page and the EPS, keep both as
editable clipped frames, and move only the EPS. All pixels matched in each
of the three delivered PNGs. Each agent rendered the earlier saved revision
after the move, and an independent read reopened both revisions unchanged.

| Runtime model | Native CLI calls | First observed correct PNG | Client solve time | Input + output tokens |
| --- | ---: | ---: | ---: | ---: |
| gpt-6.1-sol | 34 | 81.5 s | 84.0 s | 210,241 |
| gpt-6-luna | 34 | 106.3 s | 134.8 s | 560,363 |

Timing starts at client launch. The preview time is the first completed client
event that observed the expected file hash. Token totals include cached input
once. These individual trials establish that both agents completed this task.

## Native print-sheet trials

The printer's task was to place two copies of a CMYK EPS on a 46 × 28 pt
sheet, rotate one, save the arrangement, then move and recolor only the
upright copy. The ten checks covered the original EPS, native inks, both
delivered PDFs, both saved revisions and the two independently editable frames.
The judge reopened each revision in its original workspace and compared all
four print plates at 72, 144 and 288 dpi against independent reference sheets.

| Build | Runtime model | Checks passed | Native calls | Client time |
| --- | --- | ---: | ---: | ---: |
| `961469a` | gpt-6.1-sol | 10/10 | 32 | 96.0 s |
| `961469a` | gpt-6-luna | 4/10 | 31 | 105.7 s |
| `5e72162` | gpt-6-luna | 3/10 | 19 | 51.1 s |

On the earlier build, the smaller model put `cmyk` into the working
`color_space` field. Changing that one field to `srgb` recovered a saved
two-frame sheet whose twelve plate comparisons passed on both Windows and
Linux. The fresh full-task trial on the later build stopped after import,
before it attempted to save anything.

A separate repair trial gave the same smaller model the original rejected
save request on each build. With the earlier message it preserved the input
but failed to save or export (2/5 checks, nine calls, 42.9 s). With the
[field-specific message](REQUEST_DIAGNOSTICS.md) it saved the sheet, delivered
the correct plates and reopened the saved revision (5/5, twelve calls,
47.2 s). Each build had one independent repair attempt. End-to-end completion
for this model remains open.

## Moving a CMYK frame on a spot-ink sheet

Windows placed a 15-patch CMYK page over a named spot ink and backed up
the session. WSL Linux restored it, moved the frame and scaled its width
to 125%. Retrying the edit returned the same receipt. Windows restored
the Linux backup and undid the move. Each restored revision exported the
same PDF bytes as its counterpart. MuPDF, Poppler and Ghostscript matched
all 117 RGB and plate comparisons against independently drawn sheets at
72, 144 and 288 dpi. Reopening the two exported PDFs and exporting them
again matched all 78 comparisons against the same references.

Two independent Codex CLI 0.160.0 runs on Windows build `1a0fdb5` received
the spot-ink sheet, the panel and a brief giving the two positions in points
from the top left. Each model delivered the initial print, the moved print
and an editable final snapshot with all fifteen plate selections. Each passed
all ten task checks and 78 RGB and plate comparisons against the two
independent reference sheets. WSL Linux reproduced each final PDF byte for
byte from the corresponding snapshot.

| Runtime model | Engine calls | Rejected calls | Engine reply bytes | Client time |
| --- | ---: | ---: | ---: | ---: |
| GPT-6 Luna | 37 | 5 | 320,471 | 108.4 s |
| GPT-6.1 Sol | 26 | 1 | 191,972 | 82.4 s |

Both runs used medium reasoning. The evidence manifest SHA-256 is
`e7c9fbe2f8554d5c2c936f750d5c703b0cc69e2ca2e14feaf7312624600b30e0`.

Full local verification of this engine build passed all 301 stages separately
on Windows and WSL Linux. Windows ran 332 Rust tests and 3,144 Python tests,
with 48 explicit skips. Linux ran 298 Rust tests and 3,096 Python tests,
with 96 explicit skips.

## Two placements on one named plate

Two Windows agents received the same 68 × 56 pt background and a 48 × 40 pt
panel. The brief asked for two movable frames, at (8, 6) and (20, 14) pt from
the top left. Only the second panel's spot tint was to change, from 37.5% to
75%. Both agents delivered editable frames sharing the correct profile and
named plate. One delivered the requested positions.

| Model | Frame positions | Native calls | Failed calls | Solve time |
| --- | --- | ---: | ---: | ---: |
| GPT-6.1 Sol | Both correct | 25 | 1 | 90 s |
| GPT-6 Luna | Used y = 10 and 2 instead of 6 and 14 | 36 | 5 | 146 s |

These were separate Codex CLI 0.160.0 runs on source build `c9a1635`. WSL
Linux reproduced Sol's delivered PDF byte for byte from its snapshot. A
separate repair changed only the two frame translations in Luna's snapshot.
Exact matches rose from 9/24 to 24/24 across six print plates and two RGB
readers at 72, 144 and 288 dpi. This repair was scripted. The two original
agent runs produced one complete workflow.

The model-trial report SHA-256 is
`acf822576eb7306c62b9710b6b69477cd31a9a1e4f9aa26dc660db653acc7ab3`.
