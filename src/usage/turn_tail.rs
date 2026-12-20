//! Pure byte validation for the tags that follow the fifth match.

const LOW: u64 = 0x0101_0101_0101_0101;

/// ORs every complete 8-byte word so any byte above 1 leaves a high bit set.
fn high_bits(words: &[u8]) -> u64 {
    let mut acc = 0;
    for word in words.chunks_exact(8) {
        let mut bytes = [0; 8];
        bytes.copy_from_slice(word);
        acc |= u64::from_le_bytes(bytes);
    }
    acc & !LOW
}

/// Returns whether every byte is 0 or 1; empty input is valid.
/// Checks 32-byte blocks, then 8-byte words, then single trailing bytes.
pub(super) fn all_binary(tail: &[u8]) -> bool {
    let blocks = tail.chunks_exact(32);
    let rest = blocks.remainder();
    for block in blocks {
        if high_bits(block) != 0 {
            return false;
        }
    }
    let bytes = &rest[rest.len() / 8 * 8..];
    high_bits(rest) == 0 && bytes.iter().all(|&byte| byte <= 1)
}

#[cfg(test)]
mod tests {
    use super::all_binary;

    #[test]
    fn empty_and_valid_lengths() {
        assert!(all_binary(&[]));
        for len in 1..=80 {
            assert!(all_binary(&vec![0; len]), "len {len}");
            assert!(all_binary(&vec![1; len]), "len {len}");
            let mixed: Vec<u8> = (0..len).map(|i| u8::from(i % 3 == 0)).collect();
            assert!(all_binary(&mixed), "len {len}");
        }
        assert!(all_binary(&[1; 8192]));
        assert!(all_binary(&[0; 8192]));
    }

    #[test]
    fn invalid_byte_at_every_position() {
        for len in [1, 7, 8, 9, 31, 32, 33, 39, 40, 63, 64, 65, 71, 100] {
            let mut tail = vec![1; len];
            for index in 0..len {
                for invalid in [2, 3, 0x10, 0x7F, 0x80, 0xFE, 0xFF] {
                    tail[index] = invalid;
                    assert!(!all_binary(&tail), "len {len} at {index} = {invalid}");
                    tail[index] = u8::from(index % 2 == 0);
                }
            }
            assert!(all_binary(&tail), "len {len}");
        }
    }

    #[test]
    fn every_byte_value_matches_reference() {
        for value in 0..=u8::MAX {
            for len in [1, 8, 31, 32, 41] {
                for index in [0, len / 2, len - 1] {
                    let mut tail = vec![1; len];
                    tail[index] = value;
                    assert_eq!(all_binary(&tail), value <= 1, "len {len} at {index}");
                }
            }
        }
    }

    #[test]
    fn late_invalid_in_long_tails() {
        let mut tail = [1_u8; 8192];
        for index in [0, 31, 32, 4095, 8159, 8160, 8183, 8184, 8190, 8191] {
            tail[index] = 2;
            assert!(!all_binary(&tail), "at {index}");
            assert!(!all_binary(&tail[index..]), "at {index}");
            assert!(!all_binary(&tail[..=index]), "at {index}");
            assert!(all_binary(&tail[index + 1..]), "at {index}");
            assert!(all_binary(&tail[..index]), "at {index}");
            tail[index] = 1;
        }
        assert!(all_binary(&tail));
    }
}
