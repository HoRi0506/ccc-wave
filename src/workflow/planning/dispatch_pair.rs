/// Packs `ready mask << 8 | second << 4 | first`, or returns -1 for invalid input.
///
/// Picks are 1-based, lowest ready lane first, and limited to the free slots out of two.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_dispatch_pair(n: i64, lo: i64, hi: i64, done: i64, busy: i64) -> i64 {
    let picked = super::ccc_ready_pick(n, lo, hi, done, busy);
    if picked < 0 {
        return -1;
    }
    let mask = picked >> 4;
    let first = picked & 15;
    match busy.count_ones() {
        0 => (mask << 8) | (second_lane(mask) << 4) | first,
        1 => (mask << 8) | first,
        _ => mask << 8,
    }
}

fn second_lane(mask: i64) -> i64 {
    let rest = mask & (mask - 1);
    if rest == 0 {
        return 0;
    }
    i64::from(rest.trailing_zeros()) + 1
}

#[cfg(test)]
mod tests {
    use super::*;

    fn expected_pair(n: i64, ready: i64, busy: i64) -> i64 {
        let has = |mask: i64, lane: i64| (mask >> lane) & 1 == 1;
        let running = (0..n).filter(|&lane| has(busy, lane)).count();
        let mut picks = (1..=n)
            .filter(|&number| has(ready, number - 1))
            .take(2_usize.saturating_sub(running));
        let first = picks.next().unwrap_or(0);
        let second = picks.next().unwrap_or(0);
        ready * 256 + second * 16 + first
    }

    #[test]
    fn independent_tasks_cover_every_done_and_busy_combination() {
        for n in 1..=8 {
            let lanes = (1_i64 << n) - 1;
            for done in 0..=lanes {
                for busy in 0..=lanes {
                    let ready = lanes & !done & !busy;
                    assert_eq!(
                        ccc_dispatch_pair(n, 0, 0, done, busy),
                        expected_pair(n, ready, busy),
                        "n={n} done={done} busy={busy}"
                    );
                }
            }
        }
    }

    #[test]
    fn encoding_keeps_the_full_mask_while_slots_shrink() {
        assert_eq!(ccc_dispatch_pair(1, 0, 0, 0, 0), 0x101);
        assert_eq!(ccc_dispatch_pair(1, 0, 0, 1, 0), 0);
        assert_eq!(ccc_dispatch_pair(8, 0, 0, 0, 0), 0xff21);
        assert_eq!(ccc_dispatch_pair(8, 0, 0, 0, 1), 0xfe02);
        assert_eq!(ccc_dispatch_pair(8, 0, 0, 0, 3), 0xfc00);
        assert_eq!(ccc_dispatch_pair(8, 0, 0, 0, 7), 0xf800);
        assert_eq!(ccc_dispatch_pair(8, 0, 0, 0x7e, 0), 0x8181);
    }

    #[test]
    fn dependencies_gate_both_picks() {
        assert_eq!(ccc_dispatch_pair(2, 2, 0, 0, 0), 0x202);
        assert_eq!(ccc_dispatch_pair(3, 0x030000, 0, 0, 0), 0x321);
        assert_eq!(ccc_dispatch_pair(3, 0x030000, 0, 1, 0), 0x202);
        assert_eq!(ccc_dispatch_pair(3, 0x030000, 0, 1, 2), 0);
        assert_eq!(ccc_dispatch_pair(3, 0x030000, 0, 3, 0), 0x403);
        assert_eq!(ccc_dispatch_pair(4, 0x030000, 0, 0, 1), 0xa02);
        assert_eq!(ccc_dispatch_pair(4, 0x030000, 0, 0, 3), 0x800);
        assert_eq!(ccc_dispatch_pair(8, 0, 1 << 24, 0, 0), 0x7f21);
        assert_eq!(ccc_dispatch_pair(8, 0, 1 << 24, 1, 0), 0xfe32);
    }

    #[test]
    fn cycles_are_never_picked() {
        assert_eq!(ccc_dispatch_pair(1, 1, 0, 0, 0), 0);
        assert_eq!(ccc_dispatch_pair(2, 0x0102, 0, 0, 0), 0);
        assert_eq!(ccc_dispatch_pair(3, 0x0102, 0, 0, 0), 0x403);
        assert_eq!(ccc_dispatch_pair(4, 0x0102, 0, 0, 0), 0xc43);
    }

    #[test]
    fn invalid_sizes_words_and_masks_are_rejected() {
        for n in [i64::MIN, -1, 0, 9, i64::MAX] {
            assert_eq!(ccc_dispatch_pair(n, 0, 0, 0, 0), -1);
        }
        for word in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert_eq!(ccc_dispatch_pair(8, word, 0, 0, 0), -1);
            assert_eq!(ccc_dispatch_pair(8, 0, word, 0, 0), -1);
        }
        for n in 1..=8 {
            for invalid in [i64::MIN, -1, 1 << n, i64::MAX] {
                assert_eq!(ccc_dispatch_pair(n, 0, 0, invalid, 0), -1);
                assert_eq!(ccc_dispatch_pair(n, 0, 0, 0, invalid), -1);
            }
        }
    }

    #[test]
    fn dependency_padding_is_rejected_even_without_free_slots() {
        for busy in 0..=1 {
            assert_eq!(ccc_dispatch_pair(1, 2, 0, 0, busy), -1);
            assert_eq!(ccc_dispatch_pair(1, 0x0100, 0, 0, busy), -1);
        }
        for busy in [0, 1, 3, 15] {
            assert_eq!(ccc_dispatch_pair(4, 0, 1, 0, busy), -1);
            assert_eq!(ccc_dispatch_pair(4, 0x10, 0, 0, busy), -1);
        }
    }
}
