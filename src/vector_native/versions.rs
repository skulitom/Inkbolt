use super::{Error, invalid, unsupported};
use serde_json::{Value, json};

pub(super) const VERIFIED_CREATOR: usize = 30;

#[derive(Clone, Copy, Debug, Default, serde::Deserialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum VersionPolicy {
    #[default]
    Verified,
    /// Read recognized artwork from an older creator using the same file format.
    AllowOlderCreator,
}

pub(super) fn version_error(field: &str, declared: Value, supported: Value) -> Error {
    let mut error = unsupported("The declared native vector version has not been verified");
    error.details = Some(Box::new(json!({
        "reason":"unverified_vector_version", "field":field,
        "declared":declared, "supported":supported
    })));
    error
}

impl VersionPolicy {
    pub(super) fn check(self, creator: usize) -> Result<(), Error> {
        let older = (1..VERIFIED_CREATOR).contains(&creator);
        if creator == VERIFIED_CREATOR || (older && matches!(self, Self::AllowOlderCreator)) {
            return Ok(());
        }
        let mut error = version_error("creator_version", json!(creator), json!(VERIFIED_CREATOR));
        if older && let Some(details) = &mut error.details {
            details["retry_with"] = json!({"version_policy":"allow_older_creator"});
        }
        Err(error)
    }
}

fn field<'a>(header: &'a [u8], prefix: &[u8]) -> Result<&'a [u8], Error> {
    let mut matches = header
        .split(|b| matches!(b, b'\r' | b'\n'))
        .take_while(|line| *line != b"%%BeginProlog")
        .filter_map(|line| line.strip_prefix(prefix));
    match (matches.next(), matches.next()) {
        (Some(value), None) => Ok(value.trim_ascii()),
        _ => Err(invalid("Missing or duplicate editable text version")),
    }
}

fn component(number: &[u8]) -> Result<usize, Error> {
    if number.is_empty()
        || (number.len() > 1 && number[0] == b'0')
        || !number.iter().all(u8::is_ascii_digit)
    {
        return Err(invalid("Invalid numeric native version declaration"));
    }
    std::str::from_utf8(number)
        .ok()
        .and_then(|text| text.parse().ok())
        .ok_or_else(|| invalid("Native version number exceeds the supported range"))
}

pub(super) fn text_creator(data: &[u8]) -> Result<usize, Error> {
    let version = field(data, b"%AI5_FileFormat ")?;
    if version != b"14.0" {
        let dot = version
            .iter()
            .position(|b| *b == b'.')
            .ok_or_else(|| invalid("Invalid native file format version"))?;
        let (major, minor) = (&version[..dot], &version[dot + 1..]);
        let declared = format!("{}.{}", component(major)?, component(minor)?);
        return Err(version_error("file_format", json!(declared), json!("14.0")));
    }
    let creator = field(data, b"%%AI8_CreatorVersion:")?;
    let mut parts = creator.split(|b| *b == b'.');
    let major = component(parts.next().unwrap_or_default())?;
    if parts.any(|part| part.is_empty() || !part.iter().all(u8::is_ascii_digit)) {
        return Err(invalid("Invalid numeric native creator version"));
    }
    Ok(major)
}
