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
struct State {
    matrix: Matrix,
    rgb: [f64; 3],
}

pub(super) struct Drawing {
    state: State,
    saved: Vec<State>,
    path: Vec<PathCommand>,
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
                rgb: [0.; 3],
            },
            saved: vec![],
            path: vec![],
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
        let [r, g, b] = self.state.rgb;
        let geometry = Geometry::Path {
            commands: std::mem::take(&mut self.path),
        };
        document.items.push(Item::new(
            id.clone(),
            Content::Vector {
                geometry,
                fill_rule,
                fill: Some(Paint::Precise(Precise {
                    rgba: [r, g, b, 1.],
                })),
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
                "moveto" | "lineto" => {
                    let [x, y] = self.args()?;
                    let to = self.point(x, y)?;
                    if token == "moveto" {
                        self.path.push(PathCommand::Move { to });
                    } else if !self.path.is_empty() {
                        self.path.push(PathCommand::Line { to });
                    } else {
                        return Err(invalid("EPS lineto needs a current point"));
                    }
                }
                "curveto" if !self.path.is_empty() => {
                    let [a, b, c, d, x, y] = self.args()?;
                    self.path.push(PathCommand::Cubic {
                        control1: self.point(a, b)?,
                        control2: self.point(c, d)?,
                        to: self.point(x, y)?,
                    });
                }
                "closepath" if !self.path.is_empty() => {
                    self.args::<0>()?;
                    self.path.push(PathCommand::Close {});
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
                    self.state.rgb = rgb;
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
                "translate" | "scale" if self.path.is_empty() => {
                    let [x, y] = self.args()?;
                    let matrix = if token == "translate" {
                        [1., 0., 0., 1., x, y]
                    } else {
                        [x, 0., 0., y, 0., 0.]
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
