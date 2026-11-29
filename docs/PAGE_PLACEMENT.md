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

In a destination session, submit the following two operations in one edit.
This Python example assumes `opened` is the import result. The existing
destination session uses 72 pixels per inch. The top-left corner will be at
`(24, 18)` in destination coordinates.

```python
root = opened["placement"]["item_id"]
operations = [
    {"op": "transfer", "transfer": {
        "source": opened["document"], "ids": [root], "prefix": "figure"
    }},
    {"op": "transform", "id": "figure-" + root, "matrix": [1, 0, 0, 1, 24, 18]},
]
```

For another copy, transfer the same root with a new prefix. To preserve the
physical size at a different destination resolution, use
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
| Fills | `fill`, `eofill`, `rectfill`, `setgray`, `setrgbcolor` |
| Placement and state | `translate`, `scale`, `gsave`, `grestore` between paths. Source builds after v0.86.0 also read `rotate` in degrees |
| Page ending | One optional `showpage` after balanced artwork |

Operands are literal numbers. Curves retain their control points. Fractional
gray and RGB values survive as native paint. The receipt lists the source
information retained only in the EPS file. Procedure definitions, binary
previews, external resources, internal clipping paths, strokes, images and
text receive an explicit refusal. [Format description](https://www.loc.gov/preservation/digital/formats/fdd/fdd000246.shtml)

Relative offsets are measured from the current point in EPS coordinates.
All three offsets of a relative cubic use the same starting point.
`closepath` returns the current point to the beginning of that subpath.
A rotated, scaled drawing using these operators recovered the same paths
as a separately authored drawing in sheet coordinates. Ghostscript 9.55
rendered both EPS originals and the Windows and Linux PDF exports identically
at 72, 144 and 288 dpi.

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
Poppler 26.11.0 produced identical pixels for the PDF and EPS workflows.
Against the independently drawn references, it differed along rectangle
edges by up to 32 of 255 per channel. At 72 dpi this affected five pixels
on the figure and 19 on each sheet. At 288 dpi it affected 20 and 76
respectively.
