# Move one object in an SVG

Save as `diagram.svg`. The blue path moves inside a translated group.

```svg
<svg xmlns="http://www.w3.org/2000/svg" width="48" height="32">
  <g transform="translate(3,2)">
    <path id="badge" d="M4 3H12V8H4Z" fill="#1765ab"/>
    <rect id="stop" x="30" y="2" width="5" height="4" fill="#ca4232"/>
  </g>
</svg>
```

## Move and revise

Run here.

```text
inkbolt svg poster --from diagram.svg --move badge 6 3 --out revised
inkbolt svg poster --rev 1 --fill badge 28aaff --out cyan
```

`--move` uses canvas offsets. `--fill` uses RGB hex. Both commands save
SVG and PNG. Without roots or `--workspace`, `svg.edit` uses this folder.
Alternatively, pipe each JSON object separately to `inkbolt`.

```json
{"command":"svg.edit","source_path":"diagram.svg","session_id":"poster","request_id":"move","edits":[{"target":"badge","move_by":[6,3]}],"out":"revised"}
```

```json
{"command":"svg.edit","session_id":"poster","expected_revision":1,"request_id":"colour","edits":[{"target":"badge","fill":[40,170,255,255]}],"out":"cyan"}
```

For `inkbolt --workspace "$PWD" mcp --tools edit`, call `inkbolt_svg_edit`
without `command`. Use a bare stem for `out`. Check `verified` for hashes,
reopened revisions and, on small files, SVG elements and PNG dimensions.

Use the exact item name (title if present, otherwise id). Optional
`"expect_size":[48,32]` checks the canvas before writing. Review import
losses. Undo with `session.apply`. If interrupted, retry the same request.
Each file has a separate receipt. If a file changed or disappeared, keep
the edit and request ID and change only `out`. A historical replay reports
`current_revision`. Use that head for new edits after reviewing it.

## Individual commands

For the full import mapping or older releases, run this Python snippet
from a fresh directory containing the same SVG with `inkbolt` on your PATH.

```python
import json
import subprocess
from pathlib import Path

workspace = Path.cwd().resolve()
cli = ["inkbolt", "--workspace", str(workspace), "--result-only"]

def call(command, **fields):
    reply = subprocess.run(cli, input=json.dumps(dict(command=command, **fields)),
                           text=True, stdout=subprocess.PIPE, check=True)
    return json.loads(reply.stdout)

art = call("svg.import", id="diagram", source={"kind": "file", "source_path": "diagram.svg"})
with (workspace / "import-receipt.json").open("x", encoding="utf-8") as receipt:
    json.dump(art, receipt)
item = next(row["item_id"] for row in art["mapping"] if row["source_id"] == "badge")
session = {"session_id": "diagram-edit", "response_mode": "compact"}
saved = call("session.create", **session, request_id="create", document=art["document"])
move = {"op": "transform", "id": item, "space": "world", "matrix": [1, 0, 0, 1, 6, 3]}
edited = call("session.apply", **session, expected_revision=saved["document_ref"]["revision"],
              request_id="move-badge", action={"type": "edit", "operations": [move]})
for fmt, name in [("svg", "revised.svg"), ("png", "preview.png")]:
    call("document.publish", document=edited["document_ref"],
         output={"format": fmt, "file_name": name})
```

Open `preview.png`. The receipt records item mappings and import losses.
