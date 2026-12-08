use super::*;
use crate::geometry::{map, multiply};
use crate::model::{BlendMode, Clip, Content, FillRule, Geometry, Item, Matrix, identity};
use crate::swatches::{PdfBlackPoint, ProfilePolicy};
use crate::vector_canvas::ProcessSpace;
use std::rc::Rc;

mod shading;
mod soft_mask;

pub(super) struct Drawing<'a> {
    pub pdf: &'a Container<'a>,
    pub page_index: usize,
    page_size: [f64; 2],
    pub control: &'a Control,
    pub profile: ResourceProfile,
    pub document: Document,
    pub fonts: text::Fonts,
    pub mapping: Vec<serde_json::Value>,
    pub images: image::Images,
    pub swatches: print::Swatches,
    pub profiles: icc::Profiles,
    pub used_profiles: bool,
    pub used_registration: bool,
    pub used_dashed_pen: bool,
    used_luminosity_shading: bool,
    pub device_rgb_on_cmyk: bool,
    blend_profile: Option<Rc<icc::ProfileSpace>>,
    pub used_form_profile: bool,
    first_ungrouped_incompatible: Option<(Id, usize)>,
    pub painted_swatches: BTreeSet<String>,
    device_rgb_group: bool,
    device_cmyk_group: bool,
    cmyk_page_group: bool,
    pub page_has_group: bool,
    page_device_space: Option<ProcessSpace>,
    first_incompatible_ink: Option<(Id, usize)>,
    first_registration_blend_conflict: Option<(Id, usize)>,
    pub used_indexed_fill: bool,
    pub used_device_color_in_path: bool,
    pub used_text_setup: bool,
    pub used_alpha_group_blend: bool,
    pub used_profiled_alpha_group: bool,
    active: BTreeSet<Id>,
    mask_sources: BTreeMap<Id, Vec<soft_mask::Source<'a>>>,
    mask_scopes: Vec<soft_mask::Scope>,
    pub remaining_bytes: usize,
    pub operations: usize,
}
struct Group {
    isolated: bool,
    profile: Option<Rc<icc::ProfileSpace>>,
    device: Option<ProcessSpace>,
}

pub(super) struct Form<'a> {
    pub program: program::Program,
    pub resources: &'a Dict,
    pub state: State,
    pub scope: FormScope,
}

pub(super) struct FormScope {
    id: Id,
    enclosing: Option<Rc<icc::ProfileSpace>>,
}
#[derive(Clone, PartialEq)]
pub(super) struct State {
    pub font: Option<Id>,
    pub font_size: f64,
    pub leading: f64,
    pub word_spacing: f64,
    pub char_spacing: f64,
    pub text_scale_x: f64,
    pub text_rise: f64,
    pub matrix: Matrix,
    pub values: [f64; 4],
    pub space: color::FillSpace,
    pub selected_fill_policy: Option<ProfilePolicy>,
    pub default_rgb: Option<Rc<icc::ProfileSpace>>,
    calibrated_blend: bool,
    pub intent: crate::profiles::Intent,
    black_point: PdfBlackPoint,
    pub blend: BlendMode,
    pub alpha: f64,
    pub stroke: StrokeState,
    fill_overprint: bool,
    overprint_mode: crate::swatches::Overprint,
    in_isolated_or_faded_form: bool,
    isolated_rgb: bool,
    native_cmyk_page: bool,
    pub mask_source: Option<crate::artwork_masks::Mode>,
    pub mask_fill_declared: bool,
    soft_mask: Option<Rc<crate::artwork_masks::Mask>>,
    pub parent: Option<String>,
    depth: usize,
    clip_bounds: [f64; 4],
}
#[derive(Clone, PartialEq)]
pub(super) struct StrokeState {
    pub space: color::FillSpace,
    pub values: [f64; 4],
    pub width: f64,
    pub cap: crate::model::Cap,
    pub join: crate::model::Join,
    pub miter_limit: f64,
    pub dash: Option<crate::strokes::Dash>,
    pub alpha: f64,
    pub overprint: bool,
}
impl Default for StrokeState {
    fn default() -> Self {
        Self {
            space: color::FillSpace::Gray,
            values: [0.; 4],
            width: 1.,
            cap: Default::default(),
            join: Default::default(),
            miter_limit: 10.,
            dash: None,
            alpha: 1.,
            overprint: false,
        }
    }
}
impl State {
    pub fn supports_working_paint_policy(&self) -> bool {
        self.intent == crate::profiles::Intent::RelativeColorimetric
            && (self.black_point == PdfBlackPoint::Inherited
                || self.calibrated_blend && self.black_point == PdfBlackPoint::Off)
    }
    pub fn profile_policy(&self) -> ProfilePolicy {
        ProfilePolicy {
            intent: self.intent,
            // An unset source policy follows the reader. Calibrated exports
            // set OFF at page entry, so keep this paint's effective default.
            pdf_black_point: if self.calibrated_blend
                && self.black_point == PdfBlackPoint::Inherited
            {
                PdfBlackPoint::ReaderDefault
            } else {
                self.black_point
            },
        }
    }
    fn mask_paint(&self, mode: crate::artwork_masks::Mode) -> Result<crate::paint::Paint, Error> {
        let named_alpha = mode == crate::artwork_masks::Mode::Alpha
            && matches!(
                self.space,
                color::FillSpace::ProcessPlates(_) | color::FillSpace::Spot(_)
            );
        let gray_blend = mode == crate::artwork_masks::Mode::Luminance
            && matches!(self.blend, BlendMode::ColorDodge | BlendMode::Difference);
        if self.fill_overprint && !named_alpha || self.blend != BlendMode::Normal && !gray_blend {
            return Err(unsupported(
                "PDF mask artwork requires normal fills or a DeviceGray luminosity Color Dodge or Difference blend. Only alpha masks admit named-plate overprint.",
            ));
        }
        let gray = match mode {
            crate::artwork_masks::Mode::Alpha => 1.,
            crate::artwork_masks::Mode::Luminance
                if self.mask_fill_declared && matches!(self.space, color::FillSpace::Gray) =>
            {
                self.values[0]
            }
            _ => {
                return Err(unsupported(
                    "PDF luminosity mask artwork requires an unambiguous DeviceGray fill",
                ));
            }
        };
        Ok(crate::paint::Paint::Precise(crate::paint::Precise {
            rgba: [gray, gray, gray, self.alpha],
        }))
    }
    pub fn fill_paint(
        &self,
        swatches: &mut print::Swatches,
        profiles: &mut icc::Profiles,
    ) -> Result<crate::paint::Paint, Error> {
        if let Some(mode) = self.mask_source {
            if !matches!(self.space, color::FillSpace::NoColorants) {
                return self.mask_paint(mode);
            }
            // Native PDF must paint the original operand here. Readers differ
            // about the alpha produced by an otherwise colorless shape.
            if mode != crate::artwork_masks::Mode::Alpha
                || !self.native_cmyk_page
                || !self.fill_overprint
            {
                return Err(unsupported(
                    "A PDF mask containing DeviceN /None requires an overprinting colorless shape in an alpha mask on a DeviceCMYK page",
                ));
            }
        }
        if !matches!(
            self.space,
            color::FillSpace::Profile(_)
                | color::FillSpace::ProfiledSpot(_)
                | color::FillSpace::Indexed(_, Some(_))
        ) && (self.intent != crate::profiles::Intent::RelativeColorimetric
            || self.black_point != PdfBlackPoint::Inherited)
        {
            return Err(unsupported(
                "Explicit PDF black-point policy and nondefault rendering intent require a profiled fill",
            ));
        }
        if self.fill_overprint
            && matches!(
                self.space,
                color::FillSpace::Profile(_) | color::FillSpace::Indexed(_, Some(_))
            )
        {
            return Err(unsupported(
                "PDF ICCBased process overprint cannot be recovered as device CMYK overprint",
            ));
        }
        if matches!(
            self.space,
            color::FillSpace::ProcessPlates(_) | color::FillSpace::NoColorants
        ) && !self.fill_overprint
        {
            return Err(unsupported(
                "Explicit PDF process plates require a nonstroking overprint",
            ));
        }
        let mut paint = self.space.paint(
            self.values,
            self.alpha,
            swatches,
            profiles,
            self.profile_policy(),
        )?;
        if self.fill_overprint {
            let crate::paint::Paint::Named(reference) = &mut paint else {
                return Err(unsupported(
                    "PDF fill overprint requires native process or spot ink",
                ));
            };
            let named_plate = self.native_cmyk_page
                && matches!(
                    self.space,
                    color::FillSpace::ProcessPlates(_)
                        | color::FillSpace::NoColorants
                        | color::FillSpace::Spot(_)
                );
            if self.blend != BlendMode::Normal
                || !named_plate && (self.alpha != 1. || self.in_isolated_or_faded_form)
            {
                return Err(unsupported(
                    "PDF overprint requires normal blending. Partial opacity or isolation requires named plates on a DeviceCMYK page.",
                ));
            }
            reference.overprint = match self.space {
                color::FillSpace::NoColorants => crate::swatches::Overprint::NoColorants,
                color::FillSpace::ProcessPlates(plates) => {
                    crate::swatches::Overprint::ProcessPlates(plates)
                }
                _ => self.overprint_mode,
            };
        }
        if matches!(
            self.space,
            color::FillSpace::Profile(_) | color::FillSpace::Indexed(_, Some(_))
        ) && let crate::paint::Paint::Named(reference) = &mut paint
        {
            reference.pdf_selection_policy = self
                .selected_fill_policy
                .filter(|p| *p != self.profile_policy());
        }
        Ok(paint)
    }
}
impl Drawing<'_> {
    fn rgb_profile(&mut self, value: &Value) -> Result<Rc<icc::ProfileSpace>, Error> {
        let Value::Array(parts) = self.pdf.resolve(value)? else {
            return Err(unsupported("Expected an ICCBased RGB color space"));
        };
        if !parts
            .first()
            .map(|v| self.pdf.resolve(v))
            .transpose()?
            .is_some_and(|v| v.named(b"ICCBased"))
        {
            return Err(unsupported("Expected an ICCBased RGB color space"));
        }
        let p = self
            .profiles
            .read(self.pdf, parts, &mut self.remaining_bytes, self.control)?;
        if p.space != crate::profiles::device::Space::Rgb {
            return Err(unsupported("Expected three channels in the RGB profile"));
        }
        Ok(p)
    }
    fn group(
        &mut self,
        value: &Value,
        resources: &Dict,
        default_rgb: Option<&Rc<icc::ProfileSpace>>,
        page: bool,
    ) -> Result<Group, Error> {
        let d = self.pdf.resolve(value)?.dict()?;
        allowed(d, &[b"Type", b"S", b"CS", b"I", b"K"])?;
        if !field(d, b"S")?.named(b"Transparency")
            || d.get(b"Type".as_slice())
                .is_some_and(|v| !v.named(b"Group"))
        {
            return Err(unsupported(
                "Unsupported PDF transparency group color space or subtype",
            ));
        }
        let isolated = match d.get(b"I".as_slice()) {
            None | Some(Value::Bool(false)) => false,
            Some(Value::Bool(true)) => true,
            _ => return Err(invalid("Invalid PDF group isolation")),
        };
        let mut explicit_profile = None;
        let mut device = None;
        if let Some(cs) = d.get(b"CS".as_slice()) {
            let mut cs = self.pdf.resolve(cs)?;
            if let Value::Name(name) = cs
                && !matches!(
                    name.as_slice(),
                    b"DeviceRGB" | b"DeviceCMYK" | b"DeviceGray"
                )
            {
                cs = self
                    .pdf
                    .resolve(resource(self.pdf, resources, b"ColorSpace", name)?)?;
            }
            let profile = if cs.named(b"DeviceRGB") {
                default_rgb.cloned()
            } else if matches!(cs, Value::Array(_)) {
                Some(self.rgb_profile(cs)?)
            } else if cs.named(b"DeviceCMYK") && self.blend_profile.is_none() {
                self.device_cmyk_group = true;
                device = Some(ProcessSpace::Cmyk);
                None
            } else {
                return Err(unsupported(
                    "Unsupported PDF transparency group color space",
                ));
            };
            if let Some(p) = profile {
                if page {
                    let profile = self.profiles.retain(&p)?;
                    crate::profiles::rgb_blending_endpoint(&profile)?;
                    self.document.output_profile = Some(profile);
                } else if isolated {
                    explicit_profile = Some(p.clone());
                    self.used_form_profile = true;
                } else if self
                    .blend_profile
                    .as_ref()
                    .is_none_or(|root| root.digest != p.digest)
                {
                    return Err(unsupported(
                        "A nonisolated RGB form must match the enclosing blending profile",
                    ));
                }
                self.blend_profile = Some(p);
            } else if cs.named(b"DeviceRGB") {
                if self.blend_profile.is_some() {
                    return Err(unsupported(
                        "A calibrated page cannot preserve a different form blending space",
                    ));
                }
                self.device_rgb_group = true;
                device = Some(ProcessSpace::Rgb);
            }
        }
        if matches!(d.get(b"K".as_slice()),Some(v) if !matches!(v,Value::Bool(false))) {
            return Err(unsupported(
                "PDF knockout groups cannot yet be reopened as editable artwork",
            ));
        }
        Ok(Group {
            isolated,
            profile: explicit_profile,
            device,
        })
    }
    pub fn ungrouped_paint_page(&self) -> bool {
        !self.page_has_group
            && self.first_ungrouped_incompatible.is_none()
            && (self.used_luminosity_shading
                || self.document.items.iter().any(|item| {
                    matches!(
                        &item.content,
                        Content::Vector {
                            stroke: Some(_),
                            ..
                        }
                    ) || matches!(&item.content, Content::Samples { grid } if grid.pdf_rgb_image)
                }))
    }
    pub fn native_page(&self) -> Result<bool, Error> {
        if self.used_registration
            && let Some((id, offset)) = self.first_registration_blend_conflict
        {
            return Err(located(
                unsupported(
                    "On a sheet with registration ink, blended artwork requires an ungrouped page and an isolated DeviceRGB or calibrated RGB parent",
                ),
                self.page_index,
                id,
                Some(offset),
            ));
        }
        if self.used_registration && self.page_device_space == Some(ProcessSpace::Rgb) {
            return Err(unsupported(
                "Registration artwork on an untagged DeviceRGB page group requires explicit RGB native-ink page delivery",
            ));
        }
        if self.blend_profile.is_some() {
            return Ok(false);
        }
        if (self.used_profiles || self.used_form_profile) && !self.cmyk_page_group {
            if self.page_has_group || self.device_rgb_group || self.device_cmyk_group {
                return Err(unsupported(
                    "Editable profiled PDF pages require a DeviceCMYK page group or an ungrouped page with inherited form blending spaces",
                ));
            }
            if let Some((id, offset)) = self.first_ungrouped_incompatible {
                return Err(located(
                    unsupported(
                        "Ungrouped profiled PDF pages require opaque normal vector fills or text",
                    ),
                    self.page_index,
                    id,
                    Some(offset),
                ));
            }
            return Ok(false);
        }
        let native = self.device_cmyk_group || !self.painted_swatches.is_empty();
        if native {
            if let Some((id, offset)) = self.first_incompatible_ink {
                return Err(located(
                    unsupported(
                        "Native PDF pages require normal process or spot fills. Translucent fills and groups require an explicit DeviceCMYK page group",
                    ),
                    self.page_index,
                    id,
                    Some(offset),
                ));
            }
            if self.device_rgb_group {
                return Err(unsupported(
                    "Native PDF fills inside explicit RGB blending groups are unsupported",
                ));
            }
        }
        Ok(native)
    }
    pub fn placement_blending(&mut self) -> Result<crate::page_placement::Blending, Error> {
        use crate::page_placement::Blending;
        Ok(if let Some(p) = &self.blend_profile {
            Blending::Profile(self.profiles.retain(p)?)
        } else if let Some(space) = self.page_device_space {
            Blending::Device(space)
        } else if self.page_has_group {
            Blending::Inherit
        } else {
            Blending::Ungrouped
        })
    }
}

pub(super) fn resource<'a>(
    pdf: &'a Container,
    resources: &'a Dict,
    kind: &[u8],
    name: &[u8],
) -> Result<&'a Value, Error> {
    pdf.resolve(field(resources, kind)?)?
        .dict()?
        .get(name)
        .ok_or_else(|| invalid("Undefined PDF drawing resource"))
}
impl<'a> Drawing<'a> {
    fn default_rgb(&mut self, resources: &Dict) -> Result<Option<Rc<icc::ProfileSpace>>, Error> {
        let Some(cs) = resources.get(b"ColorSpace".as_slice()) else {
            return Ok(None);
        };
        let cs = self.pdf.resolve(cs)?.dict()?;
        if cs.contains_key(b"DefaultGray".as_slice()) || cs.contains_key(b"DefaultCMYK".as_slice())
        {
            return Err(unsupported(
                "Remapped device gray or CMYK color spaces are unsupported in PDF import",
            ));
        }
        cs.get(b"DefaultRGB".as_slice())
            .map(|v| self.rgb_profile(v))
            .transpose()
    }
    pub fn new(
        pdf: &'a Container<'a>,
        page_index: usize,
        page_size: [f64; 2],
        document: Document,
        fonts: text::Fonts,
        control: &'a Control,
    ) -> Self {
        Self {
            pdf,
            page_index,
            page_size,
            control,
            profile: document.resource_profile,
            profiles: icc::Profiles::new(document.resource_profile.bytes()),
            document,
            fonts,
            mapping: vec![],
            images: Default::default(),
            swatches: Default::default(),
            used_profiles: false,
            used_registration: false,
            used_dashed_pen: false,
            used_luminosity_shading: false,
            device_rgb_on_cmyk: false,
            blend_profile: None,
            used_form_profile: false,
            first_ungrouped_incompatible: None,
            painted_swatches: Default::default(),
            device_rgb_group: false,
            device_cmyk_group: false,
            cmyk_page_group: false,
            page_has_group: false,
            page_device_space: None,
            first_incompatible_ink: None,
            first_registration_blend_conflict: None,
            used_indexed_fill: false,
            used_device_color_in_path: false,
            used_text_setup: false,
            used_alpha_group_blend: false,
            used_profiled_alpha_group: false,
            active: BTreeSet::new(),
            mask_sources: BTreeMap::new(),
            mask_scopes: Vec::new(),
            remaining_bytes: vector_native::MAX_DECODED_BYTES,
            operations: 0,
        }
    }
    pub fn add(
        &mut self,
        state: &State,
        content: Content,
        clip: Option<Clip>,
        (opacity, blend): (f64, BlendMode),
        transform: Matrix,
        loc: (Id, usize),
    ) -> Result<String, Error> {
        if self.document.items.len() >= self.profile.items() {
            return Err(limit("PDF editable item limit exceeded"));
        }
        let id = format!("pdf-{}", self.document.items.len() + 1);
        if state.mask_source.is_none() {
            self.record_paint(state, &content, opacity, blend, loc)?;
        } else if let Content::Vector {
            fill: Some(crate::paint::Paint::Named(r)),
            ..
        } = &content
        {
            self.painted_swatches.insert(r.swatch.clone());
        }
        let artwork_mask = if matches!(content, Content::Group { .. } | Content::MaskSource {}) {
            None
        } else if let Some(mask) = &state.soft_mask {
            if !matches!(content, Content::Vector { .. }) {
                return Err(unsupported(
                    "PDF graphics-state masks currently require vector paint or a transparency group",
                ));
            }
            let mut mask = mask.as_ref().clone();
            mask.transform = crate::geometry::relative_transform(transform, &[mask.transform])?;
            Some(Box::new(mask))
        } else {
            None
        };
        self.document.items.push(Item {
            opacity,
            blend,
            transform,
            parent: state.parent.clone(),
            artwork_mask,
            clip,
            ..Item::new(id.clone(), content)
        });
        self.mapping.push(
            json!({"item_id":id,"object":loc.0.0,"generation":loc.0.1,"decoded_byte_offset":loc.1}),
        );
        Ok(id)
    }
    fn record_paint(
        &mut self,
        state: &State,
        content: &Content,
        opacity: f64,
        blend: BlendMode,
        loc: (Id, usize),
    ) -> Result<(), Error> {
        // A PDF path-paint operation creates one vector paint. The pen has
        // its own color space, independent of the current nonstroking color.
        let (paint, space) = match content {
            Content::Vector {
                fill: Some(fill), ..
            } => (Some(fill), &state.space),
            Content::Vector {
                stroke: Some(pen), ..
            } => (Some(&pen.color), &state.stroke.space),
            Content::Text { frame } => (Some(&frame.style.fill), &state.space),
            _ => (None, &state.space),
        };
        if self.blend_profile.is_some()
            && let Some(crate::paint::Paint::Named(r)) = paint
            && matches!(
                self.swatches[&r.swatch].definition,
                crate::swatches::Definition::Process {
                    color: crate::swatches::Process::Cmyk { .. }
                } | crate::swatches::Definition::Spot {
                    alternate: crate::swatches::Process::Cmyk { .. }
                }
            )
        {
            return Err(unsupported(
                "CMYK colors on a calibrated RGB page require an explicit source profile",
            ));
        }
        if self.blend_profile.is_some()
            && let Some(crate::paint::Paint::Named(r)) = paint
            && matches!(
                self.swatches[&r.swatch].definition,
                crate::swatches::Definition::Spot {
                    alternate: crate::swatches::Process::Srgb { .. }
                }
            )
        {
            return Err(unsupported(
                "A DeviceRGB spot alternate in a calibrated RGB group requires an explicit DefaultRGB profile",
            ));
        }
        let registration = matches!(paint, Some(crate::paint::Paint::Registration(_)));
        self.used_registration |= registration;
        if blend != BlendMode::Normal
            && (self.page_has_group || registration || !state.isolated_rgb)
        {
            self.first_registration_blend_conflict.get_or_insert(loc);
        }
        // A shading declares its own color space independently of the
        // current path color. The shading reader admits only RGB on the page.
        let native_rgb = self.cmyk_page_group
            && self.blend_profile.is_none()
            && match paint {
                Some(crate::paint::Paint::Field(_)) => true,
                Some(crate::paint::Paint::Solid(_) | crate::paint::Paint::Precise(_)) => {
                    matches!(space, color::FillSpace::Rgb)
                }
                _ => false,
            };
        self.device_rgb_on_cmyk |= native_rgb;
        let native_compatible = if registration || native_rgb {
            true
        } else if let Some(crate::paint::Paint::Named(reference)) = paint {
            self.painted_swatches.insert(reference.swatch.clone());
            self.used_profiles |= matches!(
                self.swatches[&reference.swatch].definition,
                crate::swatches::Definition::Process {
                    color: crate::swatches::Process::Device { .. }
                } | crate::swatches::Definition::Spot {
                    alternate: crate::swatches::Process::Device { .. }
                }
            );
            opacity == 1. && (reference.opacity == 1. || self.cmyk_page_group)
        } else {
            matches!(content, Content::Group { .. }) && (opacity == 1. || self.cmyk_page_group)
        };
        let opaque_fill = registration
            || match paint {
                Some(crate::paint::Paint::Named(r)) => {
                    r.opacity == 1.
                        && (r.overprint.is_knockout()
                            || matches!(
                                self.swatches[&r.swatch].definition,
                                crate::swatches::Definition::Spot {
                                    alternate: crate::swatches::Process::Device { .. }
                                }
                            ))
                }
                Some(crate::paint::Paint::Solid(rgba)) => rgba[3] == 255,
                Some(crate::paint::Paint::Precise(color)) => color.rgba[3] == 1.,
                _ => matches!(content, Content::Group { .. }),
            };
        if self.blend_profile.is_none()
            && (!opaque_fill || opacity != 1. || blend != BlendMode::Normal)
        {
            self.first_ungrouped_incompatible.get_or_insert(loc);
        }
        if self.blend_profile.is_none() && (!native_compatible || blend != BlendMode::Normal) {
            self.first_incompatible_ink.get_or_insert(loc);
        }
        Ok(())
    }
    pub fn enter_group(
        &mut self,
        state: &mut State,
        clip: Option<(Geometry, FillRule)>,
        form_isolation: Option<bool>,
        mask: Option<crate::artwork_masks::Mask>,
        composite: (f64, BlendMode),
        loc: (Id, usize),
    ) -> Result<(), Error> {
        // Several form and path clips can share the fractional page edge.
        // Applying the same coverage twice would darken or fade that edge.
        let clip = clip.filter(|(geometry, _)| {
            let Some([l, b, r, t]) = rectangle_bounds(geometry) else {
                return true;
            };
            let [left, bottom, right, top] = state.clip_bounds;
            state.clip_bounds = [left.max(l), bottom.max(b), right.min(r), top.min(t)];
            !(l <= left && b <= bottom && r >= right && t >= top)
        });
        if clip.is_none()
            && form_isolation.is_none()
            && mask.is_none()
            && composite == (1., BlendMode::Normal)
        {
            return Ok(());
        }
        if state.depth >= bounds::MAX_DEPTH {
            return Err(limit("PDF clipping and form hierarchy depth exceeded"));
        }
        let id = self.add(
            state,
            Content::Group {
                isolated: form_isolation.unwrap_or(false),
                role: if form_isolation == Some(false) {
                    crate::model::GroupRole::PdfForm
                } else {
                    Default::default()
                },
                knockout: false,
            },
            clip.map(|(geometry, fill_rule)| Clip {
                pdf_form_box: false,
                geometry,
                fill_rule,
                transform: identity(),
                enabled: true,
            }),
            composite,
            identity(),
            loc,
        )?;
        self.document
            .items
            .last_mut()
            .expect("new PDF group")
            .artwork_mask = mask.map(Box::new);
        state.depth += 1;
        state.parent = Some(id);
        Ok(())
    }
    fn decode(&mut self, id: Id) -> Result<Vec<u8>, Error> {
        let bytes = filters::stream(
            self.pdf,
            id,
            self.remaining_bytes,
            &mut self.remaining_bytes,
            self.control,
        )
        .map_err(|e| located(e, self.page_index, id, None))?;
        self.remaining_bytes -= bytes.len();
        Ok(bytes)
    }
    pub fn page(
        &mut self,
        contents: Option<&Value>,
        resources: &'a Dict,
        matrix: Matrix,
        group: Option<&Value>,
    ) -> Result<(), Error> {
        let default_rgb = self.default_rgb(resources)?;
        if let Some(v) = group {
            self.page_device_space = self.group(v, resources, default_rgb.as_ref(), true)?.device;
            self.page_has_group = true;
            self.cmyk_page_group = self.device_cmyk_group;
        }
        let Some(v) = contents else { return Ok(()) };
        let mut program = program::Program::default();
        let pdf = self.pdf;
        let streams = match v {
            Value::Array(streams) => streams.as_slice(),
            Value::Ref(id) if pdf.stream_dict(*id).is_err() => {
                let Value::Array(streams) = pdf.resolve(v)? else {
                    return Err(invalid("Expected PDF page contents"));
                };
                streams.as_slice()
            }
            _ => std::slice::from_ref(v),
        };
        for v in streams {
            let id = reference(v)?;
            let page = self.page_index;
            allowed(
                pdf.stream_dict(id)?,
                &[b"Length", b"Filter", b"DecodeParms"],
            )
            .map_err(|e| located(e, page, id, None))?;
            program.append(id, self.decode(id)?);
        }
        let state = State {
            font: None,
            font_size: 0.,
            leading: 0.,
            word_spacing: 0.,
            char_spacing: 0.,
            text_scale_x: 1.,
            text_rise: 0.,
            matrix,
            alpha: 1.,
            stroke: StrokeState::default(),
            fill_overprint: false,
            overprint_mode: crate::swatches::Overprint::Preserve,
            in_isolated_or_faded_form: false,
            isolated_rgb: false,
            native_cmyk_page: self.cmyk_page_group,
            values: [0.; 4],
            space: color::FillSpace::Gray,
            selected_fill_policy: None,
            default_rgb,
            calibrated_blend: self.blend_profile.is_some(),
            intent: Default::default(),
            black_point: PdfBlackPoint::Inherited,
            blend: Default::default(),
            parent: None,
            mask_source: None,
            mask_fill_declared: false,
            soft_mask: None,
            depth: 0,
            clip_bounds: [0., 0., self.page_size[0], self.page_size[1]],
        };
        program.run(self, resources, state)
    }
    pub fn xobject<'r>(
        &mut self,
        resources: &'r Dict,
        name: &[u8],
        state: &State,
        loc: (Id, usize),
    ) -> Result<Option<Form<'r>>, Error>
    where
        'a: 'r,
    {
        let pdf = self.pdf;
        let v = resource(pdf, resources, b"XObject", name)?;
        let id = reference(v)?;
        let d = pdf.stream_dict(id)?;
        if field(d, b"Subtype")?.named(b"Image") {
            if let Some(profile) = &state.default_rgb
                && pdf.resolve(field(d, b"ColorSpace")?)?.named(b"DeviceRGB")
                && !profile.is_working_rgb()?
            {
                return Err(unsupported(
                    "An RGB image with a remapped profile requires calibrated image samples",
                ));
            }
            let image_policy = (state.intent != crate::profiles::Intent::RelativeColorimetric
                || state.black_point != PdfBlackPoint::Inherited)
                .then(|| state.profile_policy());
            if image_policy.is_some() && state.mask_source.is_none() {
                return Err(unsupported(
                    "Explicit PDF image black-point policy or nondefault rendering intent is unsupported",
                ));
            }
            if state.fill_overprint {
                return Err(unsupported("PDF image overprint is unsupported"));
            }
            let (mut content, dimensions) = if state.mask_source
                == Some(crate::artwork_masks::Mode::Alpha)
                && pdf.resolve(field(d, b"ColorSpace")?)?.named(b"DeviceRGB")
            {
                if let Some(scope) = self.mask_scopes.last_mut() {
                    scope.record_rgb_image();
                }
                self.images.rgb_mask_placement(
                    pdf,
                    id,
                    &mut self.remaining_bytes,
                    self.profile,
                    self.control,
                    self.page_index,
                )
            } else if state.mask_source.is_some() {
                self.images.mask_placement(
                    pdf,
                    id,
                    &mut self.remaining_bytes,
                    self.profile,
                    self.control,
                )
            } else {
                self.image_placement(id, state.default_rgb.as_deref())
            }
            .map_err(|e| located(e, self.page_index, id, None))?;
            if let Content::Samples { grid } = &mut content {
                grid.pdf_image_policy = image_policy;
            }
            let [w, h] = dimensions.map(f64::from);
            let transform = multiply(state.matrix, [1. / w, 0., 0., -1. / h, 0., 1.]);
            self.add(
                state,
                content,
                None,
                (state.alpha, state.blend),
                transform,
                loc,
            )?;
            return Ok(None);
        }
        if self.active.len() >= bounds::MAX_DEPTH || !self.active.insert(id) {
            return Err(limit("Repeated or deep PDF form invocation"));
        }
        if let Some(scope) = self.mask_scopes.last_mut() {
            scope.visit_form(id, self.active.len());
        }
        if !field(d, b"Subtype")?.named(b"Form") {
            return Err(unsupported("Unsupported PDF XObject subtype"));
        }
        allowed(
            d,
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
        if d.get(b"Type".as_slice())
            .is_some_and(|v| !v.named(b"XObject"))
            || d.get(b"FormType".as_slice())
                .is_some_and(|v| !matches!(v, Value::Integer(1)))
        {
            return Err(unsupported("Unsupported PDF form type"));
        }
        let mut next = state.clone();
        if let Some(m) = d.get(b"Matrix".as_slice()) {
            next.matrix = multiply(state.matrix, numbers(pdf, m)?);
        }
        let [l, b, r, t] = rect(pdf, field(d, b"BBox")?)?;
        let corners = [[l, b], [r, b], [r, t], [l, t]].map(|p| map(next.matrix, p));
        let local = d
            .get(b"Resources".as_slice())
            .map(|v| pdf.resolve(v)?.dict())
            .transpose()?
            .unwrap_or(resources);
        next.default_rgb = self.default_rgb(local)?;
        let enclosing = self.blend_profile.clone();
        let group = d
            .get(b"Group".as_slice())
            .map(|v| match state.mask_source {
                Some(mode) => self.mask_group(v, mode, false),
                None => self.group(v, local, next.default_rgb.as_ref(), false),
            })
            .transpose()?;
        let is_group = group.as_ref().map(|g| g.isolated);
        self.used_alpha_group_blend |= is_group == Some(true)
            && state.mask_source == Some(crate::artwork_masks::Mode::Alpha)
            && state.blend != BlendMode::Normal;
        next.calibrated_blend = self.blend_profile.is_some();
        if is_group == Some(true)
            && state.mask_source.is_none()
            && state.blend != BlendMode::Normal
            && enclosing.is_none()
            && self.blend_profile.is_some()
        {
            return Err(unsupported(
                "A calibrated PDF form with an invocation blend requires an enclosing RGB blending profile",
            ));
        }
        if is_group == Some(false) && state.blend != BlendMode::Normal {
            return Err(unsupported(
                "A nonisolated PDF transparency group with an invocation blend cannot be represented",
            ));
        }
        let composite = if is_group.is_some() {
            if state.fill_overprint {
                return Err(unsupported(
                    "PDF transparency-form invocation overprint is unsupported",
                ));
            }
            next.in_isolated_or_faded_form |=
                is_group == Some(true) || next.alpha != 1. || next.blend != BlendMode::Normal;
            let composite = (next.alpha, next.blend);
            next.alpha = 1.;
            next.stroke.alpha = 1.;
            next.blend = Default::default();
            composite
        } else {
            (1., Default::default())
        };
        if corners.iter().flatten().any(|p| !p.is_finite()) {
            return Err(limit("PDF form bounds overflow"));
        }
        let mask = is_group
            .and_then(|_| next.soft_mask.take())
            .map(Rc::unwrap_or_clone);
        self.enter_group(
            &mut next,
            Some((
                Geometry::Polygon {
                    points: corners.to_vec(),
                },
                FillRule::Nonzero,
            )),
            is_group,
            mask,
            composite,
            loc,
        )?;
        if let Some(group) = group.filter(|g| g.isolated) {
            if group.device.is_some() || group.profile.is_some() {
                next.isolated_rgb =
                    group.device == Some(ProcessSpace::Rgb) || group.profile.is_some();
            }
            let item = self.document.items.last_mut().expect("isolated PDF group");
            item.pdf_device_blending_space = group.device;
            if (group.device == Some(crate::vector_canvas::ProcessSpace::Cmyk)
                || group.profile.is_some())
                && let Some(clip) = &mut item.clip
            {
                clip.pdf_form_box = true;
            }
            if let Some(profile) = group.profile {
                item.pdf_blending_profile = Some(self.profiles.retain(&profile)?);
            }
        }
        let mut program = program::Program::default();
        program.append(id, self.decode(id)?);
        Ok(Some(Form {
            program,
            resources: local,
            state: next,
            scope: FormScope { id, enclosing },
        }))
    }

    pub fn leave_form(&mut self, scope: FormScope) {
        self.blend_profile = scope.enclosing;
        self.active.remove(&scope.id);
    }
}

fn rectangle_bounds(geometry: &Geometry) -> Option<[f64; 4]> {
    use crate::model::PathCommand::{Close, Line, Move};
    let [a, b, c, d] = match geometry {
        Geometry::Polygon { points } => <[_; 4]>::try_from(points.as_slice()).ok()?,
        Geometry::Path { commands } => match commands.as_slice() {
            [
                Move { to: a },
                Line { to: b },
                Line { to: c },
                Line { to: d },
                Close {},
            ] => [*a, *b, *c, *d],
            _ => return None,
        },
        _ => return None,
    };
    crate::geometry::axis_aligned_box([a, b, c, d])
}

pub(super) fn graphics_state<'a>(
    drawing: &mut Drawing<'a>,
    resources: &'a Dict,
    name: &[u8],
    state: &mut State,
    loc: (Id, usize),
) -> Result<(), Error> {
    let pdf = drawing.pdf;
    let d = pdf
        .resolve(resource(pdf, resources, b"ExtGState", name)?)?
        .dict()?;
    allowed(
        d,
        &[
            b"Type",
            b"ca",
            b"CA",
            b"D",
            b"BM",
            b"SMask",
            b"OP",
            b"op",
            b"OPM",
            b"RI",
            b"UseBlackPtComp",
        ],
    )?;
    for (key, v) in d {
        let v = pdf.resolve(v)?;
        match key.as_slice() {
            b"Type" if v.named(b"ExtGState") => {}
            b"D" => {
                let Value::Array(pair) = v else {
                    return Err(invalid("Expected a PDF dash pattern and phase"));
                };
                let [array, phase] = pair.as_slice() else {
                    return Err(invalid("Expected a PDF dash pattern and phase"));
                };
                state.stroke.dash = program::dash_pattern(
                    pdf.resolve(array)?,
                    number(pdf.resolve(phase)?)?,
                    |v| number(pdf.resolve(v)?),
                )?;
            }
            b"RI" => {
                let Value::Name(name) = v else {
                    return Err(invalid("Expected a PDF rendering intent name"));
                };
                state.intent = icc::intent(name)?;
            }
            b"UseBlackPtComp" => {
                if !pdf.declares_pdf_2()? || !(v.named(b"Default") || v.named(b"OFF")) {
                    return Err(unsupported(
                        "PDF black-point compensation requires PDF 2.0 Default or OFF",
                    ));
                }
                state.black_point = if v.named(b"Default") {
                    PdfBlackPoint::ReaderDefault
                } else {
                    PdfBlackPoint::Off
                };
            }
            b"ca" | b"CA" => {
                let n = number(v)?;
                if !(0. ..=1.).contains(&n) {
                    return Err(invalid("PDF alpha must be in range"));
                }
                if key == b"ca" {
                    state.alpha = n;
                } else {
                    state.stroke.alpha = n;
                }
            }
            b"BM" if v.named(b"Compatible") => state.blend = Default::default(),
            b"BM" => {
                state.blend = crate::blending::MODES
                    .into_iter()
                    .find(|mode| {
                        crate::pdf::blend_name(*mode).is_some_and(|name| v.named(name.as_bytes()))
                    })
                    .ok_or_else(|| unsupported("Unsupported PDF blend mode"))?;
                if matches!(state.blend, BlendMode::ColorBurn | BlendMode::ColorDodge)
                    && !pdf.declares_pdf_2()?
                {
                    return Err(unsupported(
                        "PDF color burn and color dodge require the PDF 2.0 endpoint rules",
                    ));
                }
            }
            b"SMask" if v.named(b"None") => state.soft_mask = None,
            b"SMask" => {
                state.soft_mask = Some(Rc::new(drawing.read_mask(
                    v.dict()?,
                    resources,
                    state,
                    loc,
                )?));
            }
            b"OP" | b"op" => {
                let Value::Bool(enabled) = v else {
                    return Err(invalid("PDF overprint flag must be boolean"));
                };
                if key == b"op" || !d.contains_key(b"op".as_slice()) {
                    state.fill_overprint = *enabled;
                }
                if key == b"OP" {
                    state.stroke.overprint = *enabled;
                }
            }
            b"OPM" => {
                state.overprint_mode = match v {
                    Value::Integer(0) => crate::swatches::Overprint::Preserve,
                    Value::Integer(1) => crate::swatches::Overprint::PreserveNonzero,
                    _ => return Err(unsupported("PDF overprint mode must be zero or one")),
                };
            }
            _ => {
                return Err(unsupported(&format!(
                    "Unsupported PDF graphics state /{}",
                    String::from_utf8_lossy(key)
                )));
            }
        }
    }
    Ok(())
}
