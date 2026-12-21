use super::valid_flags;

/// Review: 0 none, 1 anchor, 2 other. Result: 0 skip, 1 unsent, 2 saved, 3 unknown.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_review_mode(review: i64, evidence: i64) -> i64 {
    if !(0..=2).contains(&review) || !valid_flags(&[evidence]) {
        return -1;
    }
    match (review, evidence) {
        (0, _) => 1,
        (1, 1) => 2,
        (1, _) => 3,
        _ => 0,
    }
}

/// Return 1 only when watch and watcher presence agree and the entry is removable.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_registration(
    watch_present: i64,
    watcher_present: i64,
    removable: i64,
) -> i64 {
    if !valid_flags(&[watch_present, watcher_present, removable]) {
        return -1;
    }
    i64::from(watch_present == watcher_present && removable == 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    const EDGES: [i64; 7] = [i64::MIN, -1, 0, 1, 2, 3, i64::MAX];

    #[test]
    fn review_mode_matches_the_full_table_and_rejects_every_edge() {
        let table = [
            ((0, 0), 1),
            ((0, 1), 1),
            ((1, 0), 3),
            ((1, 1), 2),
            ((2, 0), 0),
            ((2, 1), 0),
        ];
        let mut valid = 0;
        for review in EDGES {
            for evidence in EDGES {
                let row = table.iter().find(|(key, _)| *key == (review, evidence));
                valid += usize::from(row.is_some());
                let expected = row.map_or(-1, |&(_, result)| result);
                assert_eq!(
                    ccc_review_mode(review, evidence),
                    expected,
                    "review={review} evidence={evidence}"
                );
            }
        }
        assert_eq!(valid, table.len());
    }

    #[test]
    fn registration_matches_the_full_table_and_rejects_every_edge() {
        let table = [
            ((0, 0, 0), 0),
            ((0, 0, 1), 1),
            ((0, 1, 0), 0),
            ((0, 1, 1), 0),
            ((1, 0, 0), 0),
            ((1, 0, 1), 0),
            ((1, 1, 0), 0),
            ((1, 1, 1), 1),
        ];
        let mut valid = 0;
        for watch in EDGES {
            for watcher in EDGES {
                for removable in EDGES {
                    let key = (watch, watcher, removable);
                    let row = table.iter().find(|(flags, _)| *flags == key);
                    valid += usize::from(row.is_some());
                    let expected = row.map_or(-1, |&(_, result)| result);
                    assert_eq!(
                        ccc_registration(watch, watcher, removable),
                        expected,
                        "flags={key:?}"
                    );
                }
            }
        }
        assert_eq!(valid, table.len());
    }
}
