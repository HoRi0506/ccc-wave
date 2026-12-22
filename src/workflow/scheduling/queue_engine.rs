#[path = "resident.rs"]
pub(crate) mod resident;

/// Validated graph and lane masks with a dispatch capacity of two.
///
/// Completion overlap and larger running masks remain valid for dispatch queries.
/// Completion transitions enforce the stricter successful-batch invariants.
#[derive(Clone, Copy)]
pub(crate) struct QueueState {
    n: i64,
    lo: i64,
    hi: i64,
    done: i64,
    running: i64,
    ready: i64,
}

impl QueueState {
    pub(crate) fn new(n: i64, lo: i64, hi: i64, done: i64, running: i64) -> Option<Self> {
        let ready = crate::planning::ccc_ready(n, lo, hi, done, running);
        if ready < 0 {
            return None;
        }
        Some(Self {
            n,
            lo,
            hi,
            done,
            running,
            ready,
        })
    }

    pub(crate) fn complete(mut self, finished: i64) -> Option<Self> {
        if self.running & self.done != 0
            || !(1..=2).contains(&self.running.count_ones())
            || finished <= 0
            || finished & !self.running != 0
        {
            return None;
        }
        self.done |= finished;
        self.running ^= finished;
        // Completion preserves done | running, and readiness is monotonic.
        // Only previously blocked waiting lanes can become newly ready.
        let lanes = (1_i64 << self.n) - 1;
        let mut blocked = lanes & !(self.done | self.running | self.ready);
        while blocked != 0 {
            let lane = blocked.trailing_zeros();
            let rows = if lane < 4 { self.lo } else { self.hi };
            let dependencies = (rows >> (8 * (lane % 4))) & 0xff;
            if dependencies & !self.done == 0 {
                self.ready |= 1_i64 << lane;
            }
            blocked &= blocked - 1;
        }
        Some(self)
    }

    pub(crate) fn dispatch_pair(&self) -> i64 {
        let slots = 2_u32.saturating_sub(self.running.count_ones());
        let mut remaining = self.ready;
        let mut picks = [0_i64; 2];
        for pick in picks.iter_mut().take(slots as usize) {
            if remaining == 0 {
                break;
            }
            *pick = i64::from(remaining.trailing_zeros()) + 1;
            remaining &= remaining - 1;
        }
        (self.ready << 8) | (picks[1] << 4) | picks[0]
    }
}

#[cfg(test)]
mod tests {
    use super::QueueState;

    fn pack(rows: [i64; 8]) -> (i64, i64) {
        let mut words = [0_i64; 2];
        for (lane, row) in rows.into_iter().enumerate() {
            words[lane / 4] |= row << (8 * (lane % 4));
        }
        (words[0], words[1])
    }

    fn reference_pair(n: usize, rows: [i64; 8], done: i64, running: i64) -> i64 {
        let mut ready = 0_i64;
        let mut picks = Vec::new();
        for (lane, row) in rows.into_iter().enumerate().take(n) {
            let bit = 1_i64 << lane;
            if (done | running) & bit == 0 && row & !done == 0 {
                ready |= bit;
                picks.push(lane as i64 + 1);
            }
        }
        picks.truncate(2_usize.saturating_sub(running.count_ones() as usize));
        let first = picks.first().copied().unwrap_or(0);
        let second = picks.get(1).copied().unwrap_or(0);
        (ready << 8) | (second << 4) | first
    }

    #[test]
    fn dispatch_matches_every_independent_done_and_running_mask() {
        for n in 1..=8 {
            let lanes = (1_i64 << n) - 1;
            for done in 0..=lanes {
                for running in 0..=lanes {
                    let state = QueueState::new(n, 0, 0, done, running).expect("valid masks");
                    assert_eq!(
                        state.dispatch_pair(),
                        reference_pair(n as usize, [0; 8], done, running),
                        "n={n} done={done} running={running}"
                    );
                }
            }
        }
    }

    #[test]
    fn completion_transitions_match_full_recompute_and_reference() {
        let shapes: [fn(usize) -> i64; 8] = [
            |_| 0,
            |lane| (1_i64 << lane) >> 1,
            |lane| i64::from(lane > 0),
            |lane| (1_i64 << lane) - 1,
            |lane| 1_i64 << lane,
            |lane| 1_i64 << ((lane + 1) % 8),
            |_| 0xff,
            |lane| 0xff ^ (1_i64 << lane),
        ];
        for n in 1..=8_usize {
            let lanes = (1_i64 << n) - 1;
            for (index, shape) in shapes.into_iter().enumerate() {
                let rows =
                    std::array::from_fn(|lane| if lane < n { shape(lane) & lanes } else { 0 });
                let (lo, hi) = pack(rows);
                for done in 0..=lanes {
                    for running in 1..=lanes {
                        if running & done != 0 || running.count_ones() > 2 {
                            continue;
                        }
                        let mut finished = running;
                        while finished != 0 {
                            let state = QueueState::new(n as i64, lo, hi, done, running)
                                .expect("valid graph and masks");
                            let next = state.complete(finished).expect("valid completion");
                            let recomputed = QueueState::new(
                                n as i64,
                                lo,
                                hi,
                                done | finished,
                                running & !finished,
                            )
                            .expect("valid completed graph and masks");
                            assert_eq!(next.done, done | finished);
                            assert_eq!(next.running, running & !finished);
                            assert_eq!((next.n, next.lo, next.hi), (n as i64, lo, hi));
                            assert_eq!(
                                (next.ready, next.dispatch_pair()),
                                (recomputed.ready, recomputed.dispatch_pair()),
                                "n={n} shape={index} done={done} running={running} finished={finished}"
                            );
                            assert_eq!(
                                next.dispatch_pair(),
                                reference_pair(n, rows, done | finished, running & !finished),
                                "n={n} shape={index} done={done} running={running} finished={finished}"
                            );
                            finished = (finished - 1) & running;
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn completion_rejects_exactly_the_invalid_batch_masks() {
        for done in 0..16_i64 {
            for running in 0..16_i64 {
                for finished in (0..=16).chain([i64::MIN, -1, i64::MAX]) {
                    let state = QueueState::new(4, 0, 0, done, running).expect("valid masks");
                    let valid = done & running == 0
                        && (1..=2).contains(&running.count_ones())
                        && finished > 0
                        && finished & !running == 0;
                    assert_eq!(
                        state.complete(finished).is_some(),
                        valid,
                        "done={done} running={running} finished={finished}"
                    );
                }
            }
        }
    }

    #[test]
    fn construction_propagates_graph_and_mask_validation() {
        for n in [i64::MIN, -1, 0, 9, i64::MAX] {
            assert!(QueueState::new(n, 0, 0, 0, 0).is_none());
        }
        for word in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert!(QueueState::new(8, word, 0, 0, 0).is_none());
            assert!(QueueState::new(8, 0, word, 0, 0).is_none());
        }
        for n in 1..=8 {
            for mask in [i64::MIN, -1, 1_i64 << n, i64::MAX] {
                assert!(QueueState::new(n, 0, 0, mask, 0).is_none());
                assert!(QueueState::new(n, 0, 0, 0, mask).is_none());
            }
        }
        assert!(QueueState::new(2, 0x04, 0, 0, 0).is_none());
        assert!(QueueState::new(2, 0x010000, 0, 0, 0).is_none());
        assert!(QueueState::new(4, 0, 1, 0, 0).is_none());
    }
}
