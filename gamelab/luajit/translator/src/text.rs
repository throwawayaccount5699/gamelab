//! Lua source text of constants and names.
use crate::parse::Const;
use std::fmt::Write;

const KEYWORDS: [&str; 22] = [
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "goto", "if", "in", "local", "nil",
    "not", "or", "repeat", "return", "then", "true", "until", "while",
];

/// `{:?}` writes the shortest digits that read back as the same double.
fn float(x: f64) -> String {
    assert!(!x.is_nan());
    if x.is_infinite() {
        return if x > 0.0 { "(1/0)" } else { "(-1/0)" }.into();
    }
    if x.is_sign_negative() { format!("({x:?})") } else { format!("{x:?}") }
}

/// Negative numbers get parentheses: `-1^2` and `a--1` mean something else.
pub fn integer(x: i64) -> String {
    if x < 0 { format!("({x})") } else { x.to_string() }
}

fn quote(s: &[u8]) -> String {
    let mut o = String::with_capacity(s.len() + 2);
    o.push('"');
    for &c in s {
        match c {
            b'"' => o.push_str("\\\""),
            b'\\' => o.push_str("\\\\"),
            32..=126 => o.push(c as char),
            _ => write!(o, "\\{c:03}").unwrap(),
        }
    }
    o.push('"');
    o
}

pub fn constant(k: &Const) -> String {
    match k {
        Const::Nil => "nil".into(),
        Const::Bool(b) => b.to_string(),
        Const::Int(i) => integer(*i),
        Const::Num(n) => float(*n),
        Const::Str(s) => quote(s),
    }
}

/// The string when it can be written as a name.
pub fn name(k: &Const) -> Option<&str> {
    let Const::Str(s) = k else { return None };
    let s = std::str::from_utf8(s).ok()?;
    let plain = s.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_');
    (plain && !s.is_empty() && !s.as_bytes()[0].is_ascii_digit() && !KEYWORDS.contains(&s)).then_some(s)
}

/// The key of an index expression, `.name` or `[constant]`.
pub fn field(k: &Const) -> String {
    name(k).map_or_else(|| format!("[{}]", constant(k)), |s| format!(".{s}"))
}
