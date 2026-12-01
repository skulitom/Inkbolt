use super::*;
use crate::paint::{Paint, Precise};
use std::rc::Rc;

#[derive(Clone, PartialEq, Eq)]
pub(super) enum FillSpace {
    Gray,
    Rgb,
    Cmyk,
    ProcessPlates([bool; 4]),
    NoColorants,
    Registration,
    Spot(String),
    ProfiledSpot(String),
    Profile(Rc<icc::ProfileSpace>),
    Indexed(Rc<[[u8; 4]]>, Option<Rc<icc::ProfileSpace>>),
}

impl FillSpace {
    pub fn select(
        drawing: &mut drawing::Drawing,
        resources: &Dict,
        name: &[u8],
        default_rgb: Option<&Rc<icc::ProfileSpace>>,
    ) -> Result<Self, Error> {
        match name {
            b"DeviceGray" => return Ok(Self::Gray),
            b"DeviceRGB" => return Ok(Self::rgb(default_rgb)),
            b"DeviceCMYK" => return Ok(Self::Cmyk),
            b"Pattern" => {
                return Err(unsupported("Unsupported PDF fill color space"));
            }
            _ => {}
        }
        let pdf = drawing.pdf;
        let remaining = &mut drawing.remaining_bytes;
        let control = drawing.control;
        let value = pdf.resolve(drawing::resource(pdf, resources, b"ColorSpace", name)?)?;
        if value.named(b"DeviceGray") {
            return Ok(Self::Gray);
        }
        if value.named(b"DeviceRGB") {
            return Ok(Self::rgb(default_rgb));
        }
        if value.named(b"DeviceCMYK") {
            return Ok(Self::Cmyk);
        }
        if let Value::Array(parts) = value
            && let Some(family) = parts.first()
        {
            let family = pdf.resolve(family)?;
            if family.named(b"ICCBased") {
                return drawing
                    .profiles
                    .read(pdf, parts, remaining, control)
                    .map(Self::Profile);
            }
            if family.named(b"DeviceN") {
                return print::process_plates(drawing, parts);
            }
            if family.named(b"Separation") {
                return print::separation(drawing, parts, default_rgb);
            }
        }
        let palette = Palette::read(pdf, value)?;
        let (components, profile) = if let Value::Array(parts) = palette.base
            && let Some(family) = parts.first()
            && pdf.resolve(family)?.named(b"ICCBased")
        {
            let profile = drawing.profiles.read(pdf, parts, remaining, control)?;
            (profile.space.channels(), Some(profile))
        } else {
            let channels = palette.device_channels()?;
            (channels, default_rgb.filter(|_| channels == 3).cloned())
        };
        Ok(Self::Indexed(
            palette.entries(pdf, components, remaining, control)?.into(),
            profile,
        ))
    }

    pub fn rgb(default: Option<&Rc<icc::ProfileSpace>>) -> Self {
        default.cloned().map_or(Self::Rgb, Self::Profile)
    }

    pub fn initial(&self) -> [f64; 4] {
        match self {
            Self::Spot(_) | Self::ProfiledSpot(_) | Self::Registration | Self::NoColorants => {
                [1., 0., 0., 0.]
            }
            Self::ProcessPlates(_) => [1.; 4],
            Self::Cmyk => [0., 0., 0., 1.],
            _ => [0.; 4],
        }
    }

    pub fn components(&self) -> usize {
        match self {
            Self::ProcessPlates(plates) => plates.iter().filter(|p| **p).count(),
            Self::Cmyk => 4,
            Self::Rgb => 3,
            Self::Profile(p) => p.space.channels(),
            _ => 1,
        }
    }

    pub fn paint(
        &self,
        values: [f64; 4],
        alpha: f64,
        swatches: &mut print::Swatches,
        profiles: &mut icc::Profiles,
        policy: crate::swatches::ProfilePolicy,
    ) -> Result<Paint, Error> {
        let [a, b, c, _] = values;
        let named = |swatch, tint, profile_policy| {
            Paint::Named(crate::swatches::Reference {
                swatch,
                tint,
                opacity: alpha,
                overprint: Default::default(),
                profile_policy,
                pdf_selection_policy: None,
            })
        };
        let [r, g, b] = match self {
            Self::Registration => {
                if alpha != 1. {
                    return Err(unsupported("PDF registration fills require opaque ink"));
                }
                return Ok(Paint::Registration(crate::paint::Registration {
                    registration: a,
                }));
            }
            Self::Profile(p) => {
                return Ok(named(
                    profiles.swatch(p, values, policy, swatches)?,
                    1.,
                    None,
                ));
            }
            Self::NoColorants => {
                return Ok(named(
                    crate::swatches::import_process_cmyk(swatches, "pdf", [0.; 4])?,
                    a,
                    None,
                ));
            }
            Self::ProcessPlates(plates) => {
                let mut tints = values.into_iter();
                let cmyk = plates.map(|selected| {
                    if selected {
                        tints.next().expect("process tint")
                    } else {
                        0.
                    }
                });
                return Ok(named(
                    crate::swatches::import_process_cmyk(swatches, "pdf", cmyk)?,
                    1.,
                    None,
                ));
            }
            Self::Cmyk => {
                return Ok(named(
                    crate::swatches::import_process_cmyk(swatches, "pdf", values)?,
                    1.,
                    None,
                ));
            }
            Self::Spot(id) => return Ok(named(id.clone(), a, None)),
            Self::ProfiledSpot(id) => {
                return Ok(named(
                    id.clone(),
                    a,
                    profiles.spot_policy(id, policy, swatches)?,
                ));
            }
            Self::Gray => [a; 3],
            Self::Rgb => [a, b, c],
            Self::Indexed(table, profile) => {
                let components = table[a.round().clamp(0., (table.len() - 1) as f64) as usize]
                    .map(|v| f64::from(v) / 255.);
                if let Some(p) = profile {
                    return Ok(named(
                        profiles.swatch(p, components, policy, swatches)?,
                        1.,
                        None,
                    ));
                }
                let [r, g, b, _] = components;
                [r, g, b]
            }
        };
        let rgba = [r, g, b, alpha];
        let bytes = rgba.map(|v| (v * 255.).round() as u8);
        Ok(if bytes.map(|v| f64::from(v) / 255.) == rgba {
            Paint::Solid(bytes)
        } else {
            Paint::Precise(Precise { rgba })
        })
    }
}

/// Which admitted sample spaces take their components from device RGB?
pub(super) fn rgb_samples(pdf: &Container, space: &Value) -> Result<bool, Error> {
    let space = pdf.resolve(space)?;
    if let Value::Array(parts) = space
        && let [family, base, _, _] = parts.as_slice()
        && pdf.resolve(family)?.named(b"Indexed")
    {
        return Ok(pdf.resolve(base)?.named(b"DeviceRGB"));
    }
    Ok(space.named(b"DeviceRGB"))
}

pub(super) struct Palette<'a> {
    base: &'a Value,
    high: usize,
    lookup: &'a Value,
}

impl<'a> Palette<'a> {
    pub fn read(pdf: &'a Container, value: &'a Value) -> Result<Self, Error> {
        let Value::Array(parts) = value else {
            return Err(unsupported("Unsupported PDF color space"));
        };
        let [family, base, high, lookup] = parts.as_slice() else {
            return Err(unsupported("Expected an Indexed PDF color space"));
        };
        if !pdf.resolve(family)?.named(b"Indexed") {
            return Err(unsupported("Unsupported PDF color space"));
        }
        let high = pdf.resolve(high)?.integer()?;
        if high > 255 {
            return Err(invalid("PDF palette index exceeds 255"));
        }
        Ok(Self {
            base: pdf.resolve(base)?,
            high,
            lookup,
        })
    }

    pub fn device_channels(&self) -> Result<usize, Error> {
        if self.base.named(b"DeviceRGB") {
            Ok(3)
        } else if self.base.named(b"DeviceGray") {
            Ok(1)
        } else {
            Err(unsupported(
                "Indexed PDF colors require a supported base color space",
            ))
        }
    }

    pub fn entries(
        &self,
        pdf: &Container,
        components: usize,
        remaining: &mut usize,
        control: &Control,
    ) -> Result<Vec<[u8; 4]>, Error> {
        let lookup = self.lookup;
        let expected = (self.high + 1) * components;
        if expected > *remaining {
            return Err(limit("PDF palette exceeds decoded byte budget"));
        }
        let stream;
        let bytes = if matches!(lookup, Value::Ref(id) if pdf.stream_dict(*id).is_ok()) {
            stream = filters::stream(pdf, reference(lookup)?, expected, remaining, control)?;
            stream.as_slice()
        } else if let Value::Bytes(bytes) = pdf.resolve(lookup)? {
            bytes.as_slice()
        } else {
            return Err(invalid("Expected a PDF palette string or stream"));
        };
        if bytes.len() != expected {
            return Err(invalid("PDF palette length differs from its declared size"));
        }
        *remaining -= expected;
        Ok(bytes
            .chunks_exact(components)
            .map(|c| match c {
                [g] => [*g, *g, *g, 0],
                [r, g, b] => [*r, *g, *b, 0],
                [c, m, y, k] => [*c, *m, *y, *k],
                _ => unreachable!("PDF palette bases use one, three or four channels"),
            })
            .collect())
    }
}
