use super::{invalid, limit, unsupported};
use crate::{
    Document, Error,
    control::Control,
    geometry,
    model::{Cap, Content, FillRule, Geometry, Item, Join, Matrix, PathCommand, Point, Stroke},
    paint::{Paint, Precise},
};
use serde_json::{Value, json};

pub(super) fn number(token: &str) -> Result<f64, Error> {
    if token.len() > crate::limits::vector_native_pdf_read::MAX_TOKEN_BYTES
        || !token
            .bytes()
            .all(|b| b.is_ascii_digit() || b".+-eE".contains(&b))
    {
        return Err(invalid("Invalid EPS number"));
    }
    token
        .parse::<f64>()
        .ok()
        .filter(|v| v.is_finite())
        .ok_or_else(|| invalid("Invalid EPS number"))
}

// Brackets delimit tokens even when they touch a number or an operator.
fn tokens(mut line: &str) -> impl Iterator<Item = &str> {
    std::iter::from_fn(move || {
        line = line.trim_ascii_start();
        if line.is_empty() {
            return None;
        }
        let end = if line.starts_with(['[', ']']) {
            1
        } else {
            line.find(|c: char| c.is_ascii_whitespace() || matches!(c, '[' | ']'))
                .unwrap_or(line.len())
        };
        let (token, rest) = line.split_at(end);
        line = rest;
        Some(token)
    })
}

#[derive(Default)]
enum DashInput {
    #[default]
    None,
    Lengths(Vec<f64>),
    ExpectOffset(Vec<f64>),
    ExpectSetdash(crate::strokes::Dash),
}

#[derive(Clone, Copy)]
enum Color {
    Rgb([f64; 3]),
    Cmyk([f64; 4]),
}

impl Color {
    fn paint(self, document: &mut Document, has_paint: bool) -> Result<Paint, Error> {
        use crate::vector_canvas::ProcessSpace;
        let space = match self {
            Self::Rgb(_) => ProcessSpace::Rgb,
            Self::Cmyk(_) => ProcessSpace::Cmyk,
        };
        let canvas = document
            .vector_canvas
            .as_mut()
            .ok_or_else(|| invalid("EPS requires a vector canvas"))?;
        if has_paint && canvas.process_space != space {
            return Err(unsupported(
                "Mixed CMYK and display-color EPS artwork is unsupported",
            ));
        }
        canvas.process_space = space;
        Ok(match self {
            Self::Rgb([r, g, b]) => Paint::Precise(Precise {
                rgba: [r, g, b, 1.],
            }),
            Self::Cmyk(components) => Paint::Named(crate::swatches::Reference {
                swatch: crate::swatches::import_process_cmyk(
                    &mut document.swatches,
                    "eps",
                    components,
                )?,
                tint: 1.,
                opacity: 1.,
                overprint: Default::default(),
                profile_policy: None,
                pdf_selection_policy: None,
            }),
        })
    }
}

#[derive(Clone)]
struct State {
    clip_parent: Option<usize>,
    clip_depth: usize,
    matrix: Matrix,
    color: Color,
    width: f64,
    cap: Cap,
    join: Join,
    miter: f64,
    dash: Option<crate::strokes::Dash>,
}

struct Saved {
    state: State,
    path: Vec<PathCommand>,
    current: Point,
    subpath_start: Point,
}

#[derive(Clone, Copy)]
struct Operand {
    value: f64,
    integer: bool,
}

pub(super) struct Drawing {
    state: State,
    saved: Vec<Saved>,
    copied_commands: usize,
    has_paint: bool,
    path: Vec<PathCommand>,
    current: Point,
    subpath_start: Point,
    operands: Vec<Operand>,
    dash_input: DashInput,
    tokens: usize,
    shown: bool,
    pub mapping: Vec<Value>,
    pub used_dashed_pen: bool,
}

impl Drawing {
    pub fn new(matrix: Matrix) -> Self {
        Self {
            state: State {
                clip_parent: None,
                clip_depth: 0,
                matrix,
                color: Color::Rgb([0.; 3]),
                width: 1.,
                cap: Cap::Butt,
                join: Join::Miter,
                miter: 10.,
                dash: None,
            },
            saved: vec![],
            copied_commands: 0,
            has_paint: false,
            path: vec![],
            current: [0.; 2],
            subpath_start: [0.; 2],
            operands: vec![],
            dash_input: DashInput::None,
            tokens: 0,
            shown: false,
            mapping: vec![],
            used_dashed_pen: false,
        }
    }
    pub fn started(&self) -> bool {
        self.tokens != 0
    }
    pub fn finish(&self) -> Result<(), Error> {
        if !matches!(self.dash_input, DashInput::None) {
            return Err(invalid(
                "Unfinished EPS dash pattern, offset or setdash operator",
            ));
        }
        if self.path.is_empty() && self.operands.is_empty() && self.saved.is_empty() {
            Ok(())
        } else {
            Err(invalid("Unfinished EPS path, operands or graphics state"))
        }
    }
    fn args<const N: usize>(&mut self) -> Result<[f64; N], Error> {
        let args: &[Operand; N] = self
            .operands
            .as_slice()
            .try_into()
            .map_err(|_| invalid("Wrong EPS operator operand count"))?;
        let args = args.map(|arg| arg.value);
        self.operands.clear();
        Ok(args)
    }
    fn line_style_index(&mut self) -> Result<usize, Error> {
        let index = match self.operands.as_slice() {
            [arg] if arg.integer && (0. ..=2.).contains(&arg.value) => arg.value as usize,
            _ => {
                return Err(invalid(
                    "EPS line cap and join require an integer from zero to two",
                ));
            }
        };
        self.operands.clear();
        Ok(index)
    }
    fn dash_token(&mut self, token: &str) -> Result<(), Error> {
        self.dash_input = match std::mem::take(&mut self.dash_input) {
            DashInput::None => {
                self.args::<0>()?;
                DashInput::Lengths(Vec::new())
            }
            DashInput::Lengths(values) if token == "]" => DashInput::ExpectOffset(values),
            DashInput::Lengths(mut values) => {
                if values.len() >= crate::strokes::MAX_INTERVALS {
                    return Err(limit(
                        "EPS dash pattern exceeds the editable interval limit",
                    ));
                }
                values.push(number(token)?);
                DashInput::Lengths(values)
            }
            DashInput::ExpectOffset(_)
                if token != "setdash" && token.starts_with(|c: char| c.is_ascii_alphabetic()) =>
            {
                return Err(unsupported(
                    "EPS literal arrays are supported only with setdash",
                ));
            }
            DashInput::ExpectOffset(array) => DashInput::ExpectSetdash(crate::strokes::Dash {
                array,
                offset: number(token)?,
            }),
            DashInput::ExpectSetdash(dash) => {
                if token != "setdash" {
                    return Err(unsupported(
                        "EPS literal arrays are supported only with setdash",
                    ));
                }
                if !dash.array.is_empty() && dash.array.iter().all(|&v| v == 0.) {
                    return Err(invalid(
                        "A nonempty EPS dash pattern must advance along the path",
                    ));
                }
                dash.validate().map_err(|e| unsupported(&e.message))?;
                self.state.dash = (!dash.array.is_empty() || dash.offset != 0.).then_some(dash);
                DashInput::None
            }
        };
        Ok(())
    }
    fn point(&self, x: f64, y: f64) -> Result<Point, Error> {
        let p = geometry::map(self.state.matrix, [x, y]);
        if p.iter()
            .all(|v| v.is_finite() && v.abs() <= crate::model::MAX_COORDINATE)
        {
            // Transforms may change only between paths. Keep the original
            // coordinates until painting so a stroke retains its affine pen.
            Ok([x, y])
        } else {
            Err(limit("EPS point exceeds coordinate bounds"))
        }
    }
    fn path_point(&self, x: f64, y: f64, relative: bool) -> Result<Point, Error> {
        if relative {
            if self.path.is_empty() {
                return Err(invalid("Relative EPS path operator needs a current point"));
            }
            Ok([self.current[0] + x, self.current[1] + y])
        } else {
            Ok([x, y])
        }
    }
    fn resume_closed_path(&mut self) -> Result<(), Error> {
        if matches!(self.path.last(), Some(PathCommand::Close {})) {
            let [x, y] = self.current;
            self.path.push(PathCommand::Move {
                to: self.point(x, y)?,
            });
        }
        Ok(())
    }
    fn copy_current_path(&mut self, document: &Document) -> Result<Vec<PathCommand>, Error> {
        self.copied_commands += self.path.len();
        if self.copied_commands > document.resource_profile.commands() {
            return Err(limit(
                "EPS saved and clipped paths exceed the geometry command budget",
            ));
        }
        Ok(self.path.clone())
    }
    fn push_item(
        &mut self,
        document: &mut Document,
        mut item: Item,
        line: usize,
    ) -> Result<(), Error> {
        if document.items.len() >= document.resource_profile.items() {
            return Err(limit("EPS item limit exceeded"));
        }
        item.parent = self.state.clip_parent.map(|i| document.items[i].id.clone());
        self.mapping.push(json!({"item_id":item.id,"line":line}));
        document.items.push(item);
        Ok(())
    }
    fn rectangle(&self, [x, y, width, height]: [f64; 4]) -> Result<Vec<PathCommand>, Error> {
        Ok(vec![
            PathCommand::Move {
                to: self.point(x, y)?,
            },
            PathCommand::Line {
                to: self.point(x + width, y)?,
            },
            PathCommand::Line {
                to: self.point(x + width, y + height)?,
            },
            PathCommand::Line {
                to: self.point(x, y + height)?,
            },
            PathCommand::Close {},
        ])
    }
    fn clip(
        &mut self,
        document: &mut Document,
        line: usize,
        fill_rule: FillRule,
        mut commands: Vec<PathCommand>,
    ) -> Result<(), Error> {
        if self.state.clip_depth + 1 >= crate::scene::MAX_DEPTH {
            return Err(limit(
                "EPS clipping exceeds the hierarchy depth available inside a placed frame",
            ));
        }
        geometry::map_path(&mut commands, self.state.matrix);
        let geometry = Geometry::Path { commands };
        geometry::validate_geometry(&geometry).map_err(|error| match error.code {
            "INVALID_DOCUMENT" => unsupported("Each EPS clip contour needs a drawable outline"),
            _ => error,
        })?;
        let index = document.items.len();
        let mut group = Item::new(
            format!("eps-clip-{}", index + 1),
            Content::Group {
                isolated: false,
                knockout: false,
                role: Default::default(),
            },
        );
        group.clip = Some(crate::model::Clip {
            pdf_form_box: false,
            geometry,
            fill_rule,
            transform: crate::model::identity(),
            enabled: true,
        });
        self.push_item(document, group, line)?;
        self.state.clip_parent = Some(index);
        self.state.clip_depth += 1;
        Ok(())
    }
    fn paint(
        &mut self,
        document: &mut Document,
        line: usize,
        fill: Option<FillRule>,
        mut commands: Vec<PathCommand>,
    ) -> Result<(), Error> {
        if commands.is_empty() {
            return Ok(());
        }
        let id = format!("eps-{}", document.items.len() + 1);
        let color = self.state.color.paint(document, self.has_paint)?;
        let (paint, stroke, transform) = if fill.is_some() {
            geometry::map_path(&mut commands, self.state.matrix);
            (Some(color), None, crate::model::identity())
        } else {
            use crate::limits::strokes as bounds;
            if !(bounds::MIN_WIDTH..=f64::from(bounds::MAX_WIDTH)).contains(&self.state.width)
                || self.state.miter > f64::from(bounds::MAX_MITER_LIMIT)
            {
                return Err(unsupported(
                    "EPS stroke width or miter limit exceeds the editable range, or specifies a device hairline",
                ));
            }
            // A native square cap paints a square on a zero-length centerline.
            // The EPS stroke leaves that subpath unpainted.
            if self.state.cap == Cap::Square
                && crate::strokes::incompatible_point_cap(&commands, self.state.cap)
            {
                return Err(unsupported(
                    "Square-capped EPS strokes with a point-only subpath are unsupported",
                ));
            }
            let stroke = Stroke {
                color,
                width: self.state.width,
                cap: self.state.cap,
                join: self.state.join,
                miter_limit: self.state.miter,
                scaling: Default::default(),
                dash: self.state.dash.clone(),
                brush: None,
                width_profile: vec![],
                start_arrow: None,
                end_arrow: None,
                curve_tolerance: crate::strokes::default_tolerance(),
            };
            self.used_dashed_pen |= stroke.dash.is_some();
            (None, Some(Box::new(stroke)), self.state.matrix)
        };
        let mut item = Item::new(
            id,
            Content::Vector {
                geometry: Geometry::Path { commands },
                fill_rule: fill.unwrap_or_default(),
                fill: paint,
                stroke,
            },
        );
        item.transform = transform;
        self.push_item(document, item, line)?;
        self.has_paint = true;
        Ok(())
    }
    pub fn line(
        &mut self,
        program: &str,
        line: usize,
        document: &mut Document,
        control: &Control,
    ) -> Result<(), Error> {
        for token in tokens(program) {
            self.tokens += 1;
            if self.tokens > crate::limits::vector_native_tokens::MAX_TOKENS {
                return Err(limit("EPS token limit exceeded"));
            }
            if self
                .tokens
                .is_multiple_of(crate::limits::vector_native::PARSE_CHECK_INTERVAL)
            {
                control.check()?;
            }
            if self.shown {
                return Err(unsupported("Drawing after EPS showpage"));
            }
            if token == "[" || !matches!(self.dash_input, DashInput::None) {
                self.dash_token(token)?;
                continue;
            }
            if token.starts_with(|c: char| c.is_ascii_digit() || matches!(c, '.' | '+' | '-')) {
                if self.operands.len() >= crate::limits::vector_native::MAX_OPERANDS {
                    return Err(limit("EPS operand limit exceeded"));
                }
                self.operands.push(Operand {
                    value: number(token)?,
                    integer: token.parse::<i32>().is_ok(),
                });
                continue;
            }
            match token {
                "newpath" => {
                    self.args::<0>()?;
                    self.path.clear();
                }
                "moveto" | "rmoveto" | "lineto" | "rlineto" => {
                    let [x, y] = self.args()?;
                    let [x, y] = self.path_point(x, y, token.starts_with('r'))?;
                    let to = self.point(x, y)?;
                    if matches!(token, "moveto" | "rmoveto") {
                        self.path.push(PathCommand::Move { to });
                        self.subpath_start = [x, y];
                    } else if !self.path.is_empty() {
                        self.resume_closed_path()?;
                        self.path.push(PathCommand::Line { to });
                    } else {
                        return Err(invalid("EPS lineto needs a current point"));
                    }
                    self.current = [x, y];
                }
                "curveto" | "rcurveto" if !self.path.is_empty() => {
                    let [a, b, c, d, x, y] = self.args()?;
                    let relative = token == "rcurveto";
                    let [a, b] = self.path_point(a, b, relative)?;
                    let [c, d] = self.path_point(c, d, relative)?;
                    let [x, y] = self.path_point(x, y, relative)?;
                    self.resume_closed_path()?;
                    self.path.push(PathCommand::Cubic {
                        control1: self.point(a, b)?,
                        control2: self.point(c, d)?,
                        to: self.point(x, y)?,
                    });
                    self.current = [x, y];
                }
                "closepath" if !self.path.is_empty() => {
                    self.args::<0>()?;
                    self.path.push(PathCommand::Close {});
                    self.current = self.subpath_start;
                }
                "clip" | "eoclip" => {
                    self.args::<0>()?;
                    let rule = if token == "eoclip" {
                        FillRule::EvenOdd
                    } else {
                        FillRule::Nonzero
                    };
                    let commands = self.copy_current_path(document)?;
                    self.clip(document, line, rule, commands)?;
                }
                "fill" | "eofill" | "stroke" => {
                    self.args::<0>()?;
                    let commands = std::mem::take(&mut self.path);
                    self.paint(
                        document,
                        line,
                        match token {
                            "eofill" => Some(FillRule::EvenOdd),
                            "fill" => Some(FillRule::Nonzero),
                            _ => None,
                        },
                        commands,
                    )?;
                }
                "rectfill" | "rectstroke" | "rectclip" => {
                    let bounds = self.args()?;
                    let rectangle = self.rectangle(bounds)?;
                    if token == "rectclip" {
                        self.path.clear();
                        self.clip(document, line, FillRule::Nonzero, rectangle)?;
                    } else {
                        self.paint(
                            document,
                            line,
                            (token == "rectfill").then_some(FillRule::Nonzero),
                            rectangle,
                        )?;
                    }
                }
                "setlinewidth" => self.state.width = self.args::<1>()?[0].abs(),
                "setlinecap" => {
                    self.state.cap =
                        [Cap::Butt, Cap::Round, Cap::Square][self.line_style_index()?];
                }
                "setlinejoin" => {
                    self.state.join =
                        [Join::Miter, Join::Round, Join::Bevel][self.line_style_index()?];
                }
                "setmiterlimit" => {
                    let [miter] = self.args()?;
                    if miter < 1. {
                        return Err(invalid("EPS miter limit must be at least one"));
                    }
                    self.state.miter = miter;
                }
                "setgray" | "setrgbcolor" => {
                    let rgb = if token == "setgray" {
                        [self.args::<1>()?[0]; 3]
                    } else {
                        self.args()?
                    };
                    if !rgb.iter().all(|v| (0. ..=1.).contains(v)) {
                        return Err(unsupported(
                            "EPS color components must be in the unit range",
                        ));
                    }
                    self.state.color = Color::Rgb(rgb);
                }
                "setcmykcolor" => {
                    self.state.color = Color::Cmyk(self.args()?.map(|v| v.clamp(0., 1.)));
                }
                "gsave" => {
                    self.args::<0>()?;
                    if self.saved.len() >= crate::limits::vector_native_pdf_read::MAX_DEPTH {
                        return Err(limit("EPS graphics stack limit exceeded"));
                    }
                    let path = self.copy_current_path(document)?;
                    self.saved.push(Saved {
                        state: self.state.clone(),
                        path,
                        current: self.current,
                        subpath_start: self.subpath_start,
                    });
                }
                "grestore" => {
                    self.args::<0>()?;
                    let saved = self
                        .saved
                        .pop()
                        .ok_or_else(|| invalid("Unmatched EPS grestore"))?;
                    self.state = saved.state;
                    self.path = saved.path;
                    self.current = saved.current;
                    self.subpath_start = saved.subpath_start;
                }
                "translate" | "scale" | "rotate" if self.path.is_empty() => {
                    let matrix = if token == "rotate" {
                        let [degrees] = self.args()?;
                        // The measurement basis rotates axes in the opposite direction.
                        crate::dimensions::basis(-(degrees % 360.))?
                    } else {
                        let [x, y] = self.args()?;
                        if token == "translate" {
                            [1., 0., 0., 1., x, y]
                        } else {
                            [x, 0., 0., y, 0., 0.]
                        }
                    };
                    self.state.matrix = geometry::multiply(self.state.matrix, matrix);
                    if !self.state.matrix.iter().all(|v| v.is_finite()) {
                        return Err(limit("EPS transform overflow"));
                    }
                }
                "showpage" => {
                    self.finish()?;
                    self.shown = true;
                }
                _ => return Err(unsupported("Unsupported EPS operator or operator context")),
            }
            if self.path.len() > document.resource_profile.commands() {
                return Err(limit("EPS path segment limit exceeded"));
            }
        }
        Ok(())
    }
}
