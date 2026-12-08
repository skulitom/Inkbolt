use super::{
    drawing::{Drawing, State},
    *,
};
use crate::{
    geometry::{map, multiply},
    model::{Content, FillRule, Geometry, PathCommand, Point},
};

#[derive(Default)]
pub(super) struct Program {
    bytes: Vec<u8>,
    starts: Vec<(usize, Id)>,
}
fn space(b: u8) -> bool {
    matches!(b, 0 | 9 | 10 | 12 | 13 | 32)
}
pub(super) fn dash_pattern(
    array: &Value,
    offset: f64,
    component: impl Fn(&Value) -> Result<f64, Error>,
) -> Result<Option<crate::strokes::Dash>, Error> {
    let Value::Array(values) = array else {
        return Err(invalid("Expected a PDF dash length array"));
    };
    if values.len() > crate::strokes::MAX_INTERVALS {
        return Err(limit(
            "PDF dash pattern exceeds the editable interval limit",
        ));
    }
    if values.is_empty() && offset == 0. {
        return Ok(None);
    }
    let array: Vec<_> = values.iter().map(component).collect::<Result<_, _>>()?;
    if !array.is_empty() && array.iter().all(|&v| v == 0.) {
        return Err(invalid(
            "A nonempty PDF dash array must include a positive length",
        ));
    }
    let dash = crate::strokes::Dash { array, offset };
    dash.validate().map_err(|err| unsupported(&err.message))?;
    Ok(Some(dash))
}

fn delimiter(b: u8) -> bool {
    space(b) || b"()<>[]{}/%".contains(&b)
}
pub(super) fn scalar(token: &[u8]) -> Result<f64, Error> {
    let digits = token
        .strip_prefix(b"+")
        .or_else(|| token.strip_prefix(b"-"))
        .unwrap_or(token);
    if digits.is_empty() || !digits.iter().all(|b| b.is_ascii_digit() || *b == b'.') {
        return Err(invalid("Invalid PDF drawing number"));
    }
    std::str::from_utf8(token)
        .ok()
        .and_then(|s| s.parse::<f64>().ok())
        .filter(|v| v.is_finite())
        .ok_or_else(|| invalid("Invalid PDF drawing number"))
}
fn args<const N: usize>(tokens: &[&[u8]]) -> Result<[f64; N], Error> {
    if tokens.len() != N {
        return Err(invalid("Wrong PDF operator operand count"));
    }
    let mut values = [0.; N];
    for (out, v) in values.iter_mut().zip(tokens) {
        *out = scalar(v)?;
    }
    Ok(values)
}
fn name(tokens: &[&[u8]]) -> Result<Vec<u8>, Error> {
    let [token] = tokens else {
        return Err(invalid("Expected one PDF resource name"));
    };
    let mut text = token
        .strip_prefix(b"/")
        .ok_or_else(|| invalid("Expected PDF name operand"))?;
    let mut result = Vec::new();
    while let Some((&c, rest)) = text.split_first() {
        if c == b'#' {
            let (pair, tail) = rest
                .split_at_checked(2)
                .ok_or_else(|| invalid("Incomplete PDF name escape"))?;
            let value = std::str::from_utf8(pair)
                .ok()
                .and_then(|s| u8::from_str_radix(s, 16).ok())
                .filter(|v| *v != 0)
                .ok_or_else(|| invalid("Invalid PDF name escape"))?;
            result.push(value);
            text = tail;
        } else {
            result.push(c);
            text = rest;
        }
        if result.len() > bounds::MAX_NAME_BYTES {
            return Err(limit("PDF resource name limit exceeded"));
        }
    }
    Ok(result)
}

impl Program {
    pub fn append(&mut self, id: Id, bytes: Vec<u8>) {
        // A page Contents array is one program, including its path and graphics stack.
        if !bytes.is_empty() {
            // Stream boundaries separate lexical tokens but do not end a comment.
            if !self.bytes.is_empty() {
                self.bytes.push(b' ');
            }
            self.starts.push((self.bytes.len(), id));
            self.bytes.extend(bytes);
        }
    }
    fn location(&self, at: usize) -> (Id, usize) {
        let (start, id) = self.starts[self.starts.partition_point(|(p, _)| *p <= at) - 1];
        (id, at - start)
    }
    pub fn run<'a>(
        self,
        drawing: &mut Drawing<'a>,
        resources: &'a Dict,
        state: State,
    ) -> Result<(), Error> {
        // Suspend the caller while a form runs. Even the full admitted nesting
        // depth consumes only one native interpreter frame on every platform.
        let mut frames = vec![Frame {
            program: self,
            resources,
            execution: Execution::new(state),
            scope: None,
        }];
        while let Some(frame) = frames.last_mut() {
            if let Some((name, loc)) =
                frame
                    .program
                    .advance(drawing, frame.resources, &mut frame.execution)?
            {
                let form = drawing
                    .xobject(frame.resources, &name, &frame.execution.state, loc)
                    .map_err(|e| located(e, drawing.page_index, loc.0, Some(loc.1)))?;
                if let Some(form) = form {
                    frames.push(Frame {
                        program: form.program,
                        resources: form.resources,
                        execution: Execution::new(form.state),
                        scope: Some(form.scope),
                    });
                }
            } else {
                if let Some(scope) = frame.scope.take() {
                    drawing.leave_form(scope);
                }
                frames.pop();
            }
        }
        Ok(())
    }

    fn advance<'a>(
        &self,
        drawing: &mut Drawing<'a>,
        resources: &'a Dict,
        execution: &mut Execution,
    ) -> Result<Option<Invocation>, Error> {
        let mut at = execution.at;
        let mut operands = Vec::new();
        let mut object_operand = None;
        while let Some(&c) = self.bytes.get(at) {
            if space(c) {
                at += 1;
                continue;
            }
            if c == b'%' {
                at += 1;
                while self
                    .bytes
                    .get(at)
                    .is_some_and(|b| !matches!(b, b'\r' | b'\n'))
                {
                    at += 1;
                }
                continue;
            }
            let start = at;
            at += 1;
            let loc = self.location(start);
            let fail = |e| located(e, drawing.page_index, loc.0, Some(loc.1));
            if matches!(c, b'(' | b'<' | b'[') && self.bytes.get(start..start + 2) != Some(b"<<") {
                if object_operand.is_some() || (!execution.in_text && c != b'[') {
                    return Err(fail(unsupported("Unexpected PDF string or array operand")));
                }
                if c == b'[' && !operands.is_empty() {
                    return Err(fail(invalid("Unexpected operands before a PDF array")));
                }
                at = start;
                object_operand = Some(
                    vector_native::pdf_read::object_at(
                        &self.bytes,
                        &mut at,
                        &mut execution.object_nodes,
                        drawing.control,
                    )
                    .map_err(fail)?,
                );
                continue;
            }
            if c != b'/' && delimiter(c) {
                return Err(fail(unsupported(
                    "Unsupported PDF drawing operand or delimiter",
                )));
            }
            while self.bytes.get(at).is_some_and(|b| !delimiter(*b)) {
                at += 1;
            }
            let token = &self.bytes[start..at];
            if token.len()
                > if c == b'/' {
                    3 * bounds::MAX_NAME_BYTES + 1
                } else {
                    bounds::MAX_TOKEN_BYTES
                }
            {
                return Err(fail(limit("PDF content token limit exceeded")));
            }
            if c == b'/' || c.is_ascii_digit() || matches!(c, b'.' | b'+' | b'-') {
                if object_operand.is_some()
                    && !(matches!(object_operand, Some(Value::Array(_)))
                        && operands.is_empty()
                        && c != b'/')
                {
                    return Err(fail(invalid(
                        "Unexpected operand after a PDF string or array",
                    )));
                }
                if operands.len() >= crate::limits::vector_native::MAX_OPERANDS {
                    return Err(fail(limit("PDF drawing operand limit exceeded")));
                }
                operands.push(token);
                continue;
            }
            drawing.control.check()?;
            drawing.operations += 1;
            if drawing.operations > crate::limits::pdf::MAX_COMMANDS {
                return Err(fail(limit("PDF drawing operation limit exceeded")));
            }
            let page = drawing.page_index;
            if object_operand.is_some()
                && token != b"d"
                && !(execution.in_text && matches!(token, b"Tj" | b"TJ" | b"'" | b"\""))
            {
                return Err(fail(unsupported(
                    "Unexpected PDF string or array for this operator",
                )));
            }
            let between_paths = execution.path.is_empty() && execution.clip.is_none();
            let result = match token {
                b"Do" if between_paths && !execution.in_text => {
                    execution.at = at;
                    return Ok(Some((name(&operands).map_err(fail)?, loc)));
                }
                b"gs" if between_paths => drawing::graphics_state(
                    drawing,
                    resources,
                    &name(&operands).map_err(fail)?,
                    &mut execution.state,
                    loc,
                ),
                _ => execution.step(
                    drawing,
                    resources,
                    token,
                    &operands,
                    object_operand.take().as_ref(),
                    loc,
                ),
            };
            result.map_err(|e| located(e, page, loc.0, Some(loc.1)))?;
            operands.clear();
        }
        if object_operand.is_some()
            || !operands.is_empty()
            || !execution.saved.is_empty()
            || !execution.path.is_empty()
            || execution.clip.is_some()
            || execution.in_text
        {
            let (id, offset) = self.location(self.bytes.len());
            return Err(located(
                invalid("Unfinished PDF drawing or graphics state"),
                drawing.page_index,
                id,
                Some(offset),
            ));
        }
        Ok(None)
    }
}

type Invocation = (Vec<u8>, (Id, usize));

struct Frame<'a> {
    program: Program,
    resources: &'a Dict,
    execution: Execution,
    scope: Option<drawing::FormScope>,
}

struct Execution {
    at: usize,
    object_nodes: usize,
    in_text: bool,
    text_matrix: crate::model::Matrix,
    line_matrix: crate::model::Matrix,
    painted_text: bool,
    state: State,
    saved: Vec<State>,
    path: Vec<PathCommand>,
    current: Option<Point>,
    start: Option<Point>,
    clip: Option<FillRule>,
}
impl Execution {
    fn new(state: State) -> Self {
        Self {
            state,
            at: 0,
            object_nodes: 0,
            saved: vec![],
            path: vec![],
            current: None,
            start: None,
            clip: None,
            in_text: false,
            text_matrix: crate::model::identity(),
            line_matrix: crate::model::identity(),
            painted_text: false,
        }
    }

    fn move_text_line(&mut self, x: f64, y: f64) {
        self.line_matrix = multiply(self.line_matrix, [1., 0., 0., 1., x, y]);
        self.text_matrix = self.line_matrix;
    }

    fn point(&self, x: f64, y: f64) -> Result<Point, Error> {
        let p = map(self.state.matrix, [x, y]);
        if p.iter()
            .any(|c| !c.is_finite() || c.abs() > crate::model::MAX_COORDINATE)
        {
            return Err(limit("PDF path point exceeds document coordinate bounds"));
        }
        // The construction matrix cannot change inside an admitted path.
        // Keep the original controls until the painting operator selects their space.
        Ok([x, y])
    }
    fn move_to(&mut self, p: Point) {
        self.path.push(PathCommand::Move { to: p });
        self.current = Some(p);
        self.start = Some(p);
    }
    fn line_to(&mut self, p: Point) {
        self.path.push(PathCommand::Line { to: p });
        self.current = Some(p);
    }
    fn close(&mut self) {
        if !matches!(self.path.last(), Some(PathCommand::Close {})) {
            self.path.push(PathCommand::Close {});
        }
        self.current = self.start;
    }
    fn stroke(&mut self, drawing: &mut Drawing, loc: (Id, usize)) -> Result<(), Error> {
        use crate::limits::strokes as bounds;
        let state = &self.state.stroke;
        let registration = matches!(state.space, color::FillSpace::Registration);
        if !registration && !matches!(state.space, color::FillSpace::Rgb | color::FillSpace::Cmyk) {
            return Err(unsupported(
                "PDF strokes require explicit device RGB, process CMYK or registration ink",
            ));
        }
        if !(bounds::MIN_WIDTH..=f64::from(bounds::MAX_WIDTH)).contains(&state.width)
            || state.miter_limit > f64::from(bounds::MAX_MITER_LIMIT)
            || state.alpha != 1.
            || state.overprint
            || self.state.blend != crate::model::BlendMode::Normal
            || !self.state.supports_working_paint_policy()
        {
            return Err(unsupported(
                "PDF process and registration strokes require an editable width and miter limit, opaque normal ink, supported rendering policy and no overprint",
            ));
        }
        if !self.path.is_empty() {
            crate::geometry::inverse(self.state.matrix)?;
            let commands = std::mem::take(&mut self.path);
            if !registration && crate::strokes::incompatible_point_cap(&commands, state.cap) {
                return Err(unsupported("PDF point-only stroke has an incompatible cap"));
            }
            let stroke = crate::model::Stroke {
                color: state.space.paint(
                    state.values,
                    1.,
                    &mut drawing.swatches,
                    &mut drawing.profiles,
                    self.state.profile_policy(),
                )?,
                width: state.width,
                cap: state.cap,
                join: state.join,
                miter_limit: state.miter_limit,
                scaling: Default::default(),
                dash: state.dash.clone(),
                brush: None,
                width_profile: vec![],
                start_arrow: None,
                end_arrow: None,
                curve_tolerance: crate::strokes::default_tolerance(),
            };
            drawing.used_dashed_pen |= stroke.dash.is_some();
            drawing.add(
                &self.state,
                Content::Vector {
                    geometry: Geometry::Path { commands },
                    fill: None,
                    stroke: Some(Box::new(stroke)),
                    fill_rule: FillRule::Nonzero,
                },
                None,
                (1., Default::default()),
                self.state.matrix,
                loc,
            )?;
        }
        self.current = None;
        self.start = None;
        Ok(())
    }
    fn step(
        &mut self,
        d: &mut Drawing,
        resources: &Dict,
        op: &[u8],
        operands: &[&[u8]],
        object_operand: Option<&Value>,
        loc: (Id, usize),
    ) -> Result<(), Error> {
        if self.state.mask_source.is_some()
            && !matches!(
                op,
                b"q" | b"Q"
                    | b"d"
                    | b"cm"
                    | b"gs"
                    | b"g"
                    | b"rg"
                    | b"k"
                    | b"cs"
                    | b"sc"
                    | b"scn"
                    | b"m"
                    | b"l"
                    | b"h"
                    | b"re"
                    | b"c"
                    | b"v"
                    | b"y"
                    | b"W"
                    | b"W*"
                    | b"f"
                    | b"F"
                    | b"f*"
                    | b"n"
                    | b"Do"
                    | b"sh"
            )
        {
            return Err(unsupported(
                "PDF soft-mask sources require filled paths, clipping or vector forms",
            ));
        }
        if self.clip.is_some() && !matches!(op, b"f" | b"F" | b"f*" | b"n") {
            return Err(unsupported(
                "PDF clipping must be followed by an admitted path ending",
            ));
        }
        if op == b"d" {
            self.state.stroke.dash = dash_pattern(
                object_operand.ok_or_else(|| invalid("Missing PDF dash length array"))?,
                args::<1>(operands)?[0],
                number,
            )?;
            return Ok(());
        }
        if matches!(op, b"Tw" | b"Tc" | b"Tz" | b"Ts") {
            let [value] = args(operands)?;
            match op {
                b"Tw" => self.state.word_spacing = value,
                b"Tc" => self.state.char_spacing = value,
                b"Tz" => self.state.text_scale_x = value / 100.,
                _ => self.state.text_rise = value,
            }
            return Ok(());
        }
        // Fill and graphics-state changes between shown strings also apply
        // to subsequent page objects until restored.
        if self.in_text
            && !matches!(
                op,
                b"g" | b"rg" | b"k" | b"cs" | b"sc" | b"scn" | b"gs" | b"ri"
            )
        {
            match op {
                b"ET" => {
                    args::<0>(operands)?;
                    self.in_text = false;
                    d.used_text_setup |= !self.painted_text;
                }
                b"Tf" => {
                    let [font, size] = operands else {
                        return Err(invalid("Expected a PDF font name and size"));
                    };
                    let font = drawing::resource(d.pdf, resources, b"Font", &name(&[*font])?)?;
                    let dict = d.pdf.resolve(font)?.dict()?;
                    if !d.pdf.resolve(field(dict, b"Type")?)?.named(b"Font") {
                        return Err(invalid("Expected a PDF font resource"));
                    }
                    self.state.font = match font {
                        Value::Ref(id) => Some(*id),
                        _ => None,
                    };
                    self.state.font_size = scalar(size)?;
                }
                b"TL" => {
                    self.state.leading = args::<1>(operands)?[0];
                }
                b"Tm" => {
                    self.text_matrix = args(operands)?;
                    self.line_matrix = self.text_matrix;
                }
                b"Td" | b"TD" | b"T*" => {
                    let [x, y] = if op == b"T*" {
                        args::<0>(operands)?;
                        [0., -self.state.leading]
                    } else {
                        args(operands)?
                    };
                    if op == b"TD" {
                        self.state.leading = -y;
                    }
                    self.move_text_line(x, y);
                }
                b"Tj" | b"TJ" | b"'" | b"\"" => {
                    if op == b"\"" {
                        [self.state.word_spacing, self.state.char_spacing] = args(operands)?;
                    } else {
                        args::<0>(operands)?;
                    }
                    if matches!(op, b"'" | b"\"") {
                        self.move_text_line(0., -self.state.leading);
                    }
                    let parts = match (op, object_operand) {
                        (b"Tj" | b"'" | b"\"", Some(value @ Value::Bytes(_))) => {
                            std::slice::from_ref(value)
                        }
                        (b"TJ", Some(Value::Array(parts))) => parts.as_slice(),
                        _ => return Err(invalid("Expected a PDF text string or a TJ array")),
                    };
                    for part in parts {
                        d.control.check()?;
                        let advance = match part {
                            Value::Bytes(bytes) => {
                                self.painted_text |= !bytes.is_empty();
                                d.show_text(&self.state, self.text_matrix, bytes, loc)?
                            }
                            Value::Integer(_) | Value::Real(_) => {
                                // Adjustment in thousandths of a text-space em.
                                -number(part)? * (self.state.font_size / 1000.)
                            }
                            _ => return Err(invalid("TJ accepts only strings and numbers")),
                        };
                        self.text_matrix = multiply(
                            self.text_matrix,
                            [1., 0., 0., 1., advance * self.state.text_scale_x, 0.],
                        );
                        if !self.text_matrix.iter().all(|v| v.is_finite()) {
                            return Err(limit("PDF text matrix overflow"));
                        }
                    }
                }
                _ => {
                    return Err(unsupported(
                        "Unsupported operator in editable PDF text object",
                    ));
                }
            }
            return Ok(());
        }
        match op {
            b"BT" => {
                args::<0>(operands)?;
                if !self.path.is_empty() {
                    return Err(invalid("PDF text object inside an unfinished path"));
                }
                self.in_text = true;
                self.text_matrix = crate::model::identity();
                self.line_matrix = self.text_matrix;
                self.painted_text = false;
            }
            b"CS" => {
                let space = color::FillSpace::select(
                    d,
                    resources,
                    &name(operands)?,
                    self.state.default_rgb.as_ref(),
                )?;
                if !matches!(
                    space,
                    color::FillSpace::Registration | color::FillSpace::Rgb | color::FillSpace::Cmyk
                ) {
                    return Err(unsupported("Unsupported PDF stroking color space"));
                }
                self.state.stroke.values = space.initial();
                self.state.stroke.space = space;
            }
            b"RG" | b"K" | b"SC" | b"SCN" => {
                let pen = &mut self.state.stroke;
                if op == b"RG" {
                    pen.space = color::FillSpace::rgb(self.state.default_rgb.as_ref());
                } else if op == b"K" {
                    pen.space = color::FillSpace::Cmyk;
                }
                let values = match pen.space {
                    color::FillSpace::Rgb => {
                        let [r, g, b] = args(operands)?;
                        [r, g, b, 0.]
                    }
                    color::FillSpace::Cmyk => args(operands)?,
                    color::FillSpace::Registration => [args::<1>(operands)?[0], 0., 0., 0.],
                    _ => return Err(unsupported("Unsupported PDF stroking color space")),
                };
                if values.iter().any(|v| !(0.0..=1.0).contains(v)) {
                    return Err(unsupported("PDF stroke components outside the unit range"));
                }
                pen.values = values;
            }
            b"w" => {
                let [width] = args(operands)?;
                if width < 0. {
                    return Err(invalid("Negative PDF stroke width"));
                }
                self.state.stroke.width = width;
            }
            b"J" => {
                use crate::model::Cap;
                self.state.stroke.cap = match args(operands)? {
                    [0.] => Cap::Butt,
                    [1.] => Cap::Round,
                    [2.] => Cap::Square,
                    _ => return Err(invalid("Invalid PDF stroke cap")),
                };
            }
            b"j" => {
                use crate::model::Join;
                self.state.stroke.join = match args(operands)? {
                    [0.] => Join::Miter,
                    [1.] => Join::Round,
                    [2.] => Join::Bevel,
                    _ => return Err(invalid("Invalid PDF stroke join")),
                };
            }
            b"M" => {
                let [limit] = args(operands)?;
                if limit < 1. {
                    return Err(invalid("PDF miter limit must be at least one"));
                }
                self.state.stroke.miter_limit = limit;
            }
            b"S" | b"s" => {
                args::<0>(operands)?;
                if op == b"s" && !self.path.is_empty() {
                    self.close();
                }
                self.stroke(d, loc)?;
            }
            b"m" => {
                let [x, y] = args(operands)?;
                self.move_to(self.point(x, y)?);
            }
            b"re" => {
                let [x, y, w, h] = args(operands)?;
                self.move_to(self.point(x, y)?);
                for [a, b] in [[x + w, y], [x + w, y + h], [x, y + h]] {
                    self.line_to(self.point(a, b)?);
                }
                self.close();
            }
            b"l" | b"c" | b"v" | b"y" | b"h" => {
                let current = self
                    .current
                    .ok_or_else(|| invalid("PDF path requires a current point"))?;
                match op {
                    b"l" => {
                        let [x, y] = args(operands)?;
                        self.line_to(self.point(x, y)?);
                    }
                    b"h" => {
                        args::<0>(operands)?;
                        self.close();
                    }
                    _ => {
                        let (control1, control2, to) = if op == b"c" {
                            let [a, b, c, e, x, y] = args(operands)?;
                            (self.point(a, b)?, self.point(c, e)?, self.point(x, y)?)
                        } else {
                            let [a, b, x, y] = args(operands)?;
                            let p = self.point(a, b)?;
                            let to = self.point(x, y)?;
                            if op == b"v" {
                                (current, p, to)
                            } else {
                                (p, to, to)
                            }
                        };
                        self.path.push(PathCommand::Cubic {
                            control1,
                            control2,
                            to,
                        });
                        self.current = Some(to);
                    }
                }
            }
            b"W" | b"W*" => {
                args::<0>(operands)?;
                if self.path.is_empty() {
                    return Err(unsupported("Empty PDF clip"));
                }
                self.clip = Some(rule(op));
            }
            b"f" | b"F" | b"f*" | b"n" => {
                args::<0>(operands)?;
                if !self.path.is_empty() {
                    let mut commands = std::mem::take(&mut self.path);
                    crate::geometry::map_path(&mut commands, self.state.matrix);
                    let clip_rule = self.clip.take();
                    if op != b"n" {
                        d.used_indexed_fill |=
                            matches!(self.state.space, color::FillSpace::Indexed(..));
                        let paint = self.state.fill_paint(&mut d.swatches, &mut d.profiles)?;
                        d.add(
                            &self.state,
                            Content::Vector {
                                geometry: Geometry::Path {
                                    commands: if clip_rule.is_some() {
                                        commands.clone()
                                    } else {
                                        std::mem::take(&mut commands)
                                    },
                                },
                                fill: Some(paint),
                                stroke: None,
                                fill_rule: rule(op),
                            },
                            None,
                            (1., self.state.blend),
                            crate::model::identity(),
                            loc,
                        )?;
                    }
                    if let Some(rule) = clip_rule {
                        d.enter_group(
                            &mut self.state,
                            Some((Geometry::Path { commands }, rule)),
                            None,
                            None,
                            (1., Default::default()),
                            loc,
                        )?;
                    }
                }
                self.current = None;
                self.start = None;
            }
            // Some writers choose the device fill color after constructing
            // the contour. It only affects paint, leaving the path intact.
            _ if !self.path.is_empty() && !matches!(op, b"g" | b"rg" | b"k") => {
                return Err(unsupported(&format!(
                    "Unsupported PDF operator {} within a path",
                    String::from_utf8_lossy(op)
                )));
            }
            b"q" => {
                args::<0>(operands)?;
                if self.saved.len() >= bounds::MAX_DEPTH {
                    return Err(limit("PDF graphics stack limit exceeded"));
                }
                self.saved.push(self.state.clone());
            }
            b"Q" => {
                args::<0>(operands)?;
                self.state = self
                    .saved
                    .pop()
                    .ok_or_else(|| invalid("Unmatched graphics restore"))?;
            }
            b"cm" => {
                self.state.matrix = multiply(self.state.matrix, args(operands)?);
                if !self.state.matrix.iter().all(|v| v.is_finite()) {
                    return Err(limit("PDF matrix overflow"));
                }
            }
            b"cs" => {
                let cs = name(operands)?;
                self.state.space =
                    color::FillSpace::select(d, resources, &cs, self.state.default_rgb.as_ref())?;
                self.state.selected_fill_policy = Some(self.state.profile_policy());
                self.state.values = self.state.space.initial();
                self.state.mask_fill_declared = true;
            }
            b"sh" => d.shade(&self.state, resources, &name(operands)?, loc)?,
            b"ri" => self.state.intent = icc::intent(&name(operands)?)?,
            b"rg" | b"g" | b"k" | b"sc" | b"scn" => {
                d.used_device_color_in_path |= !self.path.is_empty();
                if matches!(op, b"g" | b"rg" | b"k") {
                    self.state.selected_fill_policy = Some(self.state.profile_policy());
                }
                match op {
                    b"g" => self.state.space = color::FillSpace::Gray,
                    b"rg" => {
                        self.state.space = color::FillSpace::rgb(self.state.default_rgb.as_ref())
                    }
                    b"k" => self.state.space = color::FillSpace::Cmyk,
                    _ => {}
                }
                let values = match self.state.space.components() {
                    1 => [args::<1>(operands)?[0], 0., 0., 0.],
                    2 => {
                        let [a, b] = args(operands)?;
                        [a, b, 0., 0.]
                    }
                    4 => args::<4>(operands)?,
                    3 => {
                        let [r, g, b] = args(operands)?;
                        [r, g, b, 0.]
                    }
                    _ => unreachable!("PDF fill spaces have one to four components"),
                };
                if !matches!(self.state.space, color::FillSpace::Indexed(..))
                    && values.iter().any(|v| !(0. ..=1.).contains(v))
                {
                    return Err(unsupported("PDF color components outside the unit range"));
                }
                self.state.values = values;
                self.state.mask_fill_declared = true;
            }
            _ => {
                return Err(unsupported(&format!(
                    "Unsupported PDF drawing operator {}",
                    String::from_utf8_lossy(op)
                )));
            }
        }
        if self.path.len() > d.profile.commands() {
            return Err(limit("PDF editable path segment limit exceeded"));
        }
        Ok(())
    }
}
fn rule(op: &[u8]) -> FillRule {
    if op.ends_with(b"*") {
        FillRule::EvenOdd
    } else {
        FillRule::Nonzero
    }
}
