mod doctor;
use inkbolt::{Error, MAX_REQUEST_BYTES, control::Control, workspace::Workspace};
use serde_json::{Value, json};
use std::{
    ffi::OsString,
    io::{Read, Write},
    path::Path,
};

fn read_request(reader: impl Read) -> Result<Value, Error> {
    let mut bytes = Vec::new();
    reader
        .take(MAX_REQUEST_BYTES + 1)
        .read_to_end(&mut bytes)
        .map_err(|_| Error::new("IO_ERROR", "Unable to read request"))?;
    inkbolt::request::decode(&bytes)
}

fn svg_command(args: &[OsString]) -> Result<Value, Error> {
    use sha2::{Digest, Sha256};
    let usage = || {
        Error::new(
            "INVALID_REQUEST",
            "Use svg SESSION (--from FILE.svg | --rev N) (--move NAME DX DY | --fill NAME RRGGBB) --out STEM. See --help.",
        )
    };
    let words: Vec<&str> = args
        .iter()
        .map(|s| s.to_str().ok_or_else(usage))
        .collect::<Result<_, _>>()?;
    let [session, input, value, change @ .., "--out", stem] = words.as_slice() else {
        return Err(usage());
    };
    let finite = |s: &str| {
        s.parse::<f64>()
            .ok()
            .filter(|x| x.is_finite())
            .ok_or_else(usage)
    };
    let edit = match change {
        ["--move", target, x, y] => json!({"target":target,"move_by":[finite(x)?,finite(y)?]}),
        ["--fill", target, color] => {
            let digits = color.strip_prefix('#').unwrap_or(color);
            if digits.len() != 6 || !digits.bytes().all(|b| b.is_ascii_hexdigit()) {
                return Err(usage());
            }
            let rgb = u32::from_str_radix(digits, 16).map_err(|_| usage())?;
            json!({"target":target,"fill":[rgb>>16,(rgb>>8)&255,rgb&255,255]})
        }
        _ => return Err(usage()),
    };
    let mut request = json!({"command":"svg.edit","session_id":session,"edits":[edit]});
    match *input {
        "--from" => request["source_path"] = json!(value),
        "--rev" => request["expected_revision"] = json!(value.parse::<u64>().map_err(|_| usage())?),
        _ => return Err(usage()),
    }
    // A re-delivery to another filename must reuse the original edit receipt.
    request["request_id"] = json!(format!("{:x}", Sha256::digest(request.to_string())));
    request["out"] = json!(stem);
    Ok(request)
}

fn run(args: &[OsString], workspace: Option<&Workspace>) -> Result<Value, Error> {
    let request = match args {
        [] => read_request(std::io::stdin().lock())?,
        [verb, tail @ ..] if verb == "svg" && !tail.is_empty() => svg_command(tail)?,
        [arg] if arg == "doctor" => return doctor::report(workspace),
        [arg] if arg == "--version" => {
            return Ok(json!({"name":env!("CARGO_PKG_NAME"), "version":env!("CARGO_PKG_VERSION")}));
        }
        [arg] if arg == "--help" || arg == "-h" => {
            return Ok(json!({
                "cli":["inkbolt svg poster --from drawing.svg --move logo 8 -2 --out shifted",
                       "inkbolt svg poster --rev 1 --fill logo FF8800 --out orange"],
                "usage":[
                    "inkbolt [--workspace ABSOLUTE_DIRECTORY] < request.json",
                    "inkbolt [--workspace ABSOLUTE_DIRECTORY] request.json",
                    "inkbolt [--workspace ABSOLUTE_DIRECTORY] capabilities|schema|implementation.status|doctor",
                    "inkbolt [--workspace ABSOLUTE_DIRECTORY] mcp [--tools edit|essentials|core|full]",
                    "inkbolt [--workspace ABSOLUTE_DIRECTORY] --help|-h|--version"
                ],
                "requests":"One JSON request on stdin or in one UTF-8 request file. No arguments reads stdin.",
                "svg_edit":{"usage":"Use svg SESSION as above or pipe JSON. Defaults to the current directory. A single command finds a title or id, saves editable history and verifies both STEM.svg and STEM.png. --move uses canvas pixels, --fill uses RGB hex. JSON fill uses RGBA bytes.",
                    "request":inkbolt::svg_edit::example(),
                    "revise":{"command":"svg.edit","session_id":"poster","expected_revision":1,"request_id":"tint","edits":[{"target":"badge","fill":[255,128,0,255]}],"out":"tinted"},
                    "history":"Import saves revision 0. The first edit saves revision 1. For a new edit supply the saved revision, new request_id and fresh out stem. Retry unchanged. Each call reopens both revisions, checks untargeted items and verifies both file hashes."},
                "workspace":"Optional existing absolute directory; selects default stores and resolves request paths within it.",
                "workspace_defaults":inkbolt::workspace::default_paths(),
                "responses":{"success":"One JSON line with ok:true and result; exit code 0.",
                    "failure":"One JSON line with ok:false and error containing code and message; exit code 1.",
                    "result_only":"Add --result-only before the command or request file to emit only the successful result. Errors go to stderr as JSON with exit code 1. Accepts stdin and can be combined with --workspace.",
                    "saved_receipt":{"command":"session.receipt","session_id":"YOUR_SESSION","request_id":"YOUR_REQUEST","response_mode":"receipt_only"},
                    "mcp":"MCP stdio. Use --tools edit for named SVG changes and history, essentials or core for broader editing."},
                "discovery":"svg SESSION edits and checks files in one command. It reopens history, counts SVG elements and decodes small PNGs. See verified in the result. Other tasks use schema.lookup with operation.fields or command.fields.",
                "examples":[
                    {"command":"schema.lookup","name":"svg.edit"},
                    {"command":"schema.lookup","name":"vector.quickstart"},
                    {"command":"schema.lookup","name":"svg.quickstart"},
                    {"command":"schema.lookup","name":"page.quickstart"},
                    {"command":"schema.lookup","name":"image.quickstart"},
                    {"command":"schema.lookup","name":"screen.quickstart"},
                    {"command":"schema.lookup","name":"handoff.quickstart"},
                    {"command":"schema.lookup","name":"index"},
                    {"command":"schema.lookup","name":"command.fields","select":"session"},
                    {"command":"schema.lookup","name":"document.create"},
                    {"command":"schema.lookup","name":"operation","select":"reorder"},
                    {"command":"schema.lookup","name":"operation","select":"text"},
                    {"command":"schema.lookup","name":"font.import"},
                    {"command":"document.create","id":"example","kind":"vector","width":32,"height":32}
                ]
            }));
        }
        [arg] if arg == "capabilities" || arg == "schema" || arg == "implementation.status" => {
            json!({"command":arg.to_str().unwrap()})
        }
        [path] => {
            let path = match workspace {
                Some(w) => w.resolve(Path::new(path))?,
                None => path.into(),
            };
            let file = std::fs::File::open(path)
                .map_err(|_| Error::new("IO_ERROR", "Unable to open request file"))?;
            read_request(file)?
        }
        _ => {
            return Err(Error::new(
                "INVALID_REQUEST",
                "Use --help for CLI usage, JSON examples and focused schema discovery",
            ));
        }
    };
    // Apply local defaults only to a rootless SVG edit. Explicit roots and
    // all other commands retain their existing resolution and validation.
    let current;
    let workspace = if workspace.is_none()
        && request["command"] == "svg.edit"
        && ["session_root", "receipt_root", "output_root"]
            .iter()
            .all(|k| request.get(*k).is_none())
    {
        let cwd = std::env::current_dir()
            .map_err(|_| Error::new("IO_ERROR", "Use --workspace with an existing directory"))?;
        current = Workspace::open(&cwd)?;
        Some(&current)
    } else {
        workspace
    };
    inkbolt::request::execute(request, workspace, &Control::default())
}

fn start(result_only: &mut bool) -> Result<Option<Value>, Error> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let mut args = args.as_slice();
    let mut root = None;
    while let Some((flag, rest)) = args.split_first() {
        if flag == "--result-only" {
            if *result_only {
                return Err(Error::new(
                    "INVALID_REQUEST",
                    "Duplicate --result-only option",
                ));
            }
            *result_only = true;
            args = rest;
        } else if flag == "--workspace" {
            if root.is_some() {
                return Err(Error::new(
                    "INVALID_REQUEST",
                    "Duplicate --workspace option",
                ));
            }
            let (path, tail) = rest.split_first().ok_or_else(|| {
                Error::new(
                    "INVALID_REQUEST",
                    "--workspace requires an existing absolute directory",
                )
            })?;
            root = Some(Path::new(path));
            args = tail;
        } else {
            break;
        }
    }
    inkbolt::jobs::configure_cli_executable(
        std::env::current_exe().map_err(|_| {
            Error::new("IO_ERROR", "Unable to locate the current engine executable")
        })?,
    );
    let native_entry = root.is_none() && !*result_only;
    match args {
        [flag, root, generation] if native_entry && flag == "--job-worker" => {
            let generation = generation
                .to_str()
                .and_then(|s| s.parse().ok())
                .ok_or_else(|| Error::new("INVALID_REQUEST", "Invalid worker generation"))?;
            inkbolt::job_process::await_start(std::io::stdin().lock())?;
            inkbolt::jobs::run_worker(Path::new(root), generation)?;
            return Ok(None);
        }
        [flag, root, id, attempt] if native_entry && flag == "--job-run" => {
            let id = id
                .to_str()
                .ok_or_else(|| Error::new("INVALID_REQUEST", "Invalid job ID"))?;
            let attempt = attempt
                .to_str()
                .and_then(|s| s.parse().ok())
                .ok_or_else(|| Error::new("INVALID_REQUEST", "Invalid attempt number"))?;
            inkbolt::job_process::await_start(std::io::stdin().lock())?;
            inkbolt::jobs::run_attempt(Path::new(root), id, attempt)?;
            return Ok(None);
        }
        _ => {}
    }
    let workspace = root.map(Workspace::open).transpose()?;
    let edit =
        matches!(args, [arg, flag, mode] if arg == "mcp" && flag == "--tools" && mode == "edit");
    let mode = match args {
        _ if edit => Some(inkbolt::mcp::CatalogMode::Essentials),
        [arg] if arg == "mcp" => Some(inkbolt::mcp::CatalogMode::Full),
        [arg, flag, mode] if arg == "mcp" && flag == "--tools" && mode == "full" => {
            Some(inkbolt::mcp::CatalogMode::Full)
        }
        [arg, flag, mode] if arg == "mcp" && flag == "--tools" && mode == "core" => {
            Some(inkbolt::mcp::CatalogMode::Core)
        }
        [arg, flag, mode] if arg == "mcp" && flag == "--tools" && mode == "essentials" => {
            Some(inkbolt::mcp::CatalogMode::Essentials)
        }
        _ => None,
    };
    if let Some(mode) = mode {
        if *result_only {
            return Err(Error::new(
                "INVALID_REQUEST",
                "--result-only applies to CLI requests. MCP uses its own response format.",
            ));
        }
        // Do not emit a CLI envelope after a protocol I/O failure.
        let result = if edit {
            inkbolt::mcp::run_edit_catalog(workspace)
        } else {
            inkbolt::mcp::run_in_workspace(mode, workspace)
        };
        if result.is_err() {
            std::process::exit(1);
        }
        return Ok(None);
    }
    run(args, workspace.as_ref()).map(Some)
}

fn main() -> std::process::ExitCode {
    let mut result_only = false;
    let (value, code) = match start(&mut result_only) {
        Ok(None) => return std::process::ExitCode::SUCCESS,
        Ok(Some(result)) if result_only => (result, 0),
        Ok(Some(result)) => (json!({"ok": true, "result": result}), 0),
        Err(error) => (json!({"ok": false, "error": error}), 1),
    };
    let written = if result_only && code != 0 {
        writeln!(std::io::stderr().lock(), "{value}")
    } else {
        writeln!(std::io::stdout().lock(), "{value}")
    };
    if written.is_err() {
        return std::process::ExitCode::FAILURE;
    }
    std::process::ExitCode::from(code)
}
