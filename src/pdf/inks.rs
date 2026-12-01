//! Original native named-ink PDF operands and resource emission.
use super::*;
use crate::swatches::{Overprint, PdfBlackPoint, Process, Reference};

pub(super) fn pdf_name(value: &str) -> String {
    use std::fmt::Write;
    let mut result = String::from("/");
    for b in value.bytes() {
        if b.is_ascii_alphanumeric() || b"._-".contains(&b) {
            result.push(char::from(b));
        } else {
            write!(result, "#{b:02X}").expect("writing to a string");
        }
    }
    result
}

pub(super) fn device_space(
    writer: &mut Writer,
    encoding: &crate::profiles::device::Endpoint,
) -> Result<String, Error> {
    use crate::profiles::device::Space;
    if encoding.space == Space::Lab {
        return Ok("[/Lab << /WhitePoint [0.9642 1 0.8249] /Range [-128 127 -128 127] >>]".into());
    }
    let bytes = encoding.bytes()?;
    let hash = crate::assets::sha256(&bytes);
    let profile = if let Some(&id) = writer.device_profiles.get(&hash) {
        id
    } else {
        let (n, alternate) = match encoding.space {
            Space::Rgb => (3, "DeviceRGB"),
            Space::Gray => (1, "DeviceGray"),
            Space::Cmyk => (4, "DeviceCMYK"),
            Space::Lab => unreachable!(),
        };
        let id = writer.stream(&format!("/N {n} /Alternate /{alternate}"), &bytes)?;
        writer.device_profiles.insert(hash, id);
        id
    };
    Ok(format!("[/ICCBased {profile} 0 R]"))
}
fn alternate(writer: &mut Writer, color: &Process) -> Result<(String, Vec<f64>, Vec<f64>), Error> {
    Ok(match color {
        Process::Device {
            encoding,
            components,
            ..
        } => {
            let space = device_space(writer, encoding)?;
            (space, encoding.white(), components.clone())
        }
        Process::Srgb { components } => ("/DeviceRGB".into(), vec![1.0; 3], components.to_vec()),
        // The declared gray is encoded-sRGB neutral, not an unspecified gray TRC.
        Process::Gray { component } => ("/DeviceRGB".into(), vec![1.0; 3], vec![*component; 3]),
        Process::Cmyk { components, .. } => {
            ("/DeviceCMYK".into(), vec![0.0; 4], components.to_vec())
        }
        Process::Lab { components, .. } => (
            "[/Lab << /WhitePoint [0.9642 1 0.8249] /Range [-128 127 -128 127] >>]".into(),
            vec![100.0, 0.0, 0.0],
            components.to_vec(),
        ),
    })
}

pub(crate) fn process_tint_program(mask: u8) -> String {
    // The alternate inserts a zero at each omitted CMYK component, from
    // the last component backwards so the supplied tints keep their order.
    let mut program = String::from("{ ");
    if mask == 0 {
        program.push_str("pop ");
    }
    for i in (0..4).rev() {
        if mask & (1 << i) == 0 {
            program.push_str("0 ");
            if i < 3 {
                program.push_str(&format!("{} 1 roll ", 4 - i));
            }
        }
    }
    program.push('}');
    program
}

/// Name the process plates explicitly inside knockout page forms. Converting
/// a DeviceCMYK paint into the group's color space can otherwise erase a spot
/// even when overprint is set. DeviceN addresses exactly the listed plates.
fn overprint_process(
    writer: &mut Writer,
    stream: &mut Stream,
    values: &[f64],
    policy: Overprint,
    tint: f64,
) -> Result<(), Error> {
    let mut mask = 0u8;
    let mut names = Vec::new();
    let mut tints = Vec::new();
    for (i, (&name, &v)) in ["/Cyan", "/Magenta", "/Yellow", "/Black"]
        .iter()
        .zip(values)
        .enumerate()
    {
        if policy.addresses_process(i, v) {
            mask |= 1 << i;
            names.push(name);
            tints.push(v);
        }
    }
    if mask == 0 {
        names.push("/None");
        tints.push(if policy == Overprint::NoColorants {
            tint
        } else {
            0.
        });
    }
    let space = if let Some(&id) = writer.process_overprint_spaces.get(&mask) {
        id
    } else {
        let program = process_tint_program(mask);
        let function = writer.stream(
            &format!(
                "/FunctionType 4 /Domain [{}] /Range [0 1 0 1 0 1 0 1]",
                vec!["0 1"; names.len()].join(" ")
            ),
            program.as_bytes(),
        )?;
        let id = writer.add(format!(
            "[/DeviceN [{}] /DeviceCMYK {function} 0 R]",
            names.join(" ")
        ))?;
        writer.process_overprint_spaces.insert(mask, id);
        id
    };
    stream.use_resource("ColorSpace", space, "cs");
    stream
        .content
        .push_str(&format!("{} scn\n", numbers(&tints)?));
    Ok(())
}

pub(super) fn profile_state(
    writer: &mut Writer,
    intent: crate::profiles::Intent,
    point: PdfBlackPoint,
) -> (&'static str, &'static str) {
    let intent = match intent {
        crate::profiles::Intent::RelativeColorimetric => " /RI /RelativeColorimetric",
        crate::profiles::Intent::AbsoluteColorimetric => " /RI /AbsoluteColorimetric",
        crate::profiles::Intent::Perceptual => " /RI /Perceptual",
        crate::profiles::Intent::Saturation => " /RI /Saturation",
    };
    writer.reader_black_point |= point != PdfBlackPoint::Off;
    writer.explicit_black_point |= point != PdfBlackPoint::Inherited;
    let black_point = match point {
        PdfBlackPoint::Inherited => "",
        PdfBlackPoint::ReaderDefault => " /UseBlackPtComp /Default",
        PdfBlackPoint::Off => " /UseBlackPtComp /OFF",
    };
    (intent, black_point)
}

pub(super) fn paint(
    writer: &mut Writer,
    stream: &mut Stream,
    reference: &Reference,
    opacity: f64,
    blend: BlendMode,
) -> Result<(), Error> {
    if !writer.native_inks {
        return Err(Error::new(
            "SWATCH_CONTEXT_REQUIRED",
            "Named ink operands require native-ink PDF mode",
        ));
    }
    let p = crate::swatches::native(&writer.swatches, reference)?;
    if writer.blend_space.is_some() && matches!(p.color, Process::Cmyk { .. }) {
        return Err(Error::new(
            "UNTAGGED_COLOR",
            "Calibrated RGB page delivery requires an explicit source profile for CMYK paint or spot alternates; assign the printing condition or use native process delivery",
        ));
    }
    if !p.overprint.is_knockout() && p.spot_id.is_none() && !matches!(p.color, Process::Cmyk { .. })
    {
        return Err(unsupported(
            "Process overprint requires explicit CMYK components; no implicit RGB/gray/Lab separation conversion is performed",
        ));
    }
    let overprint = !p.overprint.is_knockout();
    let opacity = p.opacity * opacity;
    let blend = writer.blend_state(blend, opacity)?;
    writer.page_requires_backdrop |= overprint;
    let mode = usize::from(p.overprint == Overprint::PreserveNonzero);
    let (intent, black_point) = match p.color {
        Process::Device {
            intent,
            pdf_black_point,
            ..
        } => {
            writer.profiled_paints += 1;
            profile_state(writer, intent, pdf_black_point)
        }
        _ => ("", ""),
    };
    let gs = writer.add(format!("<< /Type /ExtGState /ca {} /CA {} /BM /{blend} /SMask /None /OP {overprint} /op {overprint} /OPM {mode}{intent}{black_point} >>", number(opacity)?, number(opacity)?))?;
    // A reader can construct the color transform at cs. Retain that state
    // separately when the source changes rendering intent before painting.
    if let Some(policy) = reference.pdf_selection_policy {
        let (intent, point) = profile_state(writer, policy.intent, policy.pdf_black_point);
        let selection = writer.add(format!("<< /Type /ExtGState{intent}{point} >>"))?;
        stream.use_resource("ExtGState", selection, "gs");
    } else {
        stream.use_resource("ExtGState", gs, "gs");
    }
    let (space, white, components) = alternate(writer, &p.color)?;
    if let Some(id) = &p.spot_id {
        writer.page_has_spot_paint = true;
        let resource = if let Some(&resource) = writer.ink_spaces.get(id) {
            resource
        } else {
            let colorant = pdf_name(&writer.swatches[id].pdf_name(id));
            let function = writer.add(format!(
                "<< /FunctionType 2 /Domain [0 1] /C0 [{}] /C1 [{}] /N 1 >>",
                numbers(&white)?,
                numbers(&components)?
            ))?;
            let resource =
                writer.add(format!("[/Separation {colorant} {space} {function} 0 R]"))?;
            writer.ink_spaces.insert(id.clone(), resource);
            resource
        };
        stream.use_resource("ColorSpace", resource, "cs");
        stream
            .content
            .push_str(&format!("{} scn\n", number(p.tint)?));
    } else {
        let values = if p.tint == 1.0 {
            components
        } else if p.tint == 0.0 {
            white
        } else {
            white
                .iter()
                .zip(&components)
                .map(|(w, c)| w + p.tint * (c - w))
                .collect::<Vec<_>>()
        };
        match p.color {
            Process::Srgb { .. } | Process::Gray { .. } => stream
                .content
                .push_str(&format!("{} rg\n", numbers(&values)?)),
            Process::Cmyk { .. }
                if p.overprint.has_explicit_colorants()
                    || overprint && writer.form_depths.is_some() =>
            {
                overprint_process(writer, stream, &values, p.overprint, p.tint)?;
            }
            Process::Cmyk { .. } => stream
                .content
                .push_str(&format!("{} k\n", numbers(&values)?)),
            Process::Lab { .. } | Process::Device { .. } => {
                // A decimal operand one level below its palette byte can reverse
                // a color-dodge endpoint. Keep exact RGB bytes with their ICC base.
                let indexed = writer.blend_space.is_some()
                    && writer.page_uses_blends
                    && matches!(&p.color, Process::Device { encoding, .. } if encoding.space == crate::profiles::device::Space::Rgb)
                    && values
                        .iter()
                        .all(|&v| f64::from((v * 255.).round() as u8) / 255. == v);
                let space = if indexed {
                    let bytes = values
                        .iter()
                        .map(|v| (v * 255.).round() as u8)
                        .collect::<Vec<_>>();
                    format!("[/Indexed {space} 0 <{}>]", crate::render::hex(&bytes))
                } else {
                    space
                };
                let resource = writer.add(space)?;
                stream.use_resource("ColorSpace", resource, "cs");
                if reference.pdf_selection_policy.is_some() {
                    stream.use_resource("ExtGState", gs, "gs");
                }
                if indexed {
                    stream.content.push_str("0 scn\n");
                } else {
                    stream
                        .content
                        .push_str(&format!("{} scn\n", numbers(&values)?));
                }
            }
        }
    }
    Ok(())
}
