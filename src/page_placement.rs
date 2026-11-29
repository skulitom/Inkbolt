//! A clipped page in point coordinates, transferable by one stable item ID.
use crate::{
    Document, Error,
    boards::Frame,
    model::{Content, Item},
};
use serde_json::{Value, json};

pub(crate) fn enclose(
    document: &mut Document,
    size: [f64; 2],
    profile: Option<crate::profiles::Profile>,
) -> Result<Value, Error> {
    const ROOT: &str = "placed-page";
    if document.items.len() >= document.resource_profile.items() {
        return Err(Error::new(
            "RESOURCE_LIMIT",
            "Page placement needs one frame item",
        ));
    }
    let frame = Frame {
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
        if item.parent.is_none() {
            item.parent = Some(ROOT.to_owned());
        }
    }
    let mut item = Item::new(
        ROOT.to_owned(),
        Content::Frame {
            frame: Box::new(frame),
        },
    );
    item.pdf_blending_profile = profile;
    document.items.insert(0, item);
    Ok(json!({"item_id":ROOT,"size_pt":size}))
}
