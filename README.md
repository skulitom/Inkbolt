# Inkbolt
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-skulitom-inkbolt-0989b7c4/badge.svg)](https://www.tensorblock.co/mcp/servers/github-skulitom-inkbolt-0989b7c4)


Move one shape in a diagram and get an editable SVG and a PNG preview in one
request. Your agent can change the same shape by name tomorrow, or undo the
edit. Inkbolt keeps the original file and the earlier revisions.

Agents can use the same engine through MCP over stdio, a JSON command-line
interface or the Rust library. Inkbolt runs on your machine and works without
an account, network service, telemetry or a particular AI model.

## Try a named edit from source

With Rust installed, run `cargo build --locked --bin inkbolt` in this checkout.
Save the [sample diagram](docs/SVG_EDIT_EXAMPLE.md) as `diagram.svg` here.
In PowerShell, move the blue badge six pixels right and three down.

```powershell
./target/debug/inkbolt svg poster --from diagram.svg --move badge 6 3 --out revised
./target/debug/inkbolt svg poster --rev 1 --fill badge 28aaff --out cyan
```

Alternatively, start in a fresh directory and send the first edit as JSON.

```powershell
'{"command":"svg.edit","source_path":"diagram.svg","session_id":"poster","request_id":"move","edits":[{"target":"badge","move_by":[6,3]}],"out":"revised"}' | ./target/debug/inkbolt --workspace "$PWD"
```

Open `revised.png` or edit `revised.svg`. The red square stayed in place.
The `verified` result gives file hashes and the two reopened revisions.
Start `inkbolt --workspace "$PWD" mcp --tools edit` for the same edit
and preview through the three-tool SVG catalog.
[Turn the badge cyan](docs/SVG_EDIT_EXAMPLE.md#move-and-revise) in a second
request. The same JSON works on stdin in a Unix shell. For MCP, use
[`inkbolt_run`](docs/AGENT_DISCOVERY.md#named-svg-edits).

## Get started with a release

[Download Inkbolt](https://github.com/skulitom/Inkbolt/releases/latest) for
Windows x64, Linux x64, or macOS on Apple silicon or Intel. Extract the archive
into a writable folder. To render the included [postcard](examples/first-png.json),
open PowerShell or a Unix shell in that folder and run this command.

```text
./inkbolt --workspace "$PWD" examples/first-png.json
```

Open `postcard.png` next to the executable. To try another palette, change a
fill in the JSON and give the output a new filename. For the first launch on
macOS, see [installation](docs/INSTALLATION.md#linux-and-macos).

To connect an agent, create a folder for its artwork. Configure your MCP client
to launch the extracted executable with that folder's absolute path.

```text
inkbolt --workspace PATH_TO_EXISTING_FOLDER mcp --tools essentials
```

The agent starts with ten tools and can look up editing commands as it works.
A desktop extension is also available for Windows. [Installation and client setup](docs/INSTALLATION.md) · [First vector edit](docs/AGENT_DISCOVERY.md#vector-quickstart)

To try an edit, move one path inside an SVG group, keep its sibling in place
and export both the edited drawing and a PNG preview. [Move one object in an SVG](docs/SVG_EDIT_EXAMPLE.md)

For CLI scripts, pass the same absolute `--workspace` on every request.
If an edit succeeds but its reply is lost, the next process can recover the
receipt using the original request ID. [CLI scripting example](docs/AGENT_WORKSPACE.md) · [Recovering an edit](docs/SESSIONS.md#retries-and-conflicts)

## What you can make

| Saved diagram | After one edit |
| --- | --- |
| ![Two blue blocks connected by a curved arrow](https://skulitom.github.io/Inkbolt/compare/svg-vector-editing-mcp-servers/data/outputs-v0.82.0/original.svg) | ![The left block is lower and the right block is green](https://skulitom.github.io/Inkbolt/compare/svg-vector-editing-mcp-servers/data/outputs-v0.82.0/edited.svg) |

One edit moved the left block down 10 units and changed the right block's
fill. Undo restored the starting SVG byte for byte. [Restored SVG](https://skulitom.github.io/Inkbolt/compare/svg-vector-editing-mcp-servers/data/outputs-v0.82.0/restored.svg)

| Task | How Inkbolt helps |
| --- | --- |
| Draw a diagram or illustration | Arrange shapes, text, images and artboards. In a large drawing, look up a single object's bounds by ID. [SVG import](docs/SVG_IMPORT.md) · [Inspect one object in a 5,000-object layout](docs/LARGE_VECTOR.md#inspect-one-object-in-a-saved-layout) |
| Cut or join shapes | Combine filled paths, circles and ellipses in one undoable edit. The resulting Bézier handles stay editable. [Shape combinations](docs/BOOLEANS.md#editable-curve-output) |
| Retouch an image | Select a region, feather a mask or repair a patch. Keep 16-bit samples and share unchanged image data across revisions. [Selections](docs/NATIVE_SELECTIONS.md) · [Image repair](docs/NATIVE_REPAIR.md) |
| Reuse a drawing in a layout | Place a selected PDF page or a supported EPS drawing as one movable, clipped frame. Recolor a path or move an image inside an imported page. [PDF editing](docs/PDF.md#reopen-a-page-for-editing) · [Placement example for source builds](docs/PAGE_PLACEMENT_EXAMPLE.md) |
| Review and deliver artwork | Compare revisions, undo a change, and preflight a PNG, JPEG, TIFF, SVG or PDF before saving it. For multi-page PDFs, select the artboards to deliver and include their bleed. [Sessions](docs/AGENT_WORKSPACE.md) · [PDF export](docs/PDF.md) · [Runnable examples](examples/README.md) |
| Use artwork in a video | Send a still or timed sequence to Cutbolt. When the artwork changes, relink the intended clip and keep the earlier delivery available. [Linked graphics](docs/HANDOFF.md#linked-revisions) |

## Builds and platform support

Measured Windows and Linux workflows include a 24 MP JPEG import, a 50 MP
16-bit edit through undo and TIFF export, A2 delivery at 300 ppi and an
8192 × 8192 PNG render. [Measured workflows](docs/SCALE_WORKLOADS.md) · [50 MP agent trials](docs/B10_LARGE.md#five-matched-windows-trials) · [Engine limits](docs/LIMITS.md)

Choose the archive for Windows x64, Linux x64, Apple silicon or Intel Macs.
Background export jobs currently require Windows.
[Downloads](https://github.com/skulitom/Inkbolt/releases/latest) · [Platform test results](docs/PLATFORMS.md) · [Moving a saved edit between Windows and Linux](docs/SESSION_BACKUPS.md#resources-and-portability)

## Explore the project

- To connect an agent or script an edit, see the [agent interface](docs/AGENT_INTERFACE.md), [tool discovery](docs/AGENT_DISCOVERY.md) and [guide to saving CLI receipts](docs/AGENT_RESPONSES.md).
- See what agents delivered on 20 editing, export and recovery tasks with Inkbolt and a no-engine baseline. The comparison records successes, failures, time to preview and token use on one tested build. [Results by task](docs/BENCHMARK_RESULTS.md#results-by-task) · [Time and tool use](docs/BENCHMARK_RESULTS.md#twenty-tasks-on-one-inkbolt-build)
- For a direct comparison with Cutbolt on moving an image and recovering a saved session receipt, see the [matched agent trials](docs/BENCHMARK_COMPARISON.md#five-model-driven-placement-pairs-on-windows).
- The [capability reference](docs/IMPLEMENTATION.md) describes which editing and export operations are implemented.
- The [development plan](FIX_PLAN.md) tracks remaining work. The [development guide](docs/DEVELOPMENT_LOOP.md) explains the 2–3 minute feedback loop and full milestone checks.
- [Architecture](docs/ARCHITECTURE.md) and [source requirements](docs/RESEARCH.md) are the starting points for contributors.
- The [vector editing MCP comparison](https://skulitom.github.io/Inkbolt/compare/svg-vector-editing-mcp-servers/) covers Inkbolt and eight other tools as reviewed on 18 October 2026.

Inkbolt uses the [MIT license](LICENSE). Dependencies retain their own
[licenses and notices](THIRD_PARTY_NOTICES.md).
