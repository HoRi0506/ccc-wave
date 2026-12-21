//! Allocation-free comparison of validated JSON string contents with ASCII words.

const RESERVED_KEYS: [&[u8]; 5] = [
    b"type",
    b"usage",
    b"input_tokens",
    b"cached_input_tokens",
    b"output_tokens",
];

/// Returns whether `raw`, the contents of a string already accepted by
/// `Parser::string`, decodes exactly to `word`.
///
/// `word` must be ASCII without a backslash. Plain bytes and `\uXXXX` escapes
/// (either hex case) are compared exactly. Simple escapes, non-ASCII bytes and
/// surrogates never equal an ASCII reserved character, so they never match.
pub(super) fn decodes_to(raw: &[u8], word: &[u8]) -> bool {
    debug_assert!(word.iter().all(|&byte| byte.is_ascii() && byte != b'\\'));
    let mut pos = 0;
    for &expected in word {
        let Some(&byte) = raw.get(pos) else {
            return false;
        };
        if byte != b'\\' {
            if byte != expected {
                return false;
            }
            pos += 1;
            continue;
        }
        if raw.get(pos + 1) != Some(&b'u') {
            return false;
        }
        let Some(code) = raw.get(pos + 2..pos + 6).and_then(hex4) else {
            return false;
        };
        if code != u32::from(expected) {
            return false;
        }
        pos += 6;
    }
    pos == raw.len()
}

/// Maps validated escaped key contents to a static tracked name, or an empty key.
pub(super) fn reserved_key(raw: &[u8]) -> &'static [u8] {
    RESERVED_KEYS
        .into_iter()
        .find(|word| decodes_to(raw, word))
        .unwrap_or(b"")
}

fn hex4(digits: &[u8]) -> Option<u32> {
    digits.iter().try_fold(0u32, |acc, &digit| {
        Some(acc * 16 + char::from(digit).to_digit(16)?)
    })
}
