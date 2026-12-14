//! Small executable examples with explicit external prerequisites. No discovery I/O.
use crate::Error;
use serde_json::{Value, json};

pub(super) fn queries() -> Value {
    json!([
        {"command":"schema.lookup","name":"font.import"},
        {"command":"schema.lookup","name":"session.create"},
        {"command":"schema.lookup","name":"session.dry_run"},
        {"command":"schema.lookup","name":"document"},
        {"command":"schema.lookup","name":"content","select":"text"},
        {"command":"schema.lookup","name":"operation","select":"text"},
        {"command":"schema.lookup","name":"operation","select":"transform"},
        {"command":"schema.lookup","name":"operation","select":"fill"},
        {"command":"schema.lookup","name":"operation","select":"boolean"}
    ])
}

fn document() -> Value {
    json!({"schema_version":2,"id":"example","kind":"vector",
        "width":64,"height":64,"color_space":"srgb","items":[]})
}

fn frame() -> Value {
    json!({"text":"A","width":32,"height":24,"wrap":false,
        "style":{"font_id":"face","size":12,"fill":[20,80,150,255]}})
}

fn text_edit() -> Value {
    json!({"op":"text","id":"label","frame":frame()})
}

fn import_font() -> Value {
    json!({"command":"font.import","source_path":"typeface.ttf","license_path":"typeface-license.txt"})
}

fn save_session(document: Value) -> Value {
    json!({"command":"session.create","session_id":"example","request_id":"create",
        "document":document,"response_mode":"compact"})
}

pub(super) fn vector_quickstart() -> Value {
    let postcard: Value = serde_json::from_str(include_str!("../../examples/first-png.json"))
        .expect("bundled postcard is valid JSON");
    json!({"name":"vector.quickstart","detail":"examples",
    "publish_png":postcard,
    "import_font":import_font(),
    "text_item":{"id":"caption","transform":[1,0,0,1,12,8],"content":{"type":"text","frame":frame()}},
    "save_session":save_session(document()),
    "publish_snapshot":publish_snapshot(),
    "usage":[
        "Run requests with one selected workspace. Adapt publish_png.document and its items to your canvas and artwork. Geometry uses canvas units and fills use RGBA bytes.",
        "For text, run import_font with your own font and license paths. Set document.fonts.face to the returned result descriptor and append text_item to document.items. Its translation places the frame's top left.",
        "To keep the edit, put that document in save_session.document and use a fresh session ID. Use the saved session ID and revision as the document in publish_snapshot and publish_png. Choose unused output filenames."
    ]})
}

fn publish_snapshot() -> Value {
    serde_json::from_str(include_str!("../../examples/publish-snapshot.json"))
        .expect("bundled snapshot request is valid JSON")
}

pub(super) fn image_quickstart() -> Value {
    let snapshot = publish_snapshot();
    let artwork = json!({
        "schema_version":2,"id":"artwork","kind":"raster","color_space":"srgb",
        "width":320,"height":240,"assets":{},
        "items":[{"id":"picture","content":{"type":"image","asset_id":"photo","width":320,"height":240}}]
    });
    json!({
        "name":"image.quickstart","detail":"examples",
        "import_image":{"command":"asset.import","source_path":"photo.png"},
        "save_session":save_session(artwork),
        "publish_png":{"command":"document.publish","document":snapshot["document"],
            "output":{"format":"png","file_name":"artwork.png"}},
        "publish_snapshot":snapshot,
        "usage":[
            "Use one selected workspace. Run import_image with your source path. Copy result.asset into save_session.document.assets.photo. Its sha256 pins the imported pixels and provenance.source_sha256 identifies the original file bytes.",
            "For native size, set the image content width and height from the asset descriptor. To fit the canvas to the image, set the document width and height to those dimensions too. The image item starts at the origin and stays editable. Set locked:true only when you want to prevent layer edits.",
            "Add other artwork to document.items and choose the document kind and resource profile for your canvas. Run save_session with a fresh session ID. Use that ID and the desired saved revision in publish_snapshot and publish_png with unused filenames."
        ]
    })
}

pub(super) fn screen_quickstart() -> Value {
    json!({
        "name":"screen.quickstart", "detail":"examples",
        "arguments":{
            "document_id":"beacon", "size":"icon256", "source_name":"beacon.json", "png_name":"beacon.png",
            "items":[{"id":"light","content":{"type":"vector","geometry":{"shape":"ellipse","cx":128,"cy":128,"rx":80,"ry":80},"fill":[251,190,68,192]}}],
            "metadata":{"private":{"sketch":"First light"}}
        },
        "python_example":include_str!("../../examples/publish_screen.py"),
        "usage":[
            "Use one selected workspace. Run publish_screen(call, **arguments) with your own items, size and unused filenames. In any client, send the same four JSON requests in order. For the CLI, send JSON on stdin to inkbolt --workspace DIR --result-only. Parse stdout as the result on success and raise on a nonzero exit. For MCP, check the result of each inkbolt_run call.",
            "The preset supplies the artboard and delivery settings. Top-level artwork belongs under content_parent_id. Give nested items their own parent. The editable snapshot retains metadata and the PNG uses the preset's strip policy.",
            "Each publication is create-only. After the snapshot succeeds it remains available even if PNG delivery fails. To retry the PNG, use the recorded source hash and the same output settings."
        ]
    })
}

pub(super) fn handoff_quickstart() -> Value {
    json!({
        "name":"handoff.quickstart","detail":"examples",
        "prepare_sequence":{
            "command":"document.edit","expected_revision":0,
            "document":{"schema_version":2,"id":"signal","kind":"raster","color_space":"srgb","width":3,"height":1,
                "items":[
                    {"id":"lit","content":{"type":"raster","width":3,"height":1,"rgba_hex":"f29122fff29122ff00000000"}},
                    {"id":"dim","content":{"type":"raster","width":3,"height":1,"rgba_hex":"654618ff654618ff00000000"}}
                ]},
            "operations":[
                {"op":"sequence_from_layers","ids":["lit","dim"],"plays":0,"delay":{"numerator":1,"denominator":12}},
                {"op":"sequence_retime","id":"frame-1","delay":{"numerator":1,"denominator":6}}
            ]
        },
        "export_sequence":{"command":"handoff.export","document":{"session_id":"signal","revision":0},
            "options":{"link_key":"signal","selection":{"type":"sequence"},"duration":{"num":1,"den":2},
                "frame_rate":{"num":24,"den":1},"timing":"strict","end":"loop","alpha":{"type":"transparent"}}},
        "usage":[
            "Run in one selected workspace. Set the canvas and each raster layer to your dimensions. rgba_hex holds row-major straight RGBA8 bytes in hex. Start both layers visible. sequence_from_layers records that base visibility and selects the first frame. Use sequence_retime for individual holds.",
            "Pass prepare_sequence's result.document to session.create as document, with a fresh session_id and request_id. The saved sequence starts at revision 0. Use its session_id and revision in export_sequence.",
            "Decode each result.files entry's data to its path in a fresh delivery directory, checking bytes and sha256. Create files without overwriting and write result.manifest_file.path last. Save just result.handoff (sha256 and manifest) as the pin. Run handoff.inspect with handoff set to that pin and input_root set to the delivery directory.",
            "After a saved edit, export the new revision with the same link_key and the saved pin as previous. Write and inspect the new delivery separately. Use the scene at result.handoff.manifest.scene.path for the explicit relink in the destination timeline."
        ]
    })
}

fn example(kind: &str, value: Value, requires: &[&str], usage: &str) -> Value {
    json!({"kind":kind,"value":value,"requires":requires,"usage":usage})
}

pub(super) fn for_schema(name: &str, selected: Option<&str>, schema: &Value) -> Option<Value> {
    let text_usage = "Bind document.fonts.face to the descriptor returned as the font.import result. Supply that font store through --workspace or font_root. A text operation replaces the complete frame: copy the existing frame and change only intended fields when repairing it.";
    match schema["properties"]["op"]["const"].as_str() {
        Some("fill") => {
            return Some(example(
                "operation",
                json!({"op":"fill","id":"panel","paint":[40,90,180,255]}),
                &["An editable vector shape or procedural fill layer named panel"],
                "Set the existing item's fill. On a vector shape, the geometry, stroke and fill rule are retained. Ordered dithering is available for procedural fill layers.",
            ));
        }
        Some("text") => {
            return Some(example(
                "operation",
                text_edit(),
                &[
                    "An editable text item named label",
                    "A document font named face",
                ],
                text_usage,
            ));
        }
        Some("boolean") => {
            return Some(example(
                "operation",
                json!({"op":"boolean","ids":["outer","opening"],"new_id":"frame",
                    "mode":"difference","fill":[35,100,180,255],"sources":"hide"}),
                &[
                    "Two unlocked vector items named outer and opening",
                    "Unused item ID frame",
                ],
                "Combine filled geometry and add the explicitly painted result at the document root in one edit. Hide the sources atomically. Empty results create no item. Existing curve/topology limits still apply; this does not flatten source appearance.",
            ));
        }
        Some("transform") => {
            return Some(example(
                "operation",
                json!({"op":"transform","id":"label","matrix":[1,0,0,1,4,4],"space":"world"}),
                &["An editable item named label"],
                "Translate the existing item four document units right and down. Other geometry and items are retained.",
            ));
        }
        _ => {}
    }
    if schema["properties"]["type"]["const"] == "text" {
        return Some(example(
            "content",
            json!({"type":"text","frame":frame()}),
            &["A document font named face"],
            text_usage,
        ));
    }
    if (name == "document" && selected.is_none()) || selected == Some("Document") {
        return Some(example(
            "document",
            document(),
            &[],
            "An empty editable document; use as a document argument. Add imported font descriptors to fonts by ID before adding text.",
        ));
    }
    if selected.is_some() {
        return None;
    }
    let workspace = "Run the JSON request with --workspace EXISTING_ABSOLUTE_DIRECTORY, or through an MCP server launched with that workspace. Without a workspace, supply absolute source paths and required roots explicitly.";
    match name {
        "svg.edit" => Some(example(
            "request",
            crate::svg_edit::example(),
            &[
                "diagram.svg with a unique item named badge (title, otherwise id)",
                "New session and output names",
            ],
            &format!(
                "{workspace} To revise, replace source_path with expected_revision from the result. Use a new request_id and out. Each target takes move_by [dx,dy], fill [r,g,b,a] or both."
            ),
        )),
        "font.import" => Some(example(
            "request",
            import_font(),
            &[
                "An existing selected workspace",
                "Original typeface.ttf and typeface-license.txt files in that workspace",
            ],
            &format!(
                "{workspace} The default font store is .inkbolt/fonts. Bind the returned result descriptor as document.fonts[font_id], and use the same ID in text style.font_id. Source files are preserved."
            ),
        )),
        "session.create" => Some(example(
            "request",
            save_session(document()),
            &[
                "An existing selected workspace",
                "An unused session ID example",
            ],
            &format!(
                "{workspace} Saves revision zero in .inkbolt/sessions. For existing artwork, replace document with its snapshot or a pinned file/reference."
            ),
        )),
        "session.dry_run" => Some(example(
            "request",
            json!({"command":"session.dry_run",
            "session_id":"example","request_id":"edit","expected_revision":0,
            "action":{"type":"edit","operations":[text_edit()]},"options":{"preview":true}}),
            &[
                "An existing selected workspace",
                "Session example at revision zero with editable text item label and font face",
            ],
            &format!(
                "{workspace} Review the changes and preview. Submit the returned proposal and the identical action to session.apply_proposal. Copy existing text/frame controls when changing only one field."
            ),
        )),
        _ => None,
    }
}

pub(super) fn attach(mut result: Value, example: Option<Value>) -> Result<Value, Error> {
    if result["name"] == "svg.import" && result["select"].is_null() {
        result["svg_quickstart"] = super::lookup_request("svg.quickstart", None);
    }
    if matches!(result["name"].as_str(), Some("pdf.import" | "eps.import"))
        && result["select"].is_null()
    {
        result["page_quickstart"] = super::lookup_request("page.quickstart", None);
    }
    if let Some(example) = example {
        if serde_json::to_vec(&example).unwrap().len() > crate::limits::schema::EXAMPLE_BYTES {
            return Err(Error::new(
                "RESOURCE_LIMIT",
                "Discovery example exceeds its byte budget",
            ));
        }
        result["example"] = example;
    }
    Ok(result)
}
