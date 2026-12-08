//! Editable page graphics from a bounded classic-xref PDF.
mod color;
mod drawing;
mod filters;
mod icc;
mod image;
mod print;
mod program;
mod text;
pub use text::{FontBinding, FontOptions};

use crate::{
    Document, Error,
    control::Control,
    limits::vector_native_pdf_read as bounds,
    model::ResourceProfile,
    vector_native::{
        self,
        pdf_read::{Container, Id, Value, field},
    },
};
use serde_json::json;
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};

type Dict = BTreeMap<Vec<u8>, Value>;

fn invalid(message: &str) -> Error {
    Error::new("INVALID_PDF", message)
}
fn unsupported(message: &str) -> Error {
    Error::new("UNSUPPORTED", message)
}
fn limit(message: &str) -> Error {
    Error::new("RESOURCE_LIMIT", message)
}

fn reference(value: &Value) -> Result<Id, Error> {
    match value {
        Value::Ref(id) => Ok(*id),
        _ => Err(invalid("Expected an indirect PDF object")),
    }
}

fn allowed(dict: &Dict, names: &[&[u8]]) -> Result<(), Error> {
    if let Some(key) = dict.keys().find(|k| !names.contains(&k.as_slice())) {
        return Err(unsupported(&format!(
            "Unsupported PDF field /{}",
            String::from_utf8_lossy(key)
        )));
    }
    Ok(())
}

fn number(value: &Value) -> Result<f64, Error> {
    match value {
        Value::Integer(v) => Ok(*v as f64),
        Value::Real(v) => Ok(*v),
        _ => Err(invalid("Expected a finite PDF number")),
    }
}
fn numbers<const N: usize>(pdf: &Container, value: &Value) -> Result<[f64; N], Error> {
    let Value::Array(values) = pdf.resolve(value)? else {
        return Err(invalid("Expected a PDF array"));
    };
    if values.len() != N {
        return Err(invalid("Unexpected PDF array length"));
    }
    let mut result = [0.; N];
    for (v, out) in values.iter().zip(&mut result) {
        *out = number(pdf.resolve(v)?)?;
    }
    Ok(result)
}
fn rect(pdf: &Container, value: &Value) -> Result<[f64; 4], Error> {
    let b = numbers(pdf, value)?;
    if b[0] >= b[2] || b[1] >= b[3] {
        return Err(unsupported(
            "PDF rectangle requires positive ordered extents",
        ));
    }
    Ok(b)
}

// The page matrix can only rotate in quarter turns. Its opposite corners
// therefore give the complete bounds, including for a rotated crop.
fn sheet_box(
    source: [f64; 4],
    view: [f64; 4],
    matrix: crate::model::Matrix,
    size: [f64; 2],
) -> Option<[f64; 4]> {
    let [x0, y0, x1, y1] = source;
    if x0 < view[0] || y0 < view[1] || x1 > view[2] || y1 > view[3] {
        return None;
    }
    let a = crate::geometry::map(matrix, [x0, y0]);
    let b = crate::geometry::map(matrix, [x1, y1]);
    let bounds = [
        a[0].min(b[0]).max(0.),
        a[1].min(b[1]).max(0.),
        a[0].max(b[0]).min(size[0]),
        a[1].max(b[1]).min(size[1]),
    ];
    crate::vector_canvas::PrintBoxes::contains(size, bounds).then_some(bounds)
}

fn located(mut e: Error, page: usize, id: Id, offset: Option<usize>) -> Error {
    if e.details.is_none() {
        e.details = Some(Box::new(
            json!({"page_index":page,"object":id.0,"generation":id.1,"decoded_byte_offset":offset}),
        ));
    }
    e
}

struct PageTree<'a> {
    seen: BTreeSet<Id>,
    pages: Vec<(Id, Vec<&'a Dict>)>,
}
impl<'a> PageTree<'a> {
    fn walk(
        &mut self,
        pdf: &'a Container,
        node: &'a Value,
        parent: Option<Id>,
        ancestors: &mut Vec<&'a Dict>,
    ) -> Result<(), Error> {
        let id = reference(node)?;
        if ancestors.len() >= bounds::MAX_DEPTH {
            return Err(limit("PDF page tree depth exceeded"));
        }
        if !self.seen.insert(id) {
            return Err(invalid("Repeated PDF page tree object"));
        }
        let dict = pdf.resolve(node)?.dict()?;
        if dict.get(b"Parent".as_slice()).map(reference).transpose()? != parent {
            return Err(invalid("Invalid PDF page parent"));
        }
        ancestors.push(dict);
        let kind = field(dict, b"Type")?;
        if kind.named(b"Page") {
            if self.pages.len() >= bounds::MAX_PAGES {
                return Err(limit("PDF page limit exceeded"));
            }
            self.pages.push((id, ancestors.clone()));
        } else if kind.named(b"Pages") {
            let Value::Array(kids) = pdf.resolve(field(dict, b"Kids")?)? else {
                return Err(invalid("Expected PDF page children"));
            };
            let before = self.pages.len();
            for child in kids {
                self.walk(pdf, child, Some(id), ancestors)?;
            }
            if pdf.resolve(field(dict, b"Count")?)?.integer()? != self.pages.len() - before {
                return Err(invalid("PDF page count disagrees with page tree"));
            }
        } else {
            return Err(invalid("Expected a PDF page tree node"));
        }
        ancestors.pop();
        Ok(())
    }
}

pub fn import(
    id: String,
    source_path: &Path,
    page_index: usize,
    color_policy: vector_native::ColorPolicy,
    profile: ResourceProfile,
    control: &Control,
) -> Result<serde_json::Value, Error> {
    import_with_fonts(
        id,
        source_path,
        page_index,
        color_policy,
        profile,
        FontOptions::default(),
        control,
    )
}

pub fn import_with_fonts(
    id: String,
    source_path: &Path,
    page_index: usize,
    color_policy: vector_native::ColorPolicy,
    profile: ResourceProfile,
    options: FontOptions,
    control: &Control,
) -> Result<serde_json::Value, Error> {
    import_page(
        id,
        source_path,
        page_index,
        color_policy,
        profile,
        PageOptions {
            fonts: options,
            as_placement: false,
        },
        control,
    )
}

#[derive(Default)]
pub struct PageOptions {
    pub fonts: FontOptions,
    pub as_placement: bool,
}

pub fn import_page(
    id: String,
    source_path: &Path,
    page_index: usize,
    _color_policy: vector_native::ColorPolicy,
    profile: ResourceProfile,
    options: PageOptions,
    control: &Control,
) -> Result<serde_json::Value, Error> {
    control.check()?;
    control.check_path(source_path)?;
    if !crate::model::valid_id(&id) || profile == ResourceProfile::LargeRaster {
        return Err(Error::new(
            "INVALID_REQUEST",
            "PDF import requires a valid document ID and a vector profile",
        ));
    }
    if !std::fs::metadata(source_path).is_ok_and(|m| m.is_file()) {
        return Err(Error::new(
            "IO_ERROR",
            "PDF source must be a readable regular file",
        ));
    }
    let bytes = crate::assets::read_bounded(source_path, vector_native::MAX_SOURCE_BYTES as u64)?;
    let pdf = Container::read_for_page_import(&bytes, control)?;
    let catalog = pdf.catalog()?;
    allowed(
        catalog,
        &[
            b"Type",
            b"Pages",
            b"Version",
            b"Metadata",
            b"Info",
            b"Lang",
            b"PageMode",
            b"PageLayout",
            b"PageLabels",
            b"ViewerPreferences",
        ],
    )?;
    // Some writers repeat their producer in the catalog. Admit just this
    // descriptive string alongside the existing source-only metadata.
    if let Some(info) = catalog.get(b"Info".as_slice()) {
        let info = pdf.resolve(info)?;
        if !matches!(info, Value::Null) {
            let dict = info.dict()?;
            allowed(dict, &[b"Producer"])?;
            if !matches!(pdf.resolve(field(dict, b"Producer")?)?, Value::Bytes(_)) {
                return Err(invalid("Expected a PDF catalog producer string"));
            }
        }
    }
    // Labels describe navigation. The physical page tree alone selects artwork.
    let labels = catalog
        .get(b"PageLabels".as_slice())
        .map(|v| pdf.resolve(v))
        .transpose()?;
    let source_labels = match labels {
        None | Some(Value::Null) => false,
        Some(value) => {
            let Value::Dict(root) = value else {
                return Err(invalid("Expected a PDF page-label number tree dictionary"));
            };
            let entries = match (root.get(b"Nums".as_slice()), root.get(b"Kids".as_slice())) {
                (Some(entries), None) | (None, Some(entries)) => entries,
                _ => return Err(invalid("Expected a PDF page-label number tree")),
            };
            if !matches!(pdf.resolve(entries)?, Value::Array(_)) {
                return Err(invalid("Expected a PDF page-label number tree array"));
            }
            true
        }
    };
    let mut tree = PageTree {
        seen: BTreeSet::new(),
        pages: Vec::new(),
    };
    tree.walk(&pdf, field(catalog, b"Pages")?, None, &mut Vec::new())?;
    let (page_id, lineage) = tree.pages.get(page_index).ok_or_else(|| {
        Error::new(
            "INVALID_REQUEST",
            format!(
                "Page index {page_index} is outside the {}-page PDF",
                tree.pages.len()
            ),
        )
    })?;
    let mut result = read_page(&pdf, lineage, id, page_index, profile, options, control)
        .map_err(|e| located(e, page_index, *page_id, None))?;
    result["source"] = json!({"sha256":crate::assets::sha256(&bytes),"bytes":bytes.len(),"page_index":page_index,"pages":tree.pages.len(),"modified":false});
    if source_labels {
        result["source"]["page_labels"] = json!("source_only");
        result["losses"].as_array_mut().expect("page import loss list").push(json!(
            "The physical page index selected the artwork. Navigation labels remain in the source PDF."
        ));
    }
    if let Some(generation) = pdf.nonstandard_free_head_generation {
        result["source"]["free_head_generation"] = json!(generation);
    }
    control.check()?;
    Ok(result)
}

fn read_page(
    pdf: &Container,
    lineage: &[&Dict],
    id: String,
    page_index: usize,
    profile: ResourceProfile,
    options: PageOptions,
    control: &Control,
) -> Result<serde_json::Value, Error> {
    let (&page, parents) = lineage.split_last().unwrap();
    for dict in parents {
        allowed(
            dict,
            &[
                b"Type",
                b"Kids",
                b"Count",
                b"Parent",
                b"MediaBox",
                b"CropBox",
                b"Rotate",
                b"Resources",
            ],
        )?;
    }
    allowed(
        page,
        &[
            b"Type",
            b"Parent",
            b"MediaBox",
            b"CropBox",
            b"BleedBox",
            b"TrimBox",
            b"ArtBox",
            b"Rotate",
            b"Resources",
            b"Contents",
            b"Trans",
            b"Group",
            b"UserUnit",
            b"Metadata",
        ],
    )?;
    let transition = page
        .get(b"Trans".as_slice())
        .map(|v| pdf.resolve(v))
        .transpose()?;
    let default_transition = match transition {
        None | Some(Value::Null) => false,
        Some(v) => {
            allowed(v.dict()?, &[])?;
            true
        }
    };
    let inherit = |key: &[u8]| lineage.iter().rev().find_map(|d| d.get(key));
    let media = rect(
        pdf,
        inherit(b"MediaBox").ok_or_else(|| invalid("PDF page needs a media box"))?,
    )?;
    let crop = inherit(b"CropBox")
        .map(|v| rect(pdf, v))
        .transpose()?
        .unwrap_or(media);
    let view = [
        crop[0].max(media[0]),
        crop[1].max(media[1]),
        crop[2].min(media[2]),
        crop[3].min(media[3]),
    ];
    let unit = page
        .get(b"UserUnit".as_slice())
        .map(|v| number(pdf.resolve(v)?))
        .transpose()?
        .unwrap_or(1.);
    if !(unit > 0. && unit <= crate::limits::pdf::MAX_USER_UNIT as f64)
        || view[0] >= view[2]
        || view[1] >= view[3]
    {
        return Err(invalid("Invalid PDF page units or crop intersection"));
    }
    let rotate = match inherit(b"Rotate").map(|v| pdf.resolve(v)).transpose()? {
        None => 0,
        Some(Value::Integer(v)) if v % 90 == 0 => v.rem_euclid(360),
        _ => {
            return Err(invalid(
                "Page rotation must be an integer multiple of 90 degrees",
            ));
        }
    };
    let [l, b, r, t] = view.map(|p| p * unit);
    let matrix = match rotate {
        0 => [unit, 0., 0., -unit, -l, t],
        90 => [0., unit, unit, 0., -b, -l],
        180 => [-unit, 0., 0., unit, r, -b],
        _ => [0., -unit, -unit, 0., t, r],
    };
    let size = if rotate % 180 == 0 {
        [r - l, t - b]
    } else {
        [t - b, r - l]
    };
    let page_box = |key: &[u8]| page.get(key).map(|value| rect(pdf, value)).transpose();
    let trim = page_box(b"TrimBox")?;
    let bleed = page_box(b"BleedBox")?;
    let sheet = [0., 0., size[0], size[1]];
    let convert_box = |source: Option<[f64; 4]>| match source {
        Some(source) if source != view => sheet_box(source, view, matrix, size),
        _ => Some(sheet),
    };
    let trim_on_sheet = convert_box(trim);
    let bleed_on_sheet = convert_box(bleed);
    let print_boxes = crate::vector_canvas::PrintBoxes {
        trim: trim_on_sheet.unwrap_or(sheet),
        bleed: bleed_on_sheet.unwrap_or(sheet),
    };
    let canvas = crate::vector_canvas::Canvas {
        origin_px: [0.; 2],
        size_px: size,
        unit: crate::dimensions::Unit::Pt,
        process_space: Default::default(),
        print_boxes: (!options.as_placement
            && (print_boxes.trim != sheet || print_boxes.bleed != sheet))
            .then_some(print_boxes),
    };
    let [width, height] = canvas.dimensions()?;
    let empty = Dict::new();
    let resources = inherit(b"Resources")
        .map(|v| pdf.resolve(v)?.dict())
        .transpose()?
        .unwrap_or(&empty);
    let document: Document = serde_json::from_value(
        json!({"schema_version":2,"id":id,"kind":"vector","color_space":"srgb","resolution_ppi":72,
        "width":width,"height":height,"vector_canvas":canvas,"resource_profile":profile}),
    )
    .map_err(|e| invalid(&e.to_string()))?;
    let mut drawing = drawing::Drawing::new(
        pdf,
        page_index,
        size,
        document,
        text::Fonts::new(options.fonts, control)?,
        control,
    );
    drawing.page(
        page.get(b"Contents".as_slice()),
        resources,
        matrix,
        page.get(b"Group".as_slice()),
    )?;
    drawing.fold_shading_clips();
    let native = drawing.native_page()?;
    let ungrouped_paint_page = drawing.ungrouped_paint_page();
    let placement_blending = options
        .as_placement
        .then(|| drawing.placement_blending())
        .transpose()?;
    let mut document = drawing.document;
    if native && let Some(canvas) = &mut document.vector_canvas {
        canvas.process_space = crate::vector_canvas::ProcessSpace::Cmyk;
    }
    drawing
        .swatches
        .retain(|id, _| drawing.painted_swatches.contains(id));
    document.swatches = drawing.swatches;
    document.assets = drawing.images.assets;
    let placement = placement_blending
        .map(|blending| crate::page_placement::enclose(&mut document, size, blending))
        .transpose()?;
    crate::model::validate_controlled(&document, control)?;
    if serde_json::to_vec(&document)
        .map_err(|e| invalid(&e.to_string()))?
        .len()
        > profile.bytes()
    {
        return Err(limit("Recovered PDF exceeds editable snapshot budget"));
    }
    let mut boxes = json!({"media":media,"crop":crop});
    for (label, value) in [
        ("trim", trim),
        ("bleed", bleed),
        ("art", page_box(b"ArtBox")?),
    ] {
        if let Some(value) = value {
            boxes[label] = json!(value);
        }
    }
    let mut losses = vec![
        "Painted geometry is recovered as editable paths with new item IDs. Original shape types, names and authoring history remain in the source file.",
        "Selected page artwork is placed in physical points. Page boxes are returned as source coordinates. Metadata and other pages stay in the source file.",
    ];
    if !options.as_placement {
        if trim_on_sheet.is_none() {
            losses.push("The source trim box does not fit the recovered viewport. Its original coordinates are in page.boxes.trim; delivery defaults to the full sheet for trim.");
        }
        if bleed_on_sheet.is_none() {
            losses.push("The source bleed box does not fit the recovered viewport. Its original coordinates are in page.boxes.bleed; delivery defaults to the full sheet for bleed.");
        }
    }
    if document.output_profile.is_some() || drawing.used_form_profile {
        losses.push("PDF delivery retains the RGB blending profile. Raster previews composite the artwork in working sRGB.");
    }
    if default_transition {
        losses.push("The empty page transition dictionary has the default replacement effect. Presentation settings remain in the source PDF.");
    }
    if document
        .items
        .iter()
        .any(|i| matches!(i.content, crate::model::Content::MaskSource {}))
    {
        losses.push("Soft-mask sources retain editable scalar contours, opacity and placement. Ink colors used only to define alpha remain in the source PDF.");
    }
    if drawing.used_text_setup {
        losses.push("Unpainted PDF text setup produced no editable item. Font selection and line leading remain in the source PDF.");
    }
    if drawing.used_alpha_group_blend {
        losses.push("Isolated groups retain their blend modes and editable opacity in the alpha mask. Re-exporting nested masks can change individual color values in a reader.");
    }
    if drawing.used_profiled_alpha_group {
        losses.push("The RGB blending profile in an alpha-mask group was validated. The editable source retains the group's opacity. Its RGB color profile remains in the source PDF.");
    }
    if drawing.used_indexed_fill {
        losses.push("Indexed PDF fills retain the selected colors. The original palette and its indices remain in the source PDF.");
    }
    let has_profiled_palette = drawing
        .images
        .sources
        .values()
        .any(|s| s.get("palette_profile").is_some());
    if has_profiled_palette {
        losses.push("Calibrated palette images retain the ICC profile, color table, decoded indices and alpha. Original packing, Decode and mask instructions remain in the source PDF. Previews convert to relative-colorimetric sRGB8 with gamut clipping and nearest-byte rounding.");
    }
    if drawing
        .images
        .sources
        .values()
        .any(|s| s.get("palette_profile").is_none())
    {
        losses.push("Image samples and soft-mask alpha are normalized into straight RGBA8 PNG assets. Original image streams, packing and compression remain in the source PDF.");
    }
    if drawing.images.sources.values().any(|s| {
        s.get("palette_profile").is_none()
            && (s.get("palette_entries").is_some() || s.get("color_key").is_some())
    }) {
        losses.push("Image palettes and color keys are expanded into straight RGBA8 samples. Their original tables, indices and mask ranges remain in the source PDF.");
    }
    let mut result = json!({"document":document,"mapping":drawing.mapping,"page":{"boxes":boxes,"user_unit":unit,"rotation":rotate,"source_to_document":matrix},
        "color_policy":"caller_declared_encoded_srgb","losses":losses});
    if drawing.used_device_color_in_path {
        result["page"]["device_fill_color_in_path"] = json!(true);
    }
    if let Some(placement) = placement {
        result["placement"] = placement;
    }
    if native {
        result["color_policy"] = json!("native_cmyk_and_spot_no_display_conversion");
    }
    if drawing.used_profiles {
        let has_profiled_spot = document.swatches.values().any(|s| {
            matches!(
                s.definition,
                crate::swatches::Definition::Spot {
                    alternate: crate::swatches::Process::Device { .. }
                }
            )
        });
        result["color_policy"] = json!(if has_profiled_spot {
            "retained_ICC_components_spot_alternates_and_rendering_intent"
        } else {
            "retained_ICC_process_components_and_rendering_intent"
        });
    }
    if document.output_profile.is_some() {
        result["color_policy"] = json!("retained_ICC_RGB_page_blending_and_source_paints");
    } else if drawing.used_form_profile {
        result["color_policy"] = json!("retained_ICC_RGB_form_blending_and_source_paints");
    }
    if drawing.used_registration {
        result["page"]["registration_ink"] = json!("All");
        if result["color_policy"] == "caller_declared_encoded_srgb" {
            result["color_policy"] =
                json!("retained_registration_ink_and_caller_declared_display_colors");
        }
    }
    if drawing.device_rgb_on_cmyk {
        result["page"]["device_rgb_in_cmyk_group"] = json!(true);
        if result["color_policy"] == "native_cmyk_and_spot_no_display_conversion" {
            result["color_policy"] =
                json!("retained_device_RGB_and_native_inks_in_CMYK_page_group");
        }
    }
    if native
        || document.output_profile.is_some()
        || drawing.used_form_profile
        || drawing.used_profiles
        || drawing.used_registration
        || ungrouped_paint_page
    {
        let grouped = document.output_profile.is_some() || native && drawing.page_has_group;
        result["page"]["pdf_options"] =
            json!({"color":if grouped {"native_inks"} else {"native_inks_ungrouped"}});
    }
    if drawing.used_dashed_pen {
        crate::page_placement::retain_dashed_pens(&mut result);
    } else if options.as_placement && result["page"].get("pdf_options").is_some() {
        result["placement"]["pdf_delivery"] = json!(
            "After transfer, use the destination sheet's PDF options. page.pdf_options describes this source page."
        );
    }
    if has_profiled_palette {
        result["image_color_policy"] =
            json!("retained_ICCBased_palette_relative_colorimetric_srgb8_preview");
    }
    if !drawing.images.sources.is_empty() {
        result["image_sources"] = json!(drawing.images.sources);
    }
    if !drawing.images.mask_sources.is_empty() {
        result["mask_image_sources"] = json!(drawing.images.mask_sources);
    }
    if !drawing.images.mask_function_sources.is_empty() {
        result["mask_function_sources"] = json!(drawing.images.mask_function_sources);
    }
    if !drawing.fonts.sources.is_empty() {
        result["font_sources"] = json!(drawing.fonts.sources);
    }
    Ok(result)
}
