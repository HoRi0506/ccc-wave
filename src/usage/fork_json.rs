use super::ForkCounts;
use fork_numbers::Number;

#[path = "fork_escapes.rs"]
mod fork_escapes;
#[path = "fork_numbers.rs"]
mod fork_numbers;
#[path = "fork_string_scan.rs"]
mod fork_string_scan;

// Unsupported input always requests full Python replay. No JSON tree is retained.
enum Value<'a> {
    Other,
    Text(&'a [u8]),
    // Raw contents of a validated string that contains escapes.
    Escaped(&'a [u8]),
    // Only an unsigned integer token without fraction or exponent.
    Number(i64),
    Object {
        completed: bool,
        usage: Option<ForkCounts>,
        counts: Option<ForkCounts>,
    },
}

struct Parser<'a> {
    bytes: &'a [u8],
    pos: usize,
}

impl<'a> Parser<'a> {
    fn space(&mut self) {
        while let Some(b' ' | b'\t' | b'\r' | b'\n') = self.bytes.get(self.pos) {
            self.pos += 1;
        }
    }

    fn take(&mut self, byte: u8) -> bool {
        if self.bytes.get(self.pos) != Some(&byte) {
            return false;
        }
        self.pos += 1;
        true
    }

    fn string(&mut self) -> Option<(&'a [u8], bool)> {
        if !self.take(b'"') {
            return None;
        }
        let start = self.pos;
        let mut escaped = false;
        loop {
            self.pos = fork_string_scan::plain_end(self.bytes, self.pos);
            let byte = *self.bytes.get(self.pos)?;
            self.pos += 1;
            match byte {
                b'"' => return Some((&self.bytes[start..self.pos - 1], escaped)),
                b'\\' => {
                    escaped = true;
                    let escape = *self.bytes.get(self.pos)?;
                    self.pos += 1;
                    match escape {
                        b'u' => {
                            let digits = self.bytes.get(self.pos..self.pos + 4)?;
                            if !digits.iter().all(u8::is_ascii_hexdigit) {
                                return None;
                            }
                            self.pos += 4;
                        }
                        b'"' | b'\\' | b'/' | b'b' | b'f' | b'n' | b'r' | b't' => {}
                        _ => return None,
                    }
                }
                0..=31 => return None,
                _ => {}
            }
        }
    }

    fn value(&mut self, depth: usize) -> Option<Value<'a>> {
        if depth >= 64 {
            return None;
        }
        self.space();
        match *self.bytes.get(self.pos)? {
            b'{' => self.object(depth + 1),
            b'[' => {
                self.pos += 1;
                self.space();
                if !self.take(b']') {
                    loop {
                        self.value(depth + 1)?;
                        self.space();
                        if self.take(b']') {
                            break;
                        }
                        if !self.take(b',') {
                            return None;
                        }
                        self.space();
                    }
                }
                Some(Value::Other)
            }
            b'"' => {
                let (text, escaped) = self.string()?;
                Some(if escaped {
                    Value::Escaped(text)
                } else {
                    Value::Text(text)
                })
            }
            b'-' | b'0'..=b'9' => {
                let (number, end) = fork_numbers::scan(self.bytes, self.pos)?;
                self.pos = end;
                Some(match number {
                    Number::Count(count) => Value::Number(count),
                    Number::Other => Value::Other,
                })
            }
            _ => {
                let literal = [b"true".as_slice(), b"false".as_slice(), b"null".as_slice()]
                    .into_iter()
                    .find(|literal| self.bytes[self.pos..].starts_with(literal))?;
                self.pos += literal.len();
                Some(Value::Other)
            }
        }
    }

    fn object(&mut self, depth: usize) -> Option<Value<'a>> {
        self.pos += 1;
        self.space();
        let mut seen_usage = false;
        let (mut completed, mut usage, mut input, mut cached, mut output) =
            (false, None, None, None, None);
        if !self.take(b'}') {
            loop {
                self.space();
                let (mut key, escaped) = self.string()?;
                if escaped {
                    // Escaped spellings of relevant names keep the full replay.
                    if fork_escapes::is_reserved_key(key) {
                        return None;
                    }
                    key = b"".as_slice();
                }
                self.space();
                if !self.take(b':') {
                    return None;
                }
                let value = self.value(depth)?;
                // Reject duplicate usage names even in unrelated objects.
                if key == b"usage" {
                    if seen_usage {
                        return None;
                    }
                    seen_usage = true;
                }
                match (key, value) {
                    (b"type", value) => {
                        completed = match value {
                            Value::Text(text) => text == b"turn.completed",
                            Value::Escaped(raw) => fork_escapes::decodes_to(raw, b"turn.completed"),
                            _ => false,
                        };
                    }
                    (b"usage", Value::Object { counts, .. }) => usage = counts,
                    (b"input_tokens", Value::Number(n)) => input = Some(n),
                    (b"cached_input_tokens", Value::Number(n)) => cached = Some(n),
                    (b"output_tokens", Value::Number(n)) => output = Some(n),
                    (b"input_tokens" | b"cached_input_tokens" | b"output_tokens", _) => {
                        return None;
                    }
                    _ => {}
                }
                self.space();
                if self.take(b'}') {
                    break;
                }
                if !self.take(b',') {
                    return None;
                }
            }
        }
        let counts = match (input, cached, output) {
            (Some(input), Some(cached), Some(output)) if cached <= input => Some(ForkCounts {
                input,
                cached,
                output,
            }),
            _ => None,
        };
        Some(Value::Object {
            completed,
            usage,
            counts,
        })
    }
}

pub(super) fn parse(bytes: &[u8]) -> Option<ForkCounts> {
    std::str::from_utf8(bytes).ok()?;
    let mut result = None;
    for line in bytes.split(|&byte| byte == b'\n') {
        let mut parser = Parser {
            bytes: line,
            pos: 0,
        };
        parser.space();
        if parser.pos == line.len() {
            continue;
        }
        let value = parser.value(0)?;
        parser.space();
        if parser.pos != line.len() {
            return None;
        }
        if let Value::Object {
            completed: true,
            usage,
            ..
        } = value
        {
            if result.is_some() {
                return None;
            }
            result = Some(usage?);
        }
    }
    result
}

#[cfg(test)]
#[path = "fork_duplicates.rs"]
mod duplicates_tests;
#[cfg(test)]
#[path = "fork_escapes_tests.rs"]
mod escapes_tests;
#[cfg(test)]
#[path = "fork_json_tests.rs"]
mod tests;
