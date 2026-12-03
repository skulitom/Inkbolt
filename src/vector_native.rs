//! Original editable-vector container and source interpretation.
mod artwork;
mod boards;
mod names;
pub(crate) mod pdf_read;
mod tokens;
mod versions;
pub use versions::VersionPolicy;
use versions::{VERIFIED_CREATOR, version_error};
mod write;
pub use crate::limits::vector_native::MAX_BLOCKS;
pub use crate::limits::vector_native::MAX_DECODED_BYTES;
pub use crate::limits::vector_native::MAX_SOURCE_BYTES;
use crate::{Error, control::Control};
use std::io::Read;
pub use write::export;
#[derive(Debug, serde::Deserialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum ColorPolicy {
    EncodedSrgb,
}
pub fn import(
    id: String,
    source_path: &std::path::Path,
    color_policy: ColorPolicy,
    profile: crate::model::ResourceProfile,
    control: &Control,
) -> Result<serde_json::Value, Error> {
    import_with_version_policy(
        id,
        source_path,
        color_policy,
        profile,
        VersionPolicy::Verified,
        control,
    )
}
pub fn import_with_version_policy(
    id: String,
    source_path: &std::path::Path,
    _color_policy: ColorPolicy,
    profile: crate::model::ResourceProfile,
    version_policy: VersionPolicy,
    control: &Control,
) -> Result<serde_json::Value, Error> {
    control.check()?;
    control.check_path(source_path)?;
    if profile == crate::model::ResourceProfile::LargeRaster {
        return Err(Error::new(
            "INVALID_REQUEST",
            "Native vector import requires a vector resource profile",
        ));
    }
    let file = std::fs::File::open(source_path)
        .map_err(|e| Error::new("VECTOR_IO", format!("Cannot open vector source: {e}")))?;
    if !file
        .metadata()
        .map_err(|e| Error::new("VECTOR_IO", e.to_string()))?
        .is_file()
    {
        return Err(Error::new(
            "VECTOR_IO",
            "Vector source must be a regular file",
        ));
    }
    let mut bytes = Vec::new();
    file.take(MAX_SOURCE_BYTES as u64 + 1)
        .read_to_end(&mut bytes)
        .map_err(|e| Error::new("VECTOR_IO", e.to_string()))?;
    let decoded = decode_with_policy(&bytes, version_policy, control)?;
    let mut result = artwork::read(&decoded.data, id, profile, control)?;
    result["source"] = serde_json::json!({"sha256":crate::assets::sha256(&bytes),"bytes":bytes.len(),"decoded_sha256":crate::assets::sha256(&decoded.data),"decoded_bytes":decoded.data.len(),"preview_pages":decoded.pages,"blocks":decoded.blocks,"transport":decoded.transport,"container_version":if decoded.transport=="pdf_container"{Some(12)}else{None},"roundtrip_version":if decoded.transport=="pdf_container"{Some(24)}else{None},"creator_version":decoded.creator_version,"compression":if decoded.compressed{"zstandard"}else{"none"},"modified":false});
    result["color_policy"] = serde_json::json!("caller_declared_encoded_srgb");
    let mut losses = vec![
        "RGB numbers use the caller's explicit encoded-sRGB interpretation; source color profiles and application color-management settings are not imported.".to_owned(),
        "Unused setup resources, editor display settings and export preferences remain in the unchanged source file; no preview artwork is used.".to_owned(),
        "Native appearance is rendered by the engine; matching geometry does not establish identical external antialiasing or compositing quantization.".to_owned(),
        "Native delivery admits only its declared subset; complete native interoperability remains unfinished. Retain the source file and editable snapshot.".to_owned(),
    ];
    if decoded.creator_version != VERIFIED_CREATOR {
        result["source"]["version_status"] = serde_json::json!("older_creator_known_syntax");
        losses.push(format!(
                "Read recognized artwork from creator major {} using file format 14.0. Native delivery writes creator major {VERIFIED_CREATOR}. Older-creator rendering and version-specific settings have not been verified.",
                decoded.creator_version
        ));
    }
    result["losses"] = serde_json::json!(losses);
    control.check()?;
    Ok(result)
}
pub(crate) fn invalid(message: &str) -> Error {
    Error::new("INVALID_VECTOR_SOURCE", message)
}
pub(crate) fn unsupported(message: &str) -> Error {
    Error::new("UNSUPPORTED", message)
}
pub(crate) fn limit(message: &str) -> Error {
    Error::new("RESOURCE_LIMIT", message)
}

pub struct Decoded {
    pub transport: &'static str,
    pub data: Vec<u8>,
    pub pages: usize,
    pub blocks: usize,
    pub creator_version: usize,
    pub compressed: bool,
}
/// Validate framing before interpreting editable artwork. Preview streams are never interpreted.
pub fn decode(bytes: &[u8], control: &Control) -> Result<Decoded, Error> {
    decode_with_policy(bytes, VersionPolicy::Verified, control)
}

fn decode_with_policy(
    bytes: &[u8],
    version_policy: VersionPolicy,
    control: &Control,
) -> Result<Decoded, Error> {
    if bytes.len() > MAX_SOURCE_BYTES {
        return Err(limit(&format!(
            "Native vector source exceeds {} MiB",
            MAX_SOURCE_BYTES as f64 / 1_048_576.0
        )));
    }
    control.check()?;
    if bytes.starts_with(b"%!PS-") {
        let creator_version = versions::text_creator(bytes)?;
        version_policy.check(creator_version)?;
        return Ok(Decoded {
            transport: "editable_text",
            data: bytes.to_vec(),
            pages: 0,
            blocks: 1,
            creator_version,
            compressed: false,
        });
    }
    let pdf = pdf_read::Container::read(bytes, control)?;
    let (container, pages) = pdf.editable()?;
    let number = |key: &[u8]| pdf.resolve(pdf_read::field(container, key)?)?.integer();
    for (key, field, expected) in [
        (b"ContainerVersion".as_slice(), "container_version", 12),
        (b"RoundtripVersion".as_slice(), "roundtrip_version", 24),
    ] {
        let declared = number(key)?;
        if declared != expected {
            return Err(version_error(field, declared.into(), expected.into()));
        }
    }
    let creator_version = number(b"CreatorVersion")?;
    version_policy.check(creator_version)?;
    let blocks = match container.get(b"NumBlock".as_slice()) {
        Some(value) => pdf.resolve(value)?.integer()?,
        None => 1,
    };
    if !(1..=MAX_BLOCKS).contains(&blocks) {
        return Err(limit("Native vector block count exceeds budget"));
    }
    let compressed = match container.get(b"RoundtripStreamType".as_slice()) {
        Some(v) if pdf.resolve(v)?.integer()? == 2 => true,
        None => false,
        _ => return Err(unsupported("Unsupported native vector compression kind")),
    };
    let mut known: std::collections::BTreeSet<Vec<u8>> = [
        b"ContainerVersion".as_slice(),
        b"RoundtripVersion",
        b"CreatorVersion",
        b"NumBlock",
        b"AIMetaData",
        b"RoundtripStreamType",
    ]
    .iter()
    .map(|v| v.to_vec())
    .collect();
    let mut encoded = Vec::new();
    for n in 1..=blocks {
        control.check()?;
        let key = format!("AIPrivateData{n}").into_bytes();
        let part = pdf.stream(
            pdf_read::field(container, &key)?,
            MAX_SOURCE_BYTES - encoded.len(),
            control,
        )?;
        encoded.extend(part);
        known.insert(key);
    }
    if container.keys().any(|key| !known.contains(key)) {
        return Err(unsupported("Unknown editable-vector container field"));
    }
    let metadata = pdf.stream(
        pdf_read::field(container, b"AIMetaData")?,
        crate::limits::vector_native::MAX_METADATA_BYTES,
        control,
    )?;
    let data = if compressed {
        let source = encoded
            .strip_prefix(b"%AI24_ZStandard_Data")
            .ok_or_else(|| invalid("Invalid native compression prefix"))?;
        if !source.starts_with(&[0x28, 0xb5, 0x2f, 0xfd]) || source.len() < 5 {
            return Err(invalid("Expected one native compression frame"));
        }
        let mut decoder = ruzstd::decoding::StreamingDecoder::new_with_max_window_size(
            source,
            MAX_DECODED_BYTES as u64,
        )
        .map_err(|_| invalid("Invalid native compression frame"))?;
        let declared_size = (source[4] & 0xe0 != 0).then(|| decoder.decoder.content_size());
        if declared_size.is_some_and(|n| n > MAX_DECODED_BYTES as u64) {
            return Err(limit(&format!(
                "Declared native frame size exceeds {} MiB",
                MAX_DECODED_BYTES as f64 / 1_048_576.0
            )));
        }
        let mut data = Vec::new();
        let mut buffer = [0u8; 16384];
        loop {
            control.check()?;
            let n = decoder
                .read(&mut buffer)
                .map_err(|_| invalid("Invalid compressed native data"))?;
            if n == 0 {
                break;
            }
            if data.len() + n > MAX_DECODED_BYTES {
                return Err(limit(&format!(
                    "Decoded native vector exceeds {} MiB",
                    MAX_DECODED_BYTES as f64 / 1_048_576.0
                )));
            }
            data.extend_from_slice(&buffer[..n]);
        }
        if !decoder.decoder.is_finished() || declared_size.is_some_and(|n| n != data.len() as u64) {
            return Err(invalid("Native compression size or completion mismatch"));
        }
        if let Some(checksum) = decoder.decoder.get_checksum_from_data()
            && Some(checksum) != decoder.decoder.get_calculated_checksum()
        {
            return Err(invalid("Native compression checksum mismatch"));
        }
        if !decoder.into_inner().is_empty() {
            return Err(invalid("Trailing native compression frames or bytes"));
        }
        data
    } else {
        encoded
    };
    if !data.starts_with(b"%!PS-") || metadata.is_empty() || !data.starts_with(&metadata) {
        return Err(invalid(
            "Native editable stream and metadata header disagree",
        ));
    }
    let artwork_creator = versions::text_creator(&data)?;
    if artwork_creator != creator_version {
        let mut error =
            invalid("Container and editable artwork declare different creator versions");
        error.details = Some(Box::new(serde_json::json!({
            "reason":"inconsistent_creator_versions",
            "container_creator":creator_version, "artwork_creator":artwork_creator
        })));
        return Err(error);
    }
    control.check()?;
    Ok(Decoded {
        transport: "pdf_container",
        data,
        pages,
        blocks,
        creator_version,
        compressed,
    })
}
