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

#[cfg(test)]
mod tests {
    use super::input;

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
}
