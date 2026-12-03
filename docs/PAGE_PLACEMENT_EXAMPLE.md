# Place a drawing on a new sheet

An EPS import or a PDF page imported with `as_placement: true` returns a
clipped frame. Its `placement.item_id` moves the frame and all of its
children. Resize the imported document to start a new sheet. Use the
`transfer` edit when adding a copy to a different document.

Run this example in a fresh workspace containing `illustration.eps`, with
`inkbolt` on your PATH. It places the drawing at (12, 9) on a 120 × 90 point
sheet. Imports have 72 pixels per inch, so the translation uses points
measured right and down from the sheet's top-left corner. Choose unused
filenames for both outputs.

```python
import json
import subprocess
from pathlib import Path

workspace = Path.cwd().resolve()

def call(command, **fields):
    reply = subprocess.run(["inkbolt", "--workspace", str(workspace), "--result-only"],
                           input=json.dumps(dict(command=command, **fields)),
                           text=True, stdout=subprocess.PIPE, check=True)
    return json.loads(reply.stdout)

opened = call("eps.import", id="figure", source_path="illustration.eps",
              color_policy="encoded_srgb")
document = opened["document"]
canvas = document.get("vector_canvas") or {}
operations = [
    {"op": "vector_canvas", "action": {
        "type": "set", "origin": [0, 0], "size": [120, 90], "unit": "pt",
        "process_space": canvas.get("process_space", "rgb"),
    }},
    {"op": "transform", "id": opened["placement"]["item_id"],
     "matrix": [1, 0, 0, 1, 12, 9]},
]
edited = call("document.edit", document=document, expected_revision=document["revision"],
              operations=operations, response_mode="compact")
sheet_ref = edited["document_ref"]
call("document.publish", document=sheet_ref, output={
    "format": "snapshot", "file_name": "sheet.json", "output_root": str(workspace),
})
call("document.publish", document=sheet_ref, output={
    "format": "pdf", "file_name": "sheet.pdf", "output_root": str(workspace),
    "pdf_options": opened["page"].get("pdf_options", {}),
})
```

With the CLI or MCP, pass the same complete `document_ref` as `document`
for both publications. Its path and SHA-256 identify the exact saved edit.
The editable snapshot and PDF then come from the same revision.

For a PDF, replace the import above with the following call. Page indexes
start at zero. This example selects the second physical page.

```python
opened = call("pdf.import", id="figure", source_path="report.pdf", page_index=1,
              color_policy="encoded_srgb", as_placement=True)
```

For a width change, append `{"op":"stroke","id":item_id,"width":3}` for
each selected pen before submitting the edit. Read each item’s ID, stroke
and path commands from `document["items"]`. A `close` command closes a
subpath. The width edit preserves its other pen settings. Resizing the sheet
starts a new page layout. Set any required trim or bleed for that layout.
