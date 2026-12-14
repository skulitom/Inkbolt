//! A small request over normal SVG import, session edits and durable publication.
//! Each output is independently recoverable. The session receipt always names
//! the edited revision, even on a retry after someone else moved the head.
use crate::{
    Document, Error, ExportFormat, assets,
    control::{self, Control},
    edit::{self, Operation, TransformSpace},
    model, paint, previews, publications, publish, sessions, svg_import,
};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{fs, io::Read, path::PathBuf};

#[derive(Debug, Deserialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Recipe {
    /// Import a new SVG, or omit this and supply expected_revision to revise.
    pub source_path: Option<PathBuf>,
    pub session_root: PathBuf,
    pub session_id: String,
    /// Retry an identical edit with the same ID. New edits need new IDs.
    pub request_id: String,
    pub expected_revision: Option<u64>,
    pub edits: Vec<Change>,
    /// Optional required canvas dimensions in pixels, checked before writing.
    pub expect_size: Option<[u32; 2]>,
    /// Bare output stem, e.g. result for result.svg and result.png.
    /// Omit directory and extension.
    pub out: String,
    pub output_root: PathBuf,
    pub receipt_root: PathBuf,
    /// Include a bounded PNG in the response. Defaults on for MCP, off for CLI.
    #[serde(default)]
    pub inline_preview: bool,
    #[serde(default)]
    pub control: control::Options,
}

#[derive(Debug, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct Change {
    /// Exact unique saved name. SVG title takes precedence over id. Omit #.
    pub target: String,
    /// Translation in canvas pixels, positive right and down.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub move_by: Option<[f64; 2]>,
    /// Solid red, green, blue and alpha channels, each 0 through 255.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fill: Option<model::Color>,
}

/// One example shared by CLI help and the focused schema lookup.
pub fn example() -> Value {
    json!({"command":"svg.edit","source_path":"diagram.svg","session_id":"poster","request_id":"move",
        "edits":[{"target":"badge","move_by":[6,3]}],"out":"revised"})
}

fn invalid(message: &str) -> Error {
    Error::new("INVALID_REQUEST", message)
}

fn operations(doc: &Document, changes: &[Change]) -> Result<Vec<Operation>, Error> {
    let mut ops = Vec::new();
    for (index, change) in changes.iter().enumerate() {
        if change.target.is_empty() || (change.move_by.is_none() && change.fill.is_none()) {
            return Err(invalid("Each edit needs a target and move_by or fill").at_operation(index));
        }
        let mut matches = doc.items.iter().filter(|i| i.name == change.target);
        let Some(item) = matches.next() else {
            return Err(Error::new(
                "ITEM_NOT_FOUND",
                "Use the saved name. On import use the title if present, otherwise the SVG id without #",
            )
            .at_operation(index)
            .at_item(&change.target));
        };
        if matches.next().is_some() {
            return Err(Error::new(
                "AMBIGUOUS_TARGET",
                "Several items have this name. Use unique titles or session.apply with item IDs",
            )
            .at_operation(index)
            .at_item(&change.target));
        }
        if let Some([dx, dy]) = change.move_by {
            ops.push(Operation::Transform {
                id: item.id.clone(),
                matrix: [1., 0., 0., 1., dx, dy],
                space: TransformSpace::World,
                anchor: None,
            });
        }
        if let Some(colour) = change.fill {
            ops.push(Operation::Fill {
                id: item.id.clone(),
                paint: paint::Paint::Solid(colour),
                dither: Default::default(),
            });
        }
    }
    Ok(ops)
}

struct Delivery {
    output: publish::Options,
    target: publications::ReceiptTarget,
}

impl Delivery {
    fn preflight(&self, state: &sessions::State, control: &Control) -> Result<(), Error> {
        // A durable publication can already own this filename. Retry it through
        // its original fingerprint, never by assuming an existing file is ours.
        match publications::receipt(&self.target, control) {
            Ok(_) => Ok(()),
            Err(e) if e.code == "PUBLICATION_NOT_FOUND" => {
                publish::preflight(&state.document, &state.resources, &self.output, control)?;
                Ok(())
            }
            Err(e) => Err(e),
        }
    }

    fn publish(&self, state: &sessions::State, control: &Control) -> Result<Value, Error> {
        let mut receipt = publications::document(
            &state.document,
            &state.resources,
            &self.output,
            &self.target,
            control,
        )?;
        if receipt["publication"]["recovery_required"] == true {
            return Err(Error::new(
                "PUBLICATION_PENDING",
                "File created, retry to confirm its publication receipt",
            ));
        }
        let inspection = self.verify_output(&receipt, control)?;
        receipt["inspection"] = inspection;
        Ok(receipt)
    }

    fn verify_output(&self, receipt: &Value, control: &Control) -> Result<Value, Error> {
        // The receipt describes what was published, not what is on disk now.
        let path = publish::destination(&self.output)?;
        let stale = || {
            Error::new(
                "OUTPUT_CHANGED",
                format!(
                    "{} has changed or is missing. Retry with the same edit and a fresh out stem",
                    self.output.file_name
                ),
            )
        };
        control.check_path(&path)?;
        let meta = fs::symlink_metadata(&path).map_err(|_| stale())?;
        if !meta.is_file() || receipt["bytes"].as_u64() != Some(meta.len()) {
            return Err(stale());
        }
        let mut source = fs::File::open(&path)
            .map_err(|_| stale())?
            .take(meta.len() + 1);
        let mut hash = Sha256::new();
        // Inspect the exact bytes being hashed. Large files retain streaming
        // verification and explicitly report that parsing was skipped.
        let mut bytes =
            (meta.len() <= 1024 * 1024).then(|| Vec::with_capacity(meta.len() as usize));
        let mut chunk = [0; 8192];
        loop {
            control.check()?;
            let n = source.read(&mut chunk).map_err(|_| stale())?;
            if n == 0 {
                break;
            }
            hash.update(&chunk[..n]);
            if let Some(data) = &mut bytes {
                data.extend_from_slice(&chunk[..n]);
            }
        }
        if receipt["sha256"] != format!("{:x}", hash.finalize()) {
            return Err(stale());
        }
        let Some(bytes) = bytes else {
            return Ok(json!({"parsed":false,"reason":"over 1 MiB encoded"}));
        };
        if self.output.file_name.ends_with(".svg") {
            let s = std::str::from_utf8(&bytes).map_err(|_| stale())?;
            let tree = roxmltree::Document::parse(s).map_err(|_| stale())?;
            if !tree.root_element().has_tag_name("svg") {
                return Err(stale());
            }
            let mut shapes = 0;
            let mut images = 0;
            for node in tree.descendants().filter(|node| node.is_element()) {
                match node.tag_name().name() {
                    "path" | "rect" | "ellipse" | "polygon" | "circle" | "line" | "polyline"
                    | "text" => shapes += 1,
                    "image" => images += 1,
                    _ => {}
                }
            }
            return Ok(json!({"parsed":true,"vector_elements":shapes,"image_elements":images}));
        }
        let mut reader = png::Decoder::new(std::io::Cursor::new(&bytes))
            .read_info()
            .map_err(|_| stale())?;
        let Some(n) = reader
            .output_buffer_size()
            .filter(|&n| n <= 16 * 1024 * 1024)
        else {
            return Ok(json!({"parsed":false,"reason":"over 16 MiB decoded"}));
        };
        let mut pixels = vec![0; n];
        let frame = reader.next_frame(&mut pixels).map_err(|_| stale())?;
        let rgba =
            frame.color_type == png::ColorType::Rgba && frame.bit_depth == png::BitDepth::Eight;
        Ok(
            json!({"parsed":true,"size":[frame.width,frame.height],"rgba8":rgba,
            "has_transparency":rgba.then(|| pixels.as_chunks::<4>().0.iter().any(|p|p[3]!=255))}),
        )
    }
}

impl Recipe {
    fn input(&self, control: &Control) -> Result<(sessions::State, Option<Value>), Error> {
        match (&self.source_path, self.expected_revision) {
            (Some(path), None) => {
                let mut imported = svg_import::import_controlled(
                    self.session_id.clone(),
                    svg_import::Source::File {
                        source_path: path.clone(),
                    },
                    vec![],
                    None,
                    Default::default(),
                    control,
                )?;
                let document: Document = serde_json::from_value(imported["document"].take())
                    .map_err(|_| {
                        Error::new("IMPORT_ERROR", "Cannot read the imported SVG document")
                    })?;
                // A title on one shape can shadow the source id of another.
                // Refuse this ambiguous shortcut instead of editing the wrong item.
                let targets: std::collections::BTreeSet<_> =
                    self.edits.iter().map(|e| e.target.as_str()).collect();
                let named: std::collections::BTreeMap<_, _> = document
                    .items
                    .iter()
                    .filter(|i| targets.contains(i.name.as_str()))
                    .map(|i| (i.name.as_str(), i.id.as_str()))
                    .collect();
                for entry in imported["mapping"].as_array().into_iter().flatten() {
                    if let Some(id) = entry["source_id"].as_str()
                        && let Some(&item_id) = named.get(id)
                        && entry["item_id"] != item_id
                    {
                        return Err(Error::new("AMBIGUOUS_TARGET",
                            "An SVG id and another item's name match. Use svg.import and select by item ID")
                            .at_item(id));
                    }
                }
                let report = json!({"source":imported["source"],"losses":imported["losses"],
                                    "approximations":imported["approximations"]});
                Ok((
                    sessions::State {
                        document,
                        resources: Default::default(),
                    },
                    Some(report),
                ))
            }
            (None, Some(revision)) => Ok((
                sessions::capture(&self.session_root, &self.session_id, revision)?,
                None,
            )),
            _ => Err(invalid(
                "Supply source_path on import or expected_revision for a saved edit, never both",
            )),
        }
    }

    fn delivery(&self, format: ExportFormat, ext: &str) -> Result<Delivery, Error> {
        let output: publish::Options = serde_json::from_value(json!({
            "output_root":self.output_root, "file_name":format!("{}.{ext}", self.out), "format":format
        })).map_err(|_| invalid("Invalid SVG edit output settings"))?;
        let path = publish::destination(&output)?;
        let key = serde_json::to_vec(&(
            "svg.edit",
            &self.session_root,
            &self.session_id,
            &self.request_id,
            path,
        ))
        .map_err(|_| invalid("Cannot encode output path"))?;
        Ok(Delivery {
            output,
            target: publications::ReceiptTarget {
                receipt_root: self.receipt_root.clone(),
                request_id: assets::sha256(&key),
            },
        })
    }

    pub fn run(self, context: &Control) -> Result<Value, Error> {
        let control = &context.scoped(&self.control)?;
        if !model::valid_id(&self.request_id) || !model::valid_id(&self.out) {
            return Err(invalid(
                "Use portable request_id and out names with letters, digits, dot, dash or underscore",
            ));
        }
        sessions::store_path(&self.session_root, &self.session_id)?;
        if self.edits.is_empty() || self.edits.len() > edit::MAX_OPERATIONS {
            return Err(invalid(&format!(
                "Provide 1 to {} edits",
                edit::MAX_OPERATIONS
            )));
        }
        let svg = self.delivery(ExportFormat::Svg, "svg")?;
        let png = self.delivery(ExportFormat::Png, "png")?;
        let (state, imported) = self.input(control)?;
        control.check_resource_paths(&state.resources)?;
        let size = [state.document.width, state.document.height];
        if self.expect_size.is_some_and(|s| s != size) {
            return Err(Error::new(
                "SIZE_MISMATCH",
                format!(
                    "Canvas is {}x{} pixels. Check the document or change expect_size",
                    size[0], size[1]
                ),
            ));
        }
        let ops = operations(&state.document, &self.edits)?;
        let base = state.document.revision;
        let candidate = edit::apply_with_resources(
            &state.document,
            base,
            &ops,
            state.resources.asset_root.as_deref(),
            state.resources.font_root.as_deref(),
            control,
        )?;
        let edited = sessions::State {
            document: candidate.document,
            resources: state.resources.clone(),
        };
        let before = &state.document.items;
        let after = &edited.document.items;
        let targets: std::collections::BTreeSet<_> =
            self.edits.iter().map(|e| e.target.as_str()).collect();
        // Check item data, including sibling order. A group transform can
        // also affect how its unmodified descendants appear on the canvas.
        if before.len() != after.len()
            || before
                .iter()
                .zip(after)
                .any(|(a, b)| a.id != b.id || (a != b && !targets.contains(a.name.as_str())))
        {
            return Err(Error::new(
                "REVISION_MISMATCH",
                "The edit would change unrelated items. Review the operation with session.apply",
            ));
        }
        svg.preflight(&edited, control)?;
        png.preflight(&edited, control)?;
        let preview = if self.inline_preview {
            let max = crate::limits::previews::MAX_OVERVIEW_AXIS;
            let options = previews::Options {
                max_size: size.iter().any(|&v| v > max).then_some([max; 2]),
                ..Default::default()
            };
            Some(
                previews::preview(
                    &edited.document,
                    &options,
                    edited.resources.asset_root.as_deref(),
                    edited.resources.font_root.as_deref(),
                    control,
                )?["artifact"]
                    .take(),
            )
        } else {
            None
        };

        if let Some(info) = &imported {
            let digest = info["source"]["sha256"].as_str().ok_or_else(|| {
                Error::new("IMPORT_ERROR", "Missing source digest for SVG session")
            })?;
            let import_id = format!("svg-import-{digest}");
            if import_id == self.request_id {
                return Err(invalid(
                    "Choose a request_id distinct from the SVG import receipt",
                ));
            }
            sessions::create(
                &self.session_root,
                &self.session_id,
                &import_id,
                &state.document,
                &state.resources,
                control,
            )?;
        }
        let action = sessions::Action::Edit {
            operations: ops,
            label: "SVG edit".into(),
        };
        let committed = sessions::mutate(
            &self.session_root,
            &self.session_id,
            &self.request_id,
            base,
            &action,
            control,
        )?;
        let revision = edited.document.revision;
        let recovery = |mut e: Error| {
            e.details = Some(Box::new(json!({
                "session_id":self.session_id, "revision":revision, "request_id":self.request_id,
                "edit_committed":true, "next":"Retry the same request to resume delivery. For a file conflict change only out."
            })));
            e
        };
        // The operation is committed independently of the outputs. Never
        // publish speculative bytes if recovery returned a different state.
        if committed["document"] != json!(edited.document)
            || committed["resources"] != json!(edited.resources)
        {
            return Err(recovery(Error::new(
                "REVISION_MISMATCH",
                "Saved state differs from preflight. Inspect session.receipt before publishing",
            )));
        }
        // Read both durable revisions, independent of the mutation reply.
        for snapshot in [&state, &edited] {
            let saved = sessions::capture(
                &self.session_root,
                &self.session_id,
                snapshot.document.revision,
            )
            .map_err(recovery)?;
            if saved.document != snapshot.document
                || json!(saved.resources) != json!(snapshot.resources)
            {
                return Err(recovery(Error::new(
                    "REVISION_MISMATCH",
                    "Reopened revision differs from the edit. Check session.receipt",
                )));
            }
        }
        let svg_result = svg.publish(&edited, control).map_err(recovery)?;
        let png_result = png.publish(&edited, control).map_err(recovery)?;
        let mut result = json!({
            "session_id":self.session_id,"request_id":self.request_id,"revision":revision,
            "current_revision":committed["current_revision"],"replayed":committed["replayed"],
            "size":size,"changes":self.edits,
            "svg":svg_result["path"],"png":png_result["path"],
            "verified":{"reopened_revisions":[base,revision],"items":before.len(),
                "svg":svg_result["inspection"],"png":png_result["inspection"],
                "untargeted_items_unchanged":before.len()-targets.len(),
                "svg_sha256":svg_result["sha256"],"png_sha256":png_result["sha256"]}
        });
        if committed["current_revision"] != revision {
            result["warning"] = json!(
                "Historical files. For a new edit use expected_revision equal to current_revision."
            );
        }
        if let Some(info) = imported {
            result["import"] = info;
        }
        if let Some(artifact) = preview {
            result["preview"] = artifact;
        }
        for (key, receipt) in [("svg_losses", svg_result), ("png_losses", png_result)] {
            if receipt["losses"].as_array().is_some_and(|v| !v.is_empty()) {
                result[key] = receipt["losses"].clone();
            }
        }
        Ok(result)
    }
}
