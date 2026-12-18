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
    let precision = match digits {
        1 => 1,
        2 => 2,
        _ => return -1,
    };
    // Match Python's integer multiplication before binary64 division. Format
    // the unscaled float so decimal ties follow its actual binary64 value.
    let percent = (100 * cached) as f64 / input as f64;
    format!("{percent:.precision$}")
        .replace('.', "")
        .parse()
        .unwrap_or(-1)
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
}
