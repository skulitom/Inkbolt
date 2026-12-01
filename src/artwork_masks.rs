//! Editable, nonprinting artwork sources reused as alpha or luminance masks.
use crate::{Error, geometry, model::*, scene};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap, HashSet};

pub use crate::limits::artwork_masks::MAX_COVERAGE_PIXELS;
pub use crate::limits::artwork_masks::MAX_MASKS;
pub use crate::limits::artwork_masks::MAX_SVG_ITEMS;
use crate::limits::artwork_masks::{MAX_INSTANCES, MAX_NESTING};
fn yes() -> bool {
    true
}
#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, JsonSchema, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    #[default]
    Alpha,
    Luminance,
}
pub(crate) fn encoded_luminance(r: f64, g: f64, b: f64) -> f64 {
    r * 0.2125 + g * 0.7154 + b * 0.0721
}
/// Retains the form bounding box and the scalar transfer of an imported PDF mask.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, JsonSchema, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct PdfForm {
    /// The alpha form explicitly selected DeviceRGB for artwork containing an RGB image.
    #[serde(default, skip_serializing_if = "crate::model::is_false")]
    pub rgb_image_group: bool,
    pub scale: f64,
    /// Opaque DeviceGray backdrop of a luminosity form, including its exterior.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub backdrop_gray: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub survival_opacity: Option<f64>,
}
impl PdfForm {
    pub(crate) fn apply(self, field: f64) -> f64 {
        let coverage = match self.survival_opacity {
            None => field,
            Some(_) if field >= 1. => 0.,
            Some(opacity) => (1. - field) / (1. - opacity * field),
        };
        self.scale * coverage
    }
}
#[derive(Clone, Debug, Deserialize, Serialize, JsonSchema, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Mask {
    pub source: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pdf_form: Option<PdfForm>,
    /// x, y, width, height in region coordinates. Zero extent hides everything.
    pub region: [f64; 4],
    #[serde(default = "yes")]
    pub clip_region: bool,
    #[serde(default)]
    pub mode: Mode,
    #[serde(default = "identity")]
    pub transform: Matrix,
    #[serde(default = "identity")]
    pub region_transform: Matrix,
    #[serde(default = "yes")]
    pub linked: bool,
    #[serde(default = "yes")]
    pub enabled: bool,
}
impl Mask {
    pub(crate) fn backdrop_gray(&self) -> f64 {
        self.pdf_form.and_then(|f| f.backdrop_gray).unwrap_or(0.)
    }
    pub fn world_transform(&self, owner: Matrix) -> Matrix {
        if self.linked {
            geometry::multiply(owner, self.transform)
        } else {
            self.transform
        }
    }
    pub fn region_geometry(&self) -> Option<Geometry> {
        let [x, y, width, height] = self.region;
        (width > 0.0 && height > 0.0).then_some(Geometry::Rect {
            x,
            y,
            width,
            height,
        })
    }
    pub fn scalar(&self, premultiplied: &[f64; 4]) -> f64 {
        match self.mode {
            Mode::Alpha => premultiplied[3],
            // Linear combination commutes with premultiplication. Encoded sRGB.
            Mode::Luminance => {
                encoded_luminance(premultiplied[0], premultiplied[1], premultiplied[2])
                    + (1. - premultiplied[3]) * self.backdrop_gray()
            }
        }
        .clamp(0.0, 1.0)
    }
}
pub(crate) fn source_owner(document: &Document, index: usize) -> Result<Option<usize>, Error> {
    Ok(std::iter::once(index)
        .chain(scene::ancestors(document, index)?)
        .find(|&i| matches!(document.items[i].content, Content::MaskSource {})))
}

/// Each occurrence has its own world coordinates, even when several owners
/// reference the same source. Parents precede children for reverse evaluation.
#[derive(Clone, Copy)]
pub(crate) struct Placement {
    pub owner: usize,
    pub parent: Option<usize>,
    pub source_to_sheet: Matrix,
}

pub(crate) fn placements(document: &Document) -> Result<Vec<Placement>, Error> {
    let mut placed = Vec::new();
    let mut children = HashMap::<&str, Vec<usize>>::new();
    for (i, item) in document.items.iter().enumerate() {
        let Some(mask) = item.artwork_mask.as_ref().filter(|m| m.enabled) else {
            continue;
        };
        if let Some(source) = source_owner(document, i)? {
            children
                .entry(&document.items[source].id)
                .or_default()
                .push(i);
        } else {
            placed.push(Placement {
                owner: i,
                parent: None,
                source_to_sheet: mask.world_transform(scene::world_transform(document, i)?),
            });
        }
    }
    let mut at = 0;
    while let Some(&Placement {
        owner,
        source_to_sheet,
        ..
    }) = placed.get(at)
    {
        let mask = document.items[owner].artwork_mask.as_ref().unwrap();
        if let Some(nested) = children.get(mask.source.as_str()) {
            if placed.len() + nested.len() > MAX_INSTANCES {
                return Err(limit(
                    "Expanded artwork-mask instances exceed the placement limit",
                ));
            }
            for &i in nested {
                let nested_mask = document.items[i].artwork_mask.as_ref().unwrap();
                let local = nested_mask.world_transform(scene::world_transform(document, i)?);
                let source_to_sheet = geometry::multiply(source_to_sheet, local);
                geometry::validate_matrix(source_to_sheet)?;
                if let Some(region) = nested_mask.region_geometry() {
                    validate_world_geometry(
                        &region,
                        geometry::multiply(source_to_sheet, nested_mask.region_transform),
                    )?;
                }
                placed.push(Placement {
                    owner: i,
                    parent: Some(at),
                    source_to_sheet,
                });
            }
        }
        at += 1;
    }
    Ok(placed)
}

fn gray_fill(item: &Item) -> bool {
    match &item.content {
        Content::Samples { grid } => grid.pdf_gray_decode.is_some(),
        Content::MaskSource {} | Content::Group { .. } => true,
        Content::Vector {
            fill, stroke: None, ..
        } => match fill {
            None => true,
            Some(crate::paint::Paint::Solid([r, g, b, _])) => r == g && g == b,
            Some(crate::paint::Paint::Precise(p)) => {
                p.rgba[0] == p.rgba[1] && p.rgba[1] == p.rgba[2]
            }
            Some(crate::paint::Paint::Field(
                crate::paint::Field::Linear { stops, .. }
                | crate::paint::Field::Radial { stops, .. },
            )) => stops
                .iter()
                .all(|s| s.color[0] == s.color[1] && s.color[1] == s.color[2]),
            _ => false,
        },
        _ => false,
    }
}
/// Return expanded placements when a document exceeds the standard reference count.
pub(crate) fn validate(document: &Document) -> Result<Vec<Placement>, Error> {
    let references = document
        .items
        .iter()
        .filter(|i| i.artwork_mask.is_some())
        .count();
    let shared = references > MAX_MASKS;
    if shared && document.resource_profile != ResourceProfile::LargeVector {
        let hint = if document.kind == DocumentKind::Vector {
            ". Use resource_profile large_vector for shared sources"
        } else {
            ""
        };
        return Err(limit(&format!(
            "Document exceeds {MAX_MASKS} artwork-mask references{hint}"
        )));
    }
    if references > MAX_INSTANCES {
        return Err(limit(
            "Large-vector artwork-mask references exceed the placement limit",
        ));
    }
    let mut edges = BTreeMap::<&str, Vec<&str>>::new();
    let mut gray_blend_sources = HashSet::new();
    let mut alpha_only = HashMap::new();
    for mask in document
        .items
        .iter()
        .filter_map(|i| i.artwork_mask.as_ref())
    {
        let exclusively_alpha = alpha_only.entry(mask.source.as_str()).or_insert(true);
        *exclusively_alpha &= mask.mode == Mode::Alpha;
    }
    for (i, item) in document.items.iter().enumerate() {
        if let Some(source) = source_owner(document, i)? {
            if document.items[source].parent.is_some() {
                return Err(invalid("Mask sources must be top-level resources"));
            }
            let clip_group = matches!(
                item.content,
                Content::Group {
                    isolated: false,
                    ..
                }
            ) && item.clip.is_some()
                && item.opacity == 1.
                && item.fill_opacity == 1.;
            let supported_content = clip_group
                || matches!(&item.content, Content::Samples { grid }
                    if grid.pdf_gray_decode.is_some() || grid.pdf_rgb_image
                        && alpha_only.get(document.items[source].id.as_str()) != Some(&false))
                || matches!(
                    item.content,
                    Content::MaskSource {}
                        | Content::Instance { .. }
                        | Content::Appearance { .. }
                        | Content::Volume { .. }
                        | Content::Interpolation { .. }
                        | Content::Repeat { .. }
                        | Content::Warp { .. }
                        | Content::Vector { .. }
                        | Content::Text { .. }
                        | Content::StoryFrame { .. }
                        | Content::Group { isolated: true, .. }
                        | Content::Group {
                            role: GroupRole::PdfForm,
                            ..
                        }
                );
            // These blend functions change color while source-over coverage is
            // independent of the colors. Retain the mode on the isolated group.
            let supported_blend = match item.blend {
                BlendMode::Normal | BlendMode::ColorDodge | BlendMode::Difference => true,
                BlendMode::Multiply | BlendMode::Screen | BlendMode::Exclusion => {
                    matches!(item.content, Content::Group { isolated: true, .. })
                        && alpha_only.get(document.items[source].id.as_str()) == Some(&true)
                }
                _ => false,
            };
            if !supported_content
                || item.content.is_knockout()
                || i == source && item.artwork_mask.is_some()
                || item.mask.is_some()
                || item.clip_to.is_some()
                || !item.filters.is_empty()
                || !supported_blend
            {
                return Err(Error::new(
                    "UNSUPPORTED",
                    "Unsupported composition inside an artwork mask source",
                )
                .at_item(&item.id));
            }
            if matches!(item.blend, BlendMode::ColorDodge | BlendMode::Difference) {
                gray_blend_sources.insert(source);
            }
            if let Some(mask) = &item.artwork_mask {
                edges
                    .entry(&document.items[source].id)
                    .or_default()
                    .push(&mask.source);
            }
        }
        if let Some(mask) = &item.artwork_mask {
            if mask.pdf_form.is_some_and(|f| f.rgb_image_group) && mask.mode != Mode::Alpha {
                return Err(
                    invalid("An RGB image blending group requires an alpha mask").at_item(&item.id),
                );
            }
            if let Some(gray) = mask.pdf_form.and_then(|f| f.backdrop_gray)
                && (mask.mode != Mode::Luminance || !(0. ..=1.).contains(&gray))
            {
                return Err(invalid(
                    "A PDF mask backdrop requires a luminosity mask and a unit gray value",
                )
                .at_item(&item.id));
            }
            if let Some(form) = mask.pdf_form
                && (!(0. ..=1.).contains(&form.scale)
                    || form
                        .survival_opacity
                        .is_some_and(|p| !(0. ..=1.).contains(&p)))
            {
                return Err(
                    invalid("PDF soft-mask transfer parameters must be in the unit range")
                        .at_item(&item.id),
                );
            }
            if item.mask.is_some() {
                return Err(Error::new(
                    "UNSUPPORTED",
                    "An item cannot currently combine grid and artwork opacity masks",
                )
                .at_item(&item.id));
            }
            if !valid_id(&mask.source)
                || scene::index(document, &mask.source).is_err()
                || !matches!(
                    document.items[scene::index(document, &mask.source)?].content,
                    Content::MaskSource {}
                )
            {
                return Err(
                    invalid("Artwork mask requires an existing mask_source ID").at_item(&item.id)
                );
            }
            let [x, y, w, h] = mask.region;
            if mask
                .region
                .iter()
                .any(|v| !v.is_finite() || v.abs() > MAX_COORDINATE)
                || w < 0.0
                || h < 0.0
            {
                return Err(invalid(
                    "Artwork-mask region requires finite x/y and nonnegative extents within coordinate limits",
                ));
            }
            geometry::validate_matrix(mask.transform)?;
            geometry::validate_matrix(mask.region_transform)?;
            let world = mask.world_transform(scene::world_transform(document, i)?);
            geometry::validate_matrix(world)?;
            let region_world = geometry::multiply(world, mask.region_transform);
            geometry::validate_matrix(region_world)?;
            if let Some(region) = mask.region_geometry() {
                validate_world_geometry(&region, region_world)?;
            } else {
                let point = geometry::map(region_world, [x, y]);
                if point
                    .iter()
                    .any(|v| !v.is_finite() || v.abs() > MAX_COORDINATE)
                {
                    return Err(invalid(
                        "Empty artwork-mask region origin exceeds world bounds",
                    ));
                }
            }
        }
    }
    for source in gray_blend_sources {
        if scene::subtree(document, source)
            .into_iter()
            .any(|i| !gray_fill(&document.items[i]))
        {
            return Err(Error::new(
                "UNSUPPORTED",
                "Color Dodge and Difference mask artwork require grayscale fills or samples",
            )
            .at_item(&document.items[source].id));
        }
    }
    // Validate unused and disabled definitions too. Memoizing each depth
    // prevents shared definitions from multiplying validation work.
    fn depth<'a>(
        id: &'a str,
        edges: &BTreeMap<&'a str, Vec<&'a str>>,
        seen: &mut Vec<&'a str>,
        done: &mut BTreeMap<&'a str, usize>,
    ) -> Result<usize, Error> {
        if seen.contains(&id) {
            return Err(
                Error::new("UNSUPPORTED", "Artwork mask sources must not form a cycle").at_item(id),
            );
        }
        if let Some(&d) = done.get(id) {
            return Ok(d);
        }
        seen.push(id);
        let mut d = 1;
        for &child in edges.get(id).into_iter().flatten() {
            d = d.max(1 + depth(child, edges, seen, done)?);
        }
        seen.pop();
        if d > MAX_NESTING {
            return Err(limit("Artwork-mask nesting exceeds the source depth limit").at_item(id));
        }
        done.insert(id, d);
        Ok(d)
    }
    let mut done = BTreeMap::new();
    for &id in edges.keys() {
        depth(id, &edges, &mut Vec::new(), &mut done)?;
    }
    if shared {
        // A nested source may occur repeatedly. Count its actual occurrences
        // after checking the graph, including the transforms of each one.
        return placements(document);
    }
    Ok(Vec::new())
}

/// Each materialized copy retains shared document resources and only its source
/// subtree. Charge every occurrence, including nested masks and repeated uses.
pub(crate) fn check_instance_bytes(
    document: &Document,
    placements: &[Placement],
    mut remaining: usize,
    control: &crate::control::Control,
) -> Result<(), Error> {
    let mut sizes = HashMap::new();
    let mut serialized = Vec::new();
    for placement in placements {
        control.check()?;
        let mask = document.items[placement.owner]
            .artwork_mask
            .as_ref()
            .unwrap();
        // Equal source and transform produce the same materialized document.
        let key = (
            mask.source.as_str(),
            placement.source_to_sheet.map(f64::to_bits),
        );
        let size = if let Some(&size) = sizes.get(&key) {
            size
        } else {
            let copy = instance(document, mask, placement.source_to_sheet)?;
            serialized.clear();
            serde_json::to_writer(&mut serialized, &copy)
                .map_err(|_| invalid("Artwork mask source cannot be serialized"))?;
            sizes.insert(key, serialized.len());
            serialized.len()
        };
        remaining = remaining.checked_sub(size).ok_or_else(|| {
            limit("Expanded shared artwork masks exceed the large-vector snapshot byte budget")
        })?;
    }
    Ok(())
}
pub(crate) fn check_dependents_unlocked(document: &Document, index: usize) -> Result<(), Error> {
    if let Some(source) = source_owner(document, index)? {
        for (i, item) in document.items.iter().enumerate() {
            let Some(mask) = &item.artwork_mask else {
                continue;
            };
            if !scene::effective_locked(document, i)?
                && !scene::subtree(document, i)
                    .iter()
                    .any(|&j| document.items[j].locked)
            {
                continue;
            }
            let root = scene::index(document, &mask.source)?;
            let mut inputs = scene::subtree(document, root).into_iter().collect();
            crate::instances::include_sources(document, &mut inputs)?;
            if inputs.contains(&source) {
                return Err(Error::new(
                    "LOCKED",
                    "Mask artwork affects a locked referencing item or descendant",
                ));
            }
        }
    }
    Ok(())
}
/// Materialize only a referenced source, preserving stable IDs and local edits.
pub(crate) fn instance(
    document: &Document,
    mask: &Mask,
    source_to_sheet: Matrix,
) -> Result<Document, Error> {
    let source = scene::index(document, &mask.source)?;
    let mut members = scene::subtree(document, source);
    // Preserve the original sibling order without copying unrelated artwork.
    members.sort_unstable();
    let root = members
        .binary_search(&source)
        .expect("source belongs to its subtree");
    let mut items: Vec<_> = members
        .into_iter()
        .map(|index| {
            let mut item = document.items[index].clone();
            // The caller supplies coverage for this occurrence separately.
            item.artwork_mask = None;
            item
        })
        .collect();
    items[root].content = Content::Group {
        isolated: true,
        role: GroupRole::Group,
        knockout: false,
    };
    items[root].transform = geometry::multiply(source_to_sheet, items[root].transform);
    Ok(Document {
        items,
        kind: DocumentKind::Vector,
        // Scalar mask artwork uses encoded sRGB even for a linear owner.
        color_space: ColorSpace::Srgb,
        resource_profile: document.resource_profile,
        schema_version: document.schema_version,
        id: document.id.clone(),
        width: document.width,
        height: document.height,
        revision: document.revision,
        resolution_ppi: document.resolution_ppi,
        global_light: document.global_light,
        ink_recipe: document.ink_recipe.clone(),
        stories: document.stories.clone(),
        swatches: document.swatches.clone(),
        fonts: document.fonts.clone(),
        metadata: document.metadata.clone(),
        output_profile: document.output_profile.clone(),
        vector_canvas: None,
        variants: None,
        background: None,
        selection: None,
        assets: Default::default(),
        channels: Default::default(),
    })
}
/// Fingerprint transitive source artwork, including component and font dependencies.
pub(crate) fn dependency_hash(document: &Document, index: usize) -> Result<Option<String>, Error> {
    let Some(mask) = &document.items[index].artwork_mask else {
        return Ok(None);
    };
    let source = scene::index(document, &mask.source)?;
    let mut members: HashSet<_> = scene::subtree(document, source).into_iter().collect();
    crate::instances::include_sources(document, &mut members)?;
    let mut members: Vec<_> = members.into_iter().collect();
    members.sort_unstable();
    let bytes = serde_json::to_vec(&(
        members
            .into_iter()
            .map(|i| &document.items[i])
            .collect::<Vec<_>>(),
        &document.fonts,
    ))
    .unwrap();
    Ok(Some(crate::assets::sha256(&bytes)))
}

/// Board extraction retains shared nonprinting definitions needed by owned items.
pub(crate) fn include_sources(
    document: &Document,
    members: &mut HashSet<usize>,
) -> Result<(), Error> {
    crate::instances::include_sources(document, members)?;
    let roots = members
        .iter()
        .filter_map(|&i| {
            document.items[i]
                .artwork_mask
                .as_ref()
                .map(|m| m.source.as_str())
        })
        .collect::<Vec<_>>();
    for id in roots {
        members.extend(scene::subtree(document, scene::index(document, id)?));
    }
    Ok(())
}
