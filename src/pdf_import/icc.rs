//! Retain calibrated PDF operands and the profile that gives them meaning.
use super::*;
use crate::profiles::{
    self, Intent,
    device::{Endpoint, Space},
};
use crate::swatches::{Definition, Process, Swatch};
use base64::{Engine, engine::general_purpose::STANDARD};
use std::rc::Rc;

pub(super) struct ProfileSpace {
    pub space: Space,
    digest: String,
    encoded: String,
}

pub(super) struct Profiles {
    streams: BTreeMap<Id, Rc<ProfileSpace>>,
    // The native document stores profile bytes in each distinct managed
    // declaration. Bound that expansion before cloning the encoded stream.
    snapshot_remaining: usize,
}

impl Profiles {
    pub fn new(snapshot_bytes: usize) -> Self {
        Self {
            streams: BTreeMap::new(),
            snapshot_remaining: snapshot_bytes,
        }
    }

    pub fn read(
        &mut self,
        pdf: &Container,
        parts: &[Value],
        remaining: &mut usize,
        control: &Control,
    ) -> Result<Rc<ProfileSpace>, Error> {
        let [_, source] = parts else {
            return Err(invalid("Expected ICCBased and a PDF profile stream"));
        };
        let id = reference(source)?;
        if let Some(existing) = self.streams.get(&id) {
            return Ok(existing.clone());
        }
        let dict = pdf.stream_dict(id)?;
        allowed(
            dict,
            &[
                b"N",
                b"Alternate",
                b"Range",
                b"Length",
                b"Filter",
                b"DecodeParms",
                b"Metadata",
            ],
        )?;
        let (space, alternate, cap): (_, &[u8], _) =
            match pdf.resolve(field(dict, b"N")?)?.integer()? {
                1 => (Space::Gray, b"DeviceGray", profiles::MAX_PROFILE_BYTES),
                3 => (Space::Rgb, b"DeviceRGB", profiles::MAX_PROFILE_BYTES),
                4 => (
                    Space::Cmyk,
                    b"DeviceCMYK",
                    profiles::cmyk::MAX_PROFILE_BYTES,
                ),
                _ => {
                    return Err(unsupported(
                        "PDF ICCBased requires one, three or four components",
                    ));
                }
            };
        if let Some(v) = dict.get(b"Alternate".as_slice())
            && !pdf.resolve(v)?.named(alternate)
        {
            return Err(unsupported(
                "PDF ICCBased alternate must match its device component space",
            ));
        }
        if let Some(v) = dict.get(b"Range".as_slice()) {
            let Value::Array(nums) = pdf.resolve(v)? else {
                return Err(invalid("Expected a PDF ICCBased range array"));
            };
            if nums.len() != 2 * space.channels() {
                return Err(invalid("PDF ICCBased range length does not match N"));
            }
            for (index, value) in nums.iter().enumerate() {
                if number(pdf.resolve(value)?)? != (index % 2) as f64 {
                    return Err(unsupported(
                        "Editable PDF profile components require unit ranges",
                    ));
                }
            }
        }
        let bytes = filters::stream(pdf, id, cap, remaining, control)?;
        *remaining -= bytes.len();
        space.validate_profile(&bytes)?;
        let profile = Rc::new(ProfileSpace {
            space,
            digest: crate::assets::sha256(&bytes),
            encoded: STANDARD.encode(bytes),
        });
        self.streams.insert(id, profile.clone());
        Ok(profile)
    }

    pub fn swatch(
        &mut self,
        source: &ProfileSpace,
        values: [f64; 4],
        intent: Intent,
        pdf_black_point: crate::swatches::PdfBlackPoint,
        table: &mut print::Swatches,
    ) -> Result<String, Error> {
        let values = &values[..source.space.channels()];
        let components: Vec<_> = values
            .iter()
            .map(|&v| if v == 0. { 0. } else { v })
            .collect();
        let key = serde_json::to_vec(&(&source.digest, &components, intent, pdf_black_point))
            .expect("finite PDF color components");
        let id = format!("pdf-icc-{}", crate::assets::sha256(&key));
        if !table.contains_key(&id) {
            if table.len() >= crate::swatches::MAX_SWATCHES {
                return Err(limit("PDF paint exceeds the named swatch limit"));
            }
            self.snapshot_remaining = self
                .snapshot_remaining
                .checked_sub(source.encoded.len())
                .ok_or_else(|| {
                    limit("PDF profile declarations exceed the editable snapshot budget")
                })?;
            let encoding = Endpoint {
                space: source.space,
                profile: Some(profiles::Profile::Icc {
                    data: source.encoded.clone(),
                }),
                untagged: Default::default(),
            };
            profiles::device::validate_value(&encoding, intent, &components)?;
            table.insert(
                id.clone(),
                Swatch {
                    name: "Profiled process color".into(),
                    pdf_colorant: None,
                    definition: Definition::Process {
                        color: Process::Device {
                            encoding,
                            components,
                            intent,
                            pdf_black_point,
                        },
                    },
                },
            );
        }
        Ok(id)
    }
}

pub(super) fn intent(v: &[u8]) -> Result<Intent, Error> {
    Ok(match v {
        b"RelativeColorimetric" => Intent::RelativeColorimetric,
        b"AbsoluteColorimetric" => Intent::AbsoluteColorimetric,
        b"Perceptual" => Intent::Perceptual,
        b"Saturation" => Intent::Saturation,
        _ => return Err(unsupported("Unsupported PDF rendering intent")),
    })
}
