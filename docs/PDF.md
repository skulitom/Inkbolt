# PDF appearance and page delivery

## Reopen a page for editing

Use `pdf.import` to open a page of filled vector artwork and embedded images. This
request opens the first page of a local file in a CLI or MCP workspace.

```json
{"command":"pdf.import","id":"proof","source_path":"artwork.pdf","page_index":0,"color_policy":"encoded_srgb"}
```

The result contains a native `document`, the source file's SHA-256, the page
count, boxes and rotation, and a `mapping` from new item IDs to the PDF
object and decoded byte offset that produced them. Use the document in
`session.create`, recolor a path with the `fill` operation, or edit its cubic
control points. Publish a revised PDF under a new name.
[Start a session with the imported artwork](AGENT_WORKSPACE.md#start-a-session-with-imported-artwork)

The importer reads classic cross-reference tables and raw or Flate-compressed
page and form streams. Source builds after v0.85.1 also accept ASCII85 around
either representation. They follow the page tree and inherited resources. The
intersection of the crop and media boxes sets the canvas, including fractional
dimensions, page rotation in quarter turns and physical `UserUnit` scaling.
One document unit is one point. Omit `page_index` to open page zero.

On source builds after v0.87.0, a PDF can use catalog page labels for
navigation. Select its physical page by zero-based index, including when
numbering restarts in the middle of the file. The import receipt reports
`source.page_labels: "source_only"`. The label ranges stay in the original
PDF. Page numbers painted into the artwork follow the normal drawing and
text import rules. [PDF page indices and labels](https://pdfa.org/pdf-ux-page-labels/)

Use `as_placement:true` to retain this viewport as one clipped frame when
copying the artwork into another document. [Place a PDF page or EPS drawing](PAGE_PLACEMENT.md)

The drawing subset includes line and cubic paths, rectangles, compound fills
with either winding rule, graphics-state save and restore, transforms, clipping
paths, and repeated Form XObjects with local resources and bounding boxes.
Transparency groups retain fill and group opacity. DeviceGray and
DeviceRGB use the requested encoded-sRGB interpretation. Painted contours
remain editable. A path may have originated as a rectangle, an expanded stroke
or lettering. Its PDF geometry cannot identify the original editing operation.
The receipt records this loss and the source file remains available.

Source builds can import a graphics-state soft mask as editable vector artwork.
The paths live in a top-level, nonprinting `mask_source`. Its references move
with the painted object or placed page. The importer applies the form matrix
at the `gs` operator and respects save, restore and `/SMask /None`. An ordinary
form inherits the mask for each painted path. A transparency group receives
one mask on its combined artwork.

Repeated uses of the same PDF mask form share an editable source when the
resource dictionary, mask mode and inherited graphics state match. Each owner
keeps its own placement, backdrop and transfer function. An edit to a shared
path updates every matching placement. Different form objects keep separate
identities even when their streams contain the same artwork.

Alpha masks retain path geometry and opacity. An isolated group inside an
alpha mask keeps any of the 15 standard non-normal PDF blend modes. Edit
the group's opacity to change coverage wherever its children overlap other
mask artwork. All references to that source must use alpha coverage, except
for the grayscale Difference and Color Dodge cases below. Luminosity masks support
DeviceGray fills on any unit gray backdrop. Both support clipping and nested vector
forms. PDF delivery retains the mask form's bounds and its coverage transfer.
Admitted transfers include identity, a proportional ramp, a reversed ramp
that falls to zero, and the one-input
uniform-opacity backdrop survival curve used in print output. The snapshot
exposes its parameters in `artwork_mask.pdf_form`. A nonlinear curve requires
PDF or raster delivery, as does a nonblack backdrop. Paths inside a mask can
carry another soft mask. DeviceGray luminosity forms can use Difference
on grayscale fills and PDF 2.0 forms can also use Color Dodge. A reversed
mask covers the exterior according to the transferred backdrop. Import
preserves geometric clips and nonisolated transparency forms separately.
Sampled 8- and 16-bit grayscale mask images are editable. Other image
types, text mask sources and unsupported calculator functions return a
located refusal.

Some PDF writers choose a fill color after starting the path. Source builds
accept this ordering for device gray, RGB and CMYK fills (`g`, `rg` and `k`)
and report it in `page.device_fill_color_in_path`. The color in effect at
the fill operator paints the complete contour and stays active for subsequent
fills until changed or restored. A pending clipping operator still requires
an immediate path ending.

Source builds also reopen standard RGB blend modes on fills, images and
isolated transparency groups. For example, a path exported with Multiply
can be recolored after import and still multiply against the artwork behind
it. A form with its own transparency group applies the caller's opacity
and blend once to the assembled group. An ordinary form passes them on
to its painted objects. A nonisolated group invoked with a non-normal
blend currently receives a located refusal.
Color burn and color dodge require a PDF 2.0 header or catalog version so
their channel endpoints retain the same meaning after editing.

An Indexed fill with a DeviceGray or DeviceRGB base becomes an editable
solid color. Its palette may contain up to 256 entries in a literal string,
hexadecimal string, or raw or Flate-compressed stream, with optional ASCII85
encoding on either kind of stream. The import receipt
records that the original palette and indices remain in the source file.
Inkbolt uses these palettes when exporting exact RGB fills on blended pages.
[Profiled vector palettes](#edit-colors-from-a-profiled-palette) preserve their source components.

MuPDF 1.28.0 and Poppler 26.07.0 each checked 15 overlapping-color pages
before and after a foreground recolor. For all 60 comparisons, every pixel
of the re-export matched a PDF authored directly with the intended colors
and blend. Linux produced the same 30 re-exported files byte for byte as
Windows. In a separate MCP test, a second process retried a Hue recolor
after a disconnect and recovered the edit receipt. The original, edited and
undone revisions each rendered pixel for pixel like the corresponding reference.

### Edit a placed image

Each admitted image XObject becomes a self-contained image asset in the document.
Repeated placements share its samples and can be moved independently with the
`transform` edit. Image rows retain their original orientation, including when
the page or placement is rotated. The `image_sources` receipt maps each asset
to its PDF object and optional soft-mask object. The asset records the identity
of the normalized pixels and its encoded source. The source receipt identifies
the original PDF. Device-color images use PNG storage. Calibrated palettes
keep the profile and samples together.

Images may use 1-, 2-, 4- or 8-bit DeviceGray or DeviceRGB components, nearest
sampling, and identity or inverted decode ranges per component. Raw and
Flate-compressed samples support packed rows. Flate streams can also use TIFF
horizontal prediction or any of the five PNG row filters. A same-size grayscale
image soft mask supplies straight alpha. Hidden color samples survive zero alpha.
The per-image limit is 4,194,304 pixels. The document asset, snapshot and
decoded-stream limits also apply.

Source builds can also reopen palette images with a DeviceGray or DeviceRGB
base. Packed 1-, 2-, 4- and 8-bit samples select a palette entry. An explicit
`Decode` array remaps the sample values before the importer rounds and clamps
each index. Color-key masks use inclusive ranges on the original decoded
sample codes, before color conversion. If an image also has a soft mask,
the soft mask supplies the alpha. The receipt records the palette size,
active color-key ranges and mask precedence. Moving one copy of an image
preserves its pixels and the placement of every other copy.

#### Preserve a calibrated image palette

Source builds can open an Indexed image with an ICCBased gray, RGB or CMYK
base. Each component range must be 0 to 1. A DeviceRGB palette also follows
the current form's `DefaultRGB` profile. An explicit ICCBased base takes
precedence. If two forms assign different profiles to the same DeviceRGB
palette, the document keeps a separate asset for each appearance.

Check `image_sources[asset_id].palette_profile` for the color space and
profile digest. Move or crop the image with the usual `transform` and
`image` edits. The [indexed asset](IMAGE_IO.md#calibrated-image-palettes)
retains the full lookup table, even unused entries and colors hidden by a
mask. The PDF writer embeds the original profile and table, emits one
eight-bit decoded index per cropped pixel and writes nonopaque alpha as a
grayscale soft mask. It reports the number of painted copies in
`pdf.profiled_palette_images`. Original packing, compression, Decode and
color-key instructions stay in the source file.

The working preview uses relative-colorimetric conversion to sRGB, clips
out-of-gamut values and rounds to eight bits. PDF readers apply their own
color management to the retained components. These placements require
inherited black-point policy and relative-colorimetric intent. Direct
ICCBased images and calibrated palettes inside mask artwork remain unsupported.

Thirty-six original pages covered three profile spaces, four index depths,
opaque samples, reversed indices with a color key and separate soft masks.
Windows and Linux produced byte-identical files through three deliveries of
each page. MuPDF and Poppler each compared the first and third deliveries to
the original at 72, 144 and 288 dpi. All 432 RGB comparisons matched exactly.
A separate parser checked the delivered profile, table, cropped indices and
alpha after moving and cropping one of two placements. The 256-page archive
reproduced all 234 earlier deliveries byte for byte and the same 22 refusals
on both hosts.

#### Device palette comparisons

Eight independently authored pages exercised both palette bases, packed
rows, predictors and transparency. Poppler rendered all eight sources,
their re-exports and their edited placements exactly like the corresponding
plain RGB controls. MuPDF agreed on seven source pages. On the eighth,
its rendering of an explicit `Decode [0 2]` selected a different palette
entry at 16 pixels. It matched the RGB controls on all opaque re-exports.
On the soft-masked re-exports, six pixels differed by one 8-bit level.

Palette, grayscale and RGB pages saved by Pillow 12.0.0 and 12.3.0 can be
opened directly within the image contracts above. For an
`ASCIIHexDecode` image, the importer accepts the standard `>` end marker
or a stream ending exactly after the last complete sample byte. An odd
final digit needs the marker. The image receipt records which ending it
read. Some writers put generation 65536 on the empty cross-reference
free-list head. Page import reports this in `source.free_head_generation`
when it encounters that entry. Every live object still needs a valid
generation and matching file offset.

Each Pillow version wrote four original pages. The opaque palette pages
re-exported pixel for pixel in MuPDF and Poppler. RGB palette samples also
matched exactly under transparency. The JPEG-encoded alpha and grayscale
pages differed by at most one 8-bit level. On full-color JPEGs the maximum
page difference was two levels in MuPDF and one in Poppler.
Linux reopened the same eight source files and produced the same image
identities and re-exported PDFs byte for byte as Windows. To carry the
editable image and its revisions to another machine, see
[moving artwork with embedded image data](SESSION_BACKUPS.md#moving-artwork-with-embedded-image-data).

Source builds after v0.85.1 also reopen JPEG-compressed image objects
(`DCTDecode`). The importer accepts 8-bit
baseline and progressive Huffman-coded grayscale and RGB frames. The JPEG
dimensions and component count must match the PDF dictionary. A three-component
frame uses YCbCr by default. A PDF `/ColorTransform 0` requests direct RGB.
If the JPEG carries a supported APP14 marker, its transform takes precedence
over either setting. The image receipt reports `app14_color_transform` and
the resulting component interpretation. A grayscale soft mask retains its
own marker in the nested receipt. PDF decode ranges apply to the decoded components.
The page transformation sets the orientation, including for JPEGs that carry
an EXIF orientation. A grayscale JPEG can also supply the soft mask. The
importer checks scans and decoded working storage before invoking the codec.
Marker versions 100 and 101 support codes 0 and 1 with zero required flags.
Embedded profiles and four-component JPEGs remain outside this subset.
[DCT marker format, section 18](https://pdfa.org/norm-refs/5116.DCT_Filter.pdf)

Pillow 12.0 wrote baseline and progressive direct-RGB PDFs. Four more
pages paired direct RGB or YCbCr JPEGs with an opposing PDF dictionary
setting. All six re-exports differed from the corresponding source by at
most two 8-bit channel levels in both MuPDF and Poppler. The four standalone
JPEGs produced the same asset samples as their embedded counterparts.
Windows and Linux produced byte-identical exports on all six pages.

Six synthetic JPEGs covered baseline and progressive grayscale, full-resolution
color and 4:2:0 color. Windows and Linux recovered identical samples. Grayscale
and full-resolution color matched an independent JPEG decoder exactly. For the
two 4:2:0 images, its largest channel difference was 2 on the 8-bit scale.
With and without a soft mask, MuPDF and PDFium each compared 24 original and
edited page deliveries. Every channel was within 2 of the source rendering.

On Windows and Linux, 48 synthetic pages recovered every authored image sample.
Each page placed an image twice. Moving the rotated copy produced 96 original
and edited deliveries for comparison. PDFium matched all 96 independently
authored plain-sample controls at 144 dpi. For 20 comparisons, PDFium rendered
the packed TIFF-predicted source differently from its own plain-sample control.
MuPDF agreed on the predicted and plain sources in every case. Its re-export
comparisons were exact on opaque images and within one 8-bit channel level on
images with alpha.

Unsupported text operators, inline images, stencil masks, interpolated
images, preblended soft masks, shadings, CMYK images, remapped gray or CMYK,
images with a nonworking RGB default, unsupported soft-mask sources, knockout,
annotations and unsupported blend modes return an error.
Content errors identify the selected page and object, with a byte offset for
drawing operators. Import applies the classic container reader's object and
page limits, a 16 MiB source and cumulative decoded-stream budget, and the
selected vector profile's native item and document limits. The same checks
apply when a form is invoked repeatedly. [PDF graphics specification](https://pdfa.org/resource/iso-32000-2/)

### Keep a sheet's trim and bleed

On source builds after v0.87.0, opening a standalone sheet saves its trim
and bleed rectangles in `document.vector_canvas.print_boxes` when they
differ from the viewport. The four coordinates are left, top, right and
bottom in logical pixels from the top-left corner. Page rotation, crop
origin and physical unit scaling are already applied. Editing the artwork
and exporting a vector PDF preserves both boundaries. The import receipt's
`page.boxes` keeps the source coordinates.

If a boundary extends beyond the recovered viewport, the receipt identifies
the affected box and PDF delivery uses the full viewport for that boundary.
A placed page takes the receiving sheet's print layout. Choosing an artboard,
generating new marks or requesting flattened print delivery uses that export
layout's own boxes. Changing the logical canvas size or clearing the canvas
starts a new sheet layout.

A 48 × 40 pt sheet combined selectable CFF lettering, a translucent spot
tint, a clipped second PDF page and a bounded EPS drawing. Its trim box
was `[5,4,43,36]` and its bleed box was `[2,1,46,39]` in bottom-left PDF
coordinates. Both stayed in place through layout, moving the EPS drawing
and changing one letter. Windows and Linux delivered identical PDFs and
editable snapshots at all three revisions. Against separately drawn controls,
MuPDF and Ghostscript matched all 108 RGB and printing-plate comparisons
at 72, 144 and 288 dpi. MuPDF also matched every character and its origin.

Two agents received the sheet, two source graphics, editable font and license.
Both delivered the revised PDF and snapshot with both frames movable, the
lower A changed to B, the upper AB untouched and all five inputs unchanged.
MuPDF matched the controls for page boxes, text positions, RGB and all five
plates. Windows and Linux each reproduced the agent's delivered PDF from
its snapshot and font store. Each model ran once through Codex CLI with
medium reasoning. The smaller model's first workspace failed a write check
before the client launched. Its recorded trial used a fresh workspace.

| Model | Native calls | Rejected calls | Client time | Input + output tokens |
| --- | ---: | ---: | ---: | ---: |
| GPT-6.1 Sol | 30 | 2 | 116 s | 379,339 |
| GPT-6 Luna | 60 | 8 | 168 s | 722,447 |

### Editing an axial or radial shading

Source builds after v0.87.0 can reopen a PDF shading as an editable
linear or radial gradient. The drawing matrix places the gradient, and
the current clip bounds its painted area. Stitched linear intervals retain
their stop positions and abrupt color changes. A radial fill needs
concentric circles starting at radius zero. Both ends of the gradient
must use padding.

A direct two-stop ramp keeps its original extent and PDF function when an
endpoint color changes. Adding an intermediate stop produces a stitched
function. An explicit constant interval after the ramp retains its own
right-edge color, which can be edited independently of the preceding stop.

Each component must be in 0..1. The importer uses an RGBA8 array for an
exact byte color. For other endpoints it retains the normalized components
in a [precise stop](#editing-precise-gradient-stops). An uncalibrated gradient
can use unremapped DeviceRGB, including on a DeviceCMYK sheet. The
shading selects its own color space even if the preceding path used
process ink. Keep normal blending and overprint off. A single unmasked
top-level gradient with opaque stops can carry a uniform fade directly
on the shading, avoiding an extra group on the CMYK sheet.

In a calibrated RGB group, the shading's
`DefaultRGB` must identify Inkbolt's exact working sRGB profile. The
group can have a different RGB blending profile. The paint must use
relative colorimetric intent and PDF 2.0 black-point compensation set to
`OFF`. A different default profile, unsupported rendering policy or
out-of-range component produces an error at the drawing operator.

A DeviceGray shading in a luminosity mask supplies an independent opacity
ramp. To edit one side of a hard stop, copy the recovered color fill,
change just that stop and apply the `fill` operation to its item. Pass
`page.pdf_options` from the import receipt to `document.export`. A matched
gradient and full-form opacity ramp keep their common coordinate system
so a reader can sample the clip edge in the original frame.

Windows and native Linux each opened an independently drawn axial ramp and
a concentric radial ramp, changed the blue endpoint to green, and reopened
the edited PDF. Both hosts wrote the same four PDFs. MuPDF, Poppler and
Ghostscript each matched every pixel of all four independent references
at 72, 144 and 288 dpi (36 comparisons).

### Editing precise gradient stops

A stop such as `{"offset":0,"color":{"rgba":[0.125,0.3125,0.75,1]}}`
keeps the original channel values. To change the green component, set
`color.rgba[1]` to the new value in the copied gradient and apply `fill`.
For a grayscale luminosity mask, set all three color channels to the same
value. Use `page.pdf_options` from the import receipt when exporting.
This keeps an ungrouped page ungrouped when its opaque fill uses a
grayscale mask gradient. For a single shading covering the mask, the
writer applies the mask before selecting the RGB fill. This avoids a
color shift observed in a print reader.

Windows and Linux delivered **249 of 256** synthetic archive pages.
The standard profile handled 201 and `large_vector` added 48. All 247
previous deliveries kept their bytes. Two sheets with nested grayscale
gradients completed 20 saves. Four further proofs changed one endpoint
of a linear or radial RGB gradient or grayscale mask. At saves 1, 5
and 20, all six matched their independent references at 72, 144 and
288 dpi in MuPDF, Poppler and Ghostscript (162 RGB comparisons).
MuPDF also matched all 54 RGBA comparisons. Three mask blends, two
over-depth hierarchies, one oversized path and one oversized canvas
remain outside the import contract.

### Repeated saves of clipped gradients

At the clipped-gradient milestone, Windows and Linux reopened and exported
245 of 256 synthetic archive pages. [Two more print sheets now reopen](#editing-spot-inks-with-rgb-or-lab-alternates).
Of the
234 earlier deliveries, 207 stayed byte-identical. The other 27 and the
11 newly admitted pages completed five saves on both platforms. Every
second through fifth delivery was byte-identical for its page. Previously,
20 of those pages accumulated groups on each save. A neutral clip and a
single opaque shading inside an isolated group can now reuse the existing
compositing boundary.

MuPDF, Poppler and Ghostscript compared first and fifth deliveries with
the source at 72, 144 and 288 dpi. On the 11 new pages, 196 of 198
comparisons matched exactly. At 72 dpi MuPDF differed on the same six
pixels of one marked page after each save, by at most two levels per
channel. Changing one hard-stop color on an axial and a radial gradient
matched independent edits to the original PDF functions in all 36 checks.

For the 27 existing pages whose bytes changed, the number of exact
comparisons rose from 268 to 348 out of 486. Ghostscript's results were
unchanged. At 288 dpi on one sheet, MuPDF's largest channel difference
increased from 15 to 16 while the number of differing channels fell from
88 to 24. Some clipped paths still differ by a full channel range in
Poppler. Check critical edges in the intended reader.

### Editing a painted label

Source builds after v0.85.1 can reopen a horizontal PDF label as native text.
When `pdf.import` returns `PDF_FONT_NOT_BOUND`, its details give the embedded
program's `embedded_sha256` and the PDF font object number. Run `font.import`
on the licensed editable font and its license. Retry `pdf.import` with
`font_root` set to that store and an entry in `font_bindings` containing the
reported `embedded_sha256`, a document-local `font_id` and the returned
descriptor in `font`. A PDF subset and the original face can have different
digests. The importer checks the Unicode clusters, glyph positions, advances
and visible outlines against the bound face before accepting the label.

Each nonempty string shown with `Tj` or within a `TJ` array becomes one
editable frame. Use its mapped item ID with `text_range` to change a word.
Numeric entries in a horizontal `TJ` array position the following text.
For example, at 12 points, `[(A) 125 (B)] TJ` brings B 1.5 points closer
to A. A writer that positioned every glyph separately produces separate
frames. The `font_sources` receipt associates each PDF font and embedded
program object with the selected font ID. A producer string in a catalog
`Info` dictionary stays in the original PDF. [PDF text positioning](https://pdf-issues.pdfa.org/32000-2-2020/clause09.html)

Source builds after v0.86.0 also read the single-quote and double-quote
operators that start a new line and show a string. Character spacing (`Tc`)
becomes editable tracking. Word spacing (`Tw`) applies to the single-byte
character code 32 and becomes tracking on that part of the label. A
following string starts after the last character's spacing. Native
tracking, shaping and font-matching limits apply.

Source builds after v0.87.0 retain horizontal scaling (`Tz`) and baseline
rise (`Ts`) in each editable label's transform. Scaling affects the glyphs,
character and word spacing, and signed adjustments in `TJ`. Rise moves the
painted baseline. Subsequent lines use the original line origin and leading.
A negative scale mirrors a label. Painted labels must have a nonsingular
transform within the engine's coordinate bounds.

A synthetic CFF page combines raised, lowered and mirrored labels, adjusted
spacing and a saved graphics state. Windows and Linux produced identical
snapshots and searchable PDFs for the page, two independently positioned
controls and a one-character edit. MuPDF recovered all seven characters at
their original positions in each delivery. At 72, 144 and 288 dpi, Ghostscript
matched all 12 reference renders exactly. MuPDF differed by at most one
channel level out of 255.

Windows and Linux recovered identical documents and searchable PDFs from a
rotated TrueType label and a single-byte CFF label. In MuPDF and Poppler,
the recovered shorthand and the recovered absolute-position controls matched
at every pixel at 72, 144 and 288 dpi, including after changing a letter.
MuPDF measured the same five character origins on each original and exported
page. Against the original files, the largest RGB channel difference was
1 in MuPDF and 32 in Poppler. Ghostscript matched the TrueType original
exactly. Its renderer drew both versions of the CFF control identically,
so that control supplied no independent edit check in Ghostscript.

Supported labels use an opaque normal fill, an explicit ToUnicode map and
a static TrueType or OpenType CFF program. Display pages admit gray, RGB and
supported Indexed fills. Print pages admit the process and spot fills described
below. Horizontal matrices, line moves
and leading are retained. Symbolic byte-encoded TrueType, horizontal CID
TrueType, explicitly named CFF glyphs and horizontal CID CFF are supported.
Text clipping, vertical writing and unsupported
encodings return a located error. [Recovery measurements](DEVELOPMENT_STATUS.md#reopening-searchable-labels-for-editing)

### Editing a print label

Source builds after v0.86.0 reopen DeviceCMYK and named Separation labels on
supported native-ink pages. The recovered text style references the same swatch
as a path painted with that ink. Each text run retains its own spot tint, even
when the PDF switches ink between two strings in one text object. To revise
the wording, use `text_range` on the mapped item. Export with
`pdf_options.color` set to `native_inks` and `pdf_options.text` set to
`require_searchable` to deliver selectable lettering on its plate.
Direct text overprint, translucent text fill and mixed RGB and native pages
receive a located error.

Windows and Linux produced byte-identical editable snapshots and searchable
PDFs for a TrueType sheet and a CFF sheet before and after a one-letter edit.
MuPDF recovered all three source letters at their original positions on each
sheet. At 72, 144 and 288 dpi, MuPDF and Ghostscript each matched all 60
source-to-export comparisons across cyan, magenta, yellow, black and the
named spot. The edit changed only the spot plate. Ghostscript distinguished
the two CFF letters at 144 dpi. MuPDF distinguished them at all three sizes.

Two agents each revised the lower of three letters on the TrueType sheet.
Each received the original PDF, the editable font and its license. Both
recovered from `PDF_FONT_NOT_BOUND`, changed the requested letter and
delivered a searchable PDF and an editable snapshot. Each delivery passed
seven checks, including text positions, the process and spot plates, source
file hashes and re-export from the snapshot. On Linux, each Windows
snapshot and its font store reproduced the delivered PDF byte for byte.

| One Windows trial per model, Codex CLI 0.160.0, medium reasoning | Native CLI calls | Client time | Input plus output tokens |
| --- | ---: | ---: | ---: |
| GPT-6 Luna | 23 | 103.2 s | 329,020 |
| GPT-6.1 Sol | 17 | 55.9 s | 244,363 |

Luna's run included a valid piped font import that the benchmark recorder
dropped when `--result-only` was present. The 23 calls include that failure.
Replaying the request through the corrected recorder on Windows and Linux
returned the same font descriptor as a direct CLI call.

### Editing process and spot fills

Source builds after v0.85.1 can reopen a page made of opaque DeviceCMYK and
named spot fills. Each distinct process color becomes a swatch with its four
original components. A spot swatch carries its original PDF plate name in
`pdf_colorant`, its full-strength alternate color and a separate tint on each
paint. Supported alternates include DeviceCMYK, [DeviceRGB and D50 Lab](#editing-spot-inks-with-rgb-or-lab-alternates)
and [embedded profiles](#editing-a-spot-tint-with-a-profiled-alternate). When replacing a spot declaration with the `swatch` operation, keep
its `pdf_colorant` to retain the plate name. A swatch edit changes every path
using that ink. A `fill` edit can
change the tint of a single path. To deliver the revised print page, use
`document.export` with `"format":"pdf","pdf_options":{"color":"native_inks"}`.

The import receipt reports `native_cmyk_and_spot_no_display_conversion`.
Display rendering requires an explicit preview or color conversion. The
supported Separation functions run linearly from paper to full ink. Inkbolt
reads type 2 declarations and recognizes type 4 expressions whose four
outputs it can establish symbolically. Source builds after v0.86.0 retain
fill and group opacity when the page declares a DeviceCMYK transparency
group. The `fill` operation can change `opacity` independently of a spot's
`tint`. For a faded form, use the `properties` operation on the recovered
group. Its opacity applies once to the combined artwork, including where
children overlap. Isolated and nonisolated groups retain their mode and
clipping. DeviceCMYK page groups require normal blending. They can
combine DeviceRGB fills with process and spot artwork. The import receipt
reports `page.device_rgb_in_cmyk_group` and supplies the PDF export options.
Unsupported color combinations, knockout groups, conflicting plate
definitions and unsupported tint curves receive an error.
[Independent plate checks](DEVELOPMENT_STATUS.md#reopening-print-colors-for-editing)

Opaque process and spot paths carry their fill overprint settings through a
plain form and its clip, or within a nonisolated group at full opacity.
A nonstroking `op` flag takes precedence over `OP`.
With overprint enabled, mode 0 becomes `preserve` and mode 1 becomes
`preserve_nonzero`. A saved graphics state restores the flag and mode
independently. Edit the path's named fill to change its overprint policy,
then export with `pdf_options.color` set to `native_inks`. On a DeviceCMYK
page, a named spot with a DeviceCMYK, unremapped DeviceRGB or D50 Lab
alternate or a path with explicit
process plates can also overprint at partial opacity and inside isolated or
faded forms. Ordinary DeviceCMYK overprint still requires the opaque path
and unfaded context above. Overprint on a group as a whole, an image or
a text run receives a located refusal.

A process DeviceN path can address any nonempty subset of cyan, magenta,
yellow and black in that order. For example, the imported paint of a
cyan-and-yellow path has `"overprint":{"process_plates":[true,false,true,false]}`.
At full opacity, a zero yellow tint clears the yellow plate while the
existing magenta and black inks show through. The import accepts a DeviceCMYK
alternate with a unit-range calculator that inserts zero components for
omitted colorants. Native PDF export and `document.prepress` both use the
saved selection. Named-plate overprint inside an alpha mask contributes the
path's opacity to that mask.

A DeviceN space whose sole colorant is `/None` addresses no printing
plate. Inkbolt retains a normally blended overprinting path of this type
as a zero CMYK process swatch with `"overprint":"no_colorants"`. The
reference keeps its original tint, including the default tint of one.
The accepted calculator consumes one tint and supplies four zero alternate
components. PDF delivery retains the DeviceN operand and the editable path.
On a DeviceCMYK page the same overprinting operand can appear inside an
alpha mask. MuPDF and Ghostscript counted its shape toward opacity. Poppler
left the region clear. Native PDF delivery retains the operand so that each
reader reproduces its own source. Inkbolt's native plate evaluation uses
the shape opacity. Other mask modes and colorless mask shapes with overprint
disabled receive a located refusal. Twelve controls covered zero, fractional,
full and default tints on the page and inside isolated or nonisolated forms.
Their exports matched all 468 reader comparisons. The overprinting alpha
mask matched all 21 RGB and plate comparisons. [PDF color space specification](https://pdf-issues.pdfa.org/32000-2-2020/clause08.html)

When an isolated group in an alpha mask has one colorless fill, export
reuses that isolation. Previously two print sheets gained extra groups
until the fifteenth import exceeded the 16-ancestor limit. With
`resource_profile:"large_vector"`, both sheets completed 20 consecutive
saves on Windows and Linux. Deliveries two through twenty were identical
for each sheet. At 72, 144 and 288 dpi, the first, fifth and twentieth
deliveries matched their sources in all 54 RGB, 18 RGBA and 99 printing
plate comparisons.

A separate clipped sheet exercised all 15 nonempty process-plate selections.
Changing the cyan-and-yellow path's opacity from 50% to 87.5% preserved the
other fourteen paints. The original and edited deliveries matched independently
authored PDFs on all 66 RGB and process-channel comparisons at 72, 144 and
288 dpi in MuPDF, Poppler and Ghostscript. Ghostscript's separation output
showed the edit on the yellow plate alone. Windows and Linux produced identical
snapshots and PDF files for each version.

Two Codex CLI trials on Windows build `9cfcda1` received the original
15-patch PDF and the same editing brief. Each identified the cyan-and-yellow
patch, raised its opacity to 87.5%, retained the explicitly zero yellow tint
and delivered both requested files. The editable snapshots preserved the
other fourteen patches and reproduced the delivered PDF on Linux. The two
PDFs were byte-identical and matched the independent edited sheet on all
66 RGB and process-channel comparisons across the two deliveries.

| Evaluation model | Engine calls | Rejected calls | Engine response bytes | Client time |
| --- | ---: | ---: | ---: | ---: |
| Luna | 17 | 5 | 167,233 | 67 s |
| Sol | 21 | 0 | 208,447 | 79 s |

Four Luna rejections identified missing arguments. The fifth request put
`schema.lookup` in the top-level `name` field. A separate Sol launch stopped
at the recorder's workspace permissions check before the model ran.

Windows and Linux reopened four original sheets, changed one process path
from mode 1 overprint to knockout, and exported all eight versions. At 72,
144 and 288 dpi, Ghostscript and MuPDF each matched all 120 comparisons of
the cyan, magenta, yellow, black and named spot plates against independently
authored PDFs. The edit changed the magenta, yellow, black and spot plates
in both readers. The cyan plate stayed identical.

### Editing fills with embedded color profiles

Source builds after v0.86.0 reopen ICCBased Gray, RGB and CMYK path fills
and searchable text. Each paint refers to a swatch that holds its original
ICC bytes, component values and rendering intent. To change the color,
copy the swatch declaration, edit `definition.color.components` and submit
it with the `swatch` operation. All artwork using that swatch takes the edit.
Font binding for editable text follows the same rules as for other labels.

Pass the import receipt's `page.pdf_options` to `document.export`. An
explicit DeviceCMYK page group uses `native_inks`. A source without a page
group uses `native_inks_ungrouped`. Adding a group can visibly shift a
calibrated fill. Inkbolt also preserves whether the source inherited its
black-point setting or explicitly selected PDF 2.0 `Default` or `OFF`.
For searchable text, add `"text":"require_searchable"` to those options.

Each profile channel must cover 0 to 1. The optional alternate must be the
corresponding device space. Ungrouped import accepts opaque normal fills,
including ordinary RGB artwork alongside calibrated paths, and retains
clipping. Grouped native pages can also retain fill and group opacity.
Direct profiled images, profiled process
overprint and explicit black-point compensation `ON` remain unsupported.
For indexed images see [calibrated palettes](#preserve-a-calibrated-image-palette).
Ungrouped export requires an unmarked page without a document output profile.

Windows and Linux reopened six previously rejected PDFs, changed one component
in each and delivered byte-identical files. Three source pages were independently
constructed and three came from the native ink writer. MuPDF and Poppler each
matched all 72 RGB image comparisons against the sources and separate edited
references at 72, 144 and 288 dpi. Half the comparisons used a clipped placement.
Every component edit produced a visible change in both readers.

Each of the three independently constructed pages was also transferred into a
larger blue sheet and moved eight points right and six points down. All 18
comparisons matched independent placements across the same readers and
resolutions. These checks used MuPDF 1.29.0 and Poppler 26.11.0. Source commit
`df99fe5` passed all 300 thorough stages on both Windows x64 and WSL Linux x64.

#### Edit colors from a profiled palette

An Indexed vector fill can select colors from a grayscale, RGB or CMYK
ICC profile with unit component ranges. Each painted entry becomes an editable
process swatch with the original profile, component values, rendering intent
and black-point policy. The palette's explicit profile takes precedence over
any scoped RGB default. When the file changes its rendering intent or
black-point policy after selecting the color space, the paint retains both
states in `pdf_selection_policy` and the swatch declaration.

Three independently constructed vector pages use grayscale, RGB and CMYK
palette profiles. Each was checked before and after a swatch edit. Windows and
Linux produced identical PDF files and recovered every selected component.
Across 72, 144 and 288 dpi, all 54 renders matched their source pixels in
MuPDF, Poppler and Ghostscript. A second import and export matched all 54 again.
All 170 previously delivered archive pages kept their PDF bytes. The 21 sheets
that had stopped at a profiled palette then reached another unsupported feature.
Fourteen require calibrated blends, four require gradients and three require an
image color-management policy.

#### Agent trials on a profiled PDF

The task was to change cyan from 0.125 to 0.75, retain the other three
components and the embedded profile, and deliver a PDF and an editable snapshot.
Two fresh attempts per model used Codex CLI 0.160.0 on Windows with the same
task and engine build. The first attempts ran concurrently. The repeats ran
one at a time.

| Model | First attempt | Individual repeat |
| --- | --- | --- |
| GPT-6.1 Sol | Reported a shell startup problem and ended before calling Inkbolt | Delivered both files in 84 seconds with 23 native calls |
| GPT-6 Luna | Reopened the source but ended after nine native calls without delivering either file | Delivered both files in 84 seconds with 24 native calls |

Each repeat passed eight checks. Both PDF readers matched the separately
edited reference at all three resolutions. WSL Linux exported a byte-identical
PDF from each agent's delivered snapshot. These four attempts record two
completed workflows. The scripted acceptance and agent trial report SHA-256
values are `34a49cfe7212724247866723baba9becbe0b0e0b2f91d48c3ac3c5d3151c20aa`
and `2250fc9fa5edcf7bcc1f7bfe86d0c45d9828690240ea1e69f88f70651dee34ae`.

### Editing spot inks with RGB or Lab alternates

A named Separation can use a linear type 2 function from paper to its
full-strength alternate. For DeviceRGB, paper is `[1,1,1]`. The importer
honors the local `DefaultRGB` profile. Without one, it keeps the channel
values as encoded sRGB on uncalibrated sheets. A calibrated RGB group
requires an explicit mapping.

For Lab, paper is `[100,0,0]`. The supported white point is
`[0.9642,1,0.8249]`, the black point is zero and both signed channels
must declare the range −128 to 127. A different color space, a nonlinear
curve or a function range that clips the colors receives an error.
Change the path's `fill.tint` to alter coverage and keep the shared swatch
and its `pdf_colorant`. Reuse the import receipt's `page.pdf_options`.

At the spot-ink milestone Windows and Linux delivered 247 archive pages.
The previous 245 deliveries
kept their bytes. A spot-ink sheet and a gradient over process ink both
completed 20 saves. At saves 1, 5 and 20, the originals and deliveries
matched in 54 RGB, 18 RGBA and 81 individual plate comparisons at 72, 144
and 288 dpi. [Two more pages now retain precise gradient stops](#editing-precise-gradient-stops).

A second check changed one tint from 0.375 to 0.8125 on four sheets
covering both alternate spaces with and without translucent overprint.
A fifth changed a faded gradient endpoint from blue to green. Each revised
PDF stayed byte-identical through 20 saves on both platforms. Against
independently authored target sheets, MuPDF, Poppler and Ghostscript
matched all 135 RGB comparisons. MuPDF matched all 45 RGBA comparisons
and Ghostscript matched all 216 individual plate comparisons. The plate
references declare color spaces on the page because the tested reader
omitted the spot plate when it inherited those resources from the page tree.

### Editing a spot tint with a profiled alternate

A spot ink can carry an embedded Gray, RGB or CMYK profile for devices that
display its alternate color. Opening the PDF keeps the plate name in the
swatch's `pdf_colorant` and its full-strength components and ICC bytes in
`definition.alternate`. The path or text fill carries the `tint`. To change
one path from 37.5% to 75%, copy its named fill, set `tint` to `0.75`, and
apply the `fill` operation to that path. Reuse `page.pdf_options` from the
import receipt to deliver the print PDF.

The first painted rendering intent and black-point setting become the swatch
defaults. When another object uses different settings for the same plate,
its fill carries `profile_policy`. Copying that field when editing the tint
keeps the object's conversion settings. Changing the full-strength alternate
with a `swatch` edit updates every use of the plate.

The supported tint function interpolates from paper to the full-strength
components. Paper has value 1 in Gray and RGB and 0 in all four CMYK channels.
Type 2 functions use exponent 1. CMYK alternates also admit the same bounded
linear type 4 expressions as device CMYK spots. Conflicting alternate colors
for one plate, nonlinear ramps and components outside the unit range receive
a located refusal.

Six original sample PDFs cover all three profile channel counts, with and
without a page blending group. Windows and Linux produced identical PDFs
before and after a tint edit, both as standalone pages and as clipped frames.
Nine additional sheets tested two named inks, overprint and knockout.
At 72, 144 and 288 dpi, all 1,044 individual plate comparisons in MuPDF and
Ghostscript and all 198 composite comparisons in MuPDF and Poppler matched the
source or independently drawn expectation exactly. Changing the sample tint
changed the intended spot plate and preserved the four process plates.

Three further sheets placed the same frame twice over a second ink. Each
was exported before and after changing only the second frame's tint. All
216 plate and 36 composite comparisons matched the independently drawn
sheets at the same resolutions. For the edit request, see
[reusing a destination plate](TRANSFER.md#resources-and-document-context).

Source build `c9a1635` passed all 300 thorough verification stages on both
Windows x64 and WSL Linux x64. The scripted acceptance report SHA-256 is
`4e65e1cb5d2859b683f33d7dc5c7a6992a81b5989d70e190c9d589ae33d57fa2`.
The [two placement trials](PAGE_PLACEMENT.md#two-placements-on-one-named-plate)
check how agents used the same build.

### Reopening earlier print proofs

Source builds after v0.86.0 retain the exact RGB ICC blending profile on a
page and on an explicitly calibrated isolated form. An imported placement
keeps the page profile on the frame. PDF delivery uses that profile when the
frame moves onto a sheet with a different profile. Pass the import receipt's
`page.pdf_options` for standalone export. Working-sRGB raster previews can
differ from the calibrated PDF where translucent colors overlap.

A resource dictionary's `DefaultRGB` sets the source profile for RGB fills,
RGB-based palette entries and RGB spot alternates painted within its scope.
The profile and original component values stay editable. A nonisolated form
that changes the enclosing profile and images that need a different RGB sample
profile produce a refusal.
[PDF transparency groups](https://pdf-issues.pdfa.org/32000-2-2020/clause11.html)

If the source paints in DeviceRGB without a default profile, the caller's
`encoded_srgb` policy supplies its interpretation. In a control with a
linear page profile, MuPDF differed by up to three 8-bit levels after that
assignment. Ghostscript and Poppler matched their respective source renderings.

Of 35 distinct PDFs from earlier print-mark and knockout tests, **26 reopen
as editable frames and export on Windows and WSL Linux**, up from 9 on
`c8c4114` and 1 on `c9a1635`. Both hosts produced byte-identical PDFs and
snapshots. At 72, 144 and 288 dpi, all 894 comparisons matched each reader's
rendering of the source exactly. MuPDF and Poppler supplied 438 RGB and
separation comparisons. Ghostscript supplied 456 RGB and individual plate
comparisons. On this build, all nine remaining proofs stopped at a graphics-state soft mask.

Three separate transfer tests placed a linear RGB frame on sRGB and CMYK
sheets, and an sRGB frame on a linear RGB sheet. Each test moved the frame,
exported both positions and reopened each delivery. MuPDF, Ghostscript and
Poppler matched the independently authored references on all 108 RGB
comparisons at the three resolutions. Removing just the frame profile changed
the overlap in MuPDF and Ghostscript. Poppler rendered those controls identically.

Two Codex CLI trials on Windows placed the linear RGB frame between existing
objects on the sRGB sheet. Both agents delivered the correct profile, position
and stacking order. Each saved an editable snapshot that reproduced its PDF
byte for byte on WSL Linux. GPT-6 Luna took 27 engine calls and 92 seconds.
GPT-6.1 Sol took 22 calls and 90 seconds. Each model ran this task once.

The verification manifest for `c8c4114` has SHA-256
`8065928f5f2fb2b65bc2ed9ab717b66612e2edefeeda15a87d15d4970e1e8def`.

#### Edit a blend on a calibrated RGB page

On source builds after v0.87.0, `pdf.import` retains a path's blend mode and
the blend applied to an isolated form. Pass the import result's
`page.pdf_options` to `document.export` to preserve the page profile, source
swatches and their rendering policies. To change the interaction with the
background, apply a `properties` operation with the path or group ID and
the new `blend`. On a clipped group, the group opacity and form boundary
apply once to the assembled children. A blend on a calibrated form's
invocation requires a calibrated parent blending space.

Two paths on a linear RGB page and a clipped group over a third color were
tested with Multiply, Difference, and an edit to Screen. MuPDF, Poppler and
Ghostscript each matched the independently drawn reference at 72, 144 and
288 dpi before the edit, after the edit and after reopening the edited file.
All 108 comparisons were pixel-identical.

The calibrated-blend build reopened and exported 207 of the 256 synthetic archive
pages. The default profile handles 179. Another 28 require `large_vector`.
The ten newly admitted pages include a sheet exercising all 16 standard
blend modes and six sheets with nested masks. Each page completed three
import/export cycles on both platforms. The first and third exports matched
their sources in all 180 render comparisons. At that stage three related pages stopped
on unsupported mask composition and two on gradient color policy.

The six masked sheets subsequently completed 20 consecutive import/export
cycles on Windows and Linux. Earlier builds added another group inside the
mask on each export and reached the hierarchy limit on import 14 or 15.
A single flat fill or image inside an isolated mask group now uses the
parent’s isolation. On each sheet, exports two through twenty were
byte-identical. The first, second and twentieth exports matched the source
pixels in all 162 comparisons across the same three readers and resolutions.
On a separate linear RGB sheet, editing the mask’s opacity from 0.65 to 0.35
after the twentieth export matched an independently drawn reference in all
nine comparisons.

#### Edit a blended group inside an alpha mask

Follow the painted item's `artwork_mask.source` to its mask artwork. Set
the isolated group's `opacity` with a `properties` operation. The group
keeps its blend mode when you export and reopen the PDF. Color Burn and
Color Dodge require a PDF 2.0 source header or catalog version.

This opens 18 more of the 256 synthetic archive pages. In total, 180 open
and export in the standard profile and another 45 in `large_vector`.
Each of the 18 completed three import/export cycles. Their first and third
exports matched the source pixels in all 324 comparisons across MuPDF,
Poppler and Ghostscript at 72, 144 and 288 dpi.

On separate two-shape controls for every non-normal blend, raising group
opacity from 0.5 to 0.75 changed the overlap's expected alpha from 159 to
207 out of 255. Poppler and Ghostscript matched both independent references
at all three resolutions. MuPDF differed by at most one level per RGB channel.

Two Codex CLI models tried this edit on build `99fce8f`. With local
discovery alone, GPT-6.1 Sol delivered the PDF and editable snapshot in
19 engine calls and 68 seconds. GPT-6 Luna found the group but created an
empty session and delivered neither file after 29 calls and 109 seconds.
With the import-to-session recipe available, Luna delivered both files in
14 calls and 81 seconds, and Sol in 16 calls and 67 seconds. Both agents
kept the original intact and changed only the target group's opacity.
Each snapshot reproduced its PDF byte for byte on Windows and Linux.
Each model ran once per condition.

### Editable vector soft masks on print pages

Windows and Linux both reopened and exported 29 of the 35 archived synthetic
print proofs on `53dadb4`. Both passed all 301 stages of fresh thorough
verification. Windows ran 332 Rust tests and 3,138 Python tests with 47
explicit skips. Linux ran 298 Rust tests and 3,089 Python tests with 96
explicit skips. The three additional pages use vector alpha masks to determine
how much of an earlier printing ink survives a partially opaque shape. The
paths, mask references and curve parameters stay editable after placement.
MuPDF and Poppler matched all 510 RGB and separation comparisons. Ghostscript
matched all 519 RGB and plate comparisons at 72, 144 and 288 dpi.
The six remaining proofs return a located refusal. Four first require a white
luminosity backdrop and two select an unsupported color space in a mask source.

Source builds also retain a luminosity mask's gray backdrop in
`artwork_mask.pdf_form.backdrop_gray`. Transparent portions of the form and
its exterior show the backdrop, before the transfer function is applied.
Six controls used three backdrop values, two fill opacities and a proportional
transfer. At 72, 144 and 288 dpi, MuPDF matched every pixel of the original
and delivered pages. Poppler matched all sampled masked interiors and
exteriors, with full-page channel differences of up to 33. Windows and Linux
emitted identical snapshots, PDF bytes and RGBA previews. Four archived
proofs with white backdrops now reach a nested soft mask.

The v0.86.0 Windows and Linux downloads each reopened and exported one of
the 35 proofs. With explicit process-plate import, Windows and Linux
reopened and exported 31 of the same proofs and produced identical
snapshots and PDF bytes. At 72,
144 and 288 dpi, MuPDF and Poppler matched all 558 RGB and separation
comparisons, and Ghostscript matched all 561 RGB and plate comparisons.

Nested masks and grayscale Color Dodge brought editable reopening and export
to 33 of the same 35 proofs. Windows and Linux produced identical editable snapshots
and PDF bytes for all 33. MuPDF and Poppler matched all 606 RGB and separation
comparisons. Ghostscript matched all 603 RGB and plate comparisons at 72,
144 and 288 dpi. Four smaller controls isolate the effect of nesting and
Color Dodge. The exports matched the original in all 156 comparisons
across the three readers.

Of the last two proofs, one used a 16-bit grayscale image inside a luminosity
mask. The other selected a DeviceN space containing only the special colorant
`/None`, which addresses no printing plate. Both originally stopped with a
located refusal. Support for the colorless operand brought both platforms to
34 of 35. All 34 snapshot and PDF pairs matched across hosts.
MuPDF and Poppler matched all 630 RGB and separation comparisons.
Ghostscript matched all 624 RGB and plate comparisons at 72, 144 and 288 dpi.

Six smaller display-PDF controls distinguish ordinary forms from transparency
groups. With two overlapping paths under a proportional mask, MuPDF rendered
the overlap differently when the original file left one mask active across
both paints. Poppler agreed on the masked overlap. Its rasterization of two
unmasked rectangle edges differed by up to 32 channel levels at 72 dpi.
The print-proof counts above refer to the archived files admitted on each build.

Two Codex CLI trials used Windows build `53dadb4`. Each received a PDF
whose vector mask covered overlapping process and Lagoon spot shapes at
50% opacity, and an instruction to raise that mask to 75%. Both changed only
the fill alpha of the mask path and the document revision. Each preserved
the input file. Their print PDFs were byte-identical and their snapshots
differed only in the document ID. Linux reproduced both PDFs from the snapshots. MuPDF matched all five printing planes at 480 positions against a
separately authored 75% reference. The 50% input failed that comparison.

| Evaluation model | Engine calls | Rejected calls | Engine response bytes | Client time |
| --- | ---: | ---: | ---: | ---: |
| Luna | 23 | 1 | 252,490 | 131 s |
| Sol | 17 | 1 | 70,441 | 58 s |

Each rejected call omitted a repeated `field:` prefix during schema lookup.
Both clients recovered. One earlier Sol launch failed the sandbox recorder's
write probe before the model ran. These are two completed trials of one edit.


#### Edit a color image inside an alpha mask

A PDF alpha-mask form can paint an 8-bit DeviceRGB image with a matching
grayscale soft mask. Inkbolt retains the straight red, green, blue and alpha
bytes, including color under transparent pixels. The image uses nearest
sampling. Its editable grid has `pdf_rgb_image: true`. A one-pixel
`sample_replace` with `data_hex: "80702055"` sets the RGB values to
128, 112 and 32 and the opacity to 85/255. Reopening the exported PDF
preserves all four values and the rendering policy selected at the placement.

Five pages in the 256-page synthetic archive use this arrangement. Earlier
exports added an isolated group around an ordinary placed image on every
round trip. The five pages reached the 16-ancestor limit on imports 8–14.
An image that is the only child of an isolated group now uses that group's
isolation. Its intrinsic opacity, transform and editable asset remain intact.

Each page completed 20 import/export cycles on Windows and Linux. For each
page, deliveries two through twenty were byte-identical. The first, third
and twentieth deliveries matched their originals in all 135 comparisons across
MuPDF, Poppler and Ghostscript at 72, 144 and 288 dpi. Nine of the 175
standard-profile PDFs changed bytes and matched the previous delivery in all
81 render comparisons. The other 166 PDFs and the 22 additional large-vector
deliveries stayed byte-identical.

When the source page has no blending group and uses normal, opaque fills,
reuse the import result's `page.pdf_options` for standalone PDF delivery.
Inkbolt keeps the page ungrouped, applies the image mask directly to a single
opaque fill and preserves the mask form's explicit DeviceRGB blending space.
After transferring the artwork, use the destination sheet's PDF options.

Two sheared-image controls used the same RGB and alpha samples. One mask
form selected DeviceRGB and the other selected DeviceGray. Each control was
exported three times before and after editing one pixel. All 108 comparisons
matched the corresponding source or edited reference exactly in MuPDF,
Poppler and Ghostscript at 72, 144 and 288 dpi. The default display export
of the RGB control differed by up to one level in MuPDF.

On `d2e6496`, two agents received the same 48 × 40 point sheet. Each was
asked to set one mask pixel's opacity to 85/255, export a PDF, reopen that
PDF, set the pixel to 192/255 and save a second PDF and editable snapshot.
Each configuration used Codex CLI 0.160.0 with medium reasoning on Windows.

| Model | Delivered the two revisions | Native CLI calls | Reply bytes | Input + output tokens |
| --- | --- | ---: | ---: | ---: |
| GPT-6.1 Sol | Yes | 19 | 50,989 | 263,210 |
| GPT-6 Luna | No | 10 | 40,032 | 149,045 |

Sol's two PDFs and the PDF regenerated from its snapshot matched the reference
in all 27 reader comparisons. Linux reproduced its final PDF byte for byte
from the snapshot. Luna imported the sheet and searched for a pixel edit,
then stopped before exporting the first PDF. Both left the source intact.
These are single attempts with each configuration.

#### Edit a sampled grayscale mask

A grayscale mask image can retain the rendering intent and black-point setting
in effect where the form paints it. The sample grid exposes both values in
`pdf_image_policy` when the source selects a nondefault policy. Reusing the
image under another graphics state keeps each placement's policy. Editing a
16-bit sample and exporting the PDF preserves the policy alongside the
original sample precision. For an opaque solid fill revealed through a sampled
luminosity mask, Inkbolt applies the mask directly to the fill. An extra
isolated form changed printed coverage by up to 67 levels out of 255 in
Ghostscript on the test sheet.

Two test sheets placed the same image three times under different rendering
intents and black-point settings. The original and edited exports now match
the reference in all 36 comparisons across MuPDF, Poppler and Ghostscript at
72, 144 and 288 dpi. Windows and Linux also reproduced the same 170 standard
and 16 large-vector archive deliveries byte for byte. Three other archive
pages passed the sampled-image policy check at that stage. Two stopped at a grayscale gradient
with an explicit black-point setting. Removing only that setting in a test
copy exposes a remapped RGB gradient. The original gray endpoints are exact
byte fractions. The third page stopped at a blend inside mask artwork.

A DeviceGray function in a mask can store a rectangular grid of 16-bit
knots. Inkbolt reads a type 1 shading with a type 0 sampled function, linear
interpolation, default sample encoding and gray range, and a bounding box
equal to the function domain (or omitted). The shading matrix is the identity.
The grid records the original `pdf_function_domain` and uses bilinear sampling.
Edit a knot with `sample_replace` or place the field using an item transform.
The first and last knots lie on each edge of the domain. The PDF exporter
preserves the domain and the 16-bit values. Pixel warps on these fields
return an explicit refusal.

Six archived pages contain 115 such grids. Windows and Linux reopened and
exported 170 of 256 archived pages with identical PDF bytes on both hosts.
The previous 164 deliveries stayed byte-identical. All 115 grids kept their
knots and domains after a second import and export. For each generation,
MuPDF and Ghostscript matched all 18 original-page renders at 72, 144 and
288 dpi. Poppler matched 17 of 18. One RGB pixel differed by one level in
all three channels at 288 dpi.

A separate 3 × 2 grid with a sheared placement was tested before and after
changing one knot. The exported samples matched both reference streams.
Ghostscript and Poppler reproduced all six renders from each reader exactly.
MuPDF differed by at most one level out of 255 in each of its six renders.

A soft-mask form can contain an opaque, nearest-sampled DeviceGray image at
8 or 16 bits per component. Import accepts raw or Flate-compressed rows and
identity or inverted decode ranges. The sample stream may also have an
outer ASCII85 encoding. `mask_image_sources` gives each source
image's object number, bit depth and SHA-256 of its unpacked PDF sample bytes.
Stencil images, interpolated images, additional image masks and predictor
filters on these planes return a located error. The existing inline sample
budget covers every imported occurrence.

Follow the painted item's `artwork_mask.source` to its source tree and find
the `samples` item. Its grid stores decoded gray followed by fully opaque
alpha, in little-endian channel order. For example, on a 16-bit grid,
`sample_replace` with a one-pixel region and `data_hex:"0180ffff"` sets gray
to 32769. Retain the grid's `pdf_gray_decode` when editing. PDF delivery
restores the authored byte order, component depth and decode direction.
PNG previews and printing plates use decoded coverage. In an alpha mask the
opaque image covers the entire painted rectangle regardless of its gray values.

Windows and Linux each reopened and exported all 35 archived print proofs.
All 35 editable snapshots and all 35 exported PDFs were byte-identical
across hosts. Against the original pages at 72, 144 and 288 dpi, 654 RGB and
separation comparisons matched in MuPDF and Poppler, and 645 RGB and plate
comparisons matched in Ghostscript.

Five additional controls cover 8-bit samples, 16-bit samples that differ
by one code value, inverted decoding and compression. All five retained
the exact PDF sample bytes, bit depth and decode direction. All 195 RGB
and plate comparisons matched the independently authored controls. These
checks caught an extra transparency group that rounded the mask before
its transfer function on one reader. The PDF writer now paints the samples
directly into the mask form when the source is visible, unclipped and has
normal blending and unit opacity.

##### Agent trials on a single 16-bit sample

Two agents used the Windows CLI to change the top-middle gray value of a
3 × 2 luminosity mask from 32768 to 32769. Both kept the original file, the
five surrounding samples and the fully opaque alpha. An independent reader
recovered all six expected 16-bit values from each delivered PDF. Windows and
Linux each reproduced the delivery from the agent's editable snapshot. All
39 RGB and plate comparisons for each delivery matched a separately authored
one-code edit.

| Evaluation model | Engine calls | Rejected calls | Response bytes | Input + output tokens | Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Luna | 17 | 1 | 264,603 | 252,601 | 69 s |
| Sol | 18 | 0 | 63,977 | 232,524 | 73 s |

The client recorded one run per model on the corrected Windows build.
On an earlier build Luna edited the correct sample, but three of 18
Ghostscript comparisons differed on the magenta plate. Removing the extra
transparency group fixed that discrepancy.

### Editing one fill inside four nested masks

A 48 by 40 point CMYK proof has a Reed spot plate and four linked
luminosity masks. Two agents received the same source and were asked to
change the gray base of the innermost mask from 25% to 10%, keep all three
bands and deliver a native PDF with an editable snapshot. The independent
reference changes one gray operand in the source PDF. Its other operators,
object offsets and resources stay identical.

| Codex CLI model on Windows build `7d2e559` | Result | Native calls | Time |
| --- | --- | ---: | ---: |
| GPT-6.1 Sol | Changed only the requested mask fill. The snapshot reproduced the PDF on Windows and Linux. All 39 RGB and plate comparisons matched the reference. | 21 | 80 s |
| GPT-6 Luna | Delivered both files and the snapshot reproduced the PDF on both hosts. It recolored the printed process path and left the mask base at 25%. All 39 comparisons differed. | 19 | 142 s |

To locate the editable fill, read the painted item's `artwork_mask.source`.
List the children of that source, follow any nested mask reference, and
check the candidate child's parent, geometry and current fill. An agent can
then use the child's ID in a `fill` edit. A follow-up Luna trial received
these instructions but stopped at command discovery before importing the
page. Its three guessed command names all returned a bare error in workspace
mode. The CLI `--help` response contained the discovery index. Each model
attempt above used an external evaluation configuration.

On the candidate with discovery links for unknown commands, Luna received
the same follow-up brief. It changed the intended fill in 99 seconds with
18 native calls. Its snapshot reproduced the delivery on both operating
systems and all 39 reader comparisons matched. That run used known command
names throughout, so it did not exercise the new error response.

### Edit blended artwork on a registration sheet

An agent can edit a blended path or form on an ungrouped print sheet when
the artwork blends inside an isolated DeviceRGB or calibrated RGB group. The registration
marks retain their tint on every plate. Select the page with `pdf.import`,
change the item's `blend` through a `properties` edit and pass the returned
`page.pdf_options` to `document.export`. A form's own invocation blends
in its parent's space. Use Normal when invoking the outer RGB group on
the ungrouped sheet.

The test applied each of the 15 standard non-normal blend modes to a path
and to a form, then compared the resulting PDFs with 30 independently
drawn references. Each PDF reopened with its selected blend and registration stroke. MuPDF,
Poppler and Ghostscript matched all 270 RGB comparisons at 72, 144 and
288 dpi. Ghostscript matched all 360 process-plate comparisons.

Nine archived registration sheets also reopened. One contains a colored
gradient inside an alpha mask, with a luminosity mask on the gradient
itself. Applying that mask directly to the shading preserves its clipped
edges. First and third exports of the nine sheets matched the originals
in all 162 RGB and 216 process-plate comparisons. Across the 256-page
archive, that build exported 188 pages in the standard profile and 46
more in the large-vector profile. See the [later gradient results](#repeated-saves-of-clipped-gradients).

### Editing registration marks

Registration ink prints at the requested tint on every process and spot
plate, including plates introduced by the destination sheet. A fill or
stroke color of `{"registration":0.75}` applies 75% ink to each plate.
`pdf.import` retains opaque registration strokes as editable line and
cubic paths with their width, cap, join, miter limit and dash pattern. Move or stretch the
frame to transform its pen and path together. The working-RGB preview uses
a neutral gray. Use `document.prepress` to inspect individual plate values.

For standalone export, pass the import receipt's `page.pdf_options`. For an
ungrouped sheet with both spot and registration ink, this preserves the
original plate values along antialiased stroke edges. For a
placement, use the destination sheet's native-ink PDF options. The PDF
receipt counts artwork paints using this colorant in `pdf.registration_paints`.
SVG and display-only PDF export report an unsupported paint. Import also
reports unsupported hairlines, translucent or overprinting
strokes, and registration on an untagged DeviceRGB page group.

A transfer test placed a clipped registration frame on a sheet with two
spot inks, then moved it and stretched its width to 125%. The original,
moved and reopened deliveries matched independently drawn references at
72, 144 and 288 dpi on all 180 RGB and plate comparisons in MuPDF,
Poppler and Ghostscript. Removing an unnecessary transparency group at
the frame edge was necessary to preserve plate coverage there.

On `7110560`, a separate ungrouped sheet with a spot background and a
fractional registration stroke matched all 39 RGB and plate comparisons
in the same three readers. In diagnostic copies of the nine refused
proofs, removing the graphics-state masks let four open. The other five
also require overprint inside an isolated or faded form.

Two Windows Codex CLI trials asked for the stretched frame, a print PDF
and a reusable snapshot. Luna imported both inputs but made four rejected
attempts to save files through `document.export`. It delivered neither
file. Sol saved the correct editable frame and every plate matched. It
applied the placed page's ungrouped PDF option to the receiving sheet,
which changed MuPDF's RGB preview at all three resolutions. Its snapshot
matched the reference when exported using the receiving sheet's options.
The trials took 33 and 22 engine calls respectively. Two earlier attempts
stopped before their first engine call because the trial recorder could
not write inside its workspace.

On `ddb4c71`, the receiving sheet's import receipt supplies its PDF export
options. A file destination on a rejected `document.export` request now
points to `document.publish`. Replaying all four earlier rejections returned
that guidance on Windows and WSL Linux.

Each model repeated the frame placement once with the same inputs and
settings. Both delivered the editable snapshot and the matching print PDF.
At 72, 144 and 288 dpi, all six plates and both readers' RGB renderings
matched the reference. Each Windows snapshot reproduced its delivered PDF
byte for byte on WSL Linux.

| Codex CLI trial | Engine calls | Rejected calls | CLI response bytes | Seconds |
| --- | ---: | ---: | ---: | ---: |
| GPT-6 Luna | 36 | 7 | 254,057 | 254 |
| GPT-6.1 Sol | 25 | 1 | 77,490 | 83 |

Both agents chose the receiving sheet's native-ink options. Neither needed
the new export error during its successful trial. Each used more calls than
in its earlier attempt.

Both hosts passed all 301 thorough checks on each feature build. The
verification manifests have SHA-256
`c46086dabb6bc5cc765051bff34fb6783a9cef5b81c91582b0111ce4b780a4a2`
for `7110560` and
`ea3fc204a46dc671cfdd98973bc5aaf396011a5ca7f07d038f45be8d3917da82`
for `ddb4c71`.

### Edit a dashed PDF stroke

On a supported RGB, process CMYK or registration pen, `pdf.import` retains
the dash lengths and signed phase from a content-stream `d` operator or an
extended graphics state's `D` entry. A saved graphics state restores the pen
on exit. The lengths use the pen's local units, including under an affine
transform. A nonempty array must advance along the path. The editable limit
is 64 intervals.

Apply a `stroke` edit to change the width, or a `vector` edit to replace the
dash settings. Pass the returned `page.pdf_options` when exporting the revised
page. For a new vector page, set `pdf_options.editable_dashes` to `true` to
write eligible dashed centerlines. The export receipt reports their count in
`pdf.editable_dashed_pens`. The ordinary export default evaluates dashed pens
as filled outlines. Brushes, variable widths and other advanced pens continue
to use those outlines. Independent readers can differ on curved dashes and
odd-length patterns with a negative phase.

Two original pages exercise open and closed dashed paths, a sheared pen,
zero-length intervals and a negative phase. At 72, 144 and 288 dpi, MuPDF
and Poppler matched their respective reference images on import, after a
width edit and after six export and import cycles. All 36 RGB comparisons
passed on each of Windows and Linux. Ghostscript also matched all 36
process-plate comparisons on Linux.

### Reopening Inkbolt's own vector output

A separate check at `ad99512` collected 252 distinct PDF files produced by
nine public vector-export test modules. They included 256 pages with paths,
outlined text, gradients, masks, blends, marks and knockout artwork. Windows
and Linux reopened and exported **122 of 256 pages**, with identical PDFs on
both hosts. These figures describe this fixture set. The 35 archived print
proofs above were a separate test.

For the 122 reopened pages, MuPDF matched **348 of 366** RGBA comparisons
and Poppler matched **354 of 366** RGB comparisons. Both readers matched all
three sizes on 110 pages. The requested resolutions were 72, 144 and 288 dpi,
with the longest edge capped at 1,024 pixels for one comparison. The largest
Poppler difference occurred on a geometric clip. Outlined text and blending
also accounted for differences.

The most common first refusal affected 56 pages with a reversed soft-mask
transfer. On diagnostic copies, replacing that transfer exposed another
unsupported mask operation on every one of those pages. On the original
files, 36 other pages stopped at a mask drawing operator, 12 at a mask
group declaration and 11 at an Indexed color space with a profiled base.
The shaded-fill work subsequently raised the result to **146 of 256 pages**.
The original 122 deliveries remained byte-identical. Windows and native
Linux agreed on every admission, refusal and delivered PDF.

The 24 newly opened pages include clipped gradients, opacity masks and
knockout groups. At the three sizes, MuPDF matched 40 of 72 comparisons
exactly (largest channel difference 6 out of 255), Ghostscript matched
53 of 72 (largest difference 3), and Poppler matched 25 of 72 (largest
difference 255). On one axial fill at 72 dpi, all 123 Poppler pixels that
differed by more than six codes lay on the bottom or right clip edge.
Check delivery in the intended reader when exact edge appearance matters.

With reversed mask transfers and editable grayscale Difference fills,
both hosts reopen **147 of 256 pages**. The additional marked sheet
matched MuPDF, Poppler and Ghostscript at all three resolutions. Across
the earlier 146 pages, all 438 MuPDF and 438 Poppler renders were
unchanged. Fifteen exported files used a simpler representation for the
same transfer. The overall comparisons against the source PDFs now match
391 of 441 in MuPDF and 382 of 441 in Poppler.

Two independent drawings used a reversed mask on a red rectangle. One
used alpha coverage and the other a grayscale Difference blend. Editing
the mask and reopening the PDF produced identical results on Windows and
Linux. The original and edited deliveries matched all 36 pixel comparisons
across the three readers at 72, 144 and 288 dpi.

Isolated blend groups in alpha masks bring the result to **163 of 256
pages**. All 147 earlier PDF deliveries are byte-identical. Of the 48
comparisons for the additional 16 pages, Poppler and Ghostscript matched
all 48. MuPDF matched 39, with a largest channel difference of 3 out of
255. Within a luminosity mask that contains an isolated Difference group,
the exporter sets each flat fill's graphics state directly. It saves
and restores that state for a clipped fill so its clip ends at the fill.
This corrected the 36 Ghostscript mismatches previously seen on these
pages. The 35 archived print proofs also matched all 1,299 RGB and plate
comparisons after the change.
Three independent controls exercised Multiply, Screen and Exclusion
over partially transparent artwork. After changing each group's opacity
from 50% to 75%, the original and edited PDFs matched all 54 comparisons
across the three readers and three resolutions.

For a sheet with more than 32 mask references, set `resource_profile` to
`large_vector` on import. Of 36 archive pages that hit the standard item or
mask-reference limit, 22 open and export with that profile. The remaining 14
contain unsupported mask compositions.
The standard profile still delivers 170 of the 256 archive pages. All 170
outputs match byte for byte between Windows and Linux. [Shared mask limits](ARTWORK_MASKS.md#limits-and-verification)

Six more sheets retain 33 to 60 distinct mask sources across 64 to 124
placements. Rendering each original, first export and second export at 72,
144 and 288 dpi gave 108 exact delivery-to-source comparisons across MuPDF,
Poppler and Ghostscript. All six sheets also completed six consecutive imports
and exports. Five settled at 834 editable items after their first export and
one at 405. Deliveries two through six were byte-identical for each sheet.
All 54 sixth-delivery renders matched the original pages.

Earlier deliveries added a transparency group around each neutral mask root
and around single flat fills already inside isolated groups. One sheet reached
the 16-ancestor limit after three imports and five did so after five. In both
resource profiles, export uses the mask form's isolation for a neutral root
and the enclosing group's isolation for an eligible single fill. The fill keeps its paint, clip
and resources. In a 40-mask edit, one mask became fully opaque and the other
39 kept half coverage through three exports.

In the standard profile, a single rectangle and an isolated translucent
rectangle each completed 20 imports and exports on Windows and Linux. Both
settled at two editable items. Before the change they reached the ancestor
limit after 17 and 16 imports respectively. MuPDF, Poppler and Ghostscript
rendered the first and twentieth deliveries identically at 72, 144 and 288 dpi.
Against the original ungrouped rectangle, Poppler retained its earlier edge
difference of up to 32 channel levels. The other two readers matched that
original, and all three matched the isolated rectangle.

Requesting the large-vector profile for all 256 archive pages produced 192
PDFs before and after the grouping change. Of these, 27 stayed byte-identical.
The other 165 matched their previous output in all 1,485 render comparisons
across the three readers at 72, 144 and 288 dpi. Windows and Linux produced
identical first and second deliveries for all 22 pages that need the larger profile.
In the standard profile, all 170 deliveries also matched across hosts. The
143 standard files whose bytes changed matched their previous appearance in
all 1,287 render comparisons.

### Linked mask edits

A 48 × 40-point test sheet places one twelve-path luminosity mask 24 times.
The standard profile opens it as 37 items. The earlier importer needed the
large-vector profile and produced 336 items. Changing one gray path now
updates all 24 placements. The exported PDF reopens with the same single
source and 37 items. MuPDF, Poppler and Ghostscript matched independently
drawn original and edited pages at 72, 144 and 288 dpi in all 18 comparisons.

PDF delivery can keep one shared form for normal, flat luminosity paths
used by top-level solid fills on a display-color page. Each fill establishes
the form in its own coordinate system. This path supports per-owner transfers,
backdrops and placement. The large-vector profile also shares a nested form
when the source, sheet transform, mode and clipping agree on a display page
without knockout or external backdrop processing. Distinct source IDs stay
separately editable. Other compositions can export a separate form per placement.

A 64 × 60-point sheet with 48 placements reopened with one twelve-path source
and 61 items, including after recoloring one path and exporting. All 18
original and edited reference renders matched at 72, 144 and 288 dpi.

Two agents each received the original 48-stamp PDF and a request to make
one square solid red throughout the sheet. Each changed one source path,
left the other eleven alone and delivered an editable snapshot and PDF.
Each PDF reopened with 48 references to one mask on Windows and Linux.
Across both edited PDFs, all 18 independent comparisons at 72, 144 and
288 dpi matched an independently drawn target in MuPDF, Poppler and
Ghostscript. Both original inputs retained their hashes.

| One Windows attempt per model | Native CLI calls | Native stdout | Agent time | Input plus output tokens, including cached input |
| --- | ---: | ---: | ---: | ---: |
| Luna | 28 | 260,037 B | 173 s | 515,828 |
| Sol | 15 | 207,575 B | 81 s | 296,692 |

Both agents used medium reasoning with the same client and engine build.
Both recovered from the standard profile's initial size refusal. Luna also
tried to save the editable JSON document with `format: "native_vector"`.
The [publication error](PUBLICATION_RECEIPTS.md) now names the formats
accepted for the filename. The timings above precede that change.
[Evaluated revision](https://github.com/skulitom/Inkbolt/commit/3649686)

The first 16 additional pages survived a second import and export. The first and
second deliveries matched each other in all 144 raster comparisons. Twelve
pages also matched their original source at every resolution in every
reader. Across all 16 pages, the largest channel differences from the source
were 4 in MuPDF, 15 in Poppler and 2 in Ghostscript, out of 255.

### Keep colored gradient stops inside an alpha mask

An alpha mask uses a gradient's coverage. On unprofiled pages and pages
using the working RGB default, export preserves the colors of axial and radial gradient stops
inside that mask. An agent can reopen the delivered PDF and edit the colors
and opacity again. Luminosity masks still use their grayscale field.

Two independent drawings tested a red-to-blue axial or radial gradient
inside a nested mask. The edit changed the stops to green and yellow and
raised opacity from 50% to 75%. The original and edited deliveries preserved
every stop and matched all 36 reference renders. Seven standard-profile
archive deliveries gained RGB stops. Their before-and-after output matched
in all 63 render comparisons. The other 163 files stayed byte-identical.

### RGB profiles in alpha masks

An alpha mask may declare an RGB ICC blending profile on its root form or a
nested transparency group. Inkbolt validates the profile, retains editable
coverage and reports the color information kept only in the source PDF.
The page keeps its own blending space. A luminosity mask still requires its
supported DeviceGray interpretation. [PDF transparency specification and errata](https://pdf-issues.pdfa.org/32000-2-2020/clause11.html)

This brought the export archive to **164 of 256 pages**. The additional page
matched its source in MuPDF, Poppler and Ghostscript at 72, 144 and 288 dpi.
The previous 163 deliveries were byte-identical. In a separate control with
two different RGB profiles, increasing a nested group's opacity from 50% to
75% matched the independently drawn edit in all three readers at all three
resolutions. Ten other pages reached an indexed fill with a profiled palette.

### Opening writer-generated drawing and image pages

Some PDF writers select a default font and line spacing before drawing
anything. Source builds after v0.85.1 open pages containing that setup
(`BT`, `Tf`, `TL`, `ET`) and an empty page-transition dictionary.
The receipt records the unpainted setup and the default transition.
Glyph clipping and nonempty transition dictionaries produce a located error.

Page content, forms, palettes and image planes can use `ASCII85Decode`
alone or before `FlateDecode`. A JPEG image or JPEG soft mask can use it
before `DCTDecode`. Parameters apply to the corresponding stage. Both
the intermediate bytes and the final decoded stream count against the
page budget. The decoder requires the `~>` end marker.
[PDF stream filter specification and errata](https://pdf-issues.pdfa.org/32000-2-2020/clause07.html)

Six ReportLab 4.4.7 pages reopened on Windows and Linux, covering a filled
path and a placed JPEG in three writer configurations. The six original
re-exports and six edits were byte-identical across platforms. The edits
recolored each path or moved each image. Three companion pages containing drawn
text returned an error. At 72 and 144 dpi, Poppler reproduced the paths
exactly and MuPDF differed by at most one 8-bit channel level. On the
JPEG pages Poppler differed by at most three levels and MuPDF by up to 55.
Plain-RGB controls isolated that difference to how the readers decoded the
source's 4:2:0 JPEG. Both readers rendered the exported image within three
levels of samples independently decoded with Pillow, at both placements.

Five original source fixtures cover a rectangle, an equivalent authored path,
a renamed item, a transformed translucent cubic and overlapping shapes. On
Windows and WSL, all five pages reproduced the source pixels at 1× and 2×.
Recoloring a recovered path matched the corresponding edit in the source.
MuPDF and PDFium each rendered all ten reopened and recolored deliveries
pixel-for-pixel identically to their respective controls at 288 dpi. The
synthetic suite also checks nested form resources, clipping, opacity across
overlapping fills, rotated pages, session retry, undo and create-only delivery.

Print-mark ranges and omitted-option defaults are reported in
`capabilities.pdf.mark_limits`. Marked, process and ink-recipe writers share the
same page-coordinate and UserUnit bounds as ordinary PDF delivery.

See the generated [limit reference](LIMITS.md) for centralized resource ceilings.
`capabilities.pdf.maximum_page_coordinate` and `maximum_user_unit` report the
existing page sizing bounds used by the writer. These coordinate and multiplier
limits remain separate from document dimensions and output byte budgets.

Explicit `pdf_options.print` instead produces flattened calibrated CMYK image pages using a supplied output profile, matte and sample density. See [PRINT_CMYK.md](PRINT_CMYK.md). The native path contracts and restrictions below apply when print settings are omitted.

`document.export` accepts `format:"pdf"`. It returns a deterministic PDF 1.7 file (PDF 2.0 for explicit managed colours, a calibrated page profile, color burn or color dodge)
as base64, a `pages` receipt and explicit fidelity losses. Nested knockout
artwork that needs independent shape and paint masks or blends against surrounding artwork also uses PDF 2.0. `document.publish` and
`session.publish` deliver the same bytes to a new `.pdf` file. Existing files are
never replaced. No external application, converter or additional dependency is
needed by the engine.

Omit `pdf_options` to export the canvas as one page. To export artboards as pages:

```json
{
  "format": "pdf",
  "pdf_options": {
    "artboards": { "type": "ids", "ids": ["cover", "detail"] },
    "include_bleed": true
  }
}
```

Use these fields with a document export request, or inside publication `output`.
`all` follows hierarchy order; `range` uses zero-based, end-exclusive indices;
`ids` retains explicit order and rejects missing or duplicate artboards. A selected
artboard defaults to its owned subtree in local coordinates, independent of its
placement on the canvas. A vector artboard with `frame.scope:"scene"` instead
selects the shared artwork through its translated viewport; see
[scene artboards](SCENE_ARTBOARDS.md). Bleed extends that viewport using the saved per-edge
insets. Publication's existing `artboard_id` and `include_bleed` can select a single
page instead; combining `artboard_id` with `pdf_options` is an error.

Physical dimensions derive from `document.resolution_ppi`: one logical unit is
`72 / resolution_ppi` points. PDF export requires `scale:1`. Page receipts expose
logical dimensions, physical points, MediaBox, TrimBox and UserUnit. PDF boxes use
bottom-left coordinates. On an unmarked page, CropBox and BleedBox equal MediaBox.
TrimBox excludes the included bleed. UserUnit is at least one, increasing by whole units to keep
the largest MediaBox coordinate at most 14400; the supported maximum is 75000.
No output density rounding changes the requested physical dimensions.

### Crop and registration marks

Add `"marks": {}` inside `pdf_options` to put crop and registration marks
around each selected vector page or the whole canvas. Use `"marks": {"crop":
true, "registration": false}` for crop marks alone. Both display colour and
`"color": "native_inks"` support marks. Paths and named inks keep their
ordinary delivery semantics. The engine clips the artwork at the BleedBox
and draws marks in the added margin using the PDF `All` separation.
Opaque RGB paints can print on a clear page with marks. For translucent paint,
masks, gradients or blend groups, the exporter checks that opaque artwork
covers the full BleedBox of each selected page. It recognizes a visible raster
document matte, an opaque rectangular fill, a frame background or an opaque
image crop. Ancestor opacity, clips and masks affect this check. Multiple
partial shapes may look opaque together without passing it.

For display delivery on a chosen paper color, set `"pdf_options": {"marks": {},
"matte": [42, 96, 178]}`. The three sRGB bytes set the paper behind the
completed artwork. The color fills transparent areas and preserves how shapes
blend with one another. The same matte is available without marks. Omitting it
retains the document's own paper and allows clear areas in an unmarked export.
When a marked page needs RGB blending, `pages[].opaque_rgb_paper` identifies
the covering item, document matte or export matte. An explicit choice is also
recorded in `pages[].matte`. If coverage cannot be established, preflight
identifies the issue and publication leaves the destination free.
Native CMYK page blending retains its existing vector transparency support.
For a calibrated RGB-only page, the artwork's form carries the profile.
Calibrated native-ink pages require opaque knockout paints for marks. When a
page uses named spots, its `ArtworkBlend` resource retains the declared profile.

MediaBox and CropBox include the margin. The marked page receipt reports
the full sheet in `physical_points`, the artwork including bleed in
`artwork_physical_points`, and the crop segments and registration centres in
`marks`. Gap, stroke width, length and radius use physical points at every
page scale. For flattened native plates, use the existing
[`pdf_options.prepress.marks` setting](VECTOR_PLATES.md).
Rust callers using a full `pdf::Options` struct literal can use `marks: None` and
`matte: None` for the default display output, or `..Default::default()`.

### Selectable labels on marked sheets

Combine `"marks": {}` and `"text": "require_searchable"` inside `pdf_options`
to keep labels selectable at their printed positions. This applies to vector
pages in display color and to supported native-ink text. The margin shifts
the artwork and its word selections by the same physical distance. For a
named-ink label, a single glyph can carry several source letters, as in
the `fi` ligature. Composed clusters painted with a named ink retain the
item-level fallback.

On twelve sheets with asymmetric bleed, MuPDF and PDFium found and copied all
29 tested words at their marked positions. At 288 dpi the artwork inside each
bleed box matched the corresponding unmarked export. A separate plate renderer
matched all 54 process and spot plates inside the bleed. It also found the
registration marks on every plate and the named-ink lettering on its spot plate.

## Searchable text

Set `pdf_options.text` on a vector PDF export, preflight or publication.

| Mode | What the reader receives |
| --- | --- |
| `outlines` (default) | Positioned vector outlines. Existing requests produce the same PDF bytes. |
| `searchable` | Embedded text where supported. Other text items keep their outlines and the receipt counts the reason for each fallback. |
| `require_searchable` | Embedded text for every drawn text item or an error identifying the item and reason before publication. |

Inkbolt uses the pinned font and positions each glyph
from the document layout. A ligature drawn with one glyph can copy as several
source characters, such as `fi`. Installable and editable embedding permissions
are supported. If a static TrueType or CFF font forbids subsetting, Inkbolt
embeds the complete standalone font. Restricted, preview-and-print-only and
bitmap-only permissions fall back to outlines. Supply fonts you have the right
to distribute.

When two Unicode sequences use the same glyph in a CID-keyed CFF face, each
sequence retains its own mapping. The PDF shares one embedded font program
across the required encodings. A letter and its positioned accent have one
selectable character on the page. A drawing made of text glyphs carries the
source sequence around those components. A drawing made of gradient-filled
paths uses the outer character's Unicode mapping.

Left-to-right runs support both ligatures and clusters made of several glyphs.
For example, a base letter and a separately positioned accent copy together as
the original Unicode sequence. On a curved baseline, the letter and accent
can follow different tangents. Inkbolt preserves each glyph's position, scale
and rotation. Source builds support translucent RGB text supplied as byte
channels or a precise `rgba` value. A translucent accent over its base letter
adds a second layer of color where they overlap. The reader still copies
the original letter and accent once.

Windows and Linux produced 32 byte-identical PDF pairs. The fixtures covered
subset and whole-font TrueType and CFF, clear and painted backgrounds, and
four page color settings (untagged, sRGB, linear sRGB and Display P3).
MuPDF and pdftotext recovered each source accent once. At 288 dpi, MuPDF and
pdftoppm matched the outlined reference at all 192 sampled positions per
platform, including the overlap and the area painted by the letter alone.
Repeated letters with the same positioned accent and fill shared a font
resource on each page.

For a variable TrueType or CFF2 font with permission to subset,
Inkbolt embeds a static font at each set of axis settings used on the page.
For example, a regular label and a wide label can share one source font,
keep their different shapes and advances, and both copy as their original
text. The editable document retains the original font and axis settings.
Variable fonts that require whole-font embedding use outlines.

Source builds can also deliver searchable text with axial or radial gradients.
Use pad spread and encoded-sRGB interpolation. Each painted character or
shaping cluster becomes a positioned PDF Type 3 color glyph with its original
Unicode. Its drawing uses the font's contours and the gradient's position in
the artwork. A translucent accent paints over its base letter. Repeated letters
can show different colors along the same gradient. The color glyph references
the embedded source font, subject to the same permissions as solid text.
`pdf.text_delivery.gradient_color_glyphs` counts these painted characters
when present. [Rendering and extraction checks](DEVELOPMENT_STATUS.md#searchable-gradient-text-in-exported-pdfs)

Generated glyphs and text on knockout pages use the fallback. A left-to-right
run containing strong right-to-left source characters also falls back
(`right_to_left_source`). See the right-to-left line contract below.
Flattened print, prepress and ink-recipe exports reject the searchable option.
The PDF carries positioned text. Paragraph structure, accessibility tags and
editable layout remain outside this contract.

Read `pdf.text` for the delivered representation and `pdf.text_delivery` for
the requested mode, embedded glyph and font-program counts, and outlined items
by reason. Counts accumulate across the selected pages. Items on one page
share a font program when they use the same font and axis settings. The snapshot retains the original text,
styles and linked stories.

### Searchable right-to-left labels

Source builds after v0.84.0 can export a Hebrew or Arabic label such as
`אב באב` or `بت تبت` with `pdf_options.text` set to `require_searchable`.
Use `bidi:"unicode"` and `direction:"auto"` on the text frame. Readers can find
a word in the PDF and copy its letters in reading order. A frame can contain
both left-to-right and right-to-left lines. Each line keeps its shaped glyph
positions, fonts and paints. Overlapping translucent letters blend in the same
order as their outlines.

This applies to upright horizontal lines with one advancing glyph per source scalar.
Words can contain strong right-to-left characters (Unicode classes R and AL)
with a single ordinary space between words. Translation and positive
axis-aligned scaling are supported. Mixed directions on one line, combining
marks, multi-character ligatures, bidi controls, neutral punctuation,
repeated or edge spaces, custom tracking, individually shifted baselines,
path text, rotation, reflection and named ink use the outline fallback.
`searchable` preserves the entire item's outlines and reports the reason.
`require_searchable` reports the item before publication. Command-line text
extractors can add directional controls around a correctly ordered line.

Windows and Linux produced byte-identical searchable PDFs for 18 Hebrew and
Arabic labels with solid, axial and radial fills. The fixtures used original
TrueType and CFF geometry fonts and DejaVu Sans 2.37. MuPDF and PDFium found
all 18 labels and copied their words from the intended page regions. Across
36 word selections, the largest difference between MuPDF's horizontal search
bounds and Inkbolt's shaped advances was 0.015 points (rounded up). At 288 dpi
MuPDF's total glyph coverage differed from the outlined controls by at most
0.74%. Over MCP, both platforms preflighted a pinned editable source, published
the predicted PDF hash and preserved the file on a second publication attempt.

### Searchable variable TrueType instances

Each embedded program contains the used glyphs at the requested design
coordinates. Inkbolt takes the outlines and advances from the same pinned
font instance used for layout, rounds contours to integer font units and writes
a static TrueType subset. Readers can display and copy the result without
the original variable font.

The regression fixture sets three weight and width combinations on one page,
reuses one of them, and checks the embedded contours, advances, vertical metrics,
permissions and Unicode mappings. In a separate four-setting comparison,
two PDF readers extracted `AB fi`, including the two characters of the ligature.
At 288 dpi the maximum difference in total glyph coverage between searchable
and outlined output was 0.12% across those four samples.

### Searchable CFF2 text

Both static and variable monochrome CFF2 faces can supply searchable labels.
For example, set `pdf_options.text` to `require_searchable` to keep a print
label selectable at its chosen weight and optical size. The saved document
retains its pinned source font and design axes. On export, each used instance
becomes an embedded static TrueType subset with its shaped advances and
source Unicode.

Inkbolt resolves each glyph's local font dictionary and variation coordinates.
It subdivides cubic segments until a quadratic fits within 0.25 font units
on each axis, then rounds the controls and endpoints to integer font units.
The resulting curves stay within 0.75 font units per axis of the evaluated
outlines. Embedding requires permission to include a subset. In permissive
mode, faces that require their whole program use outlines.

The verification covers a static face, a two-axis fixture with separate local
glyph dictionaries, and a production serif face at four weight and optical-size
settings. Across 16 PDFs with solid or gradient text, MuPDF and PDFium each
found both words and returned the expected text from all 32 selected regions.
An independent font reader compared 40 nonempty glyphs with the source at the
same axes. Their bounds differed by at most 0.5 font units. At 288 dpi the largest
difference in total rendered coverage from an outlined PDF was 0.21%. Individual
edge pixels differ, especially on light strokes.

## Appearance contract

- Paths retain line/cubic controls, transforms, compound winding and geometric
  clips. Frames always clip. Ellipses use the shared four-cubic approximation.
  On unprofiled pages without blend modes, explicit paths with simple opaque
  object-scaled RGB pens or full-tint process CMYK pens retain their stroke
  operators. Use native-ink delivery for CMYK. Reimport keeps the centerline,
  pen matrix, width, cap, join and miter limit. [Editable dashed pens](#edit-a-dashed-pdf-stroke)
  also retain dash lengths and phase when requested. Other strokes use
  shared evaluated outlines, including their declared curve
  tolerance, dashes, variable widths, arrowheads, brushes and scaling space.
- Text uses the same pinned font instances, feature selection, Unicode shaping,
  bidi resolution, marks and path placement as rendering and outlined SVG.
  The default export draws each glyph as an outline. To let readers search and
  copy the text, request [searchable text](#searchable-text). Keep the snapshot
  and pinned fonts to edit the source.
- Solid RGBA, isolated/pass-through groups and item/fill opacity are supported.
  Axial and radial pad gradients retain encoded-sRGB color and per-stop opacity.
  Shapes with fill and stroke composite before item opacity is applied.
- Verified placed images retain exact cropped RGB8 samples and a gray8 alpha
  soft mask, with interpolation disabled. Inline raster layers also work.
  Nearest sampling is required; other kernels fail explicitly.
- Instances, vector warps, repeats and interpolation materialize from the same
  original evaluators used by the engine. Nonprinting work paths, mask source
  definitions and guides do not print.

The default display mode uses DeviceRGB with encoded working samples. Explicit `pdf_options.color:"native_inks"` retains named inks and overprint under the [native ink contract](INK_DELIVERY.md). Consumer color management,
antialiasing and image reconstruction may differ from engine previews. Exact
consumer pixels and print-profile fidelity are not promised. Effects, filters, dissolve, pixel warps, layer
clipping, adjustment layers, ordered dither and
other paint/sampling semantics return explicit errors. Hidden referenced fonts
and resources are still validated. Unsupported items outside selected owned
subtrees do not enter those exports. A scene view prepares all shared artwork,
including off-view resources and unsupported items.

### Knockout groups

In a source build after v0.84.0, a visible shape with zero item opacity can
cut a hole in earlier siblings in a working-RGB PDF or on a
native CMYK page. Set `content.knockout:true` on the enclosing group. Paint alpha controls how
much of the earlier artwork is removed. Item and fill opacity control how
much of the incoming shape is painted. A half-transparent paint with item
opacity zero therefore removes half of the earlier artwork in its footprint.
The receipt reports the number of delivered groups in `pdf.knockout_groups`.

Each child contributes its completed fill, stroke, clip and opacity mask.
Paths and glyphs stay vector, and a raster child shares its original image
and alpha between the paint and the cutout. Inside a group or frame, each
descendant can have its own item and fill opacity. For example, a blue shape
at 40% item opacity can cut through a red sibling behind the whole subgroup.
A second shape at zero item opacity still contributes its footprint to that
cutout. Group masks and clips apply to both the visible paint and the cutout.

When painted alpha and footprint vary independently, the PDF carries both
fields. `pdf.knockout_field_masks` counts the masks that combine them to
attenuate earlier siblings. These masks use a grayscale PDF 2.0 blend.
In an isolated knockout group, each direct child blends against transparent.
In a pass-through knockout group, each child blends against the artwork
visible at group entry. For example, a Multiply shape above a red sibling
can multiply the blue artwork behind the group. The sibling survives only
outside the incoming shape's footprint. All sixteen standard RGB modes are
supported. Nested groups share their premultiplied color and alpha until
the next paint operation needs the composed artwork. The receipt counts
groups composed against a saved backdrop in
`pdf.knockout_backdrop_groups`. It reports authored blend modes separately.
Reader precision can affect colors, especially Hue and Saturation in older
readers. [Measured reader differences](DEVELOPMENT_STATUS.md#blending-against-the-artwork-behind-a-knockout-group)

For print, set `pdf_options.color` to `native_inks` and leave the document's
RGB output profile unset. Both group modes retain native CMYK and named spot
plates with normal blending. Crop and registration marks can be added on
these pages. A pass-through knockout group can preserve inks that were
already on the page. For example, a magenta overprint inside the group can
leave a spot from an earlier group on its own plate. A zero-opacity child
still cuts earlier siblings according to its intrinsic coverage.

When a fill, stroke or outlined glyph needs the original inks, the exporter
saves the visible artwork and applies the named ink to that copy. The original
path clips the result, and its paint, item and group opacity still apply. An
isolated group starts with a clear backdrop. The
`pdf.external_overprint_paints` receipt counts paints that use the saved
artwork. Process overprint requires explicit CMYK components.
[Ink controls](INK_DELIVERY.md#explicit-pdf-ink-mode) · [Plate measurements](DEVELOPMENT_STATUS.md#native-cmyk-and-spot-knockout)

For the writer that successively attenuates earlier siblings, the limit is
24 attenuations including scene ancestry. Every knockout page has a limit
of 32 nested form and soft-mask references. On a page that saves external
backdrops, the writer additionally counts expanded resource visits,
including repeated references to the same form or graphics state. The
limit is 65,536 per page. Any exceeded limit returns `RESOURCE_LIMIT`
before publication. RGB display delivery uses the default working space or its explicit sRGB
profile. To add marks to a painted knockout group, provide opaque artwork
across the bleed area or choose an export matte.
Keep the snapshot for editable group
controls. [Footprint equations](KNOCKOUT.md#pixel-equations) · [Reader measurements](DEVELOPMENT_STATUS.md#knockout-groups-in-vector-pdf)

### Opacity masks on shapes and groups

Source builds after v0.84.0 can export an item's grayscale `mask` to PDF.
For example, along the middle of a 24 × 12 shape, this mask fades from fully
visible at x = 6 to fully transparent at x = 18.

```json
{"width":2,"height":1,"gray_hex":"ff00","clip":true,"sampling":"bilinear","transform":[12,0,0,12,0,0]}
```

The exporter applies the field once to the completed item, including any
overlapping fill and stroke. A group mask acts on its combined children.
Linked and document-space placement, feather, inversion, density and outside
coverage follow the same rules as preview. Nearest sampling produces a
grayscale image with interpolation disabled. Bilinear sampling uses adjacent
two-dimensional shadings with shared boundary samples. Only the opacity grid is sampled. Paths,
glyph outlines and gradient paints retain their vector form.

Inline and stored grayscale grids share this path. Constant fields fold into
item opacity. The receipt's `pdf.grid_masks` counts active masks drawn on the
selected pages. `pdf.grid_mask_samples` counts padded cells examined, including
cells checked for uniform coverage. Those cells and `pdf.image_pixels` share
the 4,194,304-sample budget across pages. Embedded mask samples round to
16 bits. Fine check patterns and stripes can look softer than the PNG proof. Use an
overprint-capable separation preview to inspect masked inks. On marked RGB pages, masks with partial
coverage can print over document paper or an explicit export matte.
[Mask coordinates and feathering](MASKS.md#numerical-contract) · [Measured reader differences](DEVELOPMENT_STATUS.md#grayscale-masks-in-vector-pdf)

### Masks made from editable artwork

In source builds after v0.84.0, `document.export` and publication preserve
an enabled `artwork_mask` as a PDF vector soft mask. For example, two icons
can reference the same gradient, one using its opacity and one using its
brightness. Each icon gets its own mask placement and region clip in the PDF.
Mask source children can themselves reference shared sources. Each child
mask is evaluated in the coordinates of the enclosing placement.
Keep the Inkbolt snapshot to edit their shared source after delivery.

Alpha mode uses the combined source opacity. Luminance mode paints each
source color into an isolated grayscale group using Inkbolt's encoded-sRGB
weights. Both modes preserve source order, opacity, geometric clips and
pinned-font outlines. The resulting mask applies once to the completed owner,
including overlapping fill and stroke or a group's children. A named paint
inside a mask needs a resolvable display color. In native-ink mode the owner's
ink and overprint still reach the page.

`pdf.artwork_masks.alpha` and `pdf.artwork_masks.luminance` count painted
references across the selected pages. Placed mask paths consume the PDF path
and object budgets. They generate no image samples. RGB and native CMYK pages can carry these masks. Marked RGB transparency
requires [opaque paper across the bleed area](#crop-and-registration-marks). Readers can differ in edge sampling and rounding.
[Source and placement rules](ARTWORK_MASKS.md) · [Reader measurements](DEVELOPMENT_STATUS.md#artwork-masks-in-vector-pdf)

### Gradients that fade to transparent

In a source build after v0.84.0, give each gradient stop an RGBA color. For
example, this vector fill fades from opaque blue to transparent blue over
128 document units.

```json
{
  "type": "linear",
  "start": [0, 0],
  "end": [128, 0],
  "stops": [
    {"offset": 0, "color": [30, 100, 220, 255]},
    {"offset": 1, "color": [30, 100, 220, 0]}
  ]
}
```

PDF export writes a color shading and a grayscale opacity shading with the
same transform, stop offsets and padding. Both stay vector-based in fills and
strokes. Equal stop opacities use one constant graphics-state opacity.
`pdf.gradient_opacity_masks` counts the varying-opacity paints on the
selected pages. A repeated offset makes a hard stop. At output pixels that
touch the stop, readers can render visibly different edge colors. The receipt
flags that behavior. A marked RGB page can carry a fading gradient over opaque paper.
[Measured examples](DEVELOPMENT_STATUS.md#gradient-opacity-in-vector-pdf) · [PDF transparency specification](https://pdfa.org/resource/iso-32000-2/)

### RGB blend modes

Source builds after v0.84.0 preserve standard blend modes on display PDFs. For example, a vector shape with `"blend":"multiply"` stays a vector
path and multiplies against the artwork beneath it. Inkbolt applies the blend
once to the composed fill and stroke. An isolated group's blend applies to
its combined children. Children of pass-through groups see the surrounding
artwork.

The supported modes are normal, multiply, screen, darken, lighten, color burn,
color dodge, overlay, hard light, soft light, difference, exclusion, hue,
saturation, color and luminosity. `capabilities.pdf.display_blend_modes` lists
the request values. `pdf.blend_modes` identifies the non-normal PDF operators
actually used. Display delivery supports DeviceRGB and the working sRGB
profile. In native-ink delivery, a page or enclosing group with an explicit
RGB blending profile can preserve these same modes. A group’s invocation
blends in its parent’s color space. DeviceCMYK blending requires Normal. For marks and blends on the same page, follow the [full-bleed paper rules](#crop-and-registration-marks).

On a page with blending, Inkbolt writes solid 8-bit path colors as exact RGB
bytes in indexed PDF color spaces. This keeps adjacent source colors distinct
when a reader would round a decimal paint operand down. The reader still
performs the blend. Near gray, even a one-level difference between channels
can produce a visible hue or saturation shift in some readers. Older readers
can also shift these two modes on saturated colors. Partial opacity can change
rounding. For delivery that requires the preview's exact
pixels, export a PNG proof. [Measured reader results](DEVELOPMENT_STATUS.md#vector-pdf-blend-delivery)

Color burn and color dodge select PDF 2.0 for its corrected channel endpoint
rules. The export receipt flags a visible difference in readers using the older
formulas. Burning white with black can produce black, and dodging black with
white can produce white. The corrected results are white and black respectively.
[PDF Association on the endpoint correction](https://pdfa.org/why-pdf-2-0-is-the-new-pdf-bible/)

## Calibrated page colour

An explicit document `output_profile` embeds its exact RGB ICC bytes as the page and isolated artwork groups' blending space. Gradient opacity masks use DeviceGray so their values remain scalar opacity. The profile must support both conversion directions. Every resource scope maps otherwise untyped RGB paint and images to the fixed builtin sRGB profile through `DefaultRGB`; retained managed paints keep their source profiles and per-paint intent. No source numbers are rewritten. Physical Lab and profiled grayscale/CMYK paints retain their declared interpretation. Untagged CMYK paint and spot alternates fail in this calibrated RGB mode; assign an explicit printing condition or use the native process delivery contract. An explicit CMYK vector canvas also requires its native delivery policy.

Author-created managed paints and calibrated page sources disable optional black-point compensation with PDF 2.0 `UseBlackPtComp OFF`. Imported ICC fills retain their inherited or explicit setting. The file header and receipt declare PDF 2.0 when an explicit black-point setting is emitted. Older consumers can ignore this setting, and lookup interpolation or legacy v2 perceptual black normalization can affect appearance. [PDF Association application note](https://pdfa.org/resource/pdf-2-0-application-note-001-black-point-compensation/)

Native ink delivery uses DeviceCMYK page blending by default. A profiled source page with no blending group can retain that choice through `native_inks_ungrouped`. Flattened print, native plate and independent ink-recipe paths retain their separate output-profile rules.

## Content compression

Page drawing commands and reusable form streams of at least 128 bytes use
`FlateDecode` when the encoded payload and its filter declaration make the PDF
smaller. This also applies to the drawing commands on print and prepress pages.
Small forms remain inexpensive to emit on pages with thousands of shapes.
PDF readers recover the original drawing commands losslessly. Images, ink
samples, ICC profiles and metadata keep their existing encodings.

The exporter charges the full uncompressed object size against the 32 MiB
budget. The same inputs produce the same bytes within a build. A saved
publication receipt identifies the particular file delivered.

## Metadata, bounds and verification

Public/strip metadata policy runs on each selected export view before outlining.
Public document/item descriptions and optional path-free resource manifests and
sanitized provenance are embedded as JSON in an RDF/XML metadata stream. The
envelope schema is `inkbolt.pdf.metadata.v1`, containing ordered page entries with
their artboard IDs and optional ordinary `inkbolt.metadata.v1` packets. Unselected
item descriptions and private record maps are excluded. Resource manifests retain
the existing all-resources-in-export-view contract, including unused descriptors.
Stripping descriptions does not anonymize visible artwork or erase source files.

Limits are 32 pages, 262144 generated path commands, 32768 PDF objects, 4194304
image pixels and padded opacity-grid samples across all copies/pages, and 32 MiB output. Existing scene,
font, generated-geometry and metadata limits also apply. Export completes in
memory before create-only publication; cancellation is checked before work and
before the publication commit point. There is no partial page batch on failure.

Original fixture tests independently inspect xref offsets, resource references,
page boxes, paths, font-derived geometry, gradients, image samples, metadata,
publication and session history. Additional private verification uses independent
PDF parsing and rendering against original geometry/image oracles. Source
snapshots remain unchanged. The basic page and extended vector typography
criteria cover these declared contracts. Native spot output is covered by
[INK_DELIVERY.md](INK_DELIVERY.md); combined trim/bleed/ink preparation is covered
by [PREPRESS.md](PREPRESS.md). [Page placement](PAGE_PLACEMENT.md) and
[editable text recovery](DEVELOPMENT_STATUS.md#reopening-searchable-labels-for-editing)
describe the verified subsets. Broader print transparency and mixed-color
reimport remain open.

Public format reference: [ISO 32000-1 entry](https://committee.iso.org/standard/51502.html)
and [PDF specification archive](https://pdfa.org/resource/pdf-specification-archive/).

Raster background roles deliver the explicit canvas matte beneath retained source artwork within the supported page blending space. Hidden backgrounds suppress the matte. Effects, adjustments and layer clipping still require a different delivery path. [Raster backgrounds](BACKGROUNDS.md)
