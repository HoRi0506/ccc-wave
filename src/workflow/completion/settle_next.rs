use crate::planning::queue_transitions::queue_engine::resident;

/// Settle a successful batch and pick the next lanes to dispatch.
///
/// `word` is `busy | (finished << 8)`, with `busy` taken before the batch finished.
/// The low 24 bits hold the settlement and the next 16 bits hold the dispatch pair.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_settle_next(n: i64, lo: i64, hi: i64, done: i64, word: i64) -> i64 {
    if !(0..=0xffff).contains(&word) {
        resident::invalidate();
        return -1;
    }
    let finished = word >> 8;
    let Some(state) =
        resident::resume(n, lo, hi, done, word & 0xff).and_then(|state| state.complete(finished))
    else {
        return -1;
    };
    let settled = super::settle::ccc_settle(finished, 0, 0);
    if settled < 0 {
        return -1;
    }
    settled | (resident::dispatch(state) << 24)
}

#[cfg(test)]
mod resident_tests {
    use super::{ccc_settle_next, resident};

    #[test]
    fn malformed_and_failed_settlements_invalidate_resident_state() {
        for (done, word) in [
            (0, -1),
            (0, 0x1_0000),
            (0, 0),
            (0, 0x0100),
            (0, 0x0403),
            (1, 0x0101),
            (0, 0x0107),
        ] {
            let state = resident::resume(4, 0, 0, 0, 0).expect("valid dispatch input");
            resident::dispatch(state);
            assert!(resident::has_cached_state());
            assert_eq!(ccc_settle_next(4, 0, 0, done, word), -1);
            assert!(!resident::has_cached_state());
        }
    }

    #[test]
    fn successful_settlement_keeps_updated_resident_state() {
        let state = resident::resume(3, 0, 0, 0, 0).expect("valid dispatch input");
        resident::dispatch(state);
        assert!(resident::has_cached_state());
        // Lane 1 finishes while lane 2 runs, so lane 3 is dispatched.
        assert!(ccc_settle_next(3, 0, 0, 0, 0x0103) >= 0);
        assert!(resident::has_cached_state());
    }

    #[test]
    fn terminal_settlement_clears_resident_state() {
        let state = resident::resume(1, 0, 0, 0, 0).expect("valid dispatch input");
        resident::dispatch(state);
        assert!(resident::has_cached_state());
        assert_eq!(
            ccc_settle_next(1, 0, 0, 0, 0x0101),
            super::super::settle::ccc_settle(1, 0, 0)
        );
        assert!(!resident::has_cached_state());
    }
}

#[cfg(test)]
mod tests {
    use super::super::settle::ccc_settle;
    use super::ccc_settle_next;

    const LOW: i64 = (1 << 24) - 1;

    fn pack(rows: [i64; 8]) -> (i64, i64) {
        let mut words = [0_i64; 2];
        for (lane, row) in rows.into_iter().enumerate() {
            words[lane / 4] |= row << (8 * (lane % 4));
        }
        (words[0], words[1])
    }

    fn expected_pair(n: usize, rows: [i64; 8], done: i64, busy: i64) -> i64 {
        let mut ready = 0_i64;
        let mut picks = Vec::new();
        for (lane, row) in rows.into_iter().enumerate().take(n) {
            let waiting = ((done | busy) >> lane) & 1 == 0;
            let met = (0..n).all(|dep| (row >> dep) & 1 == 0 || (done >> dep) & 1 == 1);
            if waiting && met {
                ready |= 1_i64 << lane;
                picks.push(lane as i64 + 1);
            }
        }
        picks.truncate(2 - busy.count_ones() as usize);
        let first = picks.first().copied().unwrap_or(0);
        let second = picks.get(1).copied().unwrap_or(0);
        (ready << 8) | (second << 4) | first
    }

    fn valid_words(n: usize, done: i64) -> Vec<i64> {
        let mut words = Vec::new();
        for a in 0..n {
            for b in a..n {
                let (left, right) = (1_i64 << a, 1_i64 << b);
                let busy = left | right;
                if busy & done == 0 {
                    for finished in [left, right, busy] {
                        words.push(busy | (finished << 8));
                    }
                }
            }
        }
        words
    }

    #[test]
    fn known_transitions_settle_and_dispatch() {
        // Lane 1 of two independent lanes finishes: lane 2 is next.
        let settled = ccc_settle(1, 0, 0);
        assert_eq!(ccc_settle_next(2, 0, 0, 0, 0x0101), settled | (0x202 << 24));
        // Lanes 2 and 3 depend on lane 1: both unlock.
        let result = ccc_settle_next(3, 0x010100, 0, 0, 0x0101);
        assert_eq!(result, settled | (0x632 << 24));
        // Lane 2 keeps running, so only one slot is free.
        let result = ccc_settle_next(4, 0, 0, 0, 0x0103);
        assert_eq!(result, settled | (0xc03 << 24));
        // The last lane finishes: nothing remains.
        assert_eq!(ccc_settle_next(1, 0, 0, 0, 0x0101), settled);
    }

    #[test]
    fn independent_and_dependent_dags_match_the_reference() {
        let shapes: [fn(usize) -> i64; 4] = [
            |_| 0,
            |lane| (1_i64 << lane) >> 1,
            |lane| i64::from(lane > 0),
            |lane| (1_i64 << lane) - 1,
        ];
        for n in 1..=8_usize {
            for (index, shape) in shapes.into_iter().enumerate() {
                let rows = std::array::from_fn(|lane| if lane < n { shape(lane) } else { 0 });
                let (lo, hi) = pack(rows);
                for done in 0..(1_i64 << n) {
                    for word in valid_words(n, done) {
                        let (busy, finished) = (word & 0xff, word >> 8);
                        let result = ccc_settle_next(n as i64, lo, hi, done, word);
                        let context = format!("n {n}, shape {index}, done {done}, word {word}");
                        assert!(result >= 0, "{context}");
                        assert_eq!(result & LOW, ccc_settle(finished, 0, 0), "{context}");
                        let pair = expected_pair(n, rows, done | finished, busy & !finished);
                        assert_eq!(result >> 24, pair, "{context}");
                    }
                }
            }
        }
    }

    #[test]
    fn every_word_is_accepted_only_when_its_masks_are_valid() {
        for done in 0..8 {
            let valid = valid_words(3, done);
            for word in 0..=0xffff {
                let result = ccc_settle_next(3, 0, 0, done, word);
                if valid.contains(&word) {
                    assert!(result >= 0, "done {done}, word {word}");
                } else {
                    assert_eq!(result, -1, "done {done}, word {word}");
                }
            }
        }
    }

    #[test]
    fn extreme_arguments_are_rejected() {
        for n in [i64::MIN, -1, 0, 9, i64::MAX] {
            assert_eq!(ccc_settle_next(n, 0, 0, 0, 0x0101), -1);
        }
        for row in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert_eq!(ccc_settle_next(8, row, 0, 0, 0x0101), -1);
            assert_eq!(ccc_settle_next(8, 0, row, 0, 0x0101), -1);
        }
        for word in [i64::MIN, -1, 0x1_0000, 0x1_0101, i64::MAX] {
            assert_eq!(ccc_settle_next(8, 0, 0, 0, word), -1);
        }
        for n in 1..=8 {
            for done in [i64::MIN, -1, 1_i64 << n, i64::MAX] {
                assert_eq!(ccc_settle_next(n, 0, 0, done, 0x0101), -1);
            }
        }
    }

    #[test]
    fn dependency_rows_outside_the_lanes_are_rejected() {
        assert_eq!(ccc_settle_next(2, 0x04, 0, 0, 0x0101), -1);
        assert_eq!(ccc_settle_next(2, 0x010000, 0, 0, 0x0101), -1);
        assert_eq!(ccc_settle_next(4, 0, 1, 0, 0x0101), -1);
    }
}
