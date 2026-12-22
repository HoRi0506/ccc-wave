fn read_word(bytes: &[u8]) -> u64 {
    let mut word = [0; 8];
    word.copy_from_slice(bytes);
    u64::from_le_bytes(word)
}

/// Returns the minimum number of oldest rows to remove to satisfy both limits.
///
/// The input contains little-endian u64 entry and byte limits, followed by
/// zero to 128 weights ordered from oldest to newest.
///
/// # Safety
///
/// For a non-null pointer and a length accepted by this function, `src` must
/// reference `n` initialized, readable bytes in one allocation. Those bytes
/// must remain valid and must not be mutated for the duration of the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_graph_evict(src: *const u8, n: i64) -> i64 {
    if src.is_null() || !(16..=1040).contains(&n) || n & 7 != 0 {
        return -1;
    }
    // SAFETY: The caller guarantees readable storage for the validated length.
    let bytes = unsafe { std::slice::from_raw_parts(src, n as usize) };
    let mut free_entries = read_word(&bytes[..8]);
    let mut free_bytes = read_word(&bytes[8..16]);
    let mut dropped = n / 8 - 2;
    // Keep the longest newest suffix; spending budgets down cannot overflow.
    for chunk in bytes[16..].chunks_exact(8).rev() {
        let weight = read_word(chunk);
        if free_entries == 0 || weight > free_bytes {
            break;
        }
        free_entries -= 1;
        free_bytes -= weight;
        dropped -= 1;
    }
    dropped
}

#[cfg(test)]
mod tests {
    use super::*;

    fn evict(entry_limit: u64, byte_limit: u64, weights: &[u64]) -> i64 {
        let mut bytes = Vec::with_capacity(16 + weights.len() * 8);
        for word in [entry_limit, byte_limit].iter().chain(weights) {
            bytes.extend_from_slice(&word.to_le_bytes());
        }
        // SAFETY: The vector supplies initialized storage throughout the call.
        unsafe { ccc_graph_evict(bytes.as_ptr(), bytes.len() as i64) }
    }

    /// Original oldest-first u128 algorithm, kept as an independent oracle.
    fn forward_scan(entry_limit: u64, byte_limit: u64, weights: &[u64]) -> i64 {
        let mut remaining = weights.len() as u64;
        let mut total: u128 = weights.iter().copied().map(u128::from).sum();
        let mut dropped = 0;
        for weight in weights {
            if remaining <= entry_limit && total <= u128::from(byte_limit) {
                break;
            }
            total -= u128::from(*weight);
            remaining -= 1;
            dropped += 1;
        }
        dropped
    }

    #[test]
    fn reverse_pass_matches_original_forward_scan() {
        const MAX: u64 = u64::MAX;
        let patterns = [
            [0, 0, 0, 0],
            [1, 1, 1, 1],
            [MAX, MAX, MAX, MAX],
            [0, 1, 0, MAX],
            [5, 0, 3, 1],
            [MAX, 1, 0, 2],
            [1, MAX - 1, 1, 0],
        ];
        for pattern in patterns {
            let full = pattern.repeat(32);
            for count in [0, 1, 2, 3, 4, 5, 63, 64, 127, 128] {
                let weights = &full[..count];
                for entry_limit in [0, 1, 2, 3, 63, 126, 127, 128, 129, MAX] {
                    for byte_limit in [0, 1, 2, 3, 9, 126, 127, 128, MAX - 1, MAX] {
                        let expected = forward_scan(entry_limit, byte_limit, weights);
                        assert_eq!(evict(entry_limit, byte_limit, weights), expected);
                    }
                }
            }
        }
    }

    #[test]
    fn empty_and_already_fitting_inputs_drop_nothing() {
        assert_eq!(evict(0, 0, &[]), 0);
        assert_eq!(evict(u64::MAX, u64::MAX, &[]), 0);
        assert_eq!(evict(3, 12, &[5, 4, 3]), 0);
        assert_eq!(evict(2, 0, &[0, 0]), 0);
        assert_eq!(evict(u64::MAX, u64::MAX, &[u64::MAX]), 0);
    }

    #[test]
    fn both_limits_apply_and_eviction_stops_at_first_fit() {
        assert_eq!(evict(2, 7, &[5, 4, 3]), 1);
        assert_eq!(evict(1, 7, &[5, 4, 3]), 2);
        assert_eq!(evict(2, 6, &[5, 4, 3]), 2);
        assert_eq!(evict(0, u64::MAX, &[5, 4, 3]), 3);
        assert_eq!(evict(0, 0, &[0, 0]), 2);
        assert_eq!(evict(3, 0, &[0, 1, 0]), 2);
    }

    #[test]
    fn weights_are_removed_in_oldest_first_order() {
        assert_eq!(evict(3, 2, &[6, 1, 1]), 1);
        assert_eq!(evict(3, 2, &[1, 6, 1]), 2);
        assert_eq!(evict(3, 2, &[1, 1, 6]), 3);
    }

    #[test]
    fn little_endian_limits_and_weights_are_preserved() {
        assert_eq!(evict(256, 256, &[256]), 0);
        assert_eq!(evict(256, 255, &[256]), 1);
        assert_eq!(evict(256, u64::MAX, &[0; 128]), 0);
    }

    #[test]
    fn maximum_packets_and_totals_do_not_overflow() {
        assert_eq!(evict(128, u64::MAX, &[u64::MAX; 128]), 127);
        assert_eq!(evict(128, 0, &[u64::MAX; 128]), 128);
        assert_eq!(evict(0, 0, &[0; 128]), 128);
        assert_eq!(evict(128, 0, &[0; 128]), 0);
        assert_eq!(evict(2, u64::MAX, &[u64::MAX, 1]), 1);
        assert_eq!(evict(2, u64::MAX, &[1, u64::MAX]), 1);
    }

    #[test]
    fn unaligned_storage_is_supported() {
        let mut bytes = [0_u8; 17];
        bytes[1..9].copy_from_slice(&1_u64.to_le_bytes());
        // SAFETY: The suffix contains exactly 16 initialized, readable bytes.
        let result = unsafe { ccc_graph_evict(bytes[1..].as_ptr(), 16) };
        assert_eq!(result, 0);
    }

    #[test]
    fn invalid_lengths_and_null_are_rejected() {
        let bytes = [0_u8; 16];
        for n in [i64::MIN, -1, 0, 8, 15, 17, 23, 1039, 1041, 1048, i64::MAX] {
            // SAFETY: Invalid lengths are rejected before accessing storage.
            let result = unsafe { ccc_graph_evict(bytes.as_ptr(), n) };
            assert_eq!(result, -1);
        }
        for n in [0, 16, 1040] {
            // SAFETY: Null pointers are rejected before accessing storage.
            let result = unsafe { ccc_graph_evict(std::ptr::null(), n) };
            assert_eq!(result, -1);
        }
    }
}
