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
    let entry_limit = read_word(&bytes[..8]);
    let byte_limit = u128::from(read_word(&bytes[8..16]));
    let weights = &bytes[16..];
    let mut remaining = weights.len() / 8;
    let mut total: u128 = weights.chunks_exact(8).map(read_word).map(u128::from).sum();
    let mut dropped = 0;
    for weight in weights.chunks_exact(8) {
        if remaining as u64 <= entry_limit && total <= byte_limit {
            break;
        }
        total -= u128::from(read_word(weight));
        remaining -= 1;
        dropped += 1;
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
