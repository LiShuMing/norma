//! Minimal zero-dependency RFC 8259 JSON parser and serializer for contract validation.

use std::collections::BTreeMap;

use crate::error::{NormaError, Result};

/// Maximum JSON container nesting depth accepted by [`JsonValue::parse`].
pub const MAX_JSON_DEPTH: usize = 128;

const MAX_SAFE_INT_FLOAT: f64 = 9_007_199_254_740_992.0; // 2^53

/// Dynamic JSON value tree used by zero-dependency contract codecs.
#[derive(Debug, Clone, PartialEq)]
pub enum JsonValue {
    /// JSON `null`.
    Null,
    /// JSON boolean.
    Bool(bool),
    /// Exact signed 64-bit JSON integer.
    Int(i64),
    /// Exact unsigned 64-bit JSON integer (for integers `> i64::MAX`).
    UInt(u64),
    /// JSON floating-point number (plus legacy integer indicator for compatibility).
    Number(f64, bool),
    /// JSON UTF-8 string.
    String(String),
    /// JSON array.
    Array(Vec<JsonValue>),
    /// JSON object with deterministic key order.
    Object(BTreeMap<String, JsonValue>),
}

impl JsonValue {
    /// Parse a single JSON value from `input`, failing on syntax errors, nesting depth
    /// overflow, or trailing tokens.
    pub fn parse(input: &str) -> Result<Self> {
        let mut parser = Parser {
            input,
            bytes: input.as_bytes(),
            pos: 0,
            depth: 0,
        };
        let value = parser.parse_value()?;
        parser.skip_ws();
        if parser.pos != parser.bytes.len() {
            return Err(NormaError::ContractValidation(
                "unexpected trailing tokens after JSON value".to_string(),
            ));
        }
        Ok(value)
    }

    /// Serialize this JSON value into a compact deterministic RFC 8259 JSON string,
    /// failing closed if the tree contains non-finite numbers (`NaN` / `±Infinity`) or
    /// exceeds [`MAX_JSON_DEPTH`].
    pub fn try_to_json_string(&self) -> Result<String> {
        let mut out = String::new();
        self.try_write_to(&mut out, 0)?;
        Ok(out)
    }

    /// Serialize this JSON value into a compact deterministic JSON string.
    ///
    /// Any non-finite `f64` value is emitted as `null` to avoid producing invalid JSON;
    /// callers requiring fail-closed rejection should use [`JsonValue::try_to_json_string`].
    pub fn to_json_string(&self) -> String {
        let mut out = String::new();
        self.write_to_lossy(&mut out);
        out
    }

    /// Borrow as object map if this value is a [`JsonValue::Object`].
    pub fn as_object(&self) -> Option<&BTreeMap<String, JsonValue>> {
        match self {
            Self::Object(map) => Some(map),
            _ => None,
        }
    }

    /// Borrow as slice if this value is a [`JsonValue::Array`].
    pub fn as_array(&self) -> Option<&[JsonValue]> {
        match self {
            Self::Array(items) => Some(items),
            _ => None,
        }
    }

    /// Borrow as string slice if this value is a [`JsonValue::String`].
    pub fn as_str(&self) -> Option<&str> {
        match self {
            Self::String(s) => Some(s),
            _ => None,
        }
    }

    /// Extract boolean value if this value is a [`JsonValue::Bool`].
    pub fn as_bool(&self) -> Option<bool> {
        match self {
            Self::Bool(b) => Some(*b),
            _ => None,
        }
    }

    /// Extract exact `i64` if this value is an integral JSON number representable as `i64`.
    pub fn as_i64(&self) -> Option<i64> {
        match self {
            Self::Int(i) => Some(*i),
            Self::UInt(u) => i64::try_from(*u).ok(),
            Self::Number(n, true)
                if n.is_finite()
                    && n.fract() == 0.0
                    && (-MAX_SAFE_INT_FLOAT..=MAX_SAFE_INT_FLOAT).contains(n) =>
            {
                Some(*n as i64)
            }
            _ => None,
        }
    }

    /// Extract `f64` if this value is any finite JSON number.
    pub fn as_f64(&self) -> Option<f64> {
        match self {
            Self::Int(i) => Some(*i as f64),
            Self::UInt(u) => Some(*u as f64),
            Self::Number(n, _) if n.is_finite() => Some(*n),
            _ => None,
        }
    }

    fn write_finite_f64(n: f64, out: &mut String) {
        if n == 0.0 {
            out.push('0');
        } else if n.fract() == 0.0 && (-MAX_SAFE_INT_FLOAT..=MAX_SAFE_INT_FLOAT).contains(&n) {
            out.push_str(&(n as i64).to_string());
        } else {
            out.push_str(&n.to_string());
        }
    }

    fn try_write_to(&self, out: &mut String, depth: usize) -> Result<()> {
        if depth > MAX_JSON_DEPTH {
            return Err(NormaError::ContractValidation(
                "maximum JSON nesting depth exceeded".to_string(),
            ));
        }
        match self {
            Self::Null => out.push_str("null"),
            Self::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
            Self::Int(i) => out.push_str(&i.to_string()),
            Self::UInt(u) => out.push_str(&u.to_string()),
            Self::Number(n, _) => {
                if !n.is_finite() {
                    return Err(NormaError::ContractValidation(
                        "non-finite JSON number cannot be serialized".to_string(),
                    ));
                }
                Self::write_finite_f64(*n, out);
            }
            Self::String(s) => write_escaped_str(s, out),
            Self::Array(items) => {
                out.push('[');
                for (i, item) in items.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    item.try_write_to(out, depth + 1)?;
                }
                out.push(']');
            }
            Self::Object(map) => {
                out.push('{');
                for (i, (k, v)) in map.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    write_escaped_str(k, out);
                    out.push(':');
                    v.try_write_to(out, depth + 1)?;
                }
                out.push('}');
            }
        }
        Ok(())
    }

    fn write_to_lossy(&self, out: &mut String) {
        match self {
            Self::Null => out.push_str("null"),
            Self::Bool(b) => out.push_str(if *b { "true" } else { "false" }),
            Self::Int(i) => out.push_str(&i.to_string()),
            Self::UInt(u) => out.push_str(&u.to_string()),
            Self::Number(n, _) => {
                if !n.is_finite() {
                    out.push_str("null");
                } else {
                    Self::write_finite_f64(*n, out);
                }
            }
            Self::String(s) => write_escaped_str(s, out),
            Self::Array(items) => {
                out.push('[');
                for (i, item) in items.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    item.write_to_lossy(out);
                }
                out.push(']');
            }
            Self::Object(map) => {
                out.push('{');
                for (i, (k, v)) in map.iter().enumerate() {
                    if i > 0 {
                        out.push(',');
                    }
                    write_escaped_str(k, out);
                    out.push(':');
                    v.write_to_lossy(out);
                }
                out.push('}');
            }
        }
    }
}

fn write_escaped_str(s: &str, out: &mut String) {
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\u{0008}' => out.push_str("\\b"),
            '\u{000c}' => out.push_str("\\f"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => {
                out.push_str(&format!("\\u{:04x}", c as u32));
            }
            c => out.push(c),
        }
    }
    out.push('"');
}

struct Parser<'a> {
    input: &'a str,
    bytes: &'a [u8],
    pos: usize,
    depth: usize,
}

impl<'a> Parser<'a> {
    fn skip_ws(&mut self) {
        while self.pos < self.bytes.len()
            && matches!(self.bytes[self.pos], b' ' | b'\t' | b'\r' | b'\n')
        {
            self.pos += 1;
        }
    }

    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }

    fn parse_hex4(&mut self) -> Result<u32> {
        if self.pos + 4 > self.bytes.len() {
            return Err(NormaError::ContractValidation(
                "short unicode escape".to_string(),
            ));
        }
        let slice = &self.bytes[self.pos..self.pos + 4];
        if !slice.iter().all(u8::is_ascii_hexdigit) {
            return Err(NormaError::ContractValidation(
                "invalid hex escape".to_string(),
            ));
        }
        let hex = &self.input[self.pos..self.pos + 4];
        let code = u32::from_str_radix(hex, 16)
            .map_err(|_| NormaError::ContractValidation("invalid hex escape".to_string()))?;
        self.pos += 4;
        Ok(code)
    }

    fn parse_value(&mut self) -> Result<JsonValue> {
        self.skip_ws();
        let Some(b) = self.peek() else {
            return Err(NormaError::ContractValidation(
                "unexpected EOF in JSON".to_string(),
            ));
        };
        match b {
            b'n' => self.parse_literal(b"null", JsonValue::Null),
            b't' => self.parse_literal(b"true", JsonValue::Bool(true)),
            b'f' => self.parse_literal(b"false", JsonValue::Bool(false)),
            b'"' => self.parse_string().map(JsonValue::String),
            b'[' => self.parse_array(),
            b'{' => self.parse_object(),
            b'-' | b'0'..=b'9' => self.parse_number(),
            other => Err(NormaError::ContractValidation(format!(
                "unexpected byte 0x{other:02x} at offset {}",
                self.pos
            ))),
        }
    }

    fn parse_literal(&mut self, expected: &[u8], value: JsonValue) -> Result<JsonValue> {
        if self.bytes[self.pos..].starts_with(expected) {
            self.pos += expected.len();
            Ok(value)
        } else {
            Err(NormaError::ContractValidation(format!(
                "invalid literal at offset {}",
                self.pos
            )))
        }
    }

    fn parse_string(&mut self) -> Result<String> {
        if self.peek() != Some(b'"') {
            return Err(NormaError::ContractValidation(
                "expected string quote".to_string(),
            ));
        }
        self.pos += 1;
        let mut out = String::new();
        while self.pos < self.bytes.len() {
            let run_start = self.pos;
            while self.pos < self.bytes.len() {
                let b = self.bytes[self.pos];
                if b == b'"' || b == b'\\' || b < 0x20 {
                    break;
                }
                self.pos += 1;
            }
            if self.pos > run_start {
                out.push_str(&self.input[run_start..self.pos]);
            }
            if self.pos >= self.bytes.len() {
                break;
            }
            let b = self.bytes[self.pos];
            self.pos += 1;
            match b {
                b'"' => return Ok(out),
                b'\\' => {
                    if self.pos >= self.bytes.len() {
                        return Err(NormaError::ContractValidation(
                            "unterminated escape sequence".to_string(),
                        ));
                    }
                    let esc = self.bytes[self.pos];
                    self.pos += 1;
                    match esc {
                        b'"' => out.push('"'),
                        b'\\' => out.push('\\'),
                        b'/' => out.push('/'),
                        b'b' => out.push('\u{0008}'),
                        b'f' => out.push('\u{000c}'),
                        b'n' => out.push('\n'),
                        b'r' => out.push('\r'),
                        b't' => out.push('\t'),
                        b'u' => {
                            let code = self.parse_hex4()?;
                            if (0xD800..=0xDBFF).contains(&code) {
                                if self.pos + 2 > self.bytes.len()
                                    || self.bytes[self.pos] != b'\\'
                                    || self.bytes[self.pos + 1] != b'u'
                                {
                                    return Err(NormaError::ContractValidation(
                                        "unpaired high surrogate in JSON string".to_string(),
                                    ));
                                }
                                self.pos += 2;
                                let low = self.parse_hex4()?;
                                if !(0xDC00..=0xDFFF).contains(&low) {
                                    return Err(NormaError::ContractValidation(
                                        "invalid low surrogate in JSON string".to_string(),
                                    ));
                                }
                                let combined = 0x10000 + (((code - 0xD800) << 10) | (low - 0xDC00));
                                let ch = char::from_u32(combined).ok_or_else(|| {
                                    NormaError::ContractValidation(
                                        "invalid unicode scalar".to_string(),
                                    )
                                })?;
                                out.push(ch);
                            } else if (0xDC00..=0xDFFF).contains(&code) {
                                return Err(NormaError::ContractValidation(
                                    "lone low surrogate in JSON string".to_string(),
                                ));
                            } else {
                                let ch = char::from_u32(code).ok_or_else(|| {
                                    NormaError::ContractValidation(
                                        "invalid unicode scalar".to_string(),
                                    )
                                })?;
                                out.push(ch);
                            }
                        }
                        _ => {
                            return Err(NormaError::ContractValidation(
                                "unsupported JSON escape".to_string(),
                            ));
                        }
                    }
                }
                other if other < 0x20 => {
                    return Err(NormaError::ContractValidation(
                        "unescaped control character in JSON string".to_string(),
                    ));
                }
                _ => unreachable!("loop breaks only on quote, backslash, or control byte"),
            }
        }
        Err(NormaError::ContractValidation(
            "unterminated JSON string".to_string(),
        ))
    }

    fn parse_number(&mut self) -> Result<JsonValue> {
        let start = self.pos;
        if self.peek() == Some(b'-') {
            self.pos += 1;
        }
        match self.peek() {
            Some(b'0') => {
                self.pos += 1;
                if matches!(self.peek(), Some(b'0'..=b'9')) {
                    return Err(NormaError::ContractValidation(
                        "leading zero in JSON number".to_string(),
                    ));
                }
            }
            Some(b'1'..=b'9') => {
                self.pos += 1;
                while matches!(self.peek(), Some(b'0'..=b'9')) {
                    self.pos += 1;
                }
            }
            _ => {
                return Err(NormaError::ContractValidation(
                    "expected digit in JSON number".to_string(),
                ));
            }
        }

        let mut has_frac_or_exp = false;
        if self.peek() == Some(b'.') {
            has_frac_or_exp = true;
            self.pos += 1;
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(NormaError::ContractValidation(
                    "expected digit after decimal point in JSON number".to_string(),
                ));
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }
        if matches!(self.peek(), Some(b'e' | b'E')) {
            has_frac_or_exp = true;
            self.pos += 1;
            if matches!(self.peek(), Some(b'+' | b'-')) {
                self.pos += 1;
            }
            if !matches!(self.peek(), Some(b'0'..=b'9')) {
                return Err(NormaError::ContractValidation(
                    "expected digit in JSON number exponent".to_string(),
                ));
            }
            while matches!(self.peek(), Some(b'0'..=b'9')) {
                self.pos += 1;
            }
        }

        let slice = &self.input[start..self.pos];
        if !has_frac_or_exp {
            if slice == "-0" {
                return Ok(JsonValue::Int(0));
            }
            if let Ok(i) = slice.parse::<i64>() {
                return Ok(JsonValue::Int(i));
            }
            if let Ok(u) = slice.parse::<u64>() {
                return Ok(JsonValue::UInt(u));
            }
        }
        let val = slice.parse::<f64>().map_err(|_| {
            NormaError::ContractValidation(format!("invalid JSON number: {slice:?}"))
        })?;
        if !val.is_finite() {
            return Err(NormaError::ContractValidation(
                "non-finite JSON number".to_string(),
            ));
        }
        Ok(JsonValue::Number(val, false))
    }

    fn parse_array(&mut self) -> Result<JsonValue> {
        if self.depth >= MAX_JSON_DEPTH {
            return Err(NormaError::ContractValidation(
                "maximum JSON nesting depth exceeded".to_string(),
            ));
        }
        self.depth += 1;
        let res = (|| {
            self.pos += 1; // '['
            let mut items = Vec::new();
            self.skip_ws();
            if self.peek() == Some(b']') {
                self.pos += 1;
                return Ok(JsonValue::Array(items));
            }
            loop {
                items.push(self.parse_value()?);
                self.skip_ws();
                match self.peek() {
                    Some(b',') => self.pos += 1,
                    Some(b']') => {
                        self.pos += 1;
                        return Ok(JsonValue::Array(items));
                    }
                    _ => {
                        return Err(NormaError::ContractValidation(
                            "expected ',' or ']' in JSON array".to_string(),
                        ));
                    }
                }
            }
        })();
        self.depth -= 1;
        res
    }

    fn parse_object(&mut self) -> Result<JsonValue> {
        if self.depth >= MAX_JSON_DEPTH {
            return Err(NormaError::ContractValidation(
                "maximum JSON nesting depth exceeded".to_string(),
            ));
        }
        self.depth += 1;
        let res = (|| {
            self.pos += 1; // '{'
            let mut map = BTreeMap::new();
            self.skip_ws();
            if self.peek() == Some(b'}') {
                self.pos += 1;
                return Ok(JsonValue::Object(map));
            }
            loop {
                self.skip_ws();
                let key = self.parse_string()?;
                self.skip_ws();
                if self.peek() != Some(b':') {
                    return Err(NormaError::ContractValidation(
                        "expected ':' in JSON object".to_string(),
                    ));
                }
                self.pos += 1;
                let value = self.parse_value()?;
                map.insert(key, value);
                self.skip_ws();
                match self.peek() {
                    Some(b',') => self.pos += 1,
                    Some(b'}') => {
                        self.pos += 1;
                        return Ok(JsonValue::Object(map));
                    }
                    _ => {
                        return Err(NormaError::ContractValidation(
                            "expected ',' or '}' in JSON object".to_string(),
                        ));
                    }
                }
            }
        })();
        self.depth -= 1;
        res
    }
}
