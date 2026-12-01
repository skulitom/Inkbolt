use super::*;
use crate::artwork_masks::{Mask, Mode, PdfForm};

// A shared form still has to fit at its new invocation site. Retain the
// transitive object identities and the maximum simultaneous depths reached
// while interpreting this source, including ordinary forms inside it.
struct Traversal {
    // Direct image paints in this definition, excluding separately evaluated nested masks.
    rgb_image: bool,
    forms: BTreeSet<Id>,
    form_depth: usize,
    mask_depth: usize,
}

pub(super) struct Scope {
    outer_depth: usize,
    traversal: Traversal,
}

impl Scope {
    pub(super) fn record_rgb_image(&mut self) {
        self.traversal.rgb_image = true;
    }

    pub(super) fn visit_form(&mut self, id: Id, depth: usize) {
        self.traversal.forms.insert(id);
        self.traversal.form_depth = self.traversal.form_depth.max(depth - self.outer_depth);
    }

    fn visit_mask(&mut self, child: &Traversal, depth_before_child: usize) {
        self.traversal.forms.extend(&child.forms);
        self.traversal.form_depth = self
            .traversal
            .form_depth
            .max(depth_before_child - self.outer_depth + child.form_depth);
        self.traversal.mask_depth = self.traversal.mask_depth.max(1 + child.mask_depth);
    }
}

pub(super) struct Source<'a> {
    resources: &'a Dict,
    state: State,
    blend_profile: Option<Rc<icc::ProfileSpace>>,
    item: String,
    traversal: Rc<Traversal>,
    operations: usize,
}

impl<'a> Drawing<'a> {
    // Mask artwork is evaluated in its own scalar space. Its blending space
    // must not select a native printing or display space for the page.
    pub(super) fn mask_group(
        &mut self,
        value: &Value,
        mode: Mode,
        root: bool,
    ) -> Result<Group, Error> {
        let d = self.pdf.resolve(value)?.dict()?;
        allowed(d, &[b"Type", b"S", b"CS", b"I", b"K"])?;
        let isolated = match d.get(b"I".as_slice()) {
            None => false,
            Some(Value::Bool(value)) => *value,
            _ => return Err(invalid("Invalid PDF mask group isolation")),
        };
        let space = d
            .get(b"CS".as_slice())
            .map(|v| self.pdf.resolve(v))
            .transpose()?;
        let space_supported = match (space, mode) {
            (None, Mode::Luminance) => !root,
            (None, Mode::Alpha) => true,
            (Some(space), Mode::Luminance) => space.named(b"DeviceGray"),
            (Some(space @ Value::Array(_)), Mode::Alpha) => {
                // The group contributes its alpha independently of the mixed RGB
                // color. Validate the source profile without changing the page profile.
                self.rgb_profile(space)?;
                self.used_profiled_alpha_group = true;
                true
            }
            (Some(space), Mode::Alpha) => [b"DeviceGray".as_slice(), b"DeviceRGB", b"DeviceCMYK"]
                .iter()
                .any(|name| space.named(name)),
        };
        if !field(d, b"S")?.named(b"Transparency")
            || d.get(b"Type".as_slice())
                .is_some_and(|v| !v.named(b"Group"))
            || d.get(b"K".as_slice())
                .is_some_and(|v| !matches!(v, Value::Bool(false)))
            || !space_supported
        {
            return Err(unsupported(
                "Unsupported PDF soft-mask group color space, knockout or subtype",
            ));
        }
        Ok(Group {
            isolated,
            profile: None,
            device: (root && mode == Mode::Alpha && space.is_some_and(|v| v.named(b"DeviceRGB")))
                .then_some(ProcessSpace::Rgb),
        })
    }

    fn mask_transfer(&mut self, value: Option<&Value>) -> Result<PdfForm, Error> {
        let pdf = self.pdf;
        let identity = PdfForm {
            rgb_image_group: false,
            scale: 1.,
            backdrop_gray: None,
            survival_opacity: None,
        };
        let Some(v) = value else { return Ok(identity) };
        if let Value::Ref(id) = v
            && let Ok(f) = pdf.stream_dict(*id)
        {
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
            if !matches!(field(f, b"FunctionType")?, Value::Integer(4))
                || numbers::<2>(pdf, field(f, b"Domain")?)? != [0., 1.]
                || numbers::<2>(pdf, field(f, b"Range")?)? != [0., 1.]
            {
                return Err(unsupported("Unsupported PDF soft-mask transfer stream"));
            }
            let bytes = filters::stream(
                pdf,
                *id,
                bounds::MAX_TINT_FUNCTION_BYTES,
                &mut self.remaining_bytes,
                self.control,
            )?;
            self.remaining_bytes -= bytes.len();
            return survival_curve(&bytes);
        }
        let v = pdf.resolve(v)?;
        if v.named(b"Identity") {
            return Ok(identity);
        }
        let f = v.dict()?;

        allowed(
            f,
            &[b"FunctionType", b"Domain", b"Range", b"C0", b"C1", b"N"],
        )?;
        if !matches!(field(f, b"FunctionType")?, Value::Integer(2))
            || numbers::<2>(pdf, field(f, b"Domain")?)? != [0., 1.]
            || number(pdf.resolve(field(f, b"N")?)?)? != 1.
            || f.get(b"Range".as_slice())
                .map(|v| numbers::<2>(pdf, v))
                .transpose()?
                .is_some_and(|r| r != [0., 1.])
        {
            return Err(unsupported(
                "PDF mask transfer requires a linear unit-domain ramp",
            ));
        }
        let [start] = f
            .get(b"C0".as_slice())
            .map(|v| numbers::<1>(pdf, v))
            .transpose()?
            .unwrap_or([0.]);
        let [end] = f
            .get(b"C1".as_slice())
            .map(|v| numbers::<1>(pdf, v))
            .transpose()?
            .unwrap_or([1.]);
        if !(0. ..=1.).contains(&start) || !(0. ..=1.).contains(&end) {
            return Err(unsupported("PDF mask transfer exceeds the unit range"));
        }
        if start != 0. && end != 0. {
            return Err(unsupported("PDF mask ramp requires a zero endpoint"));
        }
        Ok(PdfForm {
            scale: start.max(end),
            // At zero owner opacity the existing survival curve is 1 - field.
            survival_opacity: (start != 0.).then_some(0.),
            ..identity
        })
    }

    pub(super) fn read_mask(
        &mut self,
        d: &Dict,
        resources: &'a Dict,
        state: &State,
        loc: (Id, usize),
    ) -> Result<Mask, Error> {
        let pdf = self.pdf;
        allowed(d, &[b"Type", b"S", b"G", b"BC", b"TR"])?;
        if d.get(b"Type".as_slice()).is_some_and(|v| !v.named(b"Mask")) {
            return Err(invalid("Expected a PDF soft-mask dictionary"));
        }
        let mode = match pdf.resolve(field(d, b"S")?)? {
            v if v.named(b"Alpha") => Mode::Alpha,
            v if v.named(b"Luminosity") => Mode::Luminance,
            _ => return Err(unsupported("Unknown PDF soft-mask subtype")),
        };
        let mut transfer = self.mask_transfer(d.get(b"TR".as_slice()))?;
        if let Some(v) = d.get(b"BC".as_slice()) {
            if mode != Mode::Luminance {
                return Err(unsupported(
                    "Explicit PDF soft-mask backdrops require DeviceGray luminosity",
                ));
            }
            let [gray] = numbers::<1>(pdf, v)?;
            if !(0. ..=1.).contains(&gray) {
                return Err(invalid(
                    "PDF DeviceGray mask backdrop must be in the unit range",
                ));
            }
            transfer.backdrop_gray = (gray != 0.).then_some(gray);
        }
        let id = reference(field(d, b"G")?)?;
        let form = pdf.stream_dict(id)?;
        allowed(
            form,
            &[
                b"Type",
                b"Subtype",
                b"FormType",
                b"BBox",
                b"Matrix",
                b"Group",
                b"Resources",
                b"Length",
                b"Filter",
                b"DecodeParms",
                b"Metadata",
                b"Name",
            ],
        )?;
        if !field(form, b"Subtype")?.named(b"Form")
            || form
                .get(b"Type".as_slice())
                .is_some_and(|v| !v.named(b"XObject"))
            || form
                .get(b"FormType".as_slice())
                .is_some_and(|v| !matches!(v, Value::Integer(1)))
        {
            return Err(unsupported("A PDF soft mask requires a transparency form"));
        }
        let group = self.mask_group(field(form, b"Group")?, mode, true)?;
        if self.mask_scopes.len() >= crate::limits::artwork_masks::MAX_NESTING {
            return Err(limit(
                "PDF soft-mask nesting exceeds the source depth limit",
            ));
        }
        if self.active.len() >= bounds::MAX_DEPTH || self.active.contains(&id) {
            return Err(limit("Repeated or deep PDF soft-mask form invocation"));
        }
        let bbox = rect(pdf, field(form, b"BBox")?)?;
        let [l, b, r, t] = bbox;
        let matrix = form
            .get(b"Matrix".as_slice())
            .map(|v| numbers(pdf, v))
            .transpose()?
            .unwrap_or_else(identity);
        let local = form
            .get(b"Resources".as_slice())
            .map(|v| pdf.resolve(v)?.dict())
            .transpose()?
            .unwrap_or(resources);
        let mut inner = state.clone();
        inner.matrix = identity();
        inner.parent = None;
        inner.soft_mask = None;
        inner.mask_source = Some(mode);
        // Readers differ on inherited fill color inside a luminosity source.
        // Default black agrees with either convention until a color is set.
        inner.mask_fill_declared =
            matches!(state.space, color::FillSpace::Gray) && state.values[0] == 0.;
        inner.depth = 0;
        inner.clip_bounds = bbox;
        inner.default_rgb = self.default_rgb(local)?;
        inner.alpha = 1.;
        inner.stroke.alpha = 1.;
        inner.blend = BlendMode::Normal;
        let (source, rgb_image) = self.mask_source(id, local, inner, loc)?;
        transfer.rgb_image_group = rgb_image && group.device == Some(ProcessSpace::Rgb);
        Ok(Mask {
            pdf_form: Some(transfer),
            source,
            mode,
            region: [l, b, r - l, t - b],
            clip_region: true,
            transform: multiply(state.matrix, matrix),
            region_transform: identity(),
            linked: true,
            enabled: true,
        })
    }

    fn mask_source(
        &mut self,
        id: Id,
        resources: &'a Dict,
        state: State,
        loc: (Id, usize),
    ) -> Result<(String, bool), Error> {
        let outer_depth = self.active.len();
        let cached = self.mask_sources.get(&id).and_then(|sources| {
            sources.iter().find(|s| {
                std::ptr::eq(s.resources, resources)
                    && s.state == state
                    && s.blend_profile == self.blend_profile
                    && outer_depth + s.traversal.form_depth <= bounds::MAX_DEPTH
                    && self.mask_scopes.len() + s.traversal.mask_depth
                        <= crate::limits::artwork_masks::MAX_NESTING
                    && s.traversal.forms.is_disjoint(&self.active)
            })
        });
        let (item, traversal) = if let Some(source) = cached {
            // The editable definition is shared, but each logical invocation
            // still counts toward the page's drawing-operation limit.
            self.operations += source.operations;
            if self.operations > crate::limits::pdf::MAX_COMMANDS {
                return Err(limit("PDF drawing operation limit exceeded"));
            }
            (source.item.clone(), source.traversal.clone())
        } else {
            let before = self.operations;
            let item = self.add(
                &state,
                Content::MaskSource {},
                None,
                (1., BlendMode::Normal),
                identity(),
                loc,
            )?;
            let mut inner = state.clone();
            inner.parent = Some(item.clone());
            self.active.insert(id);
            self.mask_scopes.push(Scope {
                outer_depth,
                traversal: Traversal {
                    rgb_image: false,
                    forms: BTreeSet::from([id]),
                    form_depth: 1,
                    mask_depth: 1,
                },
            });
            let mut program = program::Program::default();
            program.append(id, self.decode(id)?);
            program.run(self, resources, inner)?;
            self.active.remove(&id);
            let traversal = Rc::new(self.mask_scopes.pop().expect("active PDF mask").traversal);
            self.mask_sources.entry(id).or_default().push(Source {
                resources,
                state,
                blend_profile: self.blend_profile.clone(),
                item: item.clone(),
                traversal: traversal.clone(),
                operations: self.operations - before,
            });
            (item, traversal)
        };
        if let Some(parent) = self.mask_scopes.last_mut() {
            parent.visit_mask(&traversal, outer_depth);
        }
        Ok((item, traversal.rgb_image))
    }
}

/// Recognize the bounded, one-input backdrop survival curve used for uniform
/// opacity. The optional final scaling multiplies the complete mask value.
fn survival_curve(bytes: &[u8]) -> Result<PdfForm, Error> {
    let fail = || unsupported("Unsupported PDF calculator soft-mask transfer");
    let code = std::str::from_utf8(bytes)
        .map_err(|_| fail())?
        .replace('{', " { ")
        .replace('}', " } ");
    let tokens: Vec<_> = code
        .split(['\0', '\t', '\n', '\x0c', '\r', ' '])
        .filter(|s| !s.is_empty())
        .collect();
    let [
        "{",
        "dup",
        "1",
        "ge",
        "{",
        "pop",
        "0",
        "}",
        "{",
        "dup",
        "1",
        "exch",
        "sub",
        "exch",
        p,
        "mul",
        "1",
        "exch",
        "sub",
        "div",
        "}",
        "ifelse",
        rest @ ..,
    ] = tokens.as_slice()
    else {
        return Err(fail());
    };
    let unit = |t: &str| {
        program::scalar(t.as_bytes())
            .ok()
            .filter(|v| (0. ..=1.).contains(v))
            .ok_or_else(fail)
    };
    let scale = match rest {
        ["}"] => 1.,
        [s, "mul", "}"] => unit(s)?,
        _ => return Err(fail()),
    };
    Ok(PdfForm {
        rgb_image_group: false,
        scale,
        backdrop_gray: None,
        survival_opacity: Some(unit(p)?),
    })
}
