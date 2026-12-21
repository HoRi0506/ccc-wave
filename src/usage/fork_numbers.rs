//! Strict JSON number scanning for the native fork usage parser.
//!
//! Grammar: `-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?`.
//! Only an unsigned integer or `-0`, with no fraction and no exponent, is an
//! exact count. Python `json.loads` reads `-0` as the integer 0, so it counts as 0.
//! Any other valid number is opaque metadata, and the caller decides whether it
//! may appear. Malformed tokens, integer parts that overflow i64, and tokens
//! longer than `MAX_TOKEN` return None so the host replays the whole response
//! in Python. Trailing bytes such as the `1` in `01` or `-01` are left for the
//! caller's separator checks.

/// Longest number token, in bytes, that the native parser accepts.
const MAX_TOKEN: usize = 128;

pub(super) enum Number {
    /// Non-negative integer without a fraction or exponent, including exact `-0`.
    Count(i64),
    /// Valid JSON number that must never be used as a counter.
    Other,
}

/// Scans one number starting at `start`. Returns the number and the end offset.
pub(super) fn scan(bytes: &[u8], start: usize) -> Option<(Number, usize)> {
    let mut pos = start;
    let negative = bytes.get(pos) == Some(&b'-');
    if negative {
        pos += 1;
    }
    let lead = *bytes.get(pos)?;
    if !lead.is_ascii_digit() {
        return None;
    }
    pos += 1;
    let mut magnitude = i64::from(lead - b'0');
    if lead != b'0' {
        while let Some(&digit @ b'0'..=b'9') = bytes.get(pos) {
            magnitude = magnitude
                .checked_mul(10)?
                .checked_add(i64::from(digit - b'0'))?;
            pos += 1;
        }
    }
    let mut exact = !negative || magnitude == 0;
    if bytes.get(pos) == Some(&b'.') {
        pos = digits(bytes, pos + 1)?;
        exact = false;
    }
    if let Some(b'e' | b'E') = bytes.get(pos) {
        pos += 1;
        if let Some(b'+' | b'-') = bytes.get(pos) {
            pos += 1;
        }
        pos = digits(bytes, pos)?;
        exact = false;
    }
    if pos - start > MAX_TOKEN {
        return None;
    }
    let number = if exact {
        Number::Count(magnitude)
    } else {
        Number::Other
    };
    Some((number, pos))
}

/// Requires at least one ASCII digit at `start` and returns the offset after the run.
fn digits(bytes: &[u8], start: usize) -> Option<usize> {
    let count = bytes
        .get(start..)?
        .iter()
        .take_while(|byte| byte.is_ascii_digit())
        .count();
    (count > 0).then_some(start + count)
}
