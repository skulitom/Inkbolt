const EPS_HEADER: &str = "%!PS-Adobe-3.0 EPSF-3.0";

mod drawing;
use crate::{
    Document, Error, control::Control, model::ResourceProfile, vector_native::ColorPolicy,
};
use serde_json::{Value, json};
use std::path::Path;

fn invalid(message: &str) -> Error {
    Error::new("INVALID_EPS", message)
}
fn unsupported(message: &str) -> Error {
    Error::new("UNSUPPORTED", message)
}
fn limit(message: &str) -> Error {
    Error::new("RESOURCE_LIMIT", message)
}
fn located(mut error: Error, line: usize) -> Error {
    error.details = Some(Box::new(json!({"line":line})));
    error
}

#[derive(Default)]
struct Header {
    bounds: Option<[f64; 4]>,
    hires: Option<[f64; 4]>,
    pages: bool,
}
impl Header {
    fn field(&mut self, line: &str) -> Result<(), Error> {
        let (name, value) = line
            .split_once(':')
            .ok_or_else(|| unsupported("Unsupported EPS header directive"))?;
        let value = value.trim();
        match name {
            "%%BoundingBox" | "%%HiResBoundingBox" => {
                let precise = name == "%%HiResBoundingBox";
                let mut parts = value.split_ascii_whitespace();
                let mut bounds = [0.; 4];
                for n in &mut bounds {
                    let token = parts
                        .next()
                        .ok_or_else(|| invalid("EPS bounds need four numbers"))?;
                    *n = if precise {
                        drawing::number(token)?
                    } else {
                        f64::from(token.parse::<i32>().map_err(|_| {
                            invalid("EPS BoundingBox must contain four integers in the header")
                        })?)
                    };
                }
                if parts.next().is_some() || bounds[0] >= bounds[2] || bounds[1] >= bounds[3] {
                    return Err(invalid("Invalid EPS bounding box"));
                }
                let field = if precise {
                    &mut self.hires
                } else {
                    &mut self.bounds
                };
                if field.replace(bounds).is_some() {
                    return Err(invalid("Duplicate EPS bounding box"));
                }
            }
            "%%Pages" if value == "1" && !self.pages => self.pages = true,
            "%%LanguageLevel" if matches!(value, "1" | "2" | "3") => {}
            "%%DocumentData" if value == "Clean7Bit" => {}
            "%%Title" | "%%Creator" | "%%CreationDate" | "%%For" => {}
            _ => return Err(unsupported("Unsupported EPS header directive or value")),
        }
        Ok(())
    }

    fn viewport(&self) -> Result<[f64; 4], Error> {
        let bounds = self
            .bounds
            .ok_or_else(|| invalid("EPS requires a header BoundingBox"))?;
        let view = self.hires.unwrap_or(bounds);
        if view[0] < bounds[0] || view[1] < bounds[1] || view[2] > bounds[2] || view[3] > bounds[3]
        {
            return Err(invalid("EPS HiResBoundingBox lies outside BoundingBox"));
        }
        Ok(view)
    }
}

pub fn import(
    id: String,
    source_path: &Path,
    _color_policy: ColorPolicy,
    profile: ResourceProfile,
    control: &Control,
) -> Result<Value, Error> {
    control.check()?;
    control.check_path(source_path)?;
    if !crate::model::valid_id(&id) || profile == ResourceProfile::LargeRaster {
        return Err(Error::new(
            "INVALID_REQUEST",
            "EPS import requires a valid document ID and a vector profile",
        ));
    }
    if !std::fs::metadata(source_path).is_ok_and(|m| m.is_file()) {
        return Err(Error::new(
            "IO_ERROR",
            "EPS source must be a readable regular file",
        ));
    }
    let bytes = crate::assets::read_bounded(source_path, crate::svg_import::MAX_BYTES as u64)?;
    if !bytes
        .iter()
        .all(|b| b.is_ascii_graphic() || matches!(b, b' ' | b'\t' | b'\n' | b'\r'))
    {
        return Err(unsupported("EPS import requires a plain ASCII program"));
    }
    let text = std::str::from_utf8(&bytes)
        .expect("checked ASCII")
        .replace("\r\n", "\n")
        .replace('\r', "\n");
    let mut lines = text
        .lines()
        .enumerate()
        .map(|(n, line)| (n + 1, line))
        .peekable();
    if lines.next().map(|(_, line)| line) != Some(EPS_HEADER) {
        return Err(located(invalid("Expected the EPS 3.0 file header"), 1));
    }
    let mut header = Header::default();
    while let Some(&(line, content)) = lines.peek() {
        let value = content.trim();
        if value == "%%EndComments" {
            lines.next();
            break;
        }
        if value == "%%EOF" || value == "%%Trailer" || value.starts_with("%%Page:") {
            break;
        }
        if value.starts_with("%%") {
            header.field(value).map_err(|e| located(e, line))?;
        } else if !value.is_empty() && !value.starts_with('%') {
            break;
        }
        lines.next();
        control.check()?;
    }
    let [l, b, r, t] = header.viewport()?;
    let size = [r - l, t - b];
    let canvas = crate::vector_canvas::Canvas {
        print_boxes: None,
        origin_px: [0.; 2],
        size_px: size,
        unit: crate::dimensions::Unit::Pt,
        process_space: Default::default(),
    };
    let [width, height] = canvas.dimensions()?;
    let mut document: Document = serde_json::from_value(json!({"schema_version":2,"id":id,"kind":"vector",
        "color_space":"srgb","resolution_ppi":72,"vector_canvas":canvas,"width":width,"height":height,"resource_profile":profile}))
        .map_err(|e| invalid(&e.to_string()))?;
    let mut drawing = drawing::Drawing::new([1., 0., 0., -1., -l, t]);
    let mut page_seen = false;
    let mut trailer = false;
    let mut eof = false;
    for (line, content) in lines {
        control.check()?;
        let value = content.trim();
        if value.is_empty() {
            continue;
        }
        if eof {
            return Err(located(invalid("Unexpected data after EPS EOF"), line));
        }
        if value == "%%EOF" {
            eof = true;
            continue;
        }
        if let Some(page) = value.strip_prefix("%%Page:") {
            let mut fields = page.split_ascii_whitespace();
            if page_seen
                || drawing.started()
                || trailer
                || fields.next().is_none()
                || fields.next() != Some("1")
                || fields.next().is_some()
            {
                return Err(located(
                    unsupported("EPS import admits a single page"),
                    line,
                ));
            }
            page_seen = true;
        } else if value == "%%Trailer" && !trailer {
            trailer = true;
        } else if value.starts_with("%%") || value.starts_with("%!") {
            return Err(located(
                unsupported("Unsupported EPS document directive"),
                line,
            ));
        } else {
            let program = value.split('%').next().unwrap_or_default().trim();
            if !program.is_empty() && trailer {
                return Err(located(unsupported("Executable EPS trailer"), line));
            }
            drawing
                .line(program, line, &mut document, control)
                .map_err(|e| located(e, line))?;
        }
    }
    drawing
        .finish()
        .map_err(|e| located(e, text.lines().count()))?;
    // EPS paints directly onto its destination. Keep the bounding-box clip
    // without introducing a transparency group along antialiased edges.
    let placement = crate::page_placement::enclose(
        &mut document,
        size,
        crate::page_placement::Blending::Ungrouped,
    )?;
    crate::model::validate_controlled(&document, control)?;
    if serde_json::to_vec(&document)
        .map_err(|e| invalid(&e.to_string()))?
        .len()
        > profile.bytes()
    {
        return Err(limit("EPS exceeds editable snapshot budget"));
    }
    control.check()?;
    let color_policy = if document.swatches.is_empty() {
        "caller_declared_encoded_srgb"
    } else {
        "native_cmyk_no_display_conversion"
    };
    let mut result = json!({"document":document,"placement":placement,"mapping":drawing.mapping,
        "page":{"bounding_box":header.bounds,"hires_bounding_box":header.hires,"source_to_document":[1.,0.,0.,-1.,-l,t],
                "pdf_options":{"color":"native_inks_ungrouped"}},
        "source":{"sha256":crate::assets::sha256(&bytes),"bytes":bytes.len(),"modified":false},
        "color_policy":color_policy,
        "losses":["Paths, fills and supported strokes remain editable. Source comments, program structure and original item names are not stored in the document."]});
    if drawing.used_dashed_pen {
        crate::page_placement::retain_dashed_pens(&mut result);
    }
    Ok(result)
}
