use super::{invalid, limit, unsupported};
use crate::{
    Document, Error,
    control::Control,
    geometry,
    model::{Content, FillRule, Geometry, Item, Matrix, PathCommand, Point},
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

#[derive(Clone, Copy)]
enum Color {
    Rgb([f64; 3]),
    Cmyk([f64; 4]),
}

impl Color {
    fn paint(self, document: &mut Document) -> Result<Paint, Error> {
        use crate::vector_canvas::ProcessSpace;
        let space = match self {
            Self::Rgb(_) => ProcessSpace::Rgb,
            Self::Cmyk(_) => ProcessSpace::Cmyk,
        };
        let canvas = document
            .vector_canvas
            .as_mut()
            .ok_or_else(|| invalid("EPS requires a vector canvas"))?;
        if !document.items.is_empty() && canvas.process_space != space {
            return Err(unsupported(
                "Mixed CMYK and display-color EPS fills are unsupported",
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
            }),
        })
    }
}

#[derive(Clone, Copy)]
struct State {
    matrix: Matrix,
    color: Color,
}

pub(super) struct Drawing {
    state: State,
    saved: Vec<State>,
    path: Vec<PathCommand>,
    current: Point,
    subpath_start: Point,
    operands: Vec<f64>,
    tokens: usize,
    shown: bool,
    pub mapping: Vec<Value>,
}

impl Drawing {
    pub fn new(matrix: Matrix) -> Self {
        Self {
            state: State {
                matrix,
                color: Color::Rgb([0.; 3]),
            },
            saved: vec![],
            path: vec![],
            current: [0.; 2],
            subpath_start: [0.; 2],
            operands: vec![],
            tokens: 0,
            shown: false,
            mapping: vec![],
        }
    }
    pub fn started(&self) -> bool {
        self.tokens != 0
    }
    pub fn finish(&self) -> Result<(), Error> {
        if self.path.is_empty() && self.operands.is_empty() && self.saved.is_empty() {
            Ok(())
        } else {
            Err(invalid("Unfinished EPS path, operands or graphics state"))
        }
    }
    fn args<const N: usize>(&mut self) -> Result<[f64; N], Error> {
        let args = self
            .operands
            .as_slice()
            .try_into()
            .map_err(|_| invalid("Wrong EPS operator operand count"))?;
        self.operands.clear();
        Ok(args)
    }
    fn point(&self, x: f64, y: f64) -> Result<Point, Error> {
        let p = geometry::map(self.state.matrix, [x, y]);
        if p.iter()
            .all(|v| v.is_finite() && v.abs() <= crate::model::MAX_COORDINATE)
        {
            Ok(p)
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
    fn paint(
        &mut self,
        document: &mut Document,
        line: usize,
        fill_rule: FillRule,
    ) -> Result<(), Error> {
        if self.path.is_empty() {
            return Ok(());
        }
        if document.items.len() >= document.resource_profile.items() {
            return Err(limit("EPS item limit exceeded"));
        }
        let id = format!("eps-{}", document.items.len() + 1);
        let fill = self.state.color.paint(document)?;
        let geometry = Geometry::Path {
            commands: std::mem::take(&mut self.path),
        };
        document.items.push(Item::new(
            id.clone(),
            Content::Vector {
                geometry,
                fill_rule,
                fill: Some(fill),
                stroke: None,
            },
        ));
        self.mapping.push(json!({"item_id":id,"line":line}));
        Ok(())
    }
    pub fn line(
        &mut self,
        program: &str,
        line: usize,
        document: &mut Document,
        control: &Control,
    ) -> Result<(), Error> {
        for token in program.split_ascii_whitespace() {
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
            if token.starts_with(|c: char| c.is_ascii_digit() || matches!(c, '.' | '+' | '-')) {
                if self.operands.len() >= crate::limits::vector_native::MAX_OPERANDS {
                    return Err(limit("EPS operand limit exceeded"));
                }
                self.operands.push(number(token)?);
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
                "fill" | "eofill" => {
                    self.args::<0>()?;
                    self.paint(
                        document,
                        line,
                        if token == "eofill" {
                            FillRule::EvenOdd
                        } else {
                            FillRule::Nonzero
                        },
                    )?;
                }
                "rectfill" if self.path.is_empty() => {
                    let [x, y, w, h] = self.args()?;
                    self.path.push(PathCommand::Move {
                        to: self.point(x, y)?,
                    });
                    for [a, b] in [[x + w, y], [x + w, y + h], [x, y + h]] {
                        self.path.push(PathCommand::Line {
                            to: self.point(a, b)?,
                        });
                    }
                    self.path.push(PathCommand::Close {});
                    self.paint(document, line, FillRule::Nonzero)?;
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
                "gsave" if self.path.is_empty() => {
                    self.args::<0>()?;
                    if self.saved.len() >= crate::limits::vector_native_pdf_read::MAX_DEPTH {
                        return Err(limit("EPS graphics stack limit exceeded"));
                    }
                    self.saved.push(self.state);
                }
                "grestore" if self.path.is_empty() => {
                    self.args::<0>()?;
                    self.state = self
                        .saved
                        .pop()
                        .ok_or_else(|| invalid("Unmatched EPS grestore"))?;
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
