const MANY: i64 = 1 << 56;
const WIDE: usize = 64;
const LOW: u64 = 0x0101_0101_0101_0101;

#[path = "turn_tail.rs"]
mod turn_tail;

pub(super) fn is_binary_tail(tags: &[u8]) -> bool {
    turn_tail::all_binary(tags)
}

/// Packs at most four ordered 1-based positions into successive 14-bit slots.
/// Five or more matches return MANY, but invalid lengths or tags always win.
/// Inputs of at least 64 tags are validated and scanned a word at a time.
pub(super) fn positions(tags: &[u8]) -> i64 {
    if !(1..=8192).contains(&tags.len()) {
        return -1;
    }
    if tags.len() < WIDE {
        scalar(tags)
    } else {
        chunked(tags)
    }
}

/// Records one 1-based position into the next free slot, if any remain.
fn record(count: &mut usize, packed: &mut i64, position: usize) {
    if *count < 4 {
        *packed |= (position as i64) << (*count * 14);
    }
    *count += 1;
}

/// Byte-at-a-time path; the caller enforces the length bounds.
fn scalar(tags: &[u8]) -> i64 {
    let (mut count, mut packed) = (0, 0);
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => {}
            1 => record(&mut count, &mut packed, index + 1),
            _ => return -1,
        }
    }
    if count > 4 { MANY } else { packed }
}

/// Scans full 8-byte words at fixed width, skipping zero words and validating
/// each nonzero word before use. Once a word completes the fifth match, the
/// later bytes are checked by turn_tail. The 0..7 byte remainder is handled
/// only after the word loop, so invalid tags there still win over MANY.
fn chunked(tags: &[u8]) -> i64 {
    let (mut count, mut packed) = (0, 0);
    let words = tags.chunks_exact(8);
    let rest = words.remainder();
    for (block, chunk) in words.enumerate() {
        let mut bytes = [0; 8];
        bytes.copy_from_slice(chunk);
        let mut bits = u64::from_le_bytes(bytes);
        if bits == 0 {
            continue;
        }
        if bits & !LOW != 0 {
            return -1;
        }
        while bits != 0 {
            let lane = (bits.trailing_zeros() / 8) as usize;
            record(&mut count, &mut packed, block * 8 + lane + 1);
            bits &= bits - 1;
        }
        if count > 4 {
            return if turn_tail::all_binary(&tags[(block + 1) * 8..]) {
                MANY
            } else {
                -1
            };
        }
    }
    let base = tags.len() - rest.len();
    for (offset, &tag) in rest.iter().enumerate() {
        match tag {
            0 => {}
            1 => record(&mut count, &mut packed, base + offset + 1),
            _ => return -1,
        }
    }
    if count > 4 { MANY } else { packed }
}

#[cfg(test)]
#[path = "turn_position_tests.rs"]
mod tests;
