/// Normalize input counts; write == -1 selects Codex's inclusive total.
pub fn input(base: i64, read: i64, write: i64) -> i64 {
    if base < 0 || read < 0 || write < -1 {
        return -1;
    }
    if write == -1 {
        return if read <= base { base } else { -1 };
    }
    base.checked_add(read)
        .and_then(|total| total.checked_add(write))
        .unwrap_or(-1)
}

/// Merge bounded counts, preserving invalid partials and rejecting overflow.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_merge_count(previous: i64, partial: i64) -> i64 {
    const LIMIT: i64 = 1_000_000_000_000;
    if !(0..=LIMIT).contains(&previous) || !(0..=LIMIT).contains(&partial) {
        return -1;
    }
    if previous > LIMIT - partial {
        return -1;
    }
    previous + partial
}

/// Return the binary64 cache percentage rounded to one or two decimal places,
/// encoded as an integer scaled by 10 or 100 respectively.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_hit(input: i64, cached: i64, digits: i64) -> i64 {
    const LIMIT: i64 = 1_000_000_000_000;
    if input <= 0 || input > LIMIT || cached < 0 || cached > input {
        return -1;
    }
    let scale = match digits {
        1 => 10_u128,
        2 => 100_u128,
        _ => return -1,
    };
    if cached == 0 {
        return 0;
    }
    // The integer product is <= 10^14 < 2^53: no overflow or conversion loss.
    let percent = (100 * cached) as f64 / input as f64;
    let bits = percent.to_bits();
    // Nonzero percent is normal in [1e-10, 100], with exponent in [-34, 6].
    // Thus percent = significand / 2^shift, where shift is in [46, 86].
    // Multiplying its < 2^53 significand by scale <= 100 yields < 2^60.
    // All products and shifts below fit u128; the rounded result is <= 10000.
    let significand = u128::from((bits & ((1_u64 << 52) - 1)) | (1_u64 << 52));
    let product = significand * scale;
    let shift = 1075 - ((bits >> 52) & 0x7ff) as u32;
    let whole = product >> shift;
    let half = 1_u128 << (shift - 1);
    let remainder = product & ((half << 1) - 1);
    // Round the exact scaled binary64 value once, choosing even at a tie.
    (whole + u128::from(remainder > half || (remainder == half && whole & 1 != 0))) as i64
}

#[cfg(test)]
mod tests {
    use super::{ccc_hit, ccc_merge_count, input};

    #[test]
    fn codex_includes_cache_reads() {
        assert_eq!(input(0, 0, -1), 0);
        assert_eq!(input(9, 0, -1), 9);
        assert_eq!(input(9, 9, -1), 9);
        assert_eq!(input(i64::MAX, i64::MAX, -1), i64::MAX);
        assert_eq!(input(0, 1, -1), -1);
        assert_eq!(input(i64::MAX - 1, i64::MAX, -1), -1);
    }

    #[test]
    fn claude_adds_all_components() {
        assert_eq!(input(0, 0, 0), 0);
        assert_eq!(input(2, 3, 4), 9);
        assert_eq!(input(0, 9, 0), 9);
        assert_eq!(input(i64::MAX, 0, 0), i64::MAX);
        assert_eq!(input(0, i64::MAX, 0), i64::MAX);
        assert_eq!(input(0, 0, i64::MAX), i64::MAX);
        assert_eq!(input(i64::MAX - 2, 1, 1), i64::MAX);
    }

    #[test]
    fn rejects_negative_counts_and_unknown_sentinels() {
        for (base, read, write) in [
            (-1, 0, -1),
            (0, -1, -1),
            (-1, 0, 0),
            (0, -1, 0),
            (0, 0, -2),
            (i64::MIN, 0, 0),
            (0, i64::MIN, 0),
            (0, 0, i64::MIN),
        ] {
            assert_eq!(input(base, read, write), -1);
        }
    }

    #[test]
    fn rejects_overflow_in_either_addition() {
        assert_eq!(input(i64::MAX, 1, 0), -1);
        assert_eq!(input(i64::MAX, 0, 1), -1);
        assert_eq!(input(i64::MAX - 1, 1, 1), -1);
        assert_eq!(input(0, i64::MAX, i64::MAX), -1);
    }

    #[test]
    fn merge_count_accepts_bounded_sums() {
        const LIMIT: i64 = 1_000_000_000_000;
        for (previous, partial, expected) in [
            (0, 0, 0),
            (2, 3, 5),
            (0, LIMIT, LIMIT),
            (LIMIT, 0, LIMIT),
            (LIMIT - 1, 1, LIMIT),
            (1, LIMIT - 1, LIMIT),
        ] {
            assert_eq!(ccc_merge_count(previous, partial), expected);
        }
    }

    #[test]
    fn merge_count_rejects_invalid_counts_and_overflow() {
        const LIMIT: i64 = 1_000_000_000_000;
        for invalid in [-1, -2, LIMIT + 1, i64::MIN, i64::MAX] {
            assert_eq!(ccc_merge_count(invalid, 0), -1);
            assert_eq!(ccc_merge_count(0, invalid), -1);
            assert_eq!(ccc_merge_count(invalid, invalid), -1);
        }
        assert_eq!(ccc_merge_count(LIMIT, 1), -1);
        assert_eq!(ccc_merge_count(1, LIMIT), -1);
        assert_eq!(ccc_merge_count(LIMIT, LIMIT), -1);
        assert_eq!(ccc_merge_count(i64::MAX, i64::MIN), -1);
        assert_eq!(ccc_merge_count(i64::MIN, i64::MAX), -1);
    }

    #[test]
    fn hit_rounds_binary64_with_decimal_ties_to_even() {
        for (input, cached, digits, expected) in [
            (16, 1, 1, 62),
            (16, 3, 1, 188),
            (32, 1, 2, 312),
            (32, 3, 2, 938),
            (4000, 107, 2, 267),
            (2000, 57, 1, 29),
            (3, 1, 1, 333),
            (3, 1, 2, 3333),
        ] {
            assert_eq!(ccc_hit(input, cached, digits), expected);
        }
    }

    #[test]
    fn hit_accepts_count_boundaries() {
        const LIMIT: i64 = 1_000_000_000_000;
        for (digits, scale) in [(1, 10), (2, 100)] {
            assert_eq!(ccc_hit(1, 0, digits), 0);
            assert_eq!(ccc_hit(1, 1, digits), 100 * scale);
            assert_eq!(ccc_hit(LIMIT, 1, digits), 0);
            assert_eq!(ccc_hit(LIMIT, LIMIT, digits), 100 * scale);
            assert_eq!(ccc_hit(LIMIT, LIMIT - 1, digits), 100 * scale);
        }
    }

    #[test]
    fn hit_rejects_invalid_counts_and_precisions() {
        for (input, cached, digits) in [
            (0, 0, 1),
            (-1, 0, 2),
            (1, -1, 1),
            (1, 2, 2),
            (1_000_000_000_001, 0, 1),
            (i64::MAX, i64::MAX, 2),
            (i64::MIN, 0, 1),
            (1, i64::MIN, 2),
            (1, i64::MAX, 1),
            (1, 0, 0),
            (1, 0, 3),
            (1, 0, i64::MIN),
            (1, 0, i64::MAX),
        ] {
            assert_eq!(ccc_hit(input, cached, digits), -1);
        }
    }

    fn assert_hit_matches_formatter(input: i64, cached: i64) {
        for digits in [1, 2] {
            let precision = digits as usize;
            let percent = (100 * cached) as f64 / input as f64;
            let expected = format!("{percent:.precision$}")
                .replace('.', "")
                .parse::<i64>()
                .unwrap();
            assert_eq!(
                ccc_hit(input, cached, digits),
                expected,
                "{input}/{cached}/{digits}"
            );
        }
    }

    #[test]
    fn hit_matches_formatter_exhaustively_and_near_halfways() {
        const LIMIT: i64 = 1_000_000_000_000;
        for input in 1..=256 {
            for cached in 0..=input {
                assert_hit_matches_formatter(input, cached);
            }
        }
        for (input, center) in [
            (16, 1),
            (16, 3),
            (32, 1),
            (32, 3),
            (4000, 107),
            (2000, 57),
            (10000, 1005),
            (LIMIT, LIMIT / 16),
            (LIMIT, LIMIT / 32),
            (LIMIT, LIMIT / 2000),
            (LIMIT - 1, (LIMIT - 1) / 16),
            (LIMIT - 1, (LIMIT - 1) / 32),
            (LIMIT - 1, 0),
            (LIMIT - 1, LIMIT - 1),
            (LIMIT, 0),
            (LIMIT, LIMIT),
        ] {
            for delta in -2..=2 {
                let cached = center + delta;
                if (0..=input).contains(&cached) {
                    assert_hit_matches_formatter(input, cached);
                }
            }
        }
    }
}
