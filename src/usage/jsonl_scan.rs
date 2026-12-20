//! Safe line-end scanning behind `ccc_jsonl_ends`.
//!
//! Separator-free 32-byte blocks are skipped at once; otherwise only eight-byte
//! words that may hold LF or CR are inspected byte by byte, in byte order.

use std::mem::MaybeUninit;

const ONES: u64 = 0x0101_0101_0101_0101;
const HIGHS: u64 = 0x8080_8080_8080_8080;
const LFS: u64 = u64::from_ne_bytes([b'\n'; 8]);
const CRS: u64 = u64::from_ne_bytes([b'\r'; 8]);

/// Writes exclusive line ends into `ends`; see `ccc_jsonl_ends` for semantics.
/// Returns `None` on CR, insufficient space, or an index beyond `u32`.
/// On `None`, some entries may already have been written and must be ignored.
pub(super) fn line_ends(bytes: &[u8], ends: &mut [MaybeUninit<u32>]) -> Option<usize> {
    let mut count = 0;
    let (blocks, rest) = bytes.as_chunks::<32>();
    for (block_index, block) in blocks.iter().enumerate() {
        let (words, _) = block.as_chunks::<8>();
        let mut masks = [0; 4];
        for (mask, word) in masks.iter_mut().zip(words) {
            *mask = word_mask(*word);
        }
        if masks.iter().fold(0, |all, &mask| all | mask) == 0 {
            continue;
        }
        let base = block_index * 32;
        for (word_index, (word, mask)) in words.iter().zip(masks).enumerate() {
            if mask != 0 {
                scan(word, base + word_index * 8, ends, &mut count)?;
            }
        }
    }
    let base = blocks.len() * 32;
    let (words, tail) = rest.as_chunks::<8>();
    for (word_index, word) in words.iter().enumerate() {
        if word_mask(*word) != 0 {
            scan(word, base + word_index * 8, ends, &mut count)?;
        }
    }
    scan(tail, base + words.len() * 8, ends, &mut count)?;
    if bytes.last().is_some_and(|&byte| byte != b'\n') {
        push(ends, &mut count, bytes.len())?;
    }
    Some(count)
}

/// Nonzero exactly when the word contains an LF or CR byte.
/// A zero byte makes (x.wrapping_sub(ONES) & !x & HIGHS) nonzero. Borrows can
/// also flag neighboring bytes, so callers use only this existence test and
/// then inspect bytes in order, which is correct on either endian.
fn word_mask(word: [u8; 8]) -> u64 {
    let word = u64::from_ne_bytes(word);
    let lf = word ^ LFS;
    let cr = word ^ CRS;
    ((lf.wrapping_sub(ONES) & !lf) | (cr.wrapping_sub(ONES) & !cr)) & HIGHS
}

fn scan(chunk: &[u8], base: usize, ends: &mut [MaybeUninit<u32>], count: &mut usize) -> Option<()> {
    for (offset, &byte) in chunk.iter().enumerate() {
        match byte {
            b'\r' => return None,
            b'\n' => push(ends, count, base + offset)?,
            _ => {}
        }
    }
    Some(())
}

fn push(ends: &mut [MaybeUninit<u32>], count: &mut usize, index: usize) -> Option<()> {
    ends.get_mut(*count)?.write(u32::try_from(index).ok()?);
    *count += 1;
    Some(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const LENGTHS: [usize; 9] = [7, 8, 9, 31, 32, 33, 63, 64, 65];
    const FILLERS: [u8; 8] = [0x00, 0xff, b'x', 0x0b, 0x0c, 0x09, 0x8a, 0x8d];
    const BIASED: [u8; 8] = [b'\n', b'\n', 0x00, 0x0b, 0x09, 0x8a, 0x8d, 0x0e];

    fn reference(bytes: &[u8], capacity: usize) -> Option<usize> {
        if bytes.contains(&b'\r') {
            return None;
        }
        let terminated = bytes.iter().filter(|&&byte| byte == b'\n').count();
        let lines = terminated + usize::from(bytes.last().is_some_and(|&byte| byte != b'\n'));
        (lines <= capacity).then_some(lines)
    }

    fn check(bytes: &[u8], capacity: usize) {
        let mut ends = [MaybeUninit::<u32>::uninit(); 512];
        assert_eq!(
            line_ends(bytes, &mut ends[..capacity]),
            reference(bytes, capacity),
            "bytes {bytes:?}, capacity {capacity}"
        );
    }

    fn check_tight(bytes: &[u8]) {
        check(bytes, 512);
        if let Some(lines) = reference(bytes, usize::MAX) {
            check(bytes, lines);
            if lines > 0 {
                check(bytes, lines - 1);
            }
        }
    }

    #[test]
    fn single_lf_or_cr_at_every_position() {
        for len in LENGTHS {
            for filler in FILLERS {
                for index in 0..len {
                    let mut buf = [filler; 65];
                    let bytes = &mut buf[..len];
                    bytes[index] = b'\n';
                    check_tight(bytes);
                    bytes[index] = b'\r';
                    check_tight(bytes);
                }
            }
        }
    }

    #[test]
    fn pairs_of_separators_at_every_position() {
        for len in LENGTHS {
            for first in 0..len {
                for second in 0..len {
                    for (a, b) in [(b'\n', b'\n'), (b'\n', b'\r'), (b'\r', b'\n')] {
                        let mut buf = [0x0b; 65];
                        let bytes = &mut buf[..len];
                        bytes[first] = a;
                        bytes[second] = b;
                        check_tight(bytes);
                    }
                }
            }
        }
    }

    #[test]
    fn consecutive_lf_runs() {
        for len in LENGTHS {
            for start in 0..len {
                for end in start + 1..=len {
                    let mut buf = [b'x'; 65];
                    let bytes = &mut buf[..len];
                    bytes[start..end].fill(b'\n');
                    check_tight(bytes);
                }
            }
        }
    }

    #[test]
    fn insufficient_capacity_and_empty_input() {
        assert_eq!(line_ends(&[], &mut []), Some(0));
        for len in LENGTHS {
            for last in [b'\n', b'x', 0x00] {
                let mut buf = [b'\n'; 65];
                buf[len - 1] = last;
                for capacity in 0..=len + 1 {
                    check(&buf[..len], capacity);
                }
            }
        }
    }

    #[test]
    fn random_data_matches_reference() {
        let mut state = 0x9e37_79b9_7f4a_7c15_u64;
        let mut next = || {
            state ^= state << 13;
            state ^= state >> 7;
            state ^= state << 17;
            state
        };
        for round in 0..4000 {
            let mut buf = [0u8; 300];
            let len = (next() % 300) as usize;
            let cr_free = round % 4 != 0;
            for byte in &mut buf[..len] {
                let value = next();
                *byte = match value % 4 {
                    0 => BIASED[(value >> 8) as usize % BIASED.len()],
                    _ => (value >> 16) as u8,
                };
                if cr_free && *byte == b'\r' {
                    *byte = b'\n';
                }
            }
            if !cr_free && len > 0 {
                buf[(next() % len as u64) as usize] = b'\r';
            }
            check_tight(&buf[..len]);
        }
    }
}
