/// Return the one-hour count for an exact nonnegative cache split, or -1.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_claude_cache(short: i64, hour: i64, written: i64) -> i64 {
    if short < 0 || hour < 0 || written < 0 {
        return -1;
    }
    match short.checked_add(hour) {
        Some(total) if total == written => hour,
        _ => -1,
    }
}

#[cfg(test)]
mod tests {
    use super::ccc_claude_cache;

    #[test]
    fn accepts_exact_nonnegative_splits() {
        for (short, hour, written, expected) in [
            (0, 0, 0, 0),
            (7, 0, 7, 0),
            (0, 7, 7, 7),
            (5, 2, 7, 2),
            (i64::MAX, 0, i64::MAX, 0),
            (0, i64::MAX, i64::MAX, i64::MAX),
            (i64::MAX - 1, 1, i64::MAX, 1),
        ] {
            assert_eq!(ccc_claude_cache(short, hour, written), expected);
        }
    }

    #[test]
    fn rejects_negative_mismatched_and_overflowing_splits() {
        for (short, hour, written) in [
            (-1, 2, 1),
            (2, -1, 1),
            (0, 0, -1),
            (i64::MIN, 0, 0),
            (0, i64::MIN, 0),
            (0, 0, i64::MIN),
            (5, 2, 6),
            (5, 2, 8),
            (i64::MAX, 1, i64::MAX),
            (1, i64::MAX, i64::MAX),
            (i64::MAX, i64::MAX, i64::MAX),
            (i64::MAX, 1, i64::MIN),
        ] {
            assert_eq!(ccc_claude_cache(short, hour, written), -1);
        }
    }
}
