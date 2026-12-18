const MAX_COUNT: i64 = 1_000_000_000_000;
const MISSING_WRITE: i64 = -2;

pub fn cache(input: i64, cached: i64, written: i64) -> i64 {
    if !(0..=MAX_COUNT).contains(&input)
        || !(0..=input).contains(&cached)
        || (written != MISSING_WRITE && !(0..=input - cached).contains(&written))
    {
        return -1;
    }
    if input == 0 {
        0
    } else if cached > 0 {
        1
    } else if written == MISSING_WRITE {
        2
    } else if written > 0 {
        3
    } else {
        4
    }
}

#[repr(C)]
pub struct CacheDetail {
    pub state: i64,
    pub uncached: i64,
    pub fresh: i64,
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_cache_detail(input: i64, cached: i64, written: i64) -> CacheDetail {
    let state = cache(input, cached, written);
    if state == -1 {
        return CacheDetail {
            state: -1,
            uncached: -1,
            fresh: -1,
        };
    }
    let uncached = input - cached;
    CacheDetail {
        state,
        uncached,
        fresh: if written == MISSING_WRITE {
            MISSING_WRITE
        } else {
            uncached - written
        },
    }
}

pub fn state(mask: i64) -> i64 {
    if !(1..=7).contains(&mask) {
        -1
    } else if mask & 4 != 0 {
        4
    } else if mask & 2 != 0 {
        2
    } else {
        1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cache_categories_and_precedence() {
        assert_eq!(cache(0, 0, 0), 0);
        assert_eq!(cache(0, 0, -2), 0);
        assert_eq!(cache(10, 1, -2), 1);
        assert_eq!(cache(10, 1, 0), 1);
        assert_eq!(cache(10, 1, 9), 1);
        assert_eq!(cache(10, 0, -2), 2);
        assert_eq!(cache(10, 0, 10), 3);
        assert_eq!(cache(10, 0, 0), 4);
        assert_eq!(cache(MAX_COUNT, MAX_COUNT, 0), 1);
        assert_eq!(cache(MAX_COUNT, 0, MAX_COUNT), 3);
    }

    #[test]
    fn cache_detail_reports_counts_and_missing_writes() {
        for (input, cached, written, state, uncached, fresh) in [
            (0, 0, 0, 0, 0, 0),
            (0, 0, MISSING_WRITE, 0, 0, MISSING_WRITE),
            (10, 1, MISSING_WRITE, 1, 9, MISSING_WRITE),
            (10, 1, 0, 1, 9, 9),
            (10, 1, 9, 1, 9, 0),
            (10, 0, MISSING_WRITE, 2, 10, MISSING_WRITE),
            (10, 0, 10, 3, 10, 0),
            (10, 0, 0, 4, 10, 10),
            (MAX_COUNT, MAX_COUNT, 0, 1, 0, 0),
            (MAX_COUNT, 0, MAX_COUNT, 3, MAX_COUNT, 0),
            (MAX_COUNT, 0, MISSING_WRITE, 2, MAX_COUNT, MISSING_WRITE),
        ] {
            let detail = ccc_cache_detail(input, cached, written);
            assert_eq!(
                (detail.state, detail.uncached, detail.fresh),
                (state, uncached, fresh)
            );
        }
    }

    #[test]
    fn cache_rejects_invalid_counts_before_classifying() {
        for (input, cached, written) in [
            (-1, 0, 0),
            (MAX_COUNT + 1, 0, 0),
            (i64::MIN, 0, 0),
            (i64::MAX, 0, 0),
            (10, -1, 0),
            (10, 11, 0),
            (10, i64::MIN, 0),
            (10, i64::MAX, 0),
            (10, 0, -1),
            (10, 0, -3),
            (10, 0, i64::MIN),
            (10, 1, 10),
            (0, 0, 1),
            (0, 1, -2),
            (10, 1, i64::MAX),
        ] {
            assert_eq!(cache(input, cached, written), -1);
            let detail = ccc_cache_detail(input, cached, written);
            assert_eq!((detail.state, detail.uncached, detail.fresh), (-1, -1, -1));
        }
    }

    #[test]
    fn state_uses_highest_set_bit_and_rejects_other_masks() {
        for (mask, expected) in [(1, 1), (2, 2), (3, 2), (4, 4), (5, 4), (6, 4), (7, 4)] {
            assert_eq!(state(mask), expected);
        }
        for mask in [i64::MIN, -1, 0, 8, 9, i64::MAX] {
            assert_eq!(state(mask), -1);
        }
    }
}
