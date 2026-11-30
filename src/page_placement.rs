//! A clipped page in point coordinates, transferable by one stable item ID.
use crate::{
    Document, Error,
    boards::Frame,
    model::{Content, Item},
};
use serde_json::{Value, json};

#[derive(Default)]
pub(crate) enum Blending {
    #[default]
    Inherit,
    Ungrouped,
    Device(crate::vector_canvas::ProcessSpace),
    Profile(crate::profiles::Profile),
}

pub(crate) fn enclose(
    document: &mut Document,
    size: [f64; 2],
    blending: Blending,
) -> Result<Value, Error> {
    const ROOT: &str = "placed-page";
    if document.items.len() >= document.resource_profile.items() {
        return Err(Error::new(
            "RESOURCE_LIMIT",
            "Page placement needs one frame item",
        ));
    }
    let frame = Frame {
        pdf_pass_through: matches!(blending, Blending::Ungrouped),
        width: document.width,
        height: document.height,
        logical_size: Some(size),
        scope: Default::default(),
        role: Default::default(),
        bleed: Default::default(),
        background: None,
        guides: vec![],
    };
    for item in &mut document.items {
        if item.parent.is_none() && !matches!(item.content, Content::MaskSource {}) {
            item.parent = Some(ROOT.to_owned());
        }
    }
    let mut item = Item::new(
        ROOT.to_owned(),
        Content::Frame {
            frame: Box::new(frame),
        },
    );
    match blending {
        Blending::Device(space) => item.pdf_device_blending_space = Some(space),
        Blending::Profile(profile) => item.pdf_blending_profile = Some(profile),
        _ => {}
    }
    document.items.insert(0, item);
    Ok(json!({"item_id":ROOT,"size_pt":size}))
}
