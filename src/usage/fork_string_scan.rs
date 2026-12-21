// Finds the end of plain JSON string bytes, skipping eight bytes at a time.

const BLOCK: usize = 8;
const HIGH: u64 = repeat(0x80);

const fn repeat(byte: u8) -> u64 {
    u64::from_le_bytes([byte; BLOCK])
}

fn is_special(byte: u8) -> bool {
    matches!(byte, 0..=31 | b'"' | b'\\')
}

// `(x - n) & !x` sets a high bit exactly when some byte of x is below n (n <= 128).
// Borrows start only at such a byte, so they can never hide or invent a match.
fn has_special(block: [u8; BLOCK]) -> bool {
    let word = u64::from_le_bytes(block);
    let quote = word ^ repeat(b'"');
    let backslash = word ^ repeat(b'\\');
    let control = word.wrapping_sub(repeat(32)) & !word;
    let quote = quote.wrapping_sub(repeat(1)) & !quote;
    let backslash = backslash.wrapping_sub(repeat(1)) & !backslash;
    (control | quote | backslash) & HIGH != 0
}

// Returns the first control, quote or backslash at or after pos, or bytes.len().
// Requires pos <= bytes.len(). Work is bounded by the skipped bytes plus one block,
// so calling it again after every escape stays linear.
pub(super) fn plain_end(bytes: &[u8], pos: usize) -> usize {
    let rest = &bytes[pos..];
    let (blocks, _) = rest.as_chunks::<BLOCK>();
    let clear = blocks
        .iter()
        .position(|block| has_special(*block))
        .unwrap_or(blocks.len());
    let skipped = clear * BLOCK;
    let tail = &rest[skipped..];
    let plain = tail
        .iter()
        .position(|&byte| is_special(byte))
        .unwrap_or(tail.len());
    pos + skipped + plain
}

#[cfg(test)]
mod tests {
    use super::super::Parser;
    use super::{has_special, is_special, plain_end};

    const ENDINGS: [&[u8]; 6] = [b"\"", b"\\n\"", b"\x1f\"", b"\\u12", b"\\", b""];

    // The byte-at-a-time scanner that Parser::string must keep matching.
    fn scalar_string<'a>(bytes: &'a [u8], pos: &mut usize) -> Option<(&'a [u8], bool)> {
        if bytes.first() != Some(&b'"') {
            return None;
        }
        *pos = 1;
        let mut escaped = false;
        loop {
            let byte = *bytes.get(*pos)?;
            *pos += 1;
            match byte {
                b'"' => return Some((&bytes[1..*pos - 1], escaped)),
                b'\\' => {
                    escaped = true;
                    let escape = *bytes.get(*pos)?;
                    *pos += 1;
                    match escape {
                        b'u' => {
                            let digits = bytes.get(*pos..*pos + 4)?;
                            if !digits.iter().all(u8::is_ascii_hexdigit) {
                                return None;
                            }
                            *pos += 4;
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

    fn assert_same(bytes: &[u8]) {
        let mut pos = 0;
        let expected = scalar_string(bytes, &mut pos);
        let mut parser = Parser { bytes, pos: 0 };
        let actual = parser.string();
        assert_eq!((actual, parser.pos), (expected, pos));
    }

    #[test]
    fn every_byte_in_every_block_position() {
        for filler in [0x20, 0x21, 0x23, 0x5b, 0x5d, 0x7f, 0x80, 0xff] {
            for position in 0..8 {
                for byte in 0..=u8::MAX {
                    let mut block = [filler; 8];
                    block[position] = byte;
                    assert_eq!(has_special(block), is_special(byte), "{block:?}");
                }
            }
        }
    }

    #[test]
    fn every_adjacent_pair_is_exact() {
        for first in 0..=u8::MAX {
            for second in 0..=u8::MAX {
                let block = [b'a', b'a', b'a', first, second, b'a', b'a', b'a'];
                let expected = is_special(first) || is_special(second);
                assert_eq!(has_special(block), expected, "{block:?}");
            }
        }
    }

    #[test]
    fn plain_end_matches_scalar_at_length_boundaries() {
        for len in 0..=25 {
            let plain = vec![b'a'; len];
            for start in 0..=len {
                assert_eq!(plain_end(&plain, start), len);
            }
            for position in 0..len {
                for byte in 0..=u8::MAX {
                    let mut bytes = plain.clone();
                    bytes[position] = byte;
                    let expected = if is_special(byte) { position } else { len };
                    assert_eq!(plain_end(&bytes, 0), expected);
                    assert_eq!(plain_end(&bytes, position), expected);
                    assert_eq!(plain_end(&bytes, position + 1), len);
                }
            }
        }
    }

    #[test]
    fn fragments_and_truncations_match_scalar() {
        let fragments: [&[u8]; 12] = [
            b"",
            b"\"",
            b"\\\"",
            b"\\\\",
            b"\\n\\/\\t",
            b"\\u12aF",
            b"\\u12g4",
            b"\\x",
            b"\x00",
            b"\x1f",
            "\u{d55c}\u{ae00}".as_bytes(),
            "\u{1f600}".as_bytes(),
        ];
        for fill in 0..=24 {
            for fragment in fragments {
                let mut input = vec![b'"'];
                input.resize(1 + fill, b'a');
                input.extend_from_slice(fragment);
                input.extend_from_slice(b"bbbbbbbbb\" : 1");
                for end in 0..=input.len() {
                    assert_same(&input[..end]);
                }
            }
        }
    }

    #[test]
    fn long_plain_text_matches_scalar() {
        for unit in ["a", "\u{d55c}", "\u{1f600}", "\u{ac00}a\u{1f600}"] {
            for shift in 0..8 {
                let body = "x".repeat(shift) + &unit.repeat(32_768 / unit.len() + 1);
                let input = format!("\"{body}\"");
                let mut parser = Parser {
                    bytes: input.as_bytes(),
                    pos: 0,
                };
                assert_eq!(parser.string(), Some((body.as_bytes(), false)));
                assert_eq!(parser.pos, input.len());
                for cut in 0..=9 {
                    assert_same(&input.as_bytes()[..input.len() - cut]);
                }
            }
        }
    }

    #[test]
    fn endings_around_32768_match_scalar() {
        for len in 32_759..=32_777 {
            for ending in ENDINGS {
                let mut input = vec![b'"'];
                input.resize(1 + len, b'a');
                input.extend_from_slice(ending);
                assert_same(&input);
            }
        }
    }

    #[test]
    fn dense_escapes_match_scalar() {
        for unit in ["\\n", "\\\"", "\\\\", "\\u0041", "a\\t"] {
            let body = unit.repeat(32_768 / unit.len());
            let input = format!("\"{body}\"");
            let mut parser = Parser {
                bytes: input.as_bytes(),
                pos: 0,
            };
            assert_eq!(parser.string(), Some((body.as_bytes(), true)));
            for cut in 0..=9 {
                assert_same(&input.as_bytes()[..input.len() - cut]);
            }
        }
    }
}
