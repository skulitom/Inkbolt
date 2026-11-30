use super::*;
use crate::artwork_masks::{self, Mode};

pub(super) fn prepare(
    writer: &mut Writer,
    document: &Document,
    fonts: &crate::fonts::Cache,
    unions: &BTreeSet<usize>,
    unweighted: bool,
) -> Result<BTreeMap<String, opacity::States>, Error> {
    let mut states = BTreeMap::new();
    let placements = artwork_masks::placements(document)?;
    let mut children = vec![BTreeMap::new(); placements.len()];
    let nested = placements.iter().any(|p| p.parent.is_some());
    for n in 0..placements.len() {
        let index = if nested { placements.len() - 1 - n } else { n };
        let placement = placements[index];
        let i = placement.owner;
        let owner = &document.items[i];
        let mask = owner.artwork_mask.as_ref().unwrap();
        writer.control.check()?;
        let mut instance = artwork_masks::instance(document, mask, placement.source_to_sheet)?;
        // A named ink contributes its declared display coverage inside a mask,
        // even when the surrounding artwork is delivered on native plates.
        if writer.native_inks
            && !instance.swatches.is_empty()
            && let Some(resolved) = crate::swatches::evaluate_mask(&instance, mask.mode, true)
                .map_err(|e| e.at_item(&owner.id))?
        {
            instance = resolved;
        }
        validate_controlled(&instance, &writer.control).map_err(|e| e.at_item(&owner.id))?;
        let layouts = checked_layouts(&instance, fonts).map_err(|e| e.at_item(&owner.id))?;
        if placement.parent.is_none() && !scene::effective_visible(document, i)?
            || matches!(owner.content, Content::WorkPath { .. })
        {
            continue;
        }
        let mut stream = Stream {
            scalar_artwork: true,
            default_rgb: writer.default_rgb,
            ..Stream::default()
        };
        let region = mask.region_geometry();
        let region_world = geometry::multiply(placement.source_to_sheet, mask.region_transform);
        let form_region = region
            .as_ref()
            .filter(|_| mask.clip_region && mask.pdf_form.is_some())
            .map(|_| (mask.region, region_world));
        if let Some(region) = region
            .as_ref()
            .filter(|_| mask.clip_region && form_region.is_none())
        {
            clip(writer, &mut stream, region, region_world, FillRule::Nonzero)?;
        }
        if !mask.clip_region || region.is_some() {
            let resources = PageResources {
                layouts,
                scalar_luminosity: mask.mode == Mode::Luminance && mask.pdf_form.is_some(),
                artwork_masks: std::mem::take(&mut children[index]),
                ..PageResources::default()
            };
            items(writer, &mut stream, &instance, None, &resources, None, None)
                .map_err(|e| e.at_item(&owner.id))?;
        }
        let parent = owner
            .parent
            .as_ref()
            .map(|id| scene::index(document, id))
            .transpose()?;
        let knockout_child = parent.is_some_and(|i| document.items[i].content.is_knockout());
        let field = opacity::artwork_field(
            writer,
            stream,
            mask.mode,
            mask.backdrop_gray(),
            form_region,
            mask.pdf_form,
        )?;
        let mask_states = field.states(
            writer,
            if knockout_child || unweighted && placement.parent.is_none() {
                1.0
            } else {
                owner.opacity * owner.fill_opacity
            },
            parent.is_some_and(|i| unions.contains(&i)),
        )?;
        if let Some(parent) = placement.parent {
            children[parent].insert(owner.id.clone(), mask_states);
        } else {
            states.insert(owner.id.clone(), mask_states);
        }
        match mask.mode {
            Mode::Alpha => writer.artwork_alpha_masks += 1,
            Mode::Luminance => writer.artwork_luminance_masks += 1,
        }
    }
    Ok(states)
}

/// A single gray PDF fill receives the current mask directly. An extra
/// isolated transparency group rounds the field before a subsequent blend.
pub(super) fn luminosity_fill(
    writer: &mut Writer,
    stream: &mut Stream,
    item: &Item,
    world: Matrix,
    mask: Option<&opacity::States>,
) -> Result<bool, Error> {
    let Content::Vector {
        geometry,
        fill: Some(Paint::Precise(p)),
        stroke: None,
        fill_rule,
    } = &item.content
    else {
        return Ok(false);
    };
    let [r, g, b, alpha] = p.rgba;
    stream.content.push_str("q\n");
    item_clip(writer, stream, item, world, false)?;
    let opacity = if mask.is_some() {
        alpha
    } else {
        alpha * item.opacity * item.fill_opacity
    };
    graphics_state(writer, stream, opacity, item.blend)?;
    if let Some(mask) = mask {
        stream.use_resource("ExtGState", mask.paint, "gs");
    }
    stream.solid_color([r, g, b])?;
    stream.path(writer, geometry, world)?;
    stream.content.push_str(if *fill_rule == FillRule::EvenOdd {
        "f*\nQ\n"
    } else {
        "f\nQ\n"
    });
    Ok(true)
}
