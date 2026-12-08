use super::*;
use crate::artwork_masks::{self, Mode};

pub(super) fn opaque_fill(owner: &Item) -> bool {
    match &owner.content {
        Content::Vector {
            fill: Some(Paint::Solid(color)),
            stroke: None,
            ..
        } => color[3] == 255,
        Content::Vector {
            fill: Some(Paint::Precise(paint)),
            stroke: None,
            ..
        } => paint.rgba[3] == 1.,
        _ => false,
    }
}

pub(super) fn opaque_shading(item: &Item) -> Option<(&crate::paint::Field, &Geometry, FillRule)> {
    let Content::Vector {
        geometry,
        fill: Some(Paint::Field(field)),
        fill_rule,
        stroke: None,
    } = &item.content
    else {
        return None;
    };
    let (crate::paint::Field::Linear { stops, .. } | crate::paint::Field::Radial { stops, .. }) =
        field
    else {
        return None;
    };
    (item.blend == BlendMode::Normal
        && item.mask.is_none()
        && stops.iter().all(|s| s.color.rgba()[3] == 1.))
    .then_some((field, geometry, *fill_rule))
}

/// When the mask consists solely of a shading that fills its form, the PDF
/// form box already clips it. Paint in source coordinates to keep hard-stop
/// colors aligned with the corresponding page gradient.
fn full_form_shading<'a>(
    document: &'a Document,
    instance: &Document,
    mask: &artwork_masks::Mask,
    region: &Geometry,
) -> Result<Option<&'a crate::paint::Field>, Error> {
    if mask.mode != Mode::Luminance
        || mask.region_transform != identity()
        || instance.items.len() != 2
    {
        return Ok(None);
    }
    let Some(child) = instance
        .items
        .iter()
        .find(|i| i.parent.as_deref() == Some(&mask.source))
    else {
        return Ok(None);
    };
    let source = &document.items[scene::index(document, &mask.source)?];
    let item = &document.items[scene::index(document, &child.id)?];
    let unchanged = |i: &Item| {
        i.visible
            && i.opacity == 1.
            && i.fill_opacity == 1.
            && i.blend == BlendMode::Normal
            && i.clip.is_none()
            && i.artwork_mask.is_none()
            && i.transform == identity()
    };
    Ok(opaque_shading(item)
        .filter(|(_, geometry, _)| *geometry == region && unchanged(source) && unchanged(item))
        .map(|(field, _, _)| field))
}

// A form contains the source artwork in a particular coordinate system.
// Backdrop, transfer and owner opacity belong to the invoking graphics state.
#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct PlacedForm<'a> {
    source: &'a str,
    source_to_sheet: [u64; 6],
    region: [u64; 4],
    region_transform: [u64; 6],
    clipped: bool,
    luminosity: bool,
    pdf_form: bool,
    rgb_image_group: bool,
}

fn placed_form(
    writer: &mut Writer,
    instance: &Document,
    mask: &artwork_masks::Mask,
    source_to_sheet: Matrix,
    local_shading: Option<&crate::paint::Field>,
    mut resources: PageResources,
) -> Result<usize, Error> {
    let mut stream = Stream {
        mask_mode: Some(mask.mode),
        default_rgb: writer.default_rgb,
        ..Stream::default()
    };
    let region = mask.region_geometry();
    let region_world = geometry::multiply(source_to_sheet, mask.region_transform);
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
    if let Some(field) = local_shading {
        gradient(writer, &mut stream, field, identity(), None)?;
    } else if !mask.clip_region || region.is_some() {
        let scalar_luminosity = mask.mode == Mode::Luminance && mask.pdf_form.is_some();
        let mut nested_gray_difference = false;
        if scalar_luminosity {
            for (i, item) in instance.items.iter().enumerate() {
                if item.blend != BlendMode::Difference
                    || !matches!(item.content, Content::Group { isolated: true, .. })
                {
                    continue;
                }
                if std::iter::once(i)
                    .chain(scene::ancestors(instance, i)?)
                    .all(|j| {
                        let node = &instance.items[j];
                        node.visible && node.opacity > 0. && node.fill_opacity > 0.
                    })
                {
                    nested_gray_difference = true;
                    break;
                }
            }
        }
        resources.scalar_luminosity = scalar_luminosity;
        resources.nested_gray_difference = nested_gray_difference;
        // The mask form already isolates its artwork. An extra group can
        // round gray samples or change the backdrop of a Difference fill.
        let source = &instance.items[scene::index(instance, &mask.source)?];
        let direct_source = source.visible
            && source.opacity == 1.
            && source.fill_opacity == 1.
            && source.blend == BlendMode::Normal
            && source.clip.is_none()
            && !resources.artwork_masks.contains_key(&source.id)
            && (mask.pdf_form.is_some()
                || instance.items.iter().any(|item| {
                    matches!(
                        &item.content, Content::Samples { grid } if grid.is_pdf_mask_sample()
                    )
                }));
        items(
            writer,
            &mut stream,
            instance,
            direct_source.then_some(source),
            &resources,
            None,
            None,
        )?;
    }
    if local_shading.is_none()
        && let Some((_, transform)) = form_region
    {
        // Other mask artwork is already expressed in sheet coordinates.
        stream.content.insert_str(
            0,
            &format!("{} cm\n", numbers(&geometry::inverse(transform)?)?),
        );
    }
    opacity::artwork_form(
        writer,
        &stream,
        form_region,
        mask.pdf_form.is_some_and(|f| f.rgb_image_group),
    )
}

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
    let mut source_uses = BTreeMap::new();
    let mut flat_forms = BTreeMap::new();
    let mut placed_forms = BTreeMap::new();
    let share_placements = document.resource_profile == ResourceProfile::LargeVector
        && placements.len() > artwork_masks::MAX_MASKS
        && !unweighted
        && !writer.native_inks
        && writer.form_depths.is_none();
    if !nested
        && !writer.native_inks
        && !unweighted
        && writer.form_depths.is_none()
        && writer.default_rgb.is_none()
    {
        for p in &placements {
            let mask = document.items[p.owner].artwork_mask.as_ref().unwrap();
            *source_uses.entry(&mask.source).or_insert(0usize) += 1;
        }
    }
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
        crate::model::validate_mask_instance(&instance, &writer.control)
            .map_err(|e| e.at_item(&owner.id))?;
        let layouts = checked_layouts(&instance, fonts).map_err(|e| e.at_item(&owner.id))?;
        if placement.parent.is_none() && !scene::effective_visible(document, i)?
            || matches!(owner.content, Content::WorkPath { .. })
        {
            continue;
        }
        if source_uses
            .get(&mask.source)
            .is_some_and(|&count| count > 1)
            && owner.parent.is_none()
            && owner.blend == BlendMode::Normal
            && owner.mask.is_none()
            && mask.mode == Mode::Luminance
            && mask.pdf_form.is_some()
            && mask.clip_region
            && mask.region_geometry().is_some()
            && mask.region_transform == identity()
            && matches!(
                owner.content,
                Content::Vector {
                    fill: Some(Paint::Solid(_) | Paint::Precise(_)),
                    stroke: None,
                    ..
                }
            )
        {
            let key = (&mask.source, mask.region.map(f64::to_bits));
            let form = match flat_forms.entry(key) {
                std::collections::btree_map::Entry::Occupied(entry) => *entry.get(),
                std::collections::btree_map::Entry::Vacant(entry) => {
                    *entry.insert(flat_luminosity_form(writer, document, mask)?)
                }
            };
            if let Some(form) = form {
                let field =
                    opacity::field_for_form(form, mask.mode, mask.backdrop_gray(), mask.pdf_form)?;
                let mut state = field.states(writer, owner.opacity * owner.fill_opacity, false)?;
                state.source_to_sheet = Some(placement.source_to_sheet);
                states.insert(owner.id.clone(), state);
                writer.artwork_luminance_masks += 1;
                continue;
            }
        }
        let parent = owner
            .parent
            .as_ref()
            .map(|id| scene::index(document, id))
            .transpose()?;
        let knockout_child = parent.is_some_and(|i| document.items[i].content.is_knockout());
        let union = parent.is_some_and(|i| unions.contains(&i));
        let local_shading = match mask.region_geometry() {
            Some(region) if mask.clip_region && mask.pdf_form.is_some() => {
                full_form_shading(document, &instance, mask, &region)?
            }
            _ => None,
        };
        // Keep a matched shading and its mask in one coordinate system.
        // Baking the clip into page points can change edge coverage in readers.
        let local_frame = local_shading.is_some()
            && placement.parent.is_none()
            && (!writer.native_inks || writer.blend_space.is_some())
            && writer.form_depths.is_none()
            && !unweighted
            && !knockout_child
            && !union
            && placement.source_to_sheet != identity()
            && opaque_shading(owner).is_some();
        let key = (share_placements && !local_frame).then(|| PlacedForm {
            source: &mask.source,
            source_to_sheet: placement.source_to_sheet.map(f64::to_bits),
            region: mask.region.map(f64::to_bits),
            region_transform: mask.region_transform.map(f64::to_bits),
            clipped: mask.clip_region,
            luminosity: mask.mode == Mode::Luminance,
            pdf_form: mask.pdf_form.is_some(),
            rgb_image_group: mask.pdf_form.is_some_and(|f| f.rgb_image_group),
        });
        let form = if let Some(&form) = key.as_ref().and_then(|k| placed_forms.get(k)) {
            form
        } else {
            let resources = PageResources {
                layouts,
                artwork_masks: std::mem::take(&mut children[index]),
                ..PageResources::default()
            };
            let form = placed_form(
                writer,
                &instance,
                mask,
                if local_frame {
                    identity()
                } else {
                    placement.source_to_sheet
                },
                local_shading,
                resources,
            )
            .map_err(|e| e.at_item(&owner.id))?;
            if let Some(key) = key {
                placed_forms.insert(key, form);
            }
            form
        };
        let field = opacity::field_for_form(form, mask.mode, mask.backdrop_gray(), mask.pdf_form)?;
        let mut mask_states = field.states(
            writer,
            if knockout_child || unweighted && placement.parent.is_none() {
                1.0
            } else {
                owner.opacity * owner.fill_opacity
            },
            union,
        )?;
        if local_frame {
            mask_states.source_to_sheet = Some(placement.source_to_sheet);
        }
        let opaque = opaque_fill(owner) && owner.opacity == 1. && owner.fill_opacity == 1.;
        mask_states.direct_sampled_fill = opaque
            && instance.items.iter().any(|item| {
                matches!(&item.content, Content::Samples { grid } if match mask.mode {
                    Mode::Luminance => grid.pdf_gray_decode.is_some(),
                    Mode::Alpha => writer.ungrouped_page && grid.pdf_rgb_image,
                })
            });
        mask_states.shaded_fill = opaque && local_shading.is_some() && placement.parent.is_none();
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

// Write a shared, flat luminosity definition in its own coordinates. Each
// owner establishes the mask under its placement transform and paints its
// path in that frame. A second transparency group would change gray coverage.
fn flat_luminosity_form(
    writer: &mut Writer,
    document: &Document,
    mask: &artwork_masks::Mask,
) -> Result<Option<usize>, Error> {
    let root = &document.items[scene::index(document, &mask.source)?];
    if !root.visible
        || root.opacity != 1.
        || root.fill_opacity != 1.
        || root.blend != BlendMode::Normal
        || root.clip.is_some()
    {
        return Ok(None);
    }
    let children = scene::children(document, Some(&mask.source));
    if !children.iter().all(|&i| {
        let item = &document.items[i];
        item.blend == BlendMode::Normal
            && item.artwork_mask.is_none()
            && item.mask.is_none()
            && matches!(
                item.content,
                Content::Vector {
                    fill: Some(Paint::Solid(_) | Paint::Precise(_)),
                    stroke: None,
                    ..
                }
            )
    }) {
        return Ok(None);
    }
    let mut stream = Stream {
        mask_mode: Some(Mode::Luminance),
        ..Default::default()
    };
    for i in children {
        let item = &document.items[i];
        if item.visible {
            writer.control.check()?;
            uniform_fill(
                writer,
                &mut stream,
                item,
                scene::world_transform(document, i)?,
                None,
                false,
            )?;
        }
    }
    opacity::artwork_form(writer, &stream, Some((mask.region, identity())), false).map(Some)
}

/// A single PDF fill receives the current mask directly. Applying the mask
/// on an enclosing transparency group can change luminosity or edge coverage.
pub(super) fn uniform_fill(
    writer: &mut Writer,
    stream: &mut Stream,
    item: &Item,
    world: Matrix,
    mask: Option<&opacity::States>,
    nested_gray_difference: bool,
) -> Result<bool, Error> {
    let Content::Vector {
        geometry,
        fill: Some(paint),
        stroke: None,
        fill_rule,
    } = &item.content
    else {
        return Ok(false);
    };
    match paint {
        Paint::Solid(_) | Paint::Precise(_) => {}
        Paint::Named(_) if writer.native_inks && stream.mask_mode.is_none() => {}
        _ => return Ok(false),
    }
    // Each scalar paint sets its own blend, opacity and mask. Saving and
    // restoring that state around an unclipped fill can change the coverage
    // of a nested Difference group in print readers. A path clip stays local.
    let scoped = !nested_gray_difference || item.clip.as_ref().is_some_and(|c| c.enabled);
    if scoped {
        stream.content.push_str("q\n");
        item_clip(writer, stream, item, world, false)?;
    }
    let opacity = if mask.is_some() {
        1.
    } else {
        item.opacity * item.fill_opacity
    };
    // Some print readers convert the active fill through the gray mask
    // space. Select the RGB color after establishing a full-form shading.
    let after_mask = if mask.is_some_and(|m| m.shaded_fill)
        && stream.mask_mode.is_none()
        && !writer.page_uses_blends
    {
        match paint {
            Paint::Solid([r, g, b, 255]) => Some([*r, *g, *b].map(|v| f64::from(v) / 255.)),
            Paint::Precise(p) if p.rgba[3] == 1. => Some([p.rgba[0], p.rgba[1], p.rgba[2]]),
            _ => None,
        }
    } else {
        None
    };
    if after_mask.is_some() {
        graphics_state(writer, stream, opacity, item.blend)?;
    } else {
        flat_paint_state(writer, stream, paint, opacity, item.blend)?;
    }
    let mut path_matrix = world;
    if let Some(mask) = mask {
        path_matrix = mask.enter_frame(stream, world)?;
        stream.use_resource("ExtGState", mask.paint, "gs");
        writer.page_requires_backdrop |= stream.mask_mode.is_none();
    }
    if let Some(rgb) = after_mask {
        stream.solid_color(rgb)?;
    }
    stream.path(writer, geometry, path_matrix)?;
    stream.content.push_str(if *fill_rule == FillRule::EvenOdd {
        "f*\n"
    } else {
        "f\n"
    });
    if scoped {
        stream.content.push_str("Q\n");
    }
    Ok(true)
}

fn sampled_gray_resource(
    writer: &mut Writer,
    grid: &crate::samples::Grid,
    world: Matrix,
    decode: crate::samples::PdfGrayDecode,
) -> Result<(usize, &'static str, &'static str, Matrix), Error> {
    let (width, height) = (grid.width, grid.height);
    charge_image(writer, width, height)?;
    let unit = grid.depth.bytes();
    let inverted = decode == crate::samples::PdfGrayDecode::Inverted;
    let mut gray = Vec::with_capacity(width as usize * height as usize * unit);
    for row in crate::render::unhex(&grid.data_hex).chunks_exact(width as usize * unit * 2) {
        writer.control.check()?;
        for pixel in row.chunks_exact(unit * 2) {
            gray.extend(
                pixel[..unit]
                    .iter()
                    .rev()
                    .map(|b| if inverted { !b } else { *b }),
            );
        }
    }
    Ok(if let Some(domain) = grid.pdf_function_domain {
        (
            opacity::sampled_shading(writer, [width, height], domain, &gray)?,
            "Shading",
            "sh",
            world,
        )
    } else {
        let decode = if inverted { " /Decode [1 0]" } else { "" };
        let bits = grid.depth.bits();
        let id = writer.stream(&format!("/Type /XObject /Subtype /Image /Width {width} /Height {height} /ColorSpace /DeviceGray /BitsPerComponent {bits} /Interpolate false{decode}"), &gray)?;
        (
            id,
            "XObject",
            "Do",
            image_matrix(world, [f64::from(width), f64::from(height)]),
        )
    })
}

pub(super) fn sampled_image(
    writer: &mut Writer,
    stream: &mut Stream,
    item: &Item,
    world: Matrix,
    grid: &crate::samples::Grid,
    mask: Option<&opacity::States>,
) -> Result<(), Error> {
    let (id, resource, operator, placement) = if let Some(decode) = grid.pdf_gray_decode {
        sampled_gray_resource(writer, grid, world, decode)?
    } else {
        let size = [grid.width, grid.height];
        let id = rgb_image_object(writer, size, &crate::render::unhex(&grid.data_hex))?;
        (
            id,
            "XObject",
            "Do",
            image_matrix(world, size.map(f64::from)),
        )
    };
    stream.content.push_str("q\n");
    item_clip(writer, stream, item, world, false)?;
    graphics_state(
        writer,
        stream,
        if mask.is_some() {
            1.
        } else {
            item.opacity * item.fill_opacity
        },
        item.blend,
    )?;
    if let Some(mask) = mask {
        stream.use_resource("ExtGState", mask.paint, "gs");
    }
    stream
        .content
        .push_str(&format!("{} cm\n", numbers(&placement)?));
    if let Some(policy) = grid.pdf_image_policy {
        let (intent, point) = inks::profile_state(writer, policy.intent, policy.pdf_black_point);
        let state = writer.add(format!("<< /Type /ExtGState{intent}{point} >>"))?;
        stream.use_resource("ExtGState", state, "gs");
    }
    stream.use_resource(resource, id, operator);
    stream.content.push_str("Q\n");
    Ok(())
}
