//! Original PDF appearance delivery using paths, transparency groups and images.
//! Snapshots remain the editable source; no external application or converter is used.
use crate::{
    Error, ExportFormat, assets, boards, geometry, metadata, model::*, scene, sessions::Resources,
};
use base64::{Engine, engine::general_purpose::STANDARD};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::io::Write;

mod artwork;
mod backdrop;
mod combined;
mod ink_backdrop;
mod inks;
pub(crate) use inks::process_tint_program;
mod knockout;
mod marks;
mod opacity;
mod paper;
mod prepress;
mod print;
mod recipe;
mod searchable;
pub use marks::Marks;
pub use prepress::{PrepressOptions, SpotFallback};
pub use print::PrintOptions;
pub use recipe::InkOptions;
pub use searchable::TextDelivery;

pub use crate::limits::pdf::MAX_COMMANDS;
pub use crate::limits::pdf::MAX_IMAGE_PIXELS;
pub use crate::limits::pdf::MAX_OBJECTS;

#[derive(Clone, Debug, Default, Deserialize, Serialize, JsonSchema)]
#[serde(default, deny_unknown_fields)]
pub struct Options {
    pub artboards: Option<boards::Selection>,
    pub include_bleed: bool,
    pub color: ColorDelivery,
    /// Deliver searchable text with embedded fonts or retain the historical outlines.
    #[serde(skip_serializing_if = "TextDelivery::is_outlines")]
    pub text: TextDelivery,
    /// Preserve ordinary dashed paths as editable PDF centerlines.
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub editable_dashes: bool,
    /// Physical crop and registration marks for vector page delivery.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub marks: Option<Marks>,
    /// Opaque sRGB paper behind the completed vector display artwork.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub matte: Option<[u8; 3]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub print: Option<PrintOptions>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub ink_recipe: Option<InkOptions>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub prepress: Option<PrepressOptions>,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ColorDelivery {
    #[default]
    Display,
    NativeInks,
    /// Retain native ink operands without assigning a page blending space.
    NativeInksUngrouped,
}

fn unsupported(message: &str) -> Error {
    Error::new("UNSUPPORTED", message)
}

// PDF numbers have no exponent notation. Rust's f64 Display uses positional,
// shortest round-trip decimal notation, including subnormal values.
fn number(value: f64) -> Result<String, Error> {
    if !value.is_finite() {
        return Err(limit("Nonfinite PDF coordinate"));
    }
    Ok(if value == 0.0 {
        "0".into()
    } else {
        value.to_string()
    })
}
fn numbers(values: &[f64]) -> Result<String, Error> {
    Ok(values
        .iter()
        .map(|&v| number(v))
        .collect::<Result<Vec<_>, _>>()?
        .join(" "))
}
fn xml(value: &str) -> String {
    value
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
}

#[derive(Default)]
struct Writer {
    text: searchable::Registry,
    control: crate::control::Control,
    objects: Vec<Vec<u8>>,
    bytes: usize,
    commands: usize,
    pixels: u64,
    profiled_palette_images: usize,
    grid_mask_samples: u64,
    grid_masks: usize,
    artwork_alpha_masks: usize,
    artwork_luminance_masks: usize,
    knockout_groups: usize,
    knockout_field_masks: usize,
    backdrop_groups: usize,
    uses_backdrop_division: bool,
    external_overprints: usize,
    form_visits: Option<BTreeMap<usize, usize>>,
    // On knockout pages, record the longest form/mask dependency chain for
    // each reusable resource. Siblings on separate branches do not add depth.
    form_depths: Option<BTreeMap<usize, usize>>,
    native_inks: bool,
    ungrouped_page: bool,
    swatches: BTreeMap<String, crate::swatches::Swatch>,
    ink_spaces: BTreeMap<String, usize>,
    process_overprint_spaces: BTreeMap<u8, usize>,
    page_has_spot_paint: bool,
    page_requires_backdrop: bool,
    page_bbox: String,
    gradient_opacity_masks: usize,
    page_uses_blends: bool,
    non_normal_modes: BTreeSet<&'static str>,
    device_profiles: BTreeMap<String, usize>,
    profiled_paints: usize,
    blend_space: Option<String>,
    device_blend_space: Option<crate::vector_canvas::ProcessSpace>,
    default_rgb: Option<usize>,
    working_rgb_resource: Option<usize>,
    registration_space: Option<usize>,
    registration_paints: usize,
    editable_dashes: bool,
    dashed_pens: usize,
    explicit_black_point: bool,
    reader_black_point: bool,
}
impl Writer {
    fn blend_state(&mut self, mode: BlendMode, opacity: f64) -> Result<&'static str, Error> {
        let name = blend_name(mode)
            .ok_or_else(|| unsupported("Blend mode has no standard PDF equivalent"))?;
        if mode != BlendMode::Normal {
            self.non_normal_modes.insert(name);
        }
        self.page_requires_backdrop |= opacity != 1.0 || mode != BlendMode::Normal;
        Ok(name)
    }
    fn use_rgb_blending(&mut self, profile: &crate::profiles::Profile) -> Result<bool, Error> {
        let encoding = crate::profiles::rgb_blending_endpoint(profile)?;
        let space = inks::device_space(self, &encoding)?;
        let working_space = inks::device_space(self, &crate::swatches::device::display())?;
        let working = space == working_space;
        self.blend_space = Some(space);
        if self.working_rgb_resource.is_none() {
            self.working_rgb_resource = Some(self.add(working_space)?);
        }
        self.default_rgb = self.working_rgb_resource;
        Ok(working)
    }
    fn working_paint_policy(&mut self, stream: &mut Stream) -> Result<(), Error> {
        self.explicit_black_point = true;
        let policy =
            self.add("<< /Type /ExtGState /RI /RelativeColorimetric /UseBlackPtComp /OFF >>")?;
        stream.use_resource("ExtGState", policy, "gs");
        Ok(())
    }
    fn isolated_form(&mut self, stream: &Stream) -> Result<usize, Error> {
        let dictionary = format!(
            "/Type /XObject /Subtype /Form /BBox [{}] /Group << /S /Transparency /I true /CS {} >> /Resources {}",
            self.page_bbox,
            self.group_space(),
            stream.dictionary(None)
        );
        self.form(&dictionary, stream)
    }
    fn form(&mut self, dictionary: &str, stream: &Stream) -> Result<usize, Error> {
        let id = self.content_stream(dictionary, stream.content.as_bytes())?;
        self.record_form_depth(
            id,
            stream
                .resources
                .values()
                .flatten()
                .chain(&stream.repeated_uses),
        )
    }
    fn mask_state(&mut self, dictionary: String, form: usize) -> Result<usize, Error> {
        let id = self.add(dictionary)?;
        self.record_form_depth(id, std::iter::once(&form))
    }
    fn record_form_depth<'a>(
        &mut self,
        id: usize,
        references: impl Iterator<Item = &'a usize> + Clone,
    ) -> Result<usize, Error> {
        if let Some(visits) = &mut self.form_visits {
            let count = references.clone().try_fold(1usize, |n, child| {
                let total = n + visits.get(child).copied().unwrap_or(1);
                (total <= crate::limits::pdf::MAX_BACKDROP_FORM_VISITS)
                    .then_some(total)
                    .ok_or_else(|| {
                        limit("PDF backdrop composition exceeds the expanded form reference budget")
                    })
            })?;
            visits.insert(id, count);
        }
        if let Some(depths) = &mut self.form_depths {
            let depth = 1 + references
                .filter_map(|child| depths.get(child))
                .max()
                .copied()
                .unwrap_or(0);
            if depth > crate::limits::pdf::MAX_KNOCKOUT_FORM_DEPTH {
                return Err(limit(
                    "PDF knockout page exceeds the supported form and soft-mask reference depth",
                ));
            }
            depths.insert(id, depth);
        }
        Ok(id)
    }
    fn group_space(&self) -> &str {
        use crate::vector_canvas::ProcessSpace;
        self.blend_space
            .as_deref()
            .unwrap_or(match self.device_blend_space {
                Some(ProcessSpace::Cmyk) => "/DeviceCMYK",
                Some(ProcessSpace::Rgb) => "/DeviceRGB",
                None if self.native_inks => "/DeviceCMYK",
                None => "/DeviceRGB",
            })
    }
    fn declared_group_space(&self) -> Option<&str> {
        (!self.ungrouped_page || self.device_blend_space.is_some() || self.blend_space.is_some())
            .then(|| self.group_space())
    }
    fn add(&mut self, data: impl Into<Vec<u8>>) -> Result<usize, Error> {
        self.control.check()?;
        let data = data.into();
        self.bytes += data.len() + 64;
        if self.bytes > crate::publish::MAX_OUTPUT_BYTES || self.objects.len() >= MAX_OBJECTS {
            return Err(limit(&format!(
                "PDF exceeds its {} MiB or object budget",
                crate::publish::MAX_OUTPUT_BYTES as f64 / 1_048_576.0
            )));
        }
        self.objects.push(data);
        Ok(self.objects.len())
    }
    fn replace(&mut self, id: usize, data: String) -> Result<(), Error> {
        self.bytes += data.len();
        if self.bytes > crate::publish::MAX_OUTPUT_BYTES {
            return Err(limit(&format!(
                "PDF exceeds {} MiB",
                crate::publish::MAX_OUTPUT_BYTES as f64 / 1_048_576.0
            )));
        }
        self.objects[id - 1] = data.into_bytes();
        Ok(())
    }
    fn stream(&mut self, entries: &str, data: &[u8]) -> Result<usize, Error> {
        if data.len() > crate::publish::MAX_OUTPUT_BYTES {
            return Err(limit(&format!(
                "PDF stream exceeds {} MiB",
                crate::publish::MAX_OUTPUT_BYTES as f64 / 1_048_576.0
            )));
        }
        let mut bytes = format!("<< {entries} /Length {} >>\nstream\n", data.len()).into_bytes();
        bytes.extend_from_slice(data);
        bytes.extend_from_slice(b"\nendstream");
        self.add(bytes)
    }
    fn content_stream(&mut self, entries: &str, data: &[u8]) -> Result<usize, Error> {
        const FILTER: &str = " /Filter /FlateDecode";
        if self.bytes + data.len() > crate::publish::MAX_OUTPUT_BYTES {
            return Err(limit(
                "PDF content exceeds the output byte budget before compression",
            ));
        }
        if data.len() < crate::limits::pdf::MIN_FLATE_CONTENT_BYTES {
            return self.stream(entries, data);
        }
        let mut encoder = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::fast());
        let encode_error = |_| Error::new("EXPORT_ERROR", "Unable to compress PDF content");
        for chunk in data.chunks(crate::limits::publish::IO_CHUNK_BYTES) {
            self.control.check()?;
            encoder.write_all(chunk).map_err(encode_error)?;
        }
        let encoded = encoder.finish().map_err(encode_error)?;
        let plain_size = data.len() + data.len().to_string().len();
        let filtered_size = encoded.len() + encoded.len().to_string().len() + FILTER.len();
        if filtered_size >= plain_size {
            return self.stream(entries, data);
        }
        // Charge the original object size even though fewer bytes are stored.
        // This preserves the document-wide budget for decoded drawing commands.
        self.bytes += plain_size - filtered_size;
        self.stream(&format!("{entries}{FILTER}"), &encoded)
    }
    fn charge_commands(&mut self, count: usize) -> Result<(), Error> {
        self.commands += count;
        if self.commands > MAX_COMMANDS {
            return Err(limit(&format!("PDF path commands exceed {MAX_COMMANDS}")));
        }
        Ok(())
    }
    fn path(&mut self, output: &mut String, shape: &Geometry, matrix: Matrix) -> Result<(), Error> {
        // Stored paths have already passed document validation. Generated
        // outlines have their own larger budget; expanding them again would
        // incorrectly apply the stored-path limit to the finished stroke.
        let expanded;
        let path = if matches!(shape, Geometry::Path { .. }) {
            shape
        } else {
            expanded = crate::primitives::expand(shape)?;
            &expanded
        };
        let Geometry::Path { commands } = path else {
            unreachable!()
        };
        self.charge_commands(commands.len())?;
        for command in commands {
            self.control.check()?;
            let (points, op) = match *command {
                PathCommand::Move { to } => (vec![to], "m"),
                PathCommand::Line { to } => (vec![to], "l"),
                PathCommand::Cubic {
                    control1,
                    control2,
                    to,
                } => (vec![control1, control2, to], "c"),
                PathCommand::Close {} => (vec![], "h"),
            };
            for point in points {
                output.push_str(&numbers(&geometry::map(matrix, point))?);
                output.push(' ');
            }
            output.push_str(op);
            output.push('\n');
            if self.bytes + output.len() > crate::publish::MAX_OUTPUT_BYTES {
                return Err(limit(&format!(
                    "PDF path data exceeds {} MiB",
                    crate::publish::MAX_OUTPUT_BYTES as f64 / 1_048_576.0
                )));
            }
        }
        Ok(())
    }
    fn corrected_blend_endpoints(&self) -> bool {
        self.non_normal_modes.contains("ColorDodge") || self.non_normal_modes.contains("ColorBurn")
    }
    fn version(&self) -> &'static str {
        if self.explicit_black_point
            || self.corrected_blend_endpoints()
            || self.uses_backdrop_division
            || self.backdrop_groups > 0
            || self.knockout_field_masks > 0
        {
            "2.0"
        } else {
            "1.7"
        }
    }
    fn finish(self, root: usize, info: usize) -> Result<Vec<u8>, Error> {
        let mut bytes = format!("%PDF-{}\n", self.version()).into_bytes();
        bytes.extend_from_slice(b"%\xe2\xe3\xcf\xd3\n");
        let mut offsets = vec![0];
        self.control.check()?;
        for (i, object) in self.objects.iter().enumerate() {
            self.control.check()?;
            offsets.push(bytes.len());
            bytes.extend_from_slice(format!("{} 0 obj\n", i + 1).as_bytes());
            bytes.extend_from_slice(object);
            bytes.extend_from_slice(b"\nendobj\n");
        }
        let start = bytes.len();
        bytes.extend_from_slice(
            format!("xref\n0 {}\n0000000000 65535 f \n", offsets.len()).as_bytes(),
        );
        for offset in &offsets[1..] {
            bytes.extend_from_slice(format!("{offset:010} 00000 n \n").as_bytes());
        }
        bytes.extend_from_slice(format!("trailer\n<< /Size {} /Root {root} 0 R /Info {info} 0 R >>\nstartxref\n{start}\n%%EOF\n", offsets.len()).as_bytes());
        if bytes.len() > crate::publish::MAX_OUTPUT_BYTES {
            return Err(limit(&format!(
                "PDF exceeds {} MiB",
                crate::publish::MAX_OUTPUT_BYTES as f64 / 1_048_576.0
            )));
        }
        Ok(bytes)
    }
}

#[derive(Clone, Default)]
struct Stream {
    content: String,
    resources: BTreeMap<&'static str, BTreeSet<usize>>,
    repeated_uses: Vec<usize>,
    rgb8_solids: BTreeSet<String>,
    default_rgb: Option<usize>,
    artwork_blend_space: Option<String>,
    mask_mode: Option<crate::artwork_masks::Mode>,
    // Actual native artwork visible to a paint inside a pass-through knockout.
    ink_entry: Option<ink_backdrop::Entry>,
    path_commands: usize,
}
impl Stream {
    fn path(&mut self, writer: &mut Writer, shape: &Geometry, matrix: Matrix) -> Result<(), Error> {
        let before = writer.commands;
        writer.path(&mut self.content, shape, matrix)?;
        self.path_commands += writer.commands - before;
        Ok(())
    }
    fn solid_color(&mut self, rgb: [f64; 3]) -> Result<(), Error> {
        if self.mask_mode.is_some() {
            let [r, g, b] = rgb;
            let gray = crate::artwork_masks::encoded_luminance(r, g, b);
            self.content.push_str(&format!("{} g\n", number(gray)?));
        } else {
            self.content.push_str(&format!("{} rg\n", numbers(&rgb)?));
        }
        Ok(())
    }

    fn use_resource(&mut self, category: &'static str, id: usize, op: &str) {
        if !self.resources.entry(category).or_default().insert(id)
            && matches!(category, "XObject" | "ExtGState")
        {
            self.repeated_uses.push(id);
        }
        self.content.push_str(&format!("/R{id} {op}\n"));
    }
    fn dictionary(&self, marks: Option<usize>) -> String {
        let mut entries: BTreeMap<_, Vec<_>> = self
            .resources
            .iter()
            .map(|(kind, ids)| {
                (
                    *kind,
                    ids.iter().map(|id| format!("/R{id} {id} 0 R")).collect(),
                )
            })
            .collect();
        if !self.rgb8_solids.is_empty() {
            let base = self
                .default_rgb
                .map_or_else(|| "/DeviceRGB".into(), |id| format!("{id} 0 R"));
            let spaces = entries.entry("ColorSpace").or_default();
            for rgb in &self.rgb8_solids {
                spaces.push(format!("/C{rgb} [/Indexed {base} 0 <{rgb}>]"));
            }
        }
        if let Some(id) = self.default_rgb {
            entries
                .entry("ColorSpace")
                .or_default()
                .push(format!("/DefaultRGB {id} 0 R"));
        }
        if let Some(id) = marks {
            entries
                .entry("ColorSpace")
                .or_default()
                .push(format!("/Marks {id} 0 R"));
        }
        if let Some(space) = &self.artwork_blend_space {
            entries
                .entry("ColorSpace")
                .or_default()
                .push(format!("/ArtworkBlend {space}"));
        }
        let entries = entries
            .iter()
            .map(|(kind, values)| format!("/{kind} << {} >>", values.join(" ")))
            .collect::<Vec<_>>()
            .join(" ");
        format!("<< {entries} >>")
    }
}
pub(crate) fn blend_name(mode: BlendMode) -> Option<&'static str> {
    Some(match mode {
        BlendMode::Normal => "Normal",
        BlendMode::Multiply => "Multiply",
        BlendMode::Screen => "Screen",
        BlendMode::Darken => "Darken",
        BlendMode::Lighten => "Lighten",
        BlendMode::ColorBurn => "ColorBurn",
        BlendMode::ColorDodge => "ColorDodge",
        BlendMode::Overlay => "Overlay",
        BlendMode::HardLight => "HardLight",
        BlendMode::SoftLight => "SoftLight",
        BlendMode::Difference => "Difference",
        BlendMode::Exclusion => "Exclusion",
        BlendMode::Hue => "Hue",
        BlendMode::Saturation => "Saturation",
        BlendMode::Color => "Color",
        BlendMode::Luminosity => "Luminosity",
        _ => return None,
    })
}

fn graphics_state(
    writer: &mut Writer,
    stream: &mut Stream,
    opacity: f64,
    mode: BlendMode,
) -> Result<(), Error> {
    let id = graphics_state_object(writer, opacity, mode)?;
    stream.use_resource("ExtGState", id, "gs");
    Ok(())
}

fn graphics_state_object(
    writer: &mut Writer,
    opacity: f64,
    mode: BlendMode,
) -> Result<usize, Error> {
    let name = writer.blend_state(mode, opacity)?;
    writer.add(format!(
        "<< /Type /ExtGState /ca {} /CA {} /BM /{name} /SMask /None /OP false /op false /OPM 0 >>",
        number(opacity)?,
        number(opacity)?
    ))
}

fn clip(
    writer: &mut Writer,
    stream: &mut Stream,
    shape: &Geometry,
    matrix: Matrix,
    rule: FillRule,
) -> Result<(), Error> {
    stream.path(writer, shape, matrix)?;
    stream.content.push_str(if rule == FillRule::EvenOdd {
        "W* n\n"
    } else {
        "W n\n"
    });
    Ok(())
}

fn gradient(
    writer: &mut Writer,
    stream: &mut Stream,
    field: &crate::paint::Field,
    paint_matrix: Matrix,
    paint_state: Option<usize>,
) -> Result<(), Error> {
    use crate::paint::{Field, Interpolation, Spread};
    let (kind, mut coordinates, stops, spread, space) = match field {
        Field::Linear {
            start,
            end,
            stops,
            spread,
            space,
            ..
        } => (
            2,
            vec![start[0], start[1], end[0], end[1]],
            stops,
            spread,
            space,
        ),
        Field::Radial {
            center,
            radius,
            stops,
            spread,
            space,
            ..
        } => (
            3,
            vec![center[0], center[1], 0.0, center[0], center[1], *radius],
            stops,
            spread,
            space,
        ),
        _ => {
            return Err(unsupported(
                "PDF currently supports solid, axial and radial paints",
            ));
        }
    };
    if *spread != Spread::Pad || *space != Interpolation::Srgb {
        return Err(unsupported(
            "PDF gradients require pad spread and encoded-sRGB interpolation",
        ));
    }
    // Extend endpoint colors and retain duplicated-offset discontinuities by
    // selecting the last stop to the right and first stop to the left.
    let mut positions = vec![0.0];
    for stop in stops {
        if stop.offset > *positions.last().unwrap() {
            positions.push(stop.offset);
        }
    }
    if *positions.last().unwrap() < 1.0 {
        positions.push(1.0);
    }
    // Extend the function beyond the final stop so its right-continuous value
    // supplies padding even when offset 1 is a discontinuity. Doubling both the
    // shading extent and domain preserves the original gradient slope.
    // Color and opacity fields for translucent artwork share the stitched
    // sampling grid, including when the artwork is placed on a marked sheet.
    let direct = matches!(stops.as_slice(), [a, b]
        if a.offset == 0. && b.offset == 1. && a.color.rgba()[3] == 1. && b.color.rgba()[3] == 1.);
    if !direct {
        positions.push(2.0);
        if kind == 2 {
            coordinates[2] = 2.0 * coordinates[2] - coordinates[0];
            coordinates[3] = 2.0 * coordinates[3] - coordinates[1];
        } else {
            coordinates[5] *= 2.0;
        }
    }
    let coords = numbers(&coordinates)?;
    let transform = numbers(&geometry::multiply(paint_matrix, field.transform()))?;
    // An alpha mask uses the coverage of its gradient. Preserve colored
    // stops in display RGB so the next editor can recover every byte.
    let channels = match stream.mask_mode {
        None => ShadingChannels::Rgb,
        Some(crate::artwork_masks::Mode::Alpha)
            if stops.iter().any(|s| {
                let [r, g, b, _] = s.color.rgba();
                r != g || g != b
            }) =>
        {
            ShadingChannels::Rgb
        }
        Some(_) => ShadingChannels::Luminance,
    };
    let color = gradient_shading(writer, kind, &coords, stops, &positions, channels)?;
    let alpha = stops[0].color.rgba()[3];
    if stops.iter().all(|s| s.color.rgba()[3] == alpha) {
        graphics_state(writer, stream, alpha, BlendMode::Normal)?;
    } else {
        let opacity = gradient_shading(
            writer,
            kind,
            &coords,
            stops,
            &positions,
            ShadingChannels::Alpha,
        )?;
        // The mask is established in the item's page coordinates. Apply the
        // paint transform inside the mask, just as for the color shading below.
        let mut mask_stream = Stream {
            default_rgb: writer.default_rgb,
            content: format!("{transform} cm\n"),
            ..Stream::default()
        };
        mask_stream.use_resource("Shading", opacity, "sh");
        let field = opacity::field(
            writer,
            mask_stream,
            crate::artwork_masks::Mode::Luminance,
            0.0,
        )?;
        graphics_state(writer, stream, 1.0, BlendMode::Normal)?;
        let state = field.state(writer, 1.0)?;
        stream.use_resource("ExtGState", state, "gs");
        writer.page_requires_backdrop = true;
        writer.gradient_opacity_masks += 1;
    }
    if writer.ungrouped_page && writer.blend_space.is_some() {
        // On a marked sheet the calibrated group has no page policy to inherit.
        writer.working_paint_policy(stream)?;
    }
    if let Some(state) = paint_state {
        stream.use_resource("ExtGState", state, "gs");
        writer.page_requires_backdrop = true;
    }
    stream.content.push_str(&format!("{transform} cm\n"));
    stream.use_resource("Shading", color, "sh");
    Ok(())
}

enum ShadingChannels {
    Rgb,
    Luminance,
    Alpha,
}

fn gradient_shading(
    writer: &mut Writer,
    kind: u8,
    coords: &str,
    stops: &[crate::paint::Stop],
    positions: &[f64],
    channels: ShadingChannels,
) -> Result<usize, Error> {
    let space = match channels {
        ShadingChannels::Rgb => "DeviceRGB",
        _ => "DeviceGray",
    };
    let components = |color: crate::paint::StopColor| {
        let [r, g, b, a] = color.rgba();
        match channels {
            ShadingChannels::Rgb => numbers(&[r, g, b]),
            ShadingChannels::Luminance if r == g && g == b => number(r),
            ShadingChannels::Luminance => number(crate::artwork_masks::encoded_luminance(r, g, b)),
            ShadingChannels::Alpha => number(a),
        }
    };
    let mut functions = Vec::new();
    for interval in positions.windows(2) {
        let lo = stops
            .iter()
            .rev()
            .find(|s| s.offset <= interval[0])
            .unwrap_or(&stops[0]);
        let hi = stops
            .iter()
            .find(|s| s.offset >= interval[1])
            .unwrap_or(stops.last().unwrap());
        let c0 = components(lo.color)?;
        let c1 = components(hi.color)?;
        let f = writer.add(format!(
            "<< /FunctionType 2 /Domain [0 1] /C0 [{c0}] /C1 [{c1}] /N 1 >>"
        ))?;
        functions.push(format!("{f} 0 R"));
    }
    if functions.len() == 1 {
        let function = &functions[0];
        return writer.add(format!("<< /ShadingType {kind} /ColorSpace /{space} /Domain [0 1] /Coords [{coords}] /Function {function} /Extend [true true] >>"));
    }
    let bounds = numbers(&positions[1..positions.len() - 1])?;
    let function = writer.add(format!(
        "<< /FunctionType 3 /Domain [0 2] /Functions [{}] /Bounds [{bounds}] /Encode [{}] >>",
        functions.join(" "),
        vec!["0 1"; functions.len()].join(" ")
    ))?;
    writer.add(format!("<< /ShadingType {kind} /ColorSpace /{space} /Domain [0 2] /Coords [{coords}] /Function {function} 0 R /Extend [true true] >>"))
}

fn flat_paint(writer: &mut Writer, stream: &mut Stream, paint: &Paint) -> Result<(), Error> {
    flat_paint_state(writer, stream, paint, 1., BlendMode::Normal)
}

fn flat_paint_state(
    writer: &mut Writer,
    stream: &mut Stream,
    paint: &Paint,
    opacity: f64,
    blend: BlendMode,
) -> Result<(), Error> {
    match paint {
        Paint::Solid(color) => {
            graphics_state(writer, stream, f64::from(color[3]) / 255.0 * opacity, blend)?;
            let [r, g, b, _] = *color;
            if writer.page_uses_blends && stream.mask_mode.is_none() {
                // A reader truncating a decimal RGB operand by one byte level
                // can turn a near-neutral hue gray or reverse a dodge result.
                // A single-entry Indexed space carries the source bytes exactly.
                let rgb = format!("{r:02x}{g:02x}{b:02x}");
                stream.content.push_str(&format!("/C{rgb} cs 0 scn\n"));
                stream.rgb8_solids.insert(rgb);
            } else {
                stream.solid_color([r, g, b].map(|v| f64::from(v) / 255.0))?;
            }
        }
        Paint::Precise(color) => {
            graphics_state(writer, stream, color.rgba[3] * opacity, blend)?;
            let [r, g, b, _] = color.rgba;
            stream.solid_color([r, g, b])?;
        }
        Paint::Named(reference) => inks::paint(writer, stream, reference, opacity, blend)?,
        Paint::Registration(r) => {
            if !writer.native_inks || stream.mask_mode.is_some() {
                return Err(unsupported(
                    "Registration ink requires native-ink PDF artwork delivery",
                ));
            }
            stream.use_resource("ColorSpace", marks::registration_space(writer)?, "cs");
            writer.registration_paints += 1;
            stream
                .content
                .push_str(&format!("{} scn\n", number(r.registration)?));
        }
        Paint::Field(_) => return Err(unsupported("A PDF text paint requires a uniform fill")),
    }
    Ok(())
}

fn paint(
    writer: &mut Writer,
    stream: &mut Stream,
    shape: &Geometry,
    shape_matrix: Matrix,
    paint: &Paint,
    paint_matrix: Matrix,
    rule: FillRule,
) -> Result<(), Error> {
    if let Some(entry) = stream.ink_entry.as_mut() {
        if let Paint::Named(reference) = paint
            && !reference.overprint.is_knockout()
        {
            return ink_backdrop::paint(writer, stream, shape, shape_matrix, rule, reference);
        }
        entry.invalidate();
    }
    stream.content.push_str("q\n");
    if let Paint::Field(field) = paint {
        clip(writer, stream, shape, shape_matrix, rule)?;
        gradient(writer, stream, field, paint_matrix, None)?;
    } else {
        flat_paint(writer, stream, paint)?;
        stream.path(writer, shape, shape_matrix)?;
        stream.content.push_str(if rule == FillRule::EvenOdd {
            "f*\n"
        } else {
            "f\n"
        });
    }
    stream.content.push_str("Q\n");
    Ok(())
}

fn image_matrix(world: Matrix, [width, height]: Point) -> Matrix {
    // The first image sample row is at the top of the PDF unit square.
    geometry::multiply(world, [width, 0., 0., -height, 0., height])
}

fn charge_image(writer: &mut Writer, width: u32, height: u32) -> Result<(), Error> {
    writer.pixels += u64::from(width) * u64::from(height);
    if writer.pixels + writer.grid_mask_samples > MAX_IMAGE_PIXELS {
        return Err(limit(&format!(
            "PDF image copies and opacity grids exceed {MAX_IMAGE_PIXELS} samples"
        )));
    }
    Ok(())
}

fn rgb_image_object(
    writer: &mut Writer,
    dimensions: [u32; 2],
    rgba: &[u8],
) -> Result<usize, Error> {
    let [width, height] = dimensions;
    charge_image(writer, width, height)?;
    let mut rgb = Vec::with_capacity(rgba.len() / 4 * 3);
    let mut gray = Vec::with_capacity(rgba.len() / 4);
    for pixel in rgba.as_chunks::<4>().0 {
        rgb.extend_from_slice(&pixel[..3]);
        gray.push(pixel[3]);
    }
    image_object(writer, dimensions, "/DeviceRGB", &rgb, &gray)
}

fn image_object(
    writer: &mut Writer,
    [width, height]: [u32; 2],
    space: &str,
    samples: &[u8],
    gray: &[u8],
) -> Result<usize, Error> {
    let mask = if gray.iter().any(|&a| a != 255) {
        writer.page_requires_backdrop = true;
        let id = writer.stream(&format!("/Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /DeviceGray /BitsPerComponent 8 /Interpolate false"), gray)?;
        format!("/SMask {id} 0 R")
    } else {
        String::new()
    };
    writer.stream(&format!("/Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace {space} /BitsPerComponent 8 /Interpolate false {mask}"), samples)
}

fn image(
    writer: &mut Writer,
    stream: &mut Stream,
    dimensions: [u32; 2],
    rgba: &[u8],
    size: [f64; 2],
    world: Matrix,
) -> Result<(), Error> {
    let id = rgb_image_object(writer, dimensions, rgba)?;
    place_image(stream, id, size, world)
}

fn indexed_image_object(
    writer: &mut Writer,
    data: &assets::Indexed,
    samples: &[u8],
    asset: &assets::ImageAsset,
    crop: assets::Crop,
) -> Result<usize, Error> {
    charge_image(writer, crop.width, crop.height)?;
    let width = asset.width;
    // The asset resolver verified this digest against the embedded ICC bytes.
    let cached = asset
        .provenance
        .as_ref()
        .and_then(|p| p.source_profile_sha256.as_ref())
        .and_then(|hash| writer.device_profiles.get(hash));
    let base = match cached {
        Some(id) => format!("[/ICCBased {id} 0 R]"),
        None => inks::device_space(writer, &data.encoding)?,
    };
    let high = data.lookup_hex.len() / (2 * data.encoding.space.channels()) - 1;
    let space = format!("[/Indexed {base} {high} <{}>]", data.lookup_hex);
    let len = crop.width as usize * crop.height as usize;
    let mut indices = Vec::with_capacity(len);
    let mut alpha = Vec::with_capacity(len);
    for y in crop.y..crop.y + crop.height {
        writer.control.check()?;
        let start = (y as usize * width as usize + crop.x as usize) * 2;
        let row = &samples[start..start + crop.width as usize * 2];
        for &[index, opacity] in row.as_chunks::<2>().0 {
            indices.push(index);
            alpha.push(opacity);
        }
    }
    writer.profiled_palette_images += 1;
    image_object(writer, [crop.width, crop.height], &space, &indices, &alpha)
}

fn place_image(stream: &mut Stream, id: usize, size: [f64; 2], world: Matrix) -> Result<(), Error> {
    stream.content.push_str("q\n");
    let matrix = image_matrix(world, size);
    stream
        .content
        .push_str(&format!("{} cm\n", numbers(&matrix)?));
    stream.use_resource("XObject", id, "Do");
    stream.content.push_str("Q\n");
    Ok(())
}

fn preflight(
    document: &Document,
    display_blends: bool,
    native_inks: bool,
    native_cmyk: bool,
) -> Result<(), Error> {
    let mut stroke_commands = 0;
    // Validate each page's inputs here, including hidden items. The writer
    // charges only painted copies to the cumulative delivery budget.
    let mut pixels = 0;
    let has_declared_blending = document.items.iter().any(Item::has_pdf_blending_space);
    for (i, item) in document.items.iter().enumerate() {
        if has_declared_blending
            && (item.has_pdf_blending_space() || item.content.is_knockout())
            && scene::ancestors(document, i)?.iter().any(|&p| {
                item.has_pdf_blending_space() && document.items[p].content.is_knockout()
                    || item.content.is_knockout() && document.items[p].has_pdf_blending_space()
            })
        {
            return Err(unsupported(
                "Native PDF knockout across an explicitly declared group blending space is unsupported",
            )
            .at_item(&item.id));
        }
        if !item.knockout_target.is_none() {
            return Err(unsupported("Vector PDF pages cannot preserve per-layer knockout targets. Use layered delivery to retain the edit or PNG to retain its appearance.").at_item(&item.id));
        }
        if blend_name(item.blend).is_none() {
            return Err(unsupported("Blend mode has no standard PDF equivalent").at_item(&item.id));
        }
        if item.blend != BlendMode::Normal
            && !display_blends
            && crate::artwork_masks::source_owner(document, i)?.is_none()
        {
            let rgb_blending = if has_declared_blending {
                scene::ancestors(document, i)?
                    .into_iter()
                    .map(|p| &document.items[p])
                    .find(|group| group.has_pdf_blending_space())
                    .map_or(document.output_profile.is_some(), |group| {
                        group.pdf_blending_profile.is_some()
                            || !native_cmyk
                                && group.pdf_device_blending_space
                                    == Some(crate::vector_canvas::ProcessSpace::Rgb)
                    })
            } else {
                document.output_profile.is_some()
            };
            if !native_inks || !rgb_blending {
                return Err(unsupported("Non-normal vector PDF blending requires working RGB display or a declared RGB ink blending space").at_item(&item.id));
            }
        }
        if item.content.is_knockout() && !(display_blends || native_cmyk) {
            return Err(unsupported("Vector PDF knockout groups require working-RGB display or native CMYK page blending").at_item(&item.id));
        }
        if !item.effects.is_empty()
            || !item.filters.is_empty()
            || !item.coverage.is_smooth()
            || item.pixel_warp.is_some()
            || item.clip_to.is_some()
        {
            return Err(unsupported(
                "PDF does not preserve effects, filters, dissolve, pixel warps or layer clipping",
            )
            .at_item(&item.id));
        }
        if let Some(mask) = item
            .mask
            .as_ref()
            .filter(|m| m.enabled && !m.constant && m.density != 0.0)
        {
            let [w, h] = mask.prepared_size();
            pixels += u64::from(w) * u64::from(h);
        }
        match &item.content {
            Content::Samples { grid } if grid.is_pdf_mask_sample()
                && crate::artwork_masks::source_owner(document, i)?.is_some() => {
                pixels += u64::from(grid.width) * u64::from(grid.height);
            }
            Content::Object { .. } => return Err(unsupported("PDF does not retain editable object sources; deliver an explicit image or snapshot").at_item(&item.id)),
            Content::Raw { .. } | Content::Samples { .. } | Content::StoredSamples { .. } => return Err(unsupported("PDF delivery does not yet preserve retained sample-grid depths; use TIFF or a snapshot").at_item(&item.id)),
            Content::Raster { sampling, .. } | Content::Image { sampling, .. } => {
                if *sampling != assets::Sampling::Nearest {
                    return Err(unsupported("PDF image delivery requires nearest sampling; consumer interpolation cannot promise an exact reconstruction kernel").at_item(&item.id));
                }
                if let Content::Raster { width, height, .. } = &item.content {
                    pixels += *width as u64 * *height as u64;
                }
                if let Content::Image { asset_id, crop, .. } = &item.content {
                    let asset = &document.assets[asset_id];
                    let crop = assets::crop(asset.width, asset.height, *crop)?;
                    pixels += crop.width as u64 * crop.height as u64;
                }
            }
            Content::Vector {
                stroke: Some(_), ..
            } => {
                stroke_commands += crate::strokes::generated_item_work(
                    item,
                    scene::world_transform(document, i)?,
                )?;
            }
            Content::Fill { dither, .. } if *dither != crate::paint::Dither::None => {
                return Err(
                    unsupported("PDF does not preserve ordered pixel dither").at_item(&item.id)
                );
            }
            Content::Adjustment { .. } => {
                return Err(
                    unsupported("PDF does not preserve adjustment layers").at_item(&item.id)
                );
            }
            _ => {}
        }
        if pixels > MAX_IMAGE_PIXELS {
            return Err(limit(&format!(
                "PDF image copies and opacity grids exceed {MAX_IMAGE_PIXELS} samples"
            ))
            .at_item(&item.id));
        }
    }
    if stroke_commands > MAX_COMMANDS as u64 {
        return Err(limit("PDF scene exceeds generated-path budget"));
    }
    Ok(())
}

#[derive(Default)]
struct PageResources {
    scalar_luminosity: bool,
    nested_gray_difference: bool,
    fonts: crate::fonts::Cache,
    text: TextDelivery,
    pixels: BTreeMap<String, assets::Pixels>,
    indexed_samples: BTreeMap<String, Vec<u8>>,
    layouts: BTreeMap<String, crate::text::Layout>,
    masks: crate::masks::PreparedDocument,
    artwork_masks: BTreeMap<String, opacity::States>,
    footprint_unions: BTreeSet<usize>,
    ink_entries: BTreeSet<usize>,
}

fn checked_layouts(
    document: &Document,
    fonts: &crate::fonts::Cache,
) -> Result<BTreeMap<String, crate::text::Layout>, Error> {
    let layouts = crate::text::prepare(document, fonts)?;
    for (id, layout) in &layouts {
        let world = scene::world_transform(document, scene::index(document, id)?)?;
        for path in &layout.paths {
            validate_world_geometry(&path.geometry, world)?;
        }
    }
    Ok(layouts)
}

fn item_clip(
    writer: &mut Writer,
    stream: &mut Stream,
    item: &Item,
    world: Matrix,
    use_form_box: bool,
) -> Result<(), Error> {
    let frame = matches!(item.content, Content::Frame { .. });
    if let Some(c) = item
        .clip
        .as_ref()
        .filter(|c| c.enabled && (frame || !use_form_box))
    {
        clip(
            writer,
            stream,
            &c.geometry,
            geometry::multiply(world, c.transform),
            c.fill_rule,
        )?;
    }
    if !use_form_box && let Content::Frame { frame } = &item.content {
        clip(writer, stream, &frame.geometry(), world, FillRule::Nonzero)?;
    }
    Ok(())
}

fn ink_form_box(item: &Item, world: Matrix, page: &Document) -> Result<Option<String>, Error> {
    if item.pdf_device_blending_space != Some(crate::vector_canvas::ProcessSpace::Cmyk)
        && item.pdf_blending_profile.is_none()
    {
        return Ok(None);
    }
    let (points, matrix) = match &item.content {
        Content::Frame { frame } => {
            let [w, h] = frame.size();
            ([[0., 0.], [w, 0.], [w, h], [0., h]], world)
        }
        Content::Group { .. } => {
            let Some(c) = item.clip.as_ref().filter(|c| c.enabled && c.pdf_form_box) else {
                return Ok(None);
            };
            let Geometry::Polygon { points } = &c.geometry else {
                return Ok(None);
            };
            let Ok(corners) = points.as_slice().try_into() else {
                return Ok(None);
            };
            (corners, geometry::multiply(world, c.transform))
        }
        _ => return Ok(None),
    };
    let Some([left, top, right, bottom]) =
        geometry::axis_aligned_box(points.map(|p| geometry::map(matrix, p)))
    else {
        return Ok(None);
    };
    let bounds = [
        left.max(0.),
        top.max(0.),
        right.min(f64::from(page.width)),
        bottom.min(f64::from(page.height)),
    ];
    (bounds[0] < bounds[2] && bounds[1] < bounds[3])
        .then(|| numbers(&bounds))
        .transpose()
}

/// Emit a centerline only when the PDF pen can keep its shape and color.
fn native_stroke(
    writer: &mut Writer,
    stream: &mut Stream,
    geometry: &Geometry,
    world: Matrix,
    stroke: &Stroke,
) -> Result<bool, Error> {
    if !stroke.scaling.is_object()
        || stroke.brush.is_some()
        || stroke.dash.is_some() && !writer.editable_dashes
        || !stroke.width_profile.is_empty()
        || stroke.start_arrow.is_some()
        || stroke.end_arrow.is_some()
    {
        return Ok(false);
    }
    if let Some(dash) = &stroke.dash
        && !dash.array.is_empty()
        && dash.array.iter().all(|&v| v == 0.)
    {
        // The document can use an all-zero pattern for a solid pen. PDF forbids it.
        return Ok(false);
    }
    let registration = matches!(stroke.color, Paint::Registration(_));
    if !registration {
        let Geometry::Path { commands } = geometry else {
            return Ok(false);
        };
        if stream.mask_mode.is_some()
            || writer.page_uses_blends
            || stream.default_rgb.is_some()
            || !crate::strokes::is_default_tolerance(&stroke.curve_tolerance)
            || crate::strokes::incompatible_point_cap(commands, stroke.cap)
        {
            return Ok(false);
        }
    }
    let operand = match &stroke.color {
        Paint::Registration(r) => {
            if !writer.native_inks || stream.mask_mode.is_some() {
                return Err(unsupported(
                    "Registration strokes require native-ink PDF artwork delivery",
                ));
            }
            format!("{} SCN", number(r.registration)?)
        }
        Paint::Solid([r, g, b, 255]) => format!(
            "{} RG",
            numbers(&[*r, *g, *b].map(|c| f64::from(c) / 255.))?
        ),
        Paint::Precise(v) if v.rgba[3] == 1. => format!("{} RG", numbers(&v.rgba[..3])?),
        Paint::Named(r) if writer.native_inks && writer.blend_space.is_none() => {
            let ink = crate::swatches::native(&writer.swatches, r)?;
            if ink.spot_id.is_some()
                || !ink.overprint.is_knockout()
                || ink.opacity != 1.
                || ink.tint != 1.
            {
                return Ok(false);
            }
            let crate::swatches::Process::Cmyk { components, .. } = ink.color else {
                return Ok(false);
            };
            format!("{} K", numbers(&components)?)
        }
        _ => return Ok(false),
    };
    stream.content.push_str("q\n");
    if let Some(entry) = &mut stream.ink_entry {
        entry.invalidate();
    }
    if registration {
        if stroke.dash.is_some() {
            graphics_state(writer, stream, 1., BlendMode::Normal)?;
        }
        stream.use_resource("ColorSpace", marks::registration_space(writer)?, "CS");
        writer.registration_paints += 1;
    } else {
        graphics_state(writer, stream, 1., BlendMode::Normal)?;
    }
    stream.content.push_str(&operand);
    stream.content.push('\n');
    let cap = match stroke.cap {
        Cap::Butt => 0,
        Cap::Round => 1,
        Cap::Square => 2,
    };
    let join = match stroke.join {
        Join::Miter => 0,
        Join::Round => 1,
        Join::Bevel => 2,
    };
    stream.content.push_str(&format!(
        "{} cm\n{} w\n{cap} J\n{join} j\n{} M\n",
        numbers(&world)?,
        number(stroke.width)?,
        number(stroke.miter_limit)?
    ));
    if let Some(dash) = &stroke.dash {
        stream.content.push_str(&format!(
            "[{}] {} d\n",
            numbers(&dash.array)?,
            number(dash.offset)?
        ));
        writer.dashed_pens += 1;
    }
    stream.path(writer, geometry, identity())?;
    stream.content.push_str("S\nQ\n");
    Ok(true)
}

fn item_paint(
    writer: &mut Writer,
    stream: &mut Stream,
    document: &Document,
    item: &Item,
    world: Matrix,
    resources: &PageResources,
) -> Result<(), Error> {
    match &item.content {
        Content::Text { .. } | Content::StoryFrame { .. } => {
            if let Some(geometry) =
                crate::text::clip_geometry(&item.content, &resources.layouts[&item.id])
            {
                clip(writer, stream, &geometry, world, FillRule::Nonzero)?;
            }
            if !resources.text.is_outlines()
                && searchable::paint_text(writer, stream, document, item, world, resources)?
            {
                return Ok(());
            }
            for path in &resources.layouts[&item.id].paths {
                paint(
                    writer,
                    stream,
                    &path.geometry,
                    world,
                    &path.fill,
                    world,
                    FillRule::Nonzero,
                )?;
            }
        }
        Content::Group { .. } => {}
        Content::Frame { frame } => {
            if let Some(color) = frame.background {
                paint(
                    writer,
                    stream,
                    &frame.geometry(),
                    world,
                    &Paint::Solid(color),
                    world,
                    FillRule::Nonzero,
                )?;
            }
        }
        Content::Vector {
            geometry,
            fill,
            stroke,
            fill_rule,
        } => {
            if let Some(fill) = fill {
                paint(writer, stream, geometry, world, fill, world, *fill_rule)?;
            }
            if let Some(stroke) = stroke
                && !native_stroke(writer, stream, geometry, world, stroke)?
                && let Some(outline) = crate::strokes::generate_placed(geometry, stroke, world)?
            {
                paint(
                    writer,
                    stream,
                    &outline,
                    stroke.scaling.matrix(world),
                    &stroke.color,
                    world,
                    FillRule::Nonzero,
                )?;
            }
        }
        Content::Image {
            asset_id,
            width,
            height,
            crop,
            ..
        } => {
            let pixels = &resources.pixels[asset_id];
            let crop = assets::crop(pixels.width, pixels.height, *crop)?;
            let id = if let assets::Storage::Indexed(data) = &document.assets[asset_id].storage {
                indexed_image_object(
                    writer,
                    data,
                    &resources.indexed_samples[asset_id],
                    &document.assets[asset_id],
                    crop,
                )?
            } else {
                rgb_image_object(writer, [crop.width, crop.height], &pixels.cropped(crop))?
            };
            place_image(stream, id, [*width, *height], world)?;
        }
        Content::Raster {
            width,
            height,
            rgba_hex,
            ..
        } => image(
            writer,
            stream,
            [*width, *height],
            &crate::render::unhex(rgba_hex),
            [*width as f64, *height as f64],
            world,
        )?,
        Content::Fill {
            width,
            height,
            paint: fill,
            ..
        } => paint(
            writer,
            stream,
            &Geometry::Rect {
                x: 0.0,
                y: 0.0,
                width: *width as f64,
                height: *height as f64,
            },
            world,
            fill,
            world,
            FillRule::Nonzero,
        )?,
        _ => {
            return Err(
                unsupported("PDF encountered unevaluated or unsupported content").at_item(&item.id),
            );
        }
    }
    Ok(())
}

fn items(
    writer: &mut Writer,
    output: &mut Stream,
    document: &Document,
    parent: Option<&Item>,
    resources: &PageResources,
    mut union: Option<&mut Stream>,
    entry: Option<usize>,
) -> Result<(), Error> {
    let mut knockout_group = if let Some(group) = parent.filter(|p| p.content.is_knockout()) {
        let depth = scene::ancestors(document, scene::index(document, &group.id)?)?.len();
        Some(knockout::Group::new(writer, depth))
    } else {
        None
    };
    // Definitions are top-level resources even when the only painted item is
    // a placed page. Count the same children we will actually emit.
    let mut children = scene::children(document, parent.map(|p| p.id.as_str()));
    children.retain(|&i| {
        let item = &document.items[i];
        item.visible
            && !matches!(
                item.content,
                Content::WorkPath { .. } | Content::MaskSource {} | Content::ComponentSource {}
            )
    });
    let ungrouped_inks = writer.native_inks && writer.ungrouped_page;
    let device_rgb = ungrouped_inks
        && writer.device_blend_space == Some(crate::vector_canvas::ProcessSpace::Rgb);
    let calibrated_inks = writer.native_inks
        && writer.blend_space.is_some()
        && output.mask_mode.is_none()
        && writer.form_depths.is_none()
        && writer.form_visits.is_none();
    let sole_ink_root = writer.native_inks
        && !writer.ungrouped_page
        && output.mask_mode.is_none()
        && writer.form_depths.is_none()
        && writer.form_visits.is_none()
        && parent.is_none()
        && children.len() == 1
        && crate::backgrounds::visible_matte(document).is_none();
    let sole_isolated_child = children.len() == 1
        && parent.is_some_and(|p| matches!(p.content, Content::Group { isolated: true, .. }));
    for i in children {
        writer.control.check()?;
        let item = &document.items[i];
        let world = scene::world_transform(document, i)?;
        // A form boundary can change a reader's cap coverage under shear.
        // A single opaque pen with no item-level compositing needs no form.
        if writer.editable_dashes
            && let Content::Vector {
                geometry,
                fill: None,
                stroke: Some(pen),
                ..
            } = &item.content
            && pen.dash.is_some()
            && item.opacity == 1.
            && item.fill_opacity == 1.
            && item.blend == BlendMode::Normal
            && item.clip.is_none()
            && item.mask.is_none()
            && item.artwork_mask.is_none()
            && !item.has_pdf_blending_space()
            && output.mask_mode.is_none()
            && knockout_group.is_none()
            && union.is_none()
            && native_stroke(writer, output, geometry, world, pen)
                .map_err(|e| e.at_item(&item.id))?
        {
            continue;
        }
        // On a CMYK sheet, fading a form around a single RGB shading
        // rounds its conversion against the backdrop twice in some readers.
        // Keep the alpha on the shading in the page's own blending space.
        if writer.native_inks
            && writer.declared_group_space() == Some("/DeviceCMYK")
            && parent.is_none()
            && output.mask_mode.is_none()
            && union.is_none()
            && item.artwork_mask.is_none()
            && !item.has_pdf_blending_space()
            && item.opacity * item.fill_opacity != 1.
            && let Some((field, geometry, rule)) = artwork::opaque_shading(item)
        {
            output.content.push_str("q\n");
            item_clip(writer, output, item, world, false)?;
            clip(writer, output, geometry, world, rule)?;
            let state =
                graphics_state_object(writer, item.opacity * item.fill_opacity, item.blend)?;
            gradient(writer, output, field, world, Some(state))?;
            output.content.push_str("Q\n");
            continue;
        }
        let direct_shading = match output.mask_mode {
            None => !writer.native_inks || device_rgb || writer.blend_space.is_some(),
            Some(crate::artwork_masks::Mode::Alpha) => {
                ungrouped_inks || writer.blend_space.is_some()
            }
            Some(crate::artwork_masks::Mode::Luminance) => false,
        };
        if direct_shading
            && knockout_group.is_none()
            && union.is_none()
            && let Some(mask) = resources.artwork_masks.get(&item.id)
            && mask.retained_pdf_form
            && let Some((field, geometry, rule)) = artwork::opaque_shading(item)
        {
            // Paint the recoverable mask on the primitive before the gradient
            // transform. A separate isolated form changes clipped stroke edges.
            output.content.push_str("q\n");
            let local = mask.enter_frame(output, world)?;
            item_clip(writer, output, item, local, false)?;
            clip(writer, output, geometry, local, rule)?;
            gradient(writer, output, field, local, Some(mask.paint))?;
            output.content.push_str("Q\n");
            continue;
        }
        if output.mask_mode.is_some()
            && let Content::Samples { grid } = &item.content
            && grid.is_pdf_mask_sample()
        {
            artwork::sampled_image(
                writer,
                output,
                item,
                world,
                grid,
                resources.artwork_masks.get(&item.id),
            )?;
            continue;
        }
        let artwork_state = resources.artwork_masks.get(&item.id);
        // Apply the recovered mask to its opaque fill. An isolated owner changes
        // sampled luminosity in print and can round alpha on an ungrouped page.
        let direct_masked_fill = artwork_state.is_some()
            && output.mask_mode.is_none()
            && knockout_group.is_none()
            && union.is_none()
            && item.mask.is_none()
            && !item.has_pdf_blending_space()
            && item.blend == BlendMode::Normal
            && item.artwork_mask.as_ref().is_some_and(|mask| {
                mask.enabled
                    && mask.pdf_form.is_some_and(|f| match mask.mode {
                        crate::artwork_masks::Mode::Luminance => {
                            device_rgb && artwork::opaque_fill(item)
                                || (!writer.native_inks || writer.ungrouped_page)
                                    && artwork_state.is_some_and(|s| s.shaded_fill)
                                || !writer.native_inks
                                    && (f.survival_opacity == Some(0.)
                                        || artwork_state.is_some_and(|s| s.direct_sampled_fill))
                        }
                        crate::artwork_masks::Mode::Alpha => {
                            writer.ungrouped_page
                                && artwork_state.is_some_and(|s| s.direct_sampled_fill)
                        }
                    })
            });
        let precise_scalar_fill = resources.scalar_luminosity
            && matches!(
                &item.content,
                Content::Vector {
                    fill: Some(Paint::Precise(_)),
                    ..
                }
            );
        let blended_rgb_fill = writer.native_inks
            && (writer.blend_space.is_some() || device_rgb)
            && output.mask_mode.is_none()
            && item.blend != BlendMode::Normal
            && !item.has_pdf_blending_space()
            && item.mask.is_none()
            && item.artwork_mask.is_none()
            && knockout_group.is_none()
            && union.is_none();
        if (precise_scalar_fill
            || blended_rgb_fill
            || direct_masked_fill
            || artwork_state.is_some_and(|s| s.source_to_sheet.is_some()))
            && artwork::uniform_fill(
                writer,
                output,
                item,
                world,
                artwork_state,
                resources.nested_gray_difference,
            )?
        {
            continue;
        }
        let mut different_space = false;
        let enclosing = if item.has_pdf_blending_space() {
            if (item.pdf_blending_profile.is_some() && !writer.native_inks)
                || output.mask_mode.is_some()
            {
                return Err(unsupported(
                    "A retained PDF group blending profile requires native_inks vector delivery",
                )
                .at_item(&item.id));
            }
            let inherited = writer.declared_group_space().map(str::to_owned);
            let previous = (
                writer.blend_space.take(),
                writer.default_rgb.take(),
                writer.device_blend_space,
            );
            writer.device_blend_space = item.pdf_device_blending_space;
            if let Some(profile) = &item.pdf_blending_profile {
                writer.use_rgb_blending(profile)?;
            }
            different_space = inherited.as_deref() != writer.declared_group_space();
            Some(previous)
        } else {
            None
        };
        let mut stream = Stream {
            default_rgb: writer.default_rgb,
            mask_mode: output.mask_mode,
            ..Stream::default()
        };
        let item_entry = if resources.ink_entries.contains(&i) {
            if knockout_group.is_some() {
                // Direct siblings all see the same initial artwork, including
                // transparent at the entrance of an isolated knockout.
                Some(match entry {
                    Some(form) => form,
                    None => writer.isolated_form(&Stream::default())?,
                })
            } else {
                Some(ink_backdrop::snapshot(writer, entry, output)?)
            }
        } else {
            None
        };
        stream.ink_entry = item_entry.map(ink_backdrop::Entry::new);
        let profiled_paints_before = writer.profiled_paints;
        // A form's original rectangular boundary clips its transparency buffer.
        // A path clip inside a page-sized buffer can change edge coverage.
        // Knockout footprint streams and the sole-page fast path keep their clips.
        let form_box = if writer.native_inks
            && stream.mask_mode.is_none()
            && !(sole_ink_root && matches!(item.content, Content::Frame { .. }))
            && writer.form_depths.is_none()
            && writer.form_visits.is_none()
        {
            ink_form_box(item, world, document)?
        } else {
            None
        };
        item_clip(writer, &mut stream, item, world, form_box.is_some())?;
        item_paint(writer, &mut stream, document, item, world, resources)
            .map_err(|e| e.at_item(&item.id))?;
        // Both streams start with the same geometric clip and frame background.
        // Their children share paint resources even when coverage and color differ.
        let mut child_union = None;
        if item.content.is_container() {
            if resources.footprint_unions.contains(&i) {
                writer
                    .charge_commands(stream.path_commands)
                    .map_err(|e| e.at_item(&item.id))?;
                child_union = Some(stream.clone());
            }
            items(
                writer,
                &mut stream,
                document,
                Some(item),
                resources,
                child_union.as_mut(),
                item_entry,
            )?;
        }
        let owner_opacity = item.opacity * item.fill_opacity;
        let mut opacity = if knockout_group.is_some() {
            1.0
        } else {
            owner_opacity
        };
        let mut mask_state = resources.artwork_masks.get(&item.id).copied();
        let mut mask_scalar = 1.0;
        if let Some(prepared) = resources.masks.items.get(&item.id) {
            let mask = item.mask.as_deref().expect("prepared item mask");
            writer.grid_masks += 1;
            mask_state =
                opacity::grid_state(writer, mask, prepared, world, opacity, union.is_some())
                    .map_err(|e| e.at_item(&item.id))?;
            if mask_state.is_none() {
                mask_scalar = prepared.outside;
                opacity *= mask_scalar;
            }
        }
        if mask_state.is_some() {
            opacity = 1.0;
        }
        let isolated = !matches!(
            item.content,
            Content::Group {
                isolated: false,
                ..
            }
        );
        let native_ink_leaf = writer.native_inks
            && item.blend == BlendMode::Normal
            && stream.mask_mode.is_none()
            && !item.content.is_container()
            && knockout_group.is_none();
        let group = if stream.mask_mode.is_some() && isolated {
            "/I true /CS /DeviceGray".into()
        } else if native_ink_leaf {
            "/I false".into()
        } else if isolated || knockout_group.is_some() {
            if writer.declared_group_space().is_none() {
                "/I true".into()
            } else {
                format!("/I true /CS {}", writer.group_space())
            }
        } else {
            "/I false".into()
        };
        // A unit-opacity leaf must paint directly into its ink backdrop. An
        // artificial isolated leaf group would erase overprint interaction.
        // Knockout members supply a separate intrinsic footprint. For ordinary
        // containers the PDF group retains the declared isolation.
        // Keep the clip of a top-level frame around opaque calibrated paints.
        // An extra transparency buffer here can add a fringe at the edge of a
        // path even when the frame and its children have full opacity.
        let opaque_profile_frame = parent.is_none()
            && matches!(item.content, Content::Frame { .. })
            && writer.native_inks
            && writer.profiled_paints > profiled_paints_before
            && writer.blend_space.is_none()
            && writer.form_depths.is_none()
            && !writer.page_requires_backdrop;
        // A sole frame already has an isolated page beneath it. Keep the clip
        // without compositing its edges through a second transparency buffer.
        let matching_page_frame = sole_ink_root
            && (calibrated_inks || item.pdf_device_blending_space.is_some())
            && matches!(item.content, Content::Frame { .. });
        // Preserve the host's existing colorants across a placed, ungrouped
        // page and its plain form clips. An extra buffer rounds edge coverage.
        let direct_ink = writer.native_inks
            && stream.mask_mode.is_none()
            && writer.form_depths.is_none()
            && writer.form_visits.is_none()
            && (matches!(&item.content, Content::Frame { frame } if frame.pdf_pass_through)
                || (!isolated && item.clip.is_some()));
        // A clip already reopens as a pass-through group. Wrapping it in
        // another transparency group adds a new ancestor on each save.
        let plain_clip = !isolated
            && item.clip.is_some()
            && (stream.mask_mode.is_some()
                || !writer.native_inks && union.is_none() && writer.form_depths.is_none());
        let plain_container = ((writer.ungrouped_page || calibrated_inks) && !isolated
            || plain_clip
            || direct_ink
            || opaque_profile_frame
            || matching_page_frame)
            && !matches!(
                item.content,
                Content::Group {
                    role: crate::model::GroupRole::PdfForm,
                    ..
                }
            )
            && !different_space
            && knockout_group.is_none()
            && item.blend == BlendMode::Normal;
        // Reuse the parent's isolation for a sole image or fill. This also
        // keeps a colorless alpha-mask operand and its overprint state
        // intact without nesting another group on each save.
        let colorless_alpha = stream.mask_mode == Some(crate::artwork_masks::Mode::Alpha)
            && matches!(&item.content, Content::Vector {
                fill: Some(Paint::Named(r)), stroke: None, ..
            } if r.overprint == crate::swatches::Overprint::NoColorants);
        let enclosed_paint = sole_isolated_child
            && (!writer.native_inks || stream.mask_mode.is_some())
            && !item.has_pdf_blending_space()
            && item.blend == BlendMode::Normal
            && item.mask.is_none()
            && knockout_group.is_none()
            && union.is_none()
            && entry.is_none()
            && (colorless_alpha
                || artwork::opaque_shading(item).is_some()
                || matches!(
                    &item.content,
                    Content::Vector {
                        fill: Some(Paint::Solid(_) | Paint::Precise(_)),
                        stroke: None,
                        ..
                    } | Content::Image { .. }
                ));
        let group = if (native_ink_leaf || plain_container || enclosed_paint)
            && opacity == 1.0
            && mask_state.is_none()
        {
            String::new()
        } else {
            format!("/Group << /S /Transparency {group} /K false >>")
        };
        let id = writer
            .form(
                &format!(
                    "/Type /XObject /Subtype /Form /FormType 1 /BBox [{}] /Resources {} {group}",
                    form_box.as_deref().unwrap_or(&writer.page_bbox),
                    stream.dictionary(None)
                ),
                &stream,
            )
            .map_err(|e| e.at_item(&item.id))?;
        let separate = child_union
            .as_ref()
            .map(|s| writer.isolated_form(s))
            .transpose()?;
        if let Some((space, default, device)) = enclosing {
            writer.blend_space = space;
            writer.default_rgb = default;
            writer.device_blend_space = device;
        }
        let intrinsic_mask = mask_state.map(|state| state.shape);
        if let Some(coverage) = union.as_deref_mut() {
            let footprint = separate.unwrap_or(id);
            if writer.native_inks && intrinsic_mask.is_some() {
                // A nested spot or process field can itself change the soft
                // mask. Close that invocation before accumulating its shape.
                let masked = knockout::masked_form(writer, footprint, mask_scalar, intrinsic_mask)?;
                knockout::draw(writer, coverage, masked, 1.0, None)?;
            } else {
                knockout::draw(writer, coverage, footprint, mask_scalar, intrinsic_mask)?;
            }
        }
        if let Some(group) = &mut knockout_group {
            let paint = knockout::masked_form(writer, id, mask_scalar, intrinsic_mask)?;
            let shape = separate
                .map(|f| knockout::masked_form(writer, f, mask_scalar, intrinsic_mask))
                .transpose()?;
            group
                .add(writer, paint, shape, owner_opacity)
                .map_err(|e| e.at_item(&item.id))?;
            continue;
        }
        output.content.push_str("q\n");
        graphics_state(writer, output, opacity, item.blend)?;
        if let Some(state) = mask_state {
            output.use_resource("ExtGState", state.paint, "gs");
            writer.page_requires_backdrop = true;
        }
        output.use_resource("XObject", id, "Do");
        output.content.push_str("Q\n");
    }
    if let (Some(group), Some(owner)) = (knockout_group, parent) {
        group
            .finish(writer, output)
            .map_err(|e| e.at_item(&owner.id))?;
    }
    Ok(())
}

pub fn export(
    document: &Document,
    resources: &Resources,
    options: &Options,
    policy: Option<metadata::Policy>,
) -> Result<Value, Error> {
    export_controlled(document, resources, options, policy, None)
}
pub fn export_controlled(
    document: &Document,
    resources: &Resources,
    options: &Options,
    policy: Option<metadata::Policy>,
    control: Option<&crate::control::Control>,
) -> Result<Value, Error> {
    validate_controlled(
        document,
        control.unwrap_or(&crate::control::Control::default()),
    )?;
    if options.matte.is_some()
        && (options.color != ColorDelivery::Display
            || options.print.is_some()
            || options.prepress.is_some()
            || options.ink_recipe.is_some())
    {
        return Err(Error::new(
            "INVALID_REQUEST",
            "pdf_options.matte applies to vector display delivery. A flattened CMYK print request takes its own print.matte.",
        ));
    }
    if [
        options.print.is_some(),
        options.ink_recipe.is_some(),
        options.prepress.is_some(),
    ]
    .into_iter()
    .filter(|&b| b)
    .count()
        > 1
    {
        return Err(Error::new(
            "INVALID_REQUEST",
            "Choose one PDF preparation mode: print, ink_recipe or prepress",
        ));
    }
    if options.marks.is_some()
        && (options.print.is_some() || options.ink_recipe.is_some() || options.prepress.is_some())
    {
        return Err(Error::new(
            "INVALID_REQUEST",
            "pdf_options.marks requires vector page delivery. For native flattened plates use prepress.marks.",
        ));
    }
    if !options.text.is_outlines()
        && (options.print.is_some() || options.prepress.is_some() || options.ink_recipe.is_some())
    {
        return Err(Error::new(
            "INVALID_REQUEST",
            "Searchable PDF text requires vector page delivery",
        ));
    }
    if options.editable_dashes
        && (document.kind != DocumentKind::Vector
            || options.print.is_some()
            || options.prepress.is_some()
            || options.ink_recipe.is_some())
    {
        return Err(Error::new(
            "INVALID_REQUEST",
            "Editable PDF dashes require vector page delivery",
        ));
    }
    if let Some(prepress) = &options.prepress {
        return prepress::export(
            document,
            resources,
            options,
            prepress,
            policy,
            control.unwrap_or(&crate::control::Control::default()),
        );
    }
    if let Some(ink) = &options.ink_recipe {
        return recipe::export(
            document,
            options,
            ink,
            policy,
            control.unwrap_or(&crate::control::Control::default()),
        );
    }
    if let Some(print) = &options.print {
        crate::vector_canvas::reject_rgb_page(document)?;
        return print::export(document, resources, options, print, policy, control);
    }
    crate::hdr::reject_page(document)?;
    let source = document;
    let native_inks = options.color != ColorDelivery::Display;
    let ungrouped_page = options.color == ColorDelivery::NativeInksUngrouped;
    if ungrouped_page && (options.marks.is_some() || document.output_profile.is_some()) {
        return Err(unsupported(
            "Ungrouped native PDF delivery requires an unmarked page without an output blending profile",
        ));
    }
    if !native_inks || document.output_profile.is_some() {
        crate::vector_canvas::reject_rgb_page(document)?;
    }
    let colors = if native_inks {
        None
    } else {
        crate::swatches::vector_export(document, ExportFormat::Pdf)?;
        crate::swatches::evaluate(document)?
    };
    let document = colors.as_ref().unwrap_or(document);
    if options.include_bleed && options.artboards.is_none() {
        return Err(Error::new(
            "INVALID_REQUEST",
            "PDF bleed requires an artboard selection",
        ));
    }
    let instances = crate::instances::evaluate(document)?;
    let document = instances.as_ref().unwrap_or(document);
    let appearance = crate::appearance::evaluate(document)?;
    let document = appearance.as_ref().unwrap_or(document);
    let volume = crate::volumes::evaluate(
        document,
        control.unwrap_or(&crate::control::Control::default()),
    )?;
    let document = volume.as_ref().unwrap_or(document);
    let warps = crate::warps::evaluate_controlled(
        document,
        control.unwrap_or(&crate::control::Control::default()),
    )?;
    let document = warps.as_ref().unwrap_or(document);
    let repeats = crate::repeats::evaluate(document)?;
    let document = repeats.as_ref().unwrap_or(document);
    let interpolation = crate::interpolation::evaluate(document)?;
    let document = interpolation.as_ref().unwrap_or(document);
    let selection = options
        .artboards
        .as_ref()
        .map(|s| boards::select(document, s))
        .transpose()?;
    let pages: Vec<Option<usize>> = selection
        .map(|s| s.into_iter().map(Some).collect())
        .unwrap_or_else(|| vec![None]);
    let mut writer = Writer {
        control: control.cloned().unwrap_or_default(),
        editable_dashes: options.editable_dashes,
        native_inks,
        ungrouped_page,
        swatches: document.swatches.clone(),
        ..Writer::default()
    };
    let (color_profile, working_blend_space) = if let Some(profile) = &document.output_profile {
        let working = writer.use_rgb_blending(profile)?;
        writer.explicit_black_point = true;
        let (bytes, _) = crate::profiles::resolve(profile)?;
        (
            Some(
                json!({"icc_sha256":assets::sha256(&bytes),"icc_bytes":bytes.len(),"profile_embedded":true,"role":"ICCBased_RGB_page_and_isolated_group_blending","untagged_RGB":"explicit_builtin_srgb_DefaultRGB_in_every_resource_scope","rendering_intent":"retained_device_paint_intent;otherwise_relative_colorimetric","source_components_changed":false}),
            ),
            working,
        )
    } else {
        (None, true)
    };
    let catalog = writer.add(Vec::new())?;
    let tree = writer.add(Vec::new())?;
    let mut references = Vec::new();
    let mut receipts = Vec::new();
    let mut envelopes = Vec::new();
    let mut glyphs = 0;
    let mut ink_pages = Vec::new();
    for selection in pages {
        let scoped = selection
            .map(|i| boards::standalone(document, &document.items[i].id, options.include_bleed))
            .transpose()?;
        let page = scoped.as_ref().unwrap_or(document);
        let packet = metadata::packet(page, ExportFormat::Pdf, 1, policy.unwrap_or_default())?;
        let logical = crate::vector_canvas::logical_size(page);
        let sheet_boxes = page.vector_canvas.and_then(|canvas| canvas.print_boxes);
        writer.page_bbox = format!("0 0 {} {}", page.width, page.height);
        let viewport = page
            .vector_canvas
            .map(|c| crate::vector_canvas::translated(page, c.origin_px.map(|v| -v)))
            .transpose()?;
        let page = viewport.as_ref().unwrap_or(page);
        preflight(
            page,
            !native_inks && working_blend_space,
            native_inks,
            native_inks && !ungrouped_page && writer.blend_space.is_none(),
        )?;
        let external = backdrop::needed(page)?;
        writer.form_visits = external.then(BTreeMap::new);
        writer.form_depths = page
            .items
            .iter()
            .any(|i| i.content.is_knockout())
            .then(BTreeMap::new);
        writer.page_uses_blends = page
            .items
            .iter()
            .any(|item| item.visible && item.blend != BlendMode::Normal);
        if native_inks {
            ink_pages.push(crate::swatches::ink_diagnostics(page)?);
        }
        let fonts = crate::fonts::resolve(page, resources.font_root.as_deref())?;
        let layouts = checked_layouts(page, &fonts)?;
        glyphs += layouts.values().map(|l| l.glyphs.len()).sum::<usize>();
        let ink_entries = if native_inks && writer.form_depths.is_some() {
            ink_backdrop::entries(page, &layouts, &writer.control)?
        } else {
            BTreeSet::new()
        };
        let native_external = !ink_entries.is_empty();
        if native_external {
            writer.form_visits = Some(BTreeMap::new());
        }
        // Prepare once per shared source, even for many small cropped placements.
        let mut indexed_samples = BTreeMap::new();
        let pixels = assets::resolve_retained(
            page,
            resources.asset_root.as_deref(),
            Some(&mut indexed_samples),
        )?;
        let masks =
            crate::masks::prepare_document(page, resources.asset_root.as_deref(), &writer.control)?;
        let footprint_unions = knockout::footprint_unions(page, &writer.control)?;
        let artwork_masks =
            artwork::prepare(&mut writer, page, &fonts, &footprint_unions, external)?;
        let page_resources = PageResources {
            scalar_luminosity: false,
            nested_gray_difference: false,
            fonts,
            text: options.text,
            pixels,
            indexed_samples,
            layouts,
            masks,
            artwork_masks,
            footprint_unions,
            ink_entries,
        };
        let ppi = page.resolution_ppi;
        let physical = 72.0 / ppi;
        let bleed = if options.include_bleed {
            selection
                .map(|i| {
                    let Content::Frame { frame } = &document.items[i].content else {
                        unreachable!()
                    };
                    frame.bleed
                })
                .unwrap_or_default()
        } else {
            boards::Insets::default()
        };
        let marked = options
            .marks
            .map(|settings| marks::Layout::new(logical, ppi, bleed, Some(settings)))
            .transpose()?;
        let user_unit = marked.as_ref().map_or_else(
            || {
                (logical[0].max(logical[1]) * physical / crate::limits::pdf::MAX_PAGE_COORDINATE)
                    .ceil()
                    .max(1.0)
            },
            |layout| layout.user_unit,
        );
        if user_unit > f64::from(crate::limits::pdf::MAX_USER_UNIT) {
            return Err(limit("PDF page exceeds the supported physical size"));
        }
        let factor = physical / user_unit;
        let width = logical[0] * factor;
        let height = logical[1] * factor;
        let mut stream = Stream {
            default_rgb: writer.default_rgb,
            content: format!(
                "q\n{} 0 0 {} 0 {} cm\n",
                number(factor)?,
                number(-factor)?,
                number(height)?
            ),
            ..Stream::default()
        };
        if writer.blend_space.is_some() {
            writer.working_paint_policy(&mut stream)?;
        }
        writer.page_has_spot_paint = false;
        writer.page_requires_backdrop = false;
        let mut logical_art = Stream {
            default_rgb: writer.default_rgb,
            ..Stream::default()
        };
        let separate_artwork = external || native_external || options.matte.is_some();
        let artwork = if separate_artwork {
            &mut logical_art
        } else {
            &mut stream
        };
        if let Some([r, g, b]) = crate::backgrounds::visible_matte(page) {
            paint(
                &mut writer,
                artwork,
                &Geometry::Rect {
                    x: 0.0,
                    y: 0.0,
                    width: page.width as f64,
                    height: page.height as f64,
                },
                identity(),
                &Paint::Solid([r, g, b, 255]),
                identity(),
                FillRule::Nonzero,
            )?;
        }
        let mut coverage = None;
        if external {
            let paper = paper::coverage(page, logical, &page_resources.pixels, &writer.control)?;
            backdrop::render(&mut writer, artwork, page, &page_resources, &paper)?;
            coverage = Some(paper);
        } else {
            items(
                &mut writer,
                artwork,
                page,
                None,
                &page_resources,
                None,
                None,
            )?;
        }
        if separate_artwork {
            let id = if native_external {
                // Keep the page's original separation and overprint context.
                let dictionary = format!(
                    "/Type /XObject /Subtype /Form /BBox [{}] /Resources {}",
                    writer.page_bbox,
                    artwork.dictionary(None)
                );
                writer.form(&dictionary, artwork)?
            } else {
                writer.isolated_form(artwork)?
            };
            if let Some([r, g, b]) = options.matte {
                // The paper sits behind the finished artwork. It must never
                // become the entry backdrop of an authored blend or knockout.
                paint(
                    &mut writer,
                    &mut stream,
                    &Geometry::Rect {
                        x: 0.0,
                        y: 0.0,
                        width: logical[0],
                        height: logical[1],
                    },
                    identity(),
                    &Paint::Solid([r, g, b, 255]),
                    identity(),
                    FillRule::Nonzero,
                )?;
            }
            stream.use_resource("XObject", id, "Do");
        }
        stream.content.push_str("Q\n");
        let mut page_group = format!(
            " /Group << /Type /Group /S /Transparency /CS {} /I true /K false >>",
            writer.group_space()
        );
        if ungrouped_page {
            page_group.clear();
        }
        let mut opaque_source = None;
        let (media, bounds, trim, mark_space) = if let Some(layout) = &marked {
            if writer.page_requires_backdrop && (!native_inks || writer.blend_space.is_some()) {
                if native_inks {
                    return Err(unsupported(
                        "Marked native inks with an RGB page profile require opaque knockout paints. Use an unmarked vector page or flattened prepress marks.",
                    ));
                }
                opaque_source = if options.matte.is_some() {
                    Some(json!({"source":"export_matte"}))
                } else {
                    match &coverage {
                        Some(paper) => paper.receipt(),
                        None => {
                            paper::coverage(page, logical, &page_resources.pixels, &writer.control)?
                                .receipt()
                        }
                    }
                };
                if opaque_source.is_none() {
                    return Err(unsupported(
                        "Marked RGB pages need opaque knockout paints or opaque paper across the bleed area. Choose pdf_options.matte or use an unmarked vector page.",
                    ));
                }
            }
            let bounds = layout.coordinates(layout.bleed);
            let placement = format!(
                "q\n1 0 0 1 {} {} cm\n0 0 {} {} re W n\n",
                number(bounds[0])?,
                number(bounds[1])?,
                number(width)?,
                number(height)?
            );
            if native_inks && (writer.blend_space.is_none() || writer.page_has_spot_paint) {
                // Isolating native separations in another form can change
                // process plate values. Opaque spot paints need no page blend.
                if writer.blend_space.is_some() {
                    stream.artwork_blend_space.clone_from(&writer.blend_space);
                    page_group.clear();
                }
                stream.content.insert_str(0, &placement);
            } else {
                // Keep RGB blending and explicit source-profile conversions on
                // the artwork. Passing All through them can erase spot marks.
                let form = writer.form(&format!("/Type /XObject /Subtype /Form /FormType 1 /BBox [0 0 {} {}] /Resources {}{page_group}",
                    number(width)?, number(height)?, stream.dictionary(None)), &stream)?;
                page_group.clear();
                stream = Stream {
                    content: placement,
                    ..Stream::default()
                };
                stream.use_resource("XObject", form, "Do");
            }
            stream.content.push_str("Q\n");
            let mark_space = layout.emit(&mut writer, &mut stream.content)?;
            (
                layout.coordinates(layout.media),
                bounds,
                layout.coordinates(layout.trim),
                mark_space,
            )
        } else if let Some(boxes) = sheet_boxes {
            let to_pdf = |[left, top, right, bottom]: [f64; 4]| {
                [
                    left * factor,
                    (logical[1] - bottom) * factor,
                    right * factor,
                    (logical[1] - top) * factor,
                ]
            };
            (
                [0., 0., width, height],
                to_pdf(boxes.bleed),
                to_pdf(boxes.trim),
                None,
            )
        } else {
            let media = [0.0, 0.0, width, height];
            (
                media,
                media,
                [
                    bleed.left as f64 * factor,
                    bleed.bottom as f64 * factor,
                    width - bleed.right as f64 * factor,
                    height - bleed.top as f64 * factor,
                ],
                None,
            )
        };
        let content = writer.content_stream("", stream.content.as_bytes())?;
        let id=writer.add(format!("<< /Type /Page /Parent {tree} 0 R /MediaBox [{}] /CropBox [{}] /BleedBox [{}] /TrimBox [{}] /UserUnit {} /Resources {} /Contents {content} 0 R{page_group} >>",numbers(&media)?,numbers(&media)?,numbers(&bounds)?,numbers(&trim)?,number(user_unit)?,stream.dictionary(mark_space)))?;
        searchable::finish_page(&mut writer, page, &page_resources.fonts)?;
        references.push(format!("{id} 0 R"));
        let artboard_id = selection.map(|i| &document.items[i].id);
        let mut receipt = json!({"index":receipts.len(),"artboard_id":artboard_id,"logical_size":logical,"physical_points":[logical[0]*physical,logical[1]*physical],"resolution_ppi":ppi,"media_box":media,"trim_box":trim,"user_unit":user_unit,"coordinates":"pdf_bottom_left_in_user_units"});
        if let Some(matte) = options.matte {
            receipt["matte"] = json!(matte);
        }
        if let Some(source) = opaque_source {
            receipt["opaque_rgb_paper"] = source;
        }
        if sheet_boxes.is_some() {
            receipt["bleed_box"] = json!(bounds);
        }
        if let Some(layout) = &marked {
            receipt["artwork_physical_points"] = receipt["physical_points"].clone();
            receipt["physical_points"] = json!([layout.media[2], layout.media[3]]);
            receipt["bleed_box"] = json!(bounds);
            receipt["marks"] = layout.receipt();
            if stream.artwork_blend_space.is_some() {
                receipt["artwork_blending"] =
                    json!("opaque_knockout_paints;declared_RGB_profile_retained_in_ArtworkBlend");
            }
        }
        receipts.push(receipt);
        envelopes.push(json!({"artboard_id":artboard_id,"packet":packet.map(|s|serde_json::from_str::<Value>(&s).unwrap())}));
    }
    let packet = if envelopes.iter().any(|v| !v["packet"].is_null()) {
        Some(
            String::from_utf8(metadata::canonical(
                &json!({"schema":"inkbolt.pdf.metadata.v1","pages":envelopes}),
            ))
            .unwrap(),
        )
    } else {
        None
    };
    let meta = if let Some(packet) = &packet {
        let xmp = format!(
            "<rdf:RDF xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\"><rdf:Description rdf:about=\"\" xmlns:inkbolt=\"urn:inkbolt:pdf:metadata:1\"><inkbolt:packet>{}</inkbolt:packet></rdf:Description></rdf:RDF>",
            xml(packet)
        );
        let id = writer.stream("/Type /Metadata /Subtype /XML", xmp.as_bytes())?;
        format!("/Metadata {id} 0 R")
    } else {
        String::new()
    };
    writer.replace(
        tree,
        format!(
            "<< /Type /Pages /Count {} /Kids [{}] >>",
            references.len(),
            references.join(" ")
        ),
    )?;
    writer.replace(
        catalog,
        format!("<< /Type /Catalog /Pages {tree} 0 R {meta} >>"),
    )?;
    let info = writer.add("<< /Producer (Inkbolt) >>".to_string())?;
    let commands = writer.commands;
    let registration_paints = writer.registration_paints;
    let dashed_pens = writer.dashed_pens;
    let image_pixels = writer.pixels;
    let profiled_palette_images = writer.profiled_palette_images;
    let grid_masks = writer.grid_masks;
    let artwork_alpha_masks = writer.artwork_alpha_masks;
    let artwork_luminance_masks = writer.artwork_luminance_masks;
    let backdrop_groups = writer.backdrop_groups;
    let knockout_groups = writer.knockout_groups;
    let knockout_field_masks = writer.knockout_field_masks;
    let grid_mask_samples = writer.grid_mask_samples;
    let version = writer.version();
    let black_point = writer.explicit_black_point;
    let reader_black_point = writer.reader_black_point;
    let corrected_endpoints = writer.corrected_blend_endpoints();
    let blend_modes = writer.non_normal_modes.clone();
    let gradient_opacity_masks = writer.gradient_opacity_masks;
    let external_overprints = writer.external_overprints;
    let text_receipt = writer.text.receipt(options.text);
    let bytes = writer.finish(catalog, info)?;
    let mut result = json!({"media_type":"application/pdf","encoding":"base64","data":STANDARD.encode(&bytes),"pages":receipts,"pdf":{"version":"1.7","include_bleed":options.include_bleed,"artboards":options.artboards,"path_commands":commands,"image_pixels":image_pixels,"text_glyphs":glyphs,"color":"DeviceRGB_encoded_working_samples_consumer_color_management","text":"vector_outlines","editable_source":"snapshot","deterministic":true},"losses":["Text is delivered as glyph outlines, without searchable text, embedded fonts or semantic tagging; retain the snapshot and pinned resources for editing.","Vector geometry remains paths. Ellipses use four cubic segments; complex strokes use the shared bounded outline evaluator.","DeviceRGB consumer color management, edge antialiasing and image sampling can differ from Inkbolt previews; this is not a print-profile or exact-pixel guarantee.","Keep the snapshot for the full editable document model, guides, selections, channels and font controls. Use pdf.import to recover supported page artwork."]});
    metadata::annotate(&mut result, packet.as_deref(), policy, false);
    if let Some((delivered, receipt)) = text_receipt {
        result["pdf"]["text"] = json!(delivered);
        result["pdf"]["text_delivery"] = receipt;
        result["losses"][0] = json!(
            "Searchable text retains positioned glyphs and Unicode mappings. The text delivery receipt counts any outlined items and their reasons. Keep the snapshot and pinned fonts for editing."
        );
    }
    result["pdf"]["version"] = json!(version);
    if registration_paints != 0 {
        result["pdf"]["registration_paints"] = json!(registration_paints);
    }
    if dashed_pens != 0 {
        result["pdf"]["editable_dashed_pens"] = json!(dashed_pens);
        result["losses"].as_array_mut().unwrap().push(json!("The PDF preserves dash lengths and phase. Readers may render curved dashes and odd periods with negative phases differently."));
    }
    if external_overprints != 0 {
        result["pdf"]["external_overprint_paints"] = json!(external_overprints);
    }
    if options.matte.is_some() {
        result["losses"].as_array_mut().unwrap().push(json!("The selected sRGB matte fills transparent areas behind the completed vector artwork. The PDF page is opaque throughout the artwork box."));
    }
    if backdrop_groups > 0 {
        result["pdf"]["knockout_backdrop_groups"] = json!(backdrop_groups);
        result["losses"].as_array_mut().unwrap().push(json!("Backdrop-dependent knockout blends use PDF 2.0 transparency fields. Reader blending and intermediate mask precision can affect delivered colors."));
    }
    if knockout_field_masks > 0 {
        result["pdf"]["knockout_field_masks"] = json!(knockout_field_masks);
        result["losses"].as_array_mut().unwrap().push(json!("Independently faded knockout members use a PDF 2.0 grayscale blend to combine footprint and paint alpha. Readers can differ in mask rounding."));
    }
    if knockout_groups > 0 {
        result["pdf"]["knockout_groups"] = json!(knockout_groups);
        result["losses"].as_array_mut().unwrap().push(json!("Knockout appearance is delivered as vector transparency forms. The snapshot retains the editable knockout group and its child footprint controls."));
    }
    if artwork_alpha_masks + artwork_luminance_masks > 0 {
        result["pdf"]["artwork_masks"] =
            json!({"alpha":artwork_alpha_masks,"luminance":artwork_luminance_masks});
        result["losses"].as_array_mut().unwrap().push(json!("Artwork mask sources are delivered as placed vector soft masks. Keep the snapshot to edit a shared source or change its links. Reader antialiasing can differ from the PNG proof."));
    }
    if grid_masks != 0 {
        result["pdf"]["grid_masks"] = json!(grid_masks);
        result["pdf"]["grid_mask_samples"] = json!(grid_mask_samples);
        if grid_mask_samples != 0 {
            result["losses"].as_array_mut().unwrap().push(json!("PDF stores sampled opacity grids at 16-bit precision. Readers can soften fine checkerboards and stripes or shift a cell edge. Use a PNG proof for exact preview pixels and keep the snapshot to edit the mask."));
        }
    }
    if profiled_palette_images > 0 {
        result["pdf"]["profiled_palette_images"] = json!(profiled_palette_images);
        result["losses"].as_array_mut().unwrap().push(json!("Indexed images keep their ICC profiles and original color tables. PDF readers convert those colors independently of the sRGB preview."));
    }
    if gradient_opacity_masks > 0 {
        result["pdf"]["gradient_opacity_masks"] = json!(gradient_opacity_masks);
        result["losses"].as_array_mut().unwrap().push(json!("Gradient opacity is retained as a vector shading. At a hard stop, a PDF reader can sample both sides of the transition within one pixel and display a different edge color from the Inkbolt preview."));
    }
    if !blend_modes.is_empty() {
        result["pdf"]["blend_modes"] = json!(blend_modes);
        result["losses"].as_array_mut().unwrap().push(json!("The PDF reader computes the native blends. Readers can differ on translucent colors and produce visible hue or saturation shifts, especially near gray. Use a PNG proof when the exact rendered pixels matter."));
    }
    if corrected_endpoints {
        result["losses"].as_array_mut().unwrap().push(json!("ColorBurn and ColorDodge use PDF 2.0 endpoint rules. Readers using the earlier formulas can render a white backdrop channel burned with black as black, or a black backdrop channel dodged with white as white."));
    }
    if black_point || reader_black_point {
        if reader_black_point {
            result["pdf"]["black_point_compensation"] = json!("per_paint_inherited_Default_or_OFF");
            result["losses"].as_array_mut().unwrap().push(json!("Managed fills with the PDF default black-point policy follow the reader's conversion settings. The Inkbolt display preview uses its own profile conversion without black-point compensation."));
        } else {
            result["pdf"]["black_point_compensation"] =
                json!("explicit_OFF_for_managed_paints_and_calibrated_page_sources");
            result["losses"].as_array_mut().unwrap().push(json!("Managed color uses PDF 2.0 UseBlackPtComp OFF to preserve the declared conversion policy. Older consumers may ignore this setting. Lookup interpolation and legacy v2 perceptual black normalization can differ across color engines."));
        }
    }
    if volume.is_some() {
        result["losses"].as_array_mut().unwrap().push(json!("Dimensional artwork is delivered as projected painted vector faces. Retain the snapshot for editable profiles, extrusion, rotation, camera and material controls."));
    }
    if native_inks {
        result["pdf"]["color"] = json!(if ungrouped_page {
            "native_named_inks;no_page_blending_group"
        } else {
            "native_named_inks;DeviceCMYK_blending;consumer_process_conversion_without_output_profile"
        });
        result["pdf"]["color_delivery"] = json!(options.color);
        result["losses"][2] = json!(
            "Native PDF color conversion, edge antialiasing and image sampling depend on the consumer; this is not an output-profile proof or exact-pixel guarantee."
        );
        let ink_identity = if document.swatches.values().any(|s| s.pdf_colorant.is_some()) {
            "explicit_pdf_colorant_or_Inkbolt.<base_swatch_id>"
        } else {
            "Inkbolt.<base_swatch_id>"
        };
        result["swatches"] = json!({"native_ink_preservation":true,"ink_identity":ink_identity,"editable_source":"snapshot","pages":ink_pages,"overprint":"explicit_OP_op_OPM;native_PDF_consumers_required","separations":"declared_spot_and_process_instructions;no_plate_raster_or_output_profile_proof"});
        result["losses"].as_array_mut().unwrap().push(json!("Native ink output retains spot identity, exact tints, CMYK/Lab declarations and overprint instructions. Display colors and unnamed RGB paints may require consumer conversion. This is not a profile-driven print proof or a plate-coverage report."));
    } else {
        crate::swatches::annotate(source, &mut result)?;
    }
    if let Some(mut profile) = color_profile {
        if options.marks.is_some() {
            profile["role"] =
                json!("RGB_artwork_blending;opaque_spot_pages_retain_profile_in_ArtworkBlend");
        }
        result["color_profile"] = profile;
        result["pdf"]["color"] =
            json!("calibrated_ICCBased_RGB_blending;retained_source_profiles_and_spot_identities");
        result["losses"][2] = json!(
            "The declared RGB profile calibrates page and isolated-group blending. Device RGB sources explicitly use sRGB; profiled paints retain their source profiles and intents. Consumer rounding, antialiasing and profile interpretation may differ; this is not a print proof or exact-pixel guarantee."
        );
        if options.marks.is_some() {
            result["losses"][2] = json!(
                "RGB artwork groups use the declared blending profile. Opaque calibrated spot pages retain that profile in ArtworkBlend and paint directly on the sheet. Device RGB uses sRGB and profiled paints retain their source profiles and intents. Rasterization and colour conversion depend on the consumer."
            );
        }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    #[test]
    fn content_compression_preserves_the_unfiltered_object_budget() {
        use super::*;
        let drawing = b"0 0 m 2 1 l 1 2 l h f\n".repeat(512);
        let mut plain = Writer::default();
        plain.stream("/Subtype /Form", &drawing).unwrap();
        let mut compact = Writer::default();
        compact.content_stream("/Subtype /Form", &drawing).unwrap();
        assert!(compact.objects[0].len() < plain.objects[0].len() / 2);
        assert_eq!(compact.bytes, plain.bytes);
        for spare in [0, 1] {
            let mut writer = Writer {
                bytes: crate::publish::MAX_OUTPUT_BYTES - plain.bytes + spare,
                ..Writer::default()
            };
            let result = writer.content_stream("/Subtype /Form", &drawing);
            if spare == 0 {
                assert!(result.is_ok());
            } else {
                assert_eq!(result.unwrap_err().code, "RESOURCE_LIMIT");
            }
        }
    }

    #[test]
    fn opacity_grid_and_image_copies_share_one_export_budget() {
        use super::*;
        let mask: crate::masks::Mask = serde_json::from_value(json!({
            "width": 1, "height": 1, "gray_hex":"80"
        }))
        .unwrap();
        let plane = crate::masks::prepare(&mask, identity()).unwrap();
        let mut writer = Writer {
            pixels: MAX_IMAGE_PIXELS - 9,
            page_bbox: "0 0 1 1".into(),
            ..Writer::default()
        };
        assert!(
            opacity::grid_state(&mut writer, &mask, &plane, identity(), 1.0, false)
                .unwrap()
                .is_some()
        );
        assert_eq!(writer.grid_mask_samples, 9);
        assert_eq!(
            opacity::grid_state(&mut writer, &mask, &plane, identity(), 1.0, false)
                .unwrap_err()
                .code,
            "RESOURCE_LIMIT"
        );
        let error = image(
            &mut writer,
            &mut Stream::default(),
            [1, 1],
            &[255; 4],
            [1.0; 2],
            identity(),
        )
        .unwrap_err();
        assert_eq!(error.code, "RESOURCE_LIMIT");
    }

    #[test]
    fn decimal_numbers_roundtrip_without_pdf_forbidden_exponents() {
        for value in [
            f64::MIN_POSITIVE,
            f64::from_bits(1),
            1e-20,
            -1e20,
            f64::MAX,
            0.0,
            -0.0,
            0.1,
        ] {
            let text = super::number(value).unwrap();
            assert!(!text.contains(['e', 'E']));
            assert_eq!(text.parse::<f64>().unwrap(), value);
        }
        assert!(super::number(f64::NAN).is_err());
    }
}
