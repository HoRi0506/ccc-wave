use super::{valid_flags, valid_mask};

/// Mask bits mark the opposite lane's work, work-repair, review and review-repair files.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_carry_gap(lane: i64, mask: i64) -> i64 {
    if !(1..=2).contains(&lane) || !valid_mask(mask, 15) {
        return -1;
    }
    if mask == 0 { lane } else { 0 }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_restore_guard(count: i64, children: i64, matched: i64) -> i64 {
    if !(1..=8).contains(&count) || !(1..=8).contains(&children) || !valid_flags(&[matched]) {
        return -1;
    }
    i64::from(count == children && matched == 1)
}

/// Returns the 1-based position of the lowest set bit, or 0 for an empty mask.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_queue_next(width: i64, mask: i64) -> i64 {
    if !(1..=8).contains(&width) {
        return -1;
    }
    let limit = (1_i64 << width) - 1;
    if !valid_mask(mask, limit) {
        return -1;
    }
    if mask == 0 {
        0
    } else {
        i64::from(mask.trailing_zeros()) + 1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn carry_gap_is_exhaustive_and_rejects_out_of_range_first() {
        for lane in -1..=4 {
            for mask in -2..=17 {
                let expected = match (lane, mask) {
                    (1 | 2, 0) => lane,
                    (1 | 2, 1..=15) => 0,
                    _ => -1,
                };
                assert_eq!(ccc_carry_gap(lane, mask), expected, "{lane} {mask}");
            }
        }
        for extreme in [i64::MIN, i64::MAX] {
            assert_eq!(ccc_carry_gap(extreme, 0), -1);
            assert_eq!(ccc_carry_gap(1, extreme), -1);
            assert_eq!(ccc_carry_gap(2, extreme), -1);
        }
    }

    #[test]
    fn restore_guard_is_exhaustive_and_rejects_out_of_range_first() {
        for count in -1..=10 {
            for children in -1..=10 {
                let in_range = [count, children].iter().all(|n| (1..=8).contains(n));
                for matched in -1..=3 {
                    let expected = match matched {
                        0 if in_range => 0,
                        1 if in_range => i64::from(count == children),
                        _ => -1,
                    };
                    assert_eq!(ccc_restore_guard(count, children, matched), expected);
                }
            }
        }
        for extreme in [i64::MIN, i64::MAX] {
            assert_eq!(ccc_restore_guard(extreme, 1, 1), -1);
            assert_eq!(ccc_restore_guard(1, extreme, 1), -1);
            assert_eq!(ccc_restore_guard(extreme, extreme, 1), -1);
            assert_eq!(ccc_restore_guard(1, 1, extreme), -1);
        }
    }

    #[test]
    fn queue_next_finds_lowest_bit_for_every_width_and_mask() {
        for width in 1..=8 {
            let size = 1_i64 << width;
            for mask in 0..size {
                let expected = (0..width)
                    .find(|bit| (mask >> bit) & 1 == 1)
                    .map_or(0, |bit| bit + 1);
                assert_eq!(ccc_queue_next(width, mask), expected, "{width} {mask}");
            }
            for mask in [i64::MIN, -1, size, size + 1, i64::MAX] {
                assert_eq!(ccc_queue_next(width, mask), -1, "{width} {mask}");
            }
        }
        for width in [i64::MIN, -1, 0, 9, 63, 64, i64::MAX] {
            for mask in [i64::MIN, -1, 0, 1, i64::MAX] {
                assert_eq!(ccc_queue_next(width, mask), -1, "{width} {mask}");
            }
        }
    }
}
