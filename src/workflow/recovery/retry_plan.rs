#[path = "pair_history.rs"]
mod pair_history;

/// Returns `reusable | (failed << 8)` for recovery lanes.
///
/// For 3..=8 lanes, dependency masks occupy little-endian bytes of `lo` and
/// `hi`; histories use the packed words accepted by `ccc_retry_lanes`.
/// Valid failed statuses are preserved even when reuse is denied.
/// For two lanes, `lo` is the first group mask (1..=3), and `a` packs
/// lane 1's history in the low 16 bits and lane 2's in the high 16 bits.
/// Each history's earliest event occupies its low nibble.
/// Tag `d = 659` requires `hi`, `b`, and `c` to be zero and returns
/// `reusable | (failed << 8)`, or zero when no approved lane can carry.
/// Interrupted tag `d = 661` requires `c = 0`; `hi` and `b` are file
/// presence masks for lanes 1 and 2 respectively, each strictly 0..=15.
/// It returns the approved first-group lane (1 or 2) only when the other
/// lane has exactly history 7 or is denied, and its file mask is zero.
/// Otherwise it returns zero. Before invoking tag 661, the host must check
/// revision, interruption, and marker, and reject hidden files and symlinks.
/// Malformed input and unsupported tags return -1.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_retry_plan(n: i64, lo: i64, hi: i64, a: i64, b: i64, c: i64, d: i64) -> i64 {
    if n == 2 {
        return pair_history::plan(lo, hi, a, b, c, d);
    }
    if super::resume_order::ccc_resume_order(n, lo, hi) == -1 {
        return -1;
    }
    let statuses = super::retry_lanes::ccc_retry_lanes(n, a, b, c, d);
    if statuses == -1 {
        return -1;
    }
    let approved = statuses & 0xFF;
    let failed = (statuses >> 8) & 0xFF;
    let selected = approved | failed;
    // DAG validation has checked the count and both unsigned 32-bit words.
    let graph = (lo as u64) | ((hi as u64) << 32);
    let mut preds = 0_i64;
    for lane in 0..n {
        if selected & (1_i64 << lane) != 0 {
            preds |= ((graph >> (8 * lane)) & 0xFF) as i64;
        }
    }
    let reusable = super::ccc_reuse(n, approved, failed, preds);
    if reusable == -1 {
        return -1;
    }
    reusable | (failed << 8)
}

#[cfg(test)]
mod tests {
    use super::ccc_retry_plan;

    #[test]
    fn independent_histories_preserve_failed_status_and_require_both_masks() {
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0006_0021, 7, 0, 0), 0x201);
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0007_0021, 6, 0, 0), 0x401);
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0007_0007, 7, 0, 0), 0);
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0021_0021, 0x21, 0, 0), 0);
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0006_0006, 6, 0, 0), 0x700);
    }

    #[test]
    fn failed_mask_is_preserved_when_all_other_lanes_are_pending_for_every_count() {
        for n in 3..=8 {
            let mut words = [0_i64; 4];
            for lane in 0..n {
                let code = if lane == 0 { 6 } else { 7 };
                words[lane / 2] |= code << (16 * (lane % 2));
            }
            let [a, b, c, d] = words;
            assert_eq!(ccc_retry_plan(n as i64, 0, 0, a, b, c, d), 0x100, "n={n}");
        }
    }

    #[test]
    fn pending_predecessor_of_approved_lane_denies_reuse_until_repaired() {
        // Lane 1 depends on pending lane 2; lane 3 failed.
        assert_eq!(ccc_retry_plan(3, 0x02, 0, 0x0007_0021, 6, 0, 0), 0x400);
        assert_eq!(ccc_retry_plan(3, 0x02, 0, 0x0021_0021, 6, 0, 0), 0x403);
    }

    #[test]
    fn pending_predecessor_of_failed_lane_also_denies_reuse_until_repaired() {
        // Lane 3 depends on lane 2, so failed lanes participate in the union.
        assert_eq!(
            ccc_retry_plan(3, 0x0002_0000, 0, 0x0007_0021, 6, 0, 0),
            0x400
        );
        assert_eq!(
            ccc_retry_plan(3, 0x0002_0000, 0, 0x0021_0021, 6, 0, 0),
            0x403
        );
    }

    #[test]
    fn failed_predecessor_denies_reuse_and_pending_lanes_are_not_selected() {
        assert_eq!(ccc_retry_plan(3, 0x04, 0, 0x0007_0021, 6, 0, 0), 0x400);
        // Only pending lane 2 depends on failed lane 3.
        assert_eq!(ccc_retry_plan(3, 0x0400, 0, 0x0007_0021, 6, 0, 0), 0x401);
    }

    #[test]
    fn high_graph_bytes_and_lane_eight_masks_are_preserved() {
        // Failed lane 8 depends on approved lane 1.
        assert_eq!(
            ccc_retry_plan(
                8,
                0,
                0x0100_0000,
                0x0007_0021,
                0x0007_0007,
                0x0007_0007,
                0x0006_0007
            ),
            0x8001
        );
        // Changing that dependency to pending lane 2 denies reuse.
        assert_eq!(
            ccc_retry_plan(
                8,
                0,
                0x0200_0000,
                0x0007_0021,
                0x0007_0007,
                0x0007_0007,
                0x0006_0007
            ),
            0x8000
        );
        assert_eq!(
            ccc_retry_plan(
                8,
                0,
                0x0200_0000,
                0x0021_0021,
                0x0007_0007,
                0x0007_0007,
                0x0006_0007
            ),
            0x8003
        );
        // Approved lane 1 depends on approved lane 8; lane 2 failed.
        assert_eq!(
            ccc_retry_plan(
                8,
                0x80,
                0,
                0x0006_0021,
                0x0007_0007,
                0x0007_0007,
                0x0021_0007
            ),
            0x281
        );
        assert_eq!(
            ccc_retry_plan(8, 0, 0, 0x0006_0006, 0x0006_0006, 0x0006_0006, 0x0006_0006),
            0xFF00
        );
    }

    #[test]
    fn all_approved_history_forms_can_be_reused() {
        for approved in [0x21, 0x5431, 0x546] {
            assert_eq!(
                ccc_retry_plan(3, 0, 0, (7 << 16) | approved, 6, 0, 0),
                0x401
            );
        }
    }

    #[test]
    fn malformed_histories_and_nonzero_padding_are_rejected() {
        for malformed in [0, 0x10, 0x621, 0xB] {
            assert_eq!(ccc_retry_plan(3, 0, 0, (7 << 16) | malformed, 7, 0, 0), -1);
        }
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0007_0007, 0x0007_0007, 0, 0), -1);
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0007_0007, 7, 7, 0), -1);
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0007_0007, 7, 0, 7), -1);
    }

    #[test]
    fn every_history_word_is_validated_as_unsigned_32_bits() {
        for index in 0..4 {
            for invalid in [i64::MIN, -1, 1_i64 << 32, i64::MAX] {
                let mut words = [0x0007_0007; 4];
                words[index] = invalid;
                let [a, b, c, d] = words;
                assert_eq!(ccc_retry_plan(8, 0, 0, a, b, c, d), -1);
            }
        }
        assert_eq!(ccc_retry_plan(3, 0, 0, 0x0007_0007, 7, 0, 1_i64 << 32), -1);
    }

    #[test]
    fn invalid_counts_and_graph_words_are_rejected() {
        for n in [i64::MIN, -1, 0, 1, 2, 9, i64::MAX] {
            assert_eq!(ccc_retry_plan(n, 0, 0, 0x0007_0007, 7, 0, 0), -1);
        }
        for invalid in [i64::MIN, -1, 1_i64 << 32, i64::MAX] {
            assert_eq!(ccc_retry_plan(3, invalid, 0, 0x0007_0007, 7, 0, 0), -1);
            assert_eq!(ccc_retry_plan(3, 0, invalid, 0x0007_0007, 7, 0, 0), -1);
        }
        for (lo, hi) in [(0x08, 0), (0x0100_0000, 0), (0, 1)] {
            assert_eq!(ccc_retry_plan(3, lo, hi, 0x0007_0007, 7, 0, 0), -1);
        }
    }

    #[test]
    fn cycles_and_self_dependencies_are_rejected_even_without_reuse() {
        for lo in [1, 0x0102, 0x0002_0104] {
            assert_eq!(ccc_retry_plan(3, lo, 0, 0x0007_0007, 7, 0, 0), -1);
            assert_eq!(ccc_retry_plan(3, lo, 0, 0x0006_0006, 6, 0, 0), -1);
        }
        assert_eq!(
            ccc_retry_plan(
                8,
                0,
                0x4080_0000,
                0x0007_0007,
                0x0007_0007,
                0x0007_0007,
                0x0007_0007
            ),
            -1
        );
    }
}
