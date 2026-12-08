//! Process plate selections and named spot paints with linear tint ramps.
use super::*;
use crate::swatches::{Definition, Process, Swatch};

pub(super) type Swatches = BTreeMap<String, Swatch>;

fn declare(swatches: &mut Swatches, id: &str, swatch: Swatch) -> Result<(), Error> {
    if let Some(old) = swatches.get(id) {
        if old != &swatch {
            return Err(unsupported(
                "Conflicting alternate colors for one PDF plate",
            ));
        }
    } else {
        if swatches.len() >= crate::swatches::MAX_SWATCHES {
            return Err(limit("PDF paint exceeds the named swatch limit"));
        }
        swatches.insert(id.to_owned(), swatch);
    }
    Ok(())
}

fn cmyk(components: [f64; 4]) -> Process {
    Process::Cmyk {
        components,
        preview_srgb: None,
    }
}

pub(super) fn spot_id(plate: &str) -> String {
    format!("pdf-spot-{}", crate::assets::sha256(plate.as_bytes()))
}

/// Admit a process-only DeviceN when its alternate copies the named inputs
/// into the matching CMYK positions and fills the missing channels with zero.
pub(super) fn process_plates(
    drawing: &mut drawing::Drawing,
    parts: &[Value],
) -> Result<color::FillSpace, Error> {
    let pdf = drawing.pdf;
    let [_, names, alternate, function] = parts else {
        return Err(unsupported(
            "PDF process DeviceN requires colorants, a CMYK alternate and a tint projection",
        ));
    };
    let Value::Array(names) = pdf.resolve(names)? else {
        return Err(invalid("Expected PDF DeviceN colorant names"));
    };
    if !pdf.resolve(alternate)?.named(b"DeviceCMYK") || !(1..=4).contains(&names.len()) {
        return Err(unsupported(
            "PDF DeviceN requires one to four process colorants and a DeviceCMYK alternate",
        ));
    }
    let mut plates = [false; 4];
    let mut next = 0;
    for v in names {
        let v = pdf.resolve(v)?;
        if names.len() == 1 && v.named(b"None") {
            break;
        }
        let i = [b"Cyan".as_slice(), b"Magenta", b"Yellow", b"Black"]
            .iter()
            .position(|name| v.named(name))
            .filter(|&i| i >= next)
            .ok_or_else(|| {
                unsupported("PDF DeviceN colorants must be a unique ordered CMYK subset")
            })?;
        plates[i] = true;
        next = i + 1;
    }
    let (id, f) = if let Value::Ref(id) = function
        && let Ok(f) = pdf.stream_dict(*id)
    {
        (*id, f)
    } else {
        pdf.resolve(function)?.dict()?;
        return Err(unsupported("PDF DeviceN requires a calculator stream"));
    };
    if !matches!(pdf.resolve(field(f, b"FunctionType")?)?, Value::Integer(4)) {
        return Err(unsupported(
            "PDF DeviceN requires a supported calculator tint projection",
        ));
    }
    allowed(
        f,
        &[
            b"FunctionType",
            b"Domain",
            b"Range",
            b"Length",
            b"Filter",
            b"DecodeParms",
        ],
    )?;
    let Value::Array(domain) = pdf.resolve(field(f, b"Domain")?)? else {
        return Err(invalid("Expected PDF DeviceN tint domain"));
    };
    if domain.len() != 2 * names.len()
        || numbers::<8>(pdf, field(f, b"Range")?)? != [0., 1., 0., 1., 0., 1., 0., 1.]
    {
        return Err(unsupported(
            "PDF DeviceN requires a unit CMYK tint projection",
        ));
    }
    for (i, v) in domain.iter().enumerate() {
        if number(pdf.resolve(v)?)? != (i % 2) as f64 {
            return Err(unsupported(
                "PDF DeviceN tint inputs require unit intervals",
            ));
        }
    }
    let bytes = filters::stream(
        pdf,
        id,
        bounds::MAX_TINT_FUNCTION_BYTES,
        &mut drawing.remaining_bytes,
        drawing.control,
    )?;
    drawing.remaining_bytes -= bytes.len();
    let fail = || unsupported("Unsupported PDF DeviceN tint projection");
    let white = ['\0', '\t', '\n', '\x0c', '\r', ' '];
    let body = std::str::from_utf8(&bytes)
        .map_err(|_| fail())?
        .trim_matches(white)
        .strip_prefix('{')
        .and_then(|v| v.strip_suffix('}'))
        .ok_or_else(fail)?;
    let mask = plates
        .iter()
        .enumerate()
        .fold(0, |mask, (i, &p)| mask | (u8::from(p) << i));
    let expected = crate::pdf::process_tint_program(mask);
    if !body
        .split(white)
        .filter(|t| !t.is_empty())
        .eq(expected.trim_matches(['{', '}']).split_ascii_whitespace())
    {
        return Err(fail());
    }
    Ok(if mask == 0 {
        color::FillSpace::NoColorants
    } else {
        color::FillSpace::ProcessPlates(plates)
    })
}

pub(super) fn separation(
    drawing: &mut drawing::Drawing,
    parts: &[Value],
    default_rgb: Option<&std::rc::Rc<icc::ProfileSpace>>,
) -> Result<color::FillSpace, Error> {
    let pdf = drawing.pdf;
    let [_, name, base, function] = parts else {
        return Err(invalid("Expected four PDF Separation entries"));
    };
    let Value::Name(name) = pdf.resolve(name)? else {
        return Err(invalid("Expected PDF separation name"));
    };
    let plate = std::str::from_utf8(name)
        .map_err(|_| unsupported("PDF plate name requires printable UTF-8"))?;
    if plate == "All" {
        if !pdf.resolve(base)?.named(b"DeviceCMYK")
            || tint_ramp(
                pdf,
                function,
                [0.; 4],
                &mut drawing.remaining_bytes,
                drawing.control,
            )? != [1.; 4]
        {
            return Err(unsupported(
                "Registration ink requires a linear tint of all four alternate CMYK components",
            ));
        }
        return Ok(color::FillSpace::Registration);
    }
    if !crate::swatches::valid_pdf_colorant(plate) {
        return Err(unsupported(
            "Expected a printable nonreserved PDF plate name",
        ));
    }
    let base = pdf.resolve(base)?;
    let remaining = &mut drawing.remaining_bytes;
    let control = drawing.control;
    let profile = if let Value::Array(parts) = base
        && let Some(family) = parts.first()
        && pdf.resolve(family)?.named(b"ICCBased")
    {
        Some(drawing.profiles.read(pdf, parts, remaining, control)?)
    } else if base.named(b"DeviceRGB") {
        default_rgb.cloned()
    } else {
        None
    };
    if let Some(profile) = profile {
        use crate::profiles::device::Space;
        let components = match profile.space {
            Space::Gray => tint_ramp(pdf, function, [1.], remaining, control)?.to_vec(),
            Space::Rgb => tint_ramp(pdf, function, [1.; 3], remaining, control)?.to_vec(),
            Space::Cmyk => tint_ramp(pdf, function, [0.; 4], remaining, control)?.to_vec(),
            Space::Lab => return Err(unsupported("Unsupported PDF ICCBased spot alternate space")),
        };
        return drawing
            .profiles
            .spot(plate, &profile, components, &mut drawing.swatches)
            .map(color::FillSpace::ProfiledSpot);
    }
    let alternate = if base.named(b"DeviceRGB") {
        // A scoped DefaultRGB was resolved above. For an untagged
        // alternate keep the operands under the caller's sRGB policy.
        Process::Srgb {
            components: tint_ramp(pdf, function, [1.; 3], remaining, control)?,
        }
    } else if base.named(b"DeviceCMYK") {
        cmyk(tint_ramp(pdf, function, [0.; 4], remaining, control)?)
    } else if let Value::Array(parts) = base
        && let [family, params] = parts.as_slice()
        && pdf.resolve(family)?.named(b"Lab")
    {
        // Preserve the physical Lab coordinates. A different reference white
        // or component range cannot be expressed by the native swatch.
        let params = pdf.resolve(params)?.dict()?;
        allowed(params, &[b"WhitePoint", b"BlackPoint", b"Range"])?;
        if numbers::<3>(pdf, field(params, b"WhitePoint")?)? != [0.9642, 1., 0.8249]
            || params
                .get(b"BlackPoint".as_slice())
                .map(|v| numbers::<3>(pdf, v))
                .transpose()?
                .unwrap_or_default()
                != [0.; 3]
            || params
                .get(b"Range".as_slice())
                .map(|v| numbers::<4>(pdf, v))
                .transpose()?
                != Some([-128., 127., -128., 127.])
        {
            return Err(unsupported(
                "PDF Lab spot alternates require D50 white, zero black and signed -128 to 127 channels",
            ));
        }
        Process::Lab {
            components: tint_ramp_in_ranges(
                pdf,
                function,
                [100., 0., 0.],
                [[0., 100.], [-128., 127.], [-128., 127.]],
                remaining,
                control,
            )?,
            preview_srgb: None,
        }
    } else {
        return Err(unsupported(
            "Expected a named spot with a DeviceRGB, DeviceCMYK, D50 Lab or supported ICCBased alternate",
        ));
    };
    let id = spot_id(plate);
    declare(
        &mut drawing.swatches,
        &id,
        Swatch {
            name: plate.into(),
            pdf_colorant: Some(plate.into()),
            definition: Definition::Spot { alternate },
        },
    )?;
    Ok(color::FillSpace::Spot(id))
}

fn tint_ramp<const N: usize>(
    pdf: &Container,
    function: &Value,
    paper: [f64; N],
    remaining: &mut usize,
    control: &Control,
) -> Result<[f64; N], Error> {
    tint_ramp_in_ranges(pdf, function, paper, [[0., 1.]; N], remaining, control)
}

fn tint_ramp_in_ranges<const N: usize>(
    pdf: &Container,
    function: &Value,
    paper: [f64; N],
    ranges: [[f64; 2]; N],
    remaining: &mut usize,
    control: &Control,
) -> Result<[f64; N], Error> {
    let stream = match function {
        Value::Ref(id) => pdf.stream_dict(*id).ok().map(|d| (*id, d)),
        _ => None,
    };
    let d = match stream {
        Some((_, d)) => d,
        None => pdf.resolve(function)?.dict()?,
    };
    if numbers::<2>(pdf, field(d, b"Domain")?)? != [0., 1.] {
        return Err(unsupported("PDF spot tint domain must cover zero to one"));
    }
    let range = d.get(b"Range".as_slice());
    if let Some(range) = range {
        let Value::Array(values) = pdf.resolve(range)? else {
            return Err(invalid("Expected a PDF spot tint range array"));
        };
        if values.len() != 2 * N {
            return Err(unsupported(
                "PDF spot tint range must match its alternate channels",
            ));
        }
        for (i, v) in values.iter().enumerate() {
            if number(pdf.resolve(v)?)? != ranges[i / 2][i % 2] {
                return Err(unsupported(
                    "PDF spot tint range must match the alternate color space",
                ));
            }
        }
    }
    match (pdf.resolve(field(d, b"FunctionType")?)?.integer()?, stream) {
        (2, None) => {
            allowed(
                d,
                &[b"FunctionType", b"Domain", b"Range", b"N", b"C0", b"C1"],
            )?;
            // The optional type 2 endpoints default to single-element arrays.
            let endpoint = |key: &[u8], default: f64| match d.get(key) {
                Some(v) => numbers::<N>(pdf, v),
                None if N == 1 => Ok([default; N]),
                None => Err(invalid(
                    "Multichannel PDF tint functions require both endpoints",
                )),
            };
            let end = endpoint(b"C1", 1.)?;
            if number(pdf.resolve(field(d, b"N")?)?)? != 1.
                || endpoint(b"C0", 0.)? != paper
                || !end
                    .iter()
                    .zip(ranges)
                    .all(|(v, [low, high])| (low..=high).contains(v))
            {
                return Err(unsupported(
                    "Expected linear PDF spot tint from paper to full ink",
                ));
            }
            Ok(end)
        }
        (4, Some((id, _))) if range.is_some() && paper.as_slice() == [0.; 4] => {
            allowed(
                d,
                &[
                    b"FunctionType",
                    b"Domain",
                    b"Range",
                    b"Length",
                    b"Filter",
                    b"DecodeParms",
                ],
            )?;
            let bytes =
                filters::stream(pdf, id, bounds::MAX_TINT_FUNCTION_BYTES, remaining, control)?;
            *remaining -= bytes.len();
            linear_calculator(&bytes)?
                .as_slice()
                .try_into()
                .map_err(|_| invalid("PDF calculator tint channel mismatch"))
        }
        _ => Err(unsupported("Unsupported PDF spot tint function")),
    }
}

/// Prove a tint ramp symbolically. Every intermediate is either a constant
/// or a coefficient times the original tint. Never run a calculator program.
fn linear_calculator(bytes: &[u8]) -> Result<[f64; 4], Error> {
    #[derive(Clone, Copy)]
    enum Term {
        Constant(f64),
        Tint(f64),
    }
    use Term::*;
    let fail = || unsupported("Unsupported PDF calculator spot tint ramp");
    let whitespace = |c: char| matches!(c, '\0' | '\t' | '\n' | '\x0c' | '\r' | ' ');
    let text = std::str::from_utf8(bytes)
        .map_err(|_| fail())?
        .trim_matches(whitespace);
    let body = text
        .strip_prefix('{')
        .and_then(|v| v.strip_suffix('}'))
        .ok_or_else(fail)?;
    let mut stack = vec![Tint(1.)];
    for token in body.split(whitespace).filter(|v| !v.is_empty()) {
        match token {
            "dup" => stack.push(*stack.last().ok_or_else(fail)?),
            "pop" => {
                stack.pop().ok_or_else(fail)?;
            }
            "exch" => {
                let n = stack.len().checked_sub(2).ok_or_else(fail)?;
                stack.swap(n, n + 1);
            }
            "mul" => {
                let b = stack.pop().ok_or_else(fail)?;
                let a = stack.pop().ok_or_else(fail)?;
                stack.push(match (a, b) {
                    (Constant(a), Constant(b)) => Constant(a * b),
                    (Tint(a), Constant(b)) | (Constant(b), Tint(a)) => Tint(a * b),
                    _ => return Err(fail()),
                });
            }
            _ => {
                let v = program::scalar(token.as_bytes()).map_err(|_| fail())?;
                if !(0. ..=1.).contains(&v) {
                    return Err(fail());
                }
                stack.push(Constant(v));
            }
        }
        if stack.len() > crate::limits::vector_native::MAX_OPERANDS {
            return Err(limit("PDF tint operand limit exceeded"));
        }
    }
    let terms: [Term; 4] = stack.try_into().map_err(|_| fail())?;
    let mut result = [0.; 4];
    for (out, term) in result.iter_mut().zip(terms) {
        *out = match term {
            Tint(v) => v,
            Constant(0.) => 0.,
            _ => return Err(fail()),
        };
    }
    Ok(result)
}
