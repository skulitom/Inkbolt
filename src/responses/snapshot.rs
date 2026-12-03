use super::{COMPACT_TARGET_BYTES, Mode, document_summary};
use crate::{
    Error, ExportFormat, Request, assets, control::Control, publish, workspace::Workspace,
};
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
};

pub(super) fn supports(command: &str) -> bool {
    matches!(command, "document.create" | "document.edit")
}

pub(crate) struct Output {
    root: PathBuf,
    create_root: bool,
}

impl Output {
    pub(super) fn take(
        value: &mut Value,
        mode: Mode,
        workspace: Option<&Workspace>,
    ) -> Result<Option<Self>, Error> {
        let supplied = value
            .as_object_mut()
            .and_then(|object| object.remove("snapshot_root"));
        if !value["command"].as_str().is_some_and(supports) || mode != Mode::Compact {
            if supplied.is_some() {
                return Err(Error::new(
                    "INVALID_REQUEST",
                    "snapshot_root selects compact output on document.create or document.edit",
                ));
            }
            return Ok(None);
        }
        let create_root = supplied.is_none();
        let root = match supplied {
            Some(value) => {
                let name = value.as_str().filter(|p| !p.is_empty()).ok_or_else(|| {
                    Error::new(
                        "INVALID_REQUEST",
                        "snapshot_root must name an existing directory",
                    )
                })?;
                let path = Path::new(name);
                let root = match workspace {
                    Some(w) => w.resolve(path)?,
                    None => {
                        if !path.is_absolute() {
                            return Err(Error::new(
                                "INVALID_PATH",
                                "Outside a workspace snapshot_root must be an absolute directory",
                            ));
                        }
                        path.to_owned()
                    }
                };
                if !root.is_dir() {
                    return Err(Error::new(
                        "IO_ERROR",
                        "The supplied snapshot_root must be an existing directory",
                    ));
                }
                root
            }
            None => {
                let ws = workspace.ok_or_else(|| {
                    Error::new(
                        "INVALID_REQUEST",
                        "Compact document output requires a workspace or an absolute snapshot_root",
                    )
                })?;
                ws.resolve(&ws.default_root("snapshot_root", "").unwrap())?
            }
        };
        Ok(Some(Self { root, create_root }))
    }

    pub(super) fn publish(self, request: Request, context: &Control) -> Result<Value, Error> {
        let control = match &request {
            Request::Edit { control, .. } => context.scoped(control)?,
            _ => context.clone(),
        };
        control.check()?;
        let mut result = crate::execute_controlled(request, &control)?;
        let changes = result.as_object_mut().and_then(|obj| obj.remove("changes"));
        let document = if changes.is_some() {
            &result["document"]
        } else {
            &result
        };
        let mut payload = publish::payload::json_file(document, &control)?;
        // A compact result must at least fit a subsequent document.validate request.
        if payload.len() + br#"{"command":"document.validate","document":}"#.len()
            > crate::MAX_REQUEST_BYTES as usize
        {
            return Err(Error::new(
                "REQUEST_TOO_LARGE",
                "The resulting snapshot exceeds the pinned document input budget; request full output or use a durable session",
            ));
        }
        let digest = payload.sha256().to_owned();
        let path = publish::output_path(
            &self.root,
            &format!("{digest}.json"),
            ExportFormat::Snapshot,
        )?;
        control.check_path(&path)?;
        let mut receipt = json!({"response_mode":"compact","document_ref":{"file_path":path,"sha256":digest},
            "document_summary":document_summary(document),"revision":document["revision"],"snapshot_bytes":payload.len(),
            "changes":[],"change_count":0,"changes_truncated":false});
        if let Some(Value::Array(changes)) = changes {
            receipt["from_revision"] = result["from_revision"].take();
            receipt["change_count"] = json!(changes.len());
            let mut bytes = serde_json::to_vec(&receipt).unwrap().len();
            let mut listed = Vec::new();
            for change in changes {
                let entry = json!({"operation_index":change["operation_index"],"action":change["action"],"id":change["id"]});
                bytes +=
                    serde_json::to_vec(&entry).unwrap().len() + usize::from(!listed.is_empty());
                if bytes > COMPACT_TARGET_BYTES {
                    receipt["changes_truncated"] = json!(true);
                    break;
                }
                listed.push(entry);
            }
            receipt["changes"] = Value::Array(listed);
        }
        drop(result);
        control.check()?;
        if self.create_root {
            fs::create_dir_all(&self.root).map_err(|_| {
                Error::new(
                    "IO_ERROR",
                    "Unable to create the workspace snapshot directory",
                )
            })?;
        }
        control.check_path(&path)?;
        match publish::exists(&path)
            .and_then(|()| publish::write_new(&path, &mut payload, &control))
        {
            Ok(()) => (),
            Err(e) if e.code == "OUTPUT_EXISTS" => {
                // Concurrent identical edits may share a file. Never trust the name alone.
                let info = fs::symlink_metadata(&path).map_err(|_| assets::io_error())?;
                if !info.is_file()
                    || info.len() != payload.len() as u64
                    || assets::sha256(&assets::read_bounded(&path, crate::MAX_REQUEST_BYTES)?)
                        != digest
                {
                    return Err(Error::new(
                        "SOURCE_MISMATCH",
                        "The existing snapshot does not match its content-addressed name",
                    ));
                }
                control.check()?;
            }
            Err(e) => return Err(e),
        }
        Ok(receipt)
    }
}
