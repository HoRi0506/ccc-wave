/// Validated predecessor rows for one through eight lanes.
/// Self edges and cycles are retained so callers can choose their cycle result.
pub(crate) struct LaneGraph {
    lanes: u8,
    independent: bool,
    predecessors: [u8; 8],
}

impl LaneGraph {
    /// Decodes unsigned words and rejects references or padding outside `n`.
    #[inline]
    pub(crate) fn decode(n: i64, lo: i64, hi: i64) -> Option<Self> {
        let count = u32::try_from(n).ok()?;
        if !(1..=8).contains(&count) {
            return None;
        }
        let lo = u32::try_from(lo).ok()?;
        let hi = u32::try_from(hi).ok()?;
        let lanes = u8::MAX >> (8 - count);
        let rows = u64::from(lo) | (u64::from(hi) << 32);
        // Repeat the lane mask in every row, then keep only the first `n` rows.
        let used_rows = u64::MAX >> (64 - 8 * count);
        let allowed = (u64::from(lanes) * 0x0101_0101_0101_0101) & used_rows;
        if rows & !allowed != 0 {
            return None;
        }
        Some(Self {
            lanes,
            independent: rows == 0,
            predecessors: rows.to_le_bytes(),
        })
    }

    pub(crate) fn lanes(&self) -> u8 {
        self.lanes
    }

    pub(crate) fn checked_mask(&self, value: i64) -> Option<u8> {
        let mask = u8::try_from(value).ok()?;
        (mask & !self.lanes == 0).then_some(mask)
    }

    /// Returns the full available frontier; completion and activity may overlap.
    #[inline]
    pub(crate) fn ready(&self, done: u8, busy: u8) -> u8 {
        let available = self.lanes & !(done | busy);
        if self.independent {
            return available;
        }
        // Fixed-size scan without data-dependent branches; unused rows are zero.
        let mut blocked = 0_u8;
        for (lane, &mask) in self.predecessors.iter().enumerate() {
            blocked |= u8::from(mask & !done != 0) << lane;
        }
        available & !blocked
    }

    /// Returns the zero-based lowest unfinished lane whose predecessors are done.
    #[inline]
    pub(crate) fn lowest_ready(&self, done: u8) -> Option<usize> {
        let available = self.lanes & !done;
        if self.independent {
            return (available != 0).then(|| available.trailing_zeros() as usize);
        }
        for (lane, &mask) in self.predecessors.iter().enumerate() {
            if available & (1_u8 << lane) != 0 && mask & !done == 0 {
                return Some(lane);
            }
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::LaneGraph;
    use crate::planning::ccc_ready;
    use crate::planning::stage_plan::ccc_stage_plan;

    fn oracle_ready(predecessors: &[u8; 8], count: usize, done: u8, busy: u8) -> u8 {
        let mut ready = 0;
        for (lane, &mask) in predecessors.iter().enumerate().take(count) {
            if (done | busy) & (1_u8 << lane) != 0 {
                continue;
            }
            let mut satisfied = true;
            for dependency in 0..count {
                if mask & (1_u8 << dependency) != 0 && done & (1_u8 << dependency) == 0 {
                    satisfied = false;
                }
            }
            if satisfied {
                ready |= 1_u8 << lane;
            }
        }
        ready
    }

    // Synchronous longest-path relaxation is independent of frontier scheduling.
    fn oracle_stages(predecessors: &[u8; 8], count: usize) -> i64 {
        let mut stages = [1_i64; 8];
        for pass in 0..count {
            let previous = stages;
            for (lane, &mask) in predecessors.iter().enumerate().take(count) {
                for (dependency, &level) in previous.iter().enumerate().take(count) {
                    if mask & (1_u8 << dependency) != 0 {
                        stages[lane] = stages[lane].max(level + 1);
                    }
                }
            }
            if stages == previous {
                break;
            }
            if pass + 1 == count {
                return -2;
            }
        }
        stages
            .iter()
            .enumerate()
            .take(count)
            .fold(0, |plan, (lane, &stage)| plan | (stage << (4 * lane)))
    }

    #[test]
    fn lowest_ready_skips_blocked_and_finished_lanes() {
        for (n, lo, hi, done, expected) in [
            // Lane 0 waits for lane 2, so it is reconsidered only after lane 2.
            (4, 0x04, 0, 0, Some(1)),
            (4, 0x04, 0, 0b0010, Some(2)),
            (4, 0x04, 0, 0b0110, Some(0)),
            (4, 0x04, 0, 0b0111, Some(3)),
            (4, 0x04, 0, 0b1111, None),
            // Every earlier lane waits for the last one.
            (8, 0x8080_8080, 0x0080_8080, 0, Some(7)),
            (8, 0x8080_8080, 0x0080_8080, 0x80, Some(0)),
            // A self edge never becomes ready.
            (3, 0x01, 0, 0b110, None),
            // Independent lanes.
            (3, 0, 0, 0b001, Some(1)),
            (3, 0, 0, 0b111, None),
        ] {
            let graph = LaneGraph::decode(n, lo, hi).unwrap();
            assert_eq!(graph.lowest_ready(done), expected);
        }
    }

    #[test]
    fn exhaustive_small_matrices_match_readiness_and_stage_oracles() {
        for count in 1..=3_u32 {
            let limit = (1_u32 << count) - 1;
            for matrix in 0..(1_u32 << (count * count)) {
                let mut predecessors = [0_u8; 8];
                for (lane, mask) in predecessors.iter_mut().enumerate().take(count as usize) {
                    *mask = ((matrix >> (lane as u32 * count)) & limit) as u8;
                }
                let lo = i64::from(u32::from_le_bytes([
                    predecessors[0],
                    predecessors[1],
                    predecessors[2],
                    predecessors[3],
                ]));
                let graph = LaneGraph::decode(i64::from(count), lo, 0).unwrap();
                for done in 0..=limit as u8 {
                    let idle = oracle_ready(&predecessors, count as usize, done, 0);
                    let lowest = (0..count as usize).find(|&lane| idle & (1_u8 << lane) != 0);
                    assert_eq!(graph.lowest_ready(done), lowest);
                    for busy in 0..=limit as u8 {
                        let expected = oracle_ready(&predecessors, count as usize, done, busy);
                        assert_eq!(graph.ready(done, busy), expected);
                        assert_eq!(
                            ccc_ready(i64::from(count), lo, 0, i64::from(done), i64::from(busy)),
                            i64::from(expected)
                        );
                    }
                }
                assert_eq!(
                    ccc_stage_plan(i64::from(count), lo, 0),
                    oracle_stages(&predecessors, count as usize)
                );
            }
        }
    }
}
