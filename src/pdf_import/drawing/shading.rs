use super::*;
use crate::artwork_masks::Mode;
use crate::paint::{Field, Paint, Precise, Stop, StopColor};

fn array<'a>(pdf: &'a Container, value: &'a Value) -> Result<&'a [Value], Error> {
    match pdf.resolve(value)? {
        Value::Array(values) => Ok(values),
        _ => Err(invalid("Expected a PDF shading array")),
    }
}

fn endpoints(pdf: &Container, f: &Dict, gray: bool) -> Result<[StopColor; 2], Error> {
    allowed(
        f,
        &[b"FunctionType", b"Domain", b"C0", b"C1", b"N", b"Range"],
    )?;
    if pdf.resolve(field(f, b"FunctionType")?)?.integer()? != 2
        || numbers::<2>(pdf, field(f, b"Domain")?)? != [0., 1.]
        || number(pdf.resolve(field(f, b"N")?)?)? != 1.
    {
        return Err(unsupported(
            "PDF gradient intervals require a linear unit-domain function",
        ));
    }
    unit_range(pdf, f, gray)?;
    let color = |key: &[u8], default: f64| -> Result<StopColor, Error> {
        let value = f.get(key);
        let rgb = if gray {
            let [v] = value
                .map(|v| numbers(pdf, v))
                .transpose()?
                .unwrap_or([default]);
            [v; 3]
        } else {
            numbers(
                pdf,
                value.ok_or_else(|| {
                    unsupported("PDF RGB gradient functions require three-component endpoints")
                })?,
            )?
        };
        if rgb.iter().any(|v| !(0. ..=1.).contains(v)) {
            return Err(unsupported(
                "PDF gradient components must be between zero and one",
            ));
        }
        let rgba = [rgb[0], rgb[1], rgb[2], 1.];
        let c = rgba.map(|v| (v * 255.).round() as u8);
        Ok(if c.map(|v| f64::from(v) / 255.) == rgba {
            StopColor::Bytes(c)
        } else {
            StopColor::Precise(Precise { rgba })
        })
    };
    Ok([color(b"C0", 0.)?, color(b"C1", 1.)?])
}

fn unit_range(pdf: &Container, f: &Dict, gray: bool) -> Result<(), Error> {
    if let Some(range) = f.get(b"Range".as_slice()) {
        let range = array(pdf, range)?;
        if range.len() != if gray { 2 } else { 6 } {
            return Err(unsupported(
                "PDF gradient function range must match the color space",
            ));
        }
        for [low, high] in range.as_chunks::<2>().0 {
            if number(pdf.resolve(low)?)? != 0. || number(pdf.resolve(high)?)? != 1. {
                return Err(unsupported(
                    "PDF gradient functions require unit output ranges",
                ));
            }
        }
    }
    Ok(())
}

/// The fraction is the physical portion of the PDF axis used by the editable ramp.
fn stops(
    pdf: &Container,
    value: &Value,
    gray: bool,
    domain: [f64; 2],
) -> Result<(Vec<Stop>, f64), Error> {
    let f = pdf.resolve(value)?.dict()?;
    if pdf.resolve(field(f, b"FunctionType")?)?.integer()? == 2 {
        if domain != [0., 1.] {
            return Err(unsupported(
                "A direct PDF gradient function needs a unit shading domain",
            ));
        }
        let [start, end] = endpoints(pdf, f, gray)?;
        return Ok((
            vec![
                Stop {
                    offset: 0.,
                    color: start,
                },
                Stop {
                    offset: 1.,
                    color: end,
                },
            ],
            1.,
        ));
    }
    allowed(
        f,
        &[
            b"FunctionType",
            b"Domain",
            b"Functions",
            b"Bounds",
            b"Encode",
            b"Range",
        ],
    )?;
    if pdf.resolve(field(f, b"FunctionType")?)?.integer()? != 3
        || numbers::<2>(pdf, field(f, b"Domain")?)? != domain
        || domain[0] >= domain[1]
    {
        return Err(unsupported(
            "PDF stitched gradients require matching, increasing domains",
        ));
    }
    unit_range(pdf, f, gray)?;
    let funcs = array(pdf, field(f, b"Functions")?)?;
    let bounds = array(pdf, field(f, b"Bounds")?)?;
    let encode = array(pdf, field(f, b"Encode")?)?;
    if funcs.len() > crate::paint::MAX_STOPS + 1 {
        return Err(limit("PDF gradient exceeds the editable stop limit"));
    }
    if funcs.is_empty() || bounds.len() + 1 != funcs.len() || encode.len() != funcs.len() * 2 {
        return Err(invalid(
            "PDF stitching arrays disagree on the interval count",
        ));
    }
    let mut positions = vec![domain[0]];
    for v in bounds {
        positions.push(number(pdf.resolve(v)?)?);
    }
    positions.push(domain[1]);
    if !positions.windows(2).all(|v| v[0] < v[1]) {
        return Err(invalid(
            "PDF gradient boundaries must increase inside the function domain",
        ));
    }
    let mut result = Vec::<Stop>::new();
    let mut end = domain[1];
    for (i, func) in funcs.iter().enumerate() {
        let mut colors = endpoints(pdf, pdf.resolve(func)?.dict()?, gray)?;
        let lo = number(pdf.resolve(&encode[i * 2])?)?;
        let hi = number(pdf.resolve(&encode[i * 2 + 1])?)?;
        if [lo, hi] == [1., 0.] {
            colors.swap(0, 1);
        } else if [lo, hi] != [0., 1.] {
            return Err(unsupported(
                "PDF gradient interval encoding must span both endpoints",
            ));
        }
        let [c0, c1] = colors;
        let padding = i > 0 && i + 1 == funcs.len() && c0 == c1;
        // An explicit padding interval has its own editable edge color, even
        // when it originally matches the incoming ramp. A direct two-stop
        // PDF function instead pads with the endpoint itself.
        if result.last().is_none_or(|v| v.color != c0)
            || padding && result.len() < crate::paint::MAX_STOPS
        {
            result.push(Stop {
                offset: positions[i],
                color: c0,
            });
        }
        // The writer extends past the final stop with a constant interval to
        // preserve a jump exactly at the padded edge. Recover that edge so
        // successive exports keep the same gradient coordinates and stops.
        if padding {
            end = positions[i];
        } else {
            result.push(Stop {
                offset: positions[i + 1],
                color: c1,
            });
        }
    }
    if result.len() > crate::paint::MAX_STOPS {
        return Err(limit("PDF gradient exceeds the editable stop limit"));
    }
    for stop in &mut result {
        stop.offset = (stop.offset - domain[0]) / (end - domain[0]);
    }
    Ok((result, (end - domain[0]) / (domain[1] - domain[0])))
}

impl Drawing<'_> {
    /// A path clip used by just one shading is its editable outline. Keeping
    /// a second, rectangular paint edge can apply fractional coverage twice.
    pub(in crate::pdf_import) fn fold_shading_clips(&mut self) {
        let items = &mut self.document.items;
        let is_shading = |item: &Item| {
            matches!(
                &item.content,
                Content::Vector {
                    fill: Some(Paint::Field(_)),
                    stroke: None,
                    ..
                }
            )
        };
        if !items.iter().any(is_shading) {
            return;
        }
        let mut only_child = BTreeMap::new();
        for (i, item) in items.iter().enumerate() {
            if let Some(parent) = &item.parent {
                only_child
                    .entry(parent.as_str())
                    .and_modify(|slot| *slot = None)
                    .or_insert(Some(i));
            }
        }
        let mut pairs = Vec::new();
        for (i, group) in items.iter().enumerate() {
            if !matches!(
                group.content,
                Content::Group {
                    isolated: false,
                    role: crate::model::GroupRole::Group,
                    ..
                }
            ) || group.clip.is_none()
            {
                continue;
            }
            if let Some(Some(child)) = only_child.get(group.id.as_str())
                && is_shading(&items[*child])
            {
                pairs.push((i, *child));
            }
        }
        let mut removed = BTreeSet::new();
        for (group, child) in pairs {
            // Imported path clip groups have identity transforms, normal
            // compositing and no mask. Keep both source operator locations.
            let clip = items[group].clip.take().expect("imported clip");
            let (parents, descendants) = items.split_at_mut(child);
            let parent = &mut parents[group];
            let shaded = &mut descendants[0];
            let Content::Vector {
                geometry,
                fill_rule,
                ..
            } = &mut shaded.content
            else {
                unreachable!()
            };
            *geometry = clip.geometry;
            *fill_rule = clip.fill_rule;
            shaded.id.clone_from(&parent.id);
            shaded.parent.clone_from(&parent.parent);
            self.mapping[child]["item_id"] = json!(shaded.id);
            std::mem::swap(parent, shaded);
            removed.insert(child);
        }
        let mut index = 0;
        items.retain(|_| {
            let keep = !removed.contains(&index);
            index += 1;
            keep
        });
    }

    fn gray_mask_shading(
        &mut self,
        state: &State,
        def: &Dict,
        loc: (Id, usize),
    ) -> Result<(), Error> {
        let pdf = self.pdf;
        allowed(
            def,
            &[
                b"ShadingType",
                b"ColorSpace",
                b"Function",
                b"Domain",
                b"BBox",
                b"Matrix",
                b"AntiAlias",
            ],
        )?;
        if state.mask_source.is_none()
            || state.blend != BlendMode::Normal
            || state.fill_overprint
            || state.intent != crate::profiles::Intent::RelativeColorimetric
            || state.black_point != PdfBlackPoint::Inherited
            || !pdf
                .resolve(field(def, b"ColorSpace")?)?
                .named(b"DeviceGray")
            || def
                .get(b"AntiAlias".as_slice())
                .is_some_and(|v| !matches!(v, Value::Bool(false)))
            || def
                .get(b"Matrix".as_slice())
                .map(|v| numbers::<6>(pdf, v))
                .transpose()?
                .is_some_and(|v| v != identity())
        {
            return Err(unsupported(
                "Editable function shading requires normal DeviceGray mask artwork and the identity shading matrix",
            ));
        }
        let domain = def
            .get(b"Domain".as_slice())
            .map(|v| numbers::<4>(pdf, v))
            .transpose()?
            .unwrap_or([0., 1., 0., 1.]);
        let [x0, x1, y0, y1] = domain;
        if x1 <= x0 || y1 <= y0 {
            return Err(invalid("PDF mask function has an empty domain"));
        }
        if def
            .get(b"BBox".as_slice())
            .map(|v| rect(pdf, v))
            .transpose()?
            .is_some_and(|v| v != [x0, y0, x1, y1])
        {
            return Err(unsupported(
                "PDF mask function bounding box must match the sample domain",
            ));
        }
        let id = reference(field(def, b"Function")?)?;
        let content = self
            .images
            .mask_function(
                pdf,
                id,
                domain,
                &mut self.remaining_bytes,
                self.profile,
                self.control,
            )
            .map_err(|e| located(e, self.page_index, id, None))?;
        self.add(
            state,
            content,
            None,
            (state.alpha, state.blend),
            state.matrix,
            loc,
        )?;
        Ok(())
    }

    pub(in crate::pdf_import) fn shade(
        &mut self,
        state: &State,
        resources: &Dict,
        name: &[u8],
        loc: (Id, usize),
    ) -> Result<(), Error> {
        let pdf = self.pdf;
        let def = pdf
            .resolve(resource(pdf, resources, b"Shading", name)?)?
            .dict()?;
        let kind = pdf.resolve(field(def, b"ShadingType")?)?.integer()?;
        if kind == 1 {
            return self.gray_mask_shading(state, def, loc);
        }
        allowed(
            def,
            &[
                b"ShadingType",
                b"ColorSpace",
                b"Coords",
                b"Domain",
                b"Function",
                b"Extend",
                b"AntiAlias",
            ],
        )?;
        if !matches!(kind, 2 | 3)
            || def
                .get(b"AntiAlias".as_slice())
                .is_some_and(|v| !matches!(v, Value::Bool(false)))
        {
            return Err(unsupported(
                "Editable PDF shadings require an axial or concentric radial gradient",
            ));
        }
        if !matches!(
            def.get(b"Extend".as_slice())
                .map(|v| array(pdf, v))
                .transpose()?,
            Some([Value::Bool(true), Value::Bool(true)])
        ) {
            return Err(unsupported(
                "Editable PDF gradients require padding at both ends",
            ));
        }
        let space = pdf.resolve(field(def, b"ColorSpace")?)?;
        let gray = space.named(b"DeviceGray");
        // A calibrated group can blend in another RGB space. Its shading
        // operands still have to be encoded in our exact working space.
        let supported_space = if space.named(b"DeviceRGB") {
            match &state.default_rgb {
                Some(profile) => {
                    state.calibrated_blend
                        && state.black_point == PdfBlackPoint::Off
                        && profile.is_working_rgb()?
                }
                None => !state.calibrated_blend || state.mask_source.is_some(),
            }
        } else {
            gray && state.mask_source.is_some()
        };
        if !supported_space
            || state.fill_overprint
            || !state.supports_working_paint_policy()
            || state.mask_source == Some(Mode::Luminance) && !gray
            || state.mask_source.is_some() && state.blend != BlendMode::Normal
        {
            return Err(unsupported(
                "PDF gradient needs display RGB paint or a supported opacity-mask color space",
            ));
        }
        let domain = def
            .get(b"Domain".as_slice())
            .map(|v| numbers(pdf, v))
            .transpose()?
            .unwrap_or([0., 1.]);
        let (stops, extent) = stops(pdf, field(def, b"Function")?, gray, domain)?;
        let coords = field(def, b"Coords")?;
        let field = if kind == 2 {
            let [x, y, u, v] = numbers(pdf, coords)?;
            Field::Linear {
                start: [x, y],
                end: [x + (u - x) * extent, y + (v - y) * extent],
                stops,
                transform: state.matrix,
                spread: Default::default(),
                space: Default::default(),
            }
        } else {
            let [x, y, r0, u, v, r1] = numbers(pdf, coords)?;
            if x != u || y != v || r0 != 0. || r1 <= 0. {
                return Err(unsupported(
                    "Editable PDF radial gradients require concentric circles starting at radius zero",
                ));
            }
            Field::Radial {
                center: [x, y],
                radius: r1 * extent,
                stops,
                transform: state.matrix,
                spread: Default::default(),
                space: Default::default(),
            }
        };
        self.used_luminosity_shading |= state.mask_source == Some(Mode::Luminance);
        let paint = Paint::Field(field);
        crate::paint::validate(&paint)?;
        let [left, top, right, bottom] = state.clip_bounds;
        if right > left && bottom > top {
            self.add(
                state,
                Content::Vector {
                    geometry: Geometry::Rect {
                        x: left,
                        y: top,
                        width: right - left,
                        height: bottom - top,
                    },
                    fill_rule: FillRule::Nonzero,
                    fill: Some(paint),
                    stroke: None,
                },
                None,
                (state.alpha, state.blend),
                identity(),
                loc,
            )?;
        }
        Ok(())
    }
}
