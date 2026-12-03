//! Explicit JSON response projection; persistent identity and retry inputs stay unchanged.
use crate::{Error, Request, control::Control};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::path::PathBuf;

mod review;
mod snapshot;
pub use review::ReviewOutput;

pub use crate::limits::responses::COMPACT_TARGET_BYTES;
pub const COMMANDS: &[&str] = &[
    "document.create",
    "document.edit",
    "session.create",
    "session.continue",
    "session.read",
    "session.apply",
    "session.apply_proposal",
    "session.receipt",
];

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    #[default]
    Full,
    Compact,
    ReceiptOnly,
}

fn take_mode(value: &mut Value) -> Result<Mode, Error> {
    let Some(object) = value.as_object_mut() else {
        return Ok(Mode::Full);
    };
    let Some(mode) = object.remove("response_mode") else {
        return Ok(if object.contains_key("snapshot_root") {
            Mode::Compact
        } else {
            Mode::Full
        });
    };
    let Some(command) = object
        .get("command")
        .and_then(Value::as_str)
        .filter(|c| COMMANDS.contains(c))
    else {
        return Err(Error::new(
            "INVALID_REQUEST",
            "Use response_mode on document.create, document.edit or a supported session command",
        ));
    };
    let receipt_lookup = command == "session.receipt";
    let choices = if receipt_lookup {
        "session.receipt response_mode must be full, compact or receipt_only"
    } else {
        "response_mode must be full or compact for this command"
    };
    let mode = serde_json::from_value(mode).map_err(|_| Error::new("INVALID_REQUEST", choices))?;
    if mode == Mode::ReceiptOnly && !receipt_lookup {
        return Err(Error::new("INVALID_REQUEST", choices));
    }
    Ok(mode)
}

pub(crate) fn describe(command: &str, schema: &mut Value) {
    if command == "session.dry_run" {
        schema["properties"]["review_output"] = ReviewOutput::schema();
    }
    if command == "session.receipt" {
        schema["properties"]["response_mode"] = json!({"type":"string","enum":["full","receipt_only","compact"],"default":"full","description":"Use receipt_only to return the original complete receipt object, including changes, without the artwork. Full also returns the historical document and current head. Compact returns references and summaries."});
    } else if snapshot::supports(command) {
        schema["properties"]["response_mode"] = json!({"type":"string","enum":["full","compact"],"description":"Compact saves the result and returns a hashed document_ref, summary and changes. Full returns the original result. Supplying snapshot_root selects compact by default."});
        schema["properties"]["snapshot_root"] = json!({"type":"string","description":"Existing directory for compact snapshot files. Defaults to .inkbolt/snapshots inside a workspace. Outside a workspace supply an absolute directory."});
    } else if COMMANDS.contains(&command) {
        schema["properties"]["response_mode"] = json!({"type":"string","enum":["full","compact"],"default":"full","description":"Compact returns pinned document/receipt references and summaries, omitting snapshot pixels, receipt changes and the snapshot list. Full preserves the original response. Presentation does not change durable retry identity."});
    }
}

fn target(request: &Request) -> Option<(PathBuf, String)> {
    match request {
        Request::SessionApplyProposal {
            session_root,
            proposal,
            ..
        } => Some((session_root.clone(), proposal.session_id.clone())),
        Request::SessionCreate {
            session_root,
            session_id,
            ..
        }
        | Request::SessionContinue {
            session_root,
            session_id,
            ..
        }
        | Request::SessionRead {
            session_root,
            session_id,
            ..
        }
        | Request::SessionApply {
            session_root,
            session_id,
            ..
        }
        | Request::SessionReceipt {
            session_root,
            session_id,
            ..
        } => Some((session_root.clone(), session_id.clone())),
        _ => None,
    }
}

fn document_summary(document: &Value) -> Value {
    json!({"id":document["id"],"kind":document["kind"],"width":document["width"],"height":document["height"],
            "item_count":document["items"].as_array().map_or(0, Vec::len),
            "asset_count":document["assets"].as_object().map_or(0, serde_json::Map::len),
            "font_count":document["fonts"].as_object().map_or(0, serde_json::Map::len)})
}

fn compact(result: Value, root: PathBuf, session_id: String) -> Value {
    let document = &result["document"];
    let mut summary = json!({"response_mode":"compact",
        "document_ref":{"session_root":root,"session_id":session_id,"revision":document["revision"]},
        "document_summary":document_summary(document),
        "omitted":["document"]});
    for key in [
        "session_id",
        "revision",
        "current_revision",
        "state_id",
        "current_state_id",
        "state_sha256",
        "resources",
        "undo_depth",
        "redo_depth",
        "replayed",
        "lineage",
    ] {
        if let Some(value) = result.get(key) {
            summary[key] = value.clone();
        }
    }
    if let Some(receipt) = result.get("receipt") {
        let mut reduced = receipt.clone();
        reduced.as_object_mut().unwrap().remove("changes");
        reduced["change_count"] = json!(receipt["changes"].as_array().map_or(0, Vec::len));
        summary["receipt_summary"] = reduced;
        summary["receipt_ref"] =
            json!({"session_root":root,"session_id":session_id,"request_id":receipt["request_id"]});
        summary["omitted"]
            .as_array_mut()
            .unwrap()
            .push(json!("receipt.changes"));
    }
    if let Some(snapshots) = result.get("snapshots").and_then(Value::as_array) {
        summary["snapshot_count"] = json!(snapshots.len());
        summary["omitted"]
            .as_array_mut()
            .unwrap()
            .push(json!("snapshots"));
    }
    summary
}

pub(crate) enum Output {
    Mode(Mode),
    Review(ReviewOutput),
    Snapshot(snapshot::Output),
}

impl Output {
    pub(crate) fn take(
        value: &mut Value,
        workspace: Option<&crate::workspace::Workspace>,
    ) -> Result<Self, Error> {
        let mode = take_mode(value)?;
        let output = snapshot::Output::take(value, mode, workspace)?;
        if let Some(review) = ReviewOutput::take(value, workspace)? {
            return Ok(Self::Review(review));
        }
        Ok(match output {
            Some(output) => Self::Snapshot(output),
            None => Self::Mode(mode),
        })
    }

    pub(crate) fn execute(self, request: Request, context: &Control) -> Result<Value, Error> {
        match self {
            Self::Snapshot(output) => output.publish(request, context),
            Self::Review(output) => output.publish(request, context),
            Self::Mode(mode) => execute(request, context, mode),
        }
    }
}

fn execute(request: Request, context: &Control, mode: Mode) -> Result<Value, Error> {
    let target = if mode == Mode::Compact {
        Some(target(&request).ok_or_else(|| {
            Error::new(
                "INVALID_REQUEST",
                "Compact mode requires a durable session result",
            )
        })?)
    } else {
        None
    };
    let mut result = crate::execute_controlled(request, context)?;
    if mode == Mode::ReceiptOnly {
        // The ordinary receipt lookup has verified the receipt and its historical state.
        return result
            .as_object_mut()
            .and_then(|object| object.remove("receipt"))
            .ok_or_else(|| Error::new("SESSION_CORRUPT", "Committed receipt is missing"));
    }
    // Projection cannot turn a committed success into a size-limit failure.
    Ok(match target {
        Some((root, session_id)) => compact(result, root, session_id),
        None => result,
    })
}
