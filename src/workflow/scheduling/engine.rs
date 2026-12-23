#[path = "journal.rs"]
mod journal;

#[path = "driver.rs"]
mod driver;

#[cfg(test)]
#[path = "driver_tests.rs"]
mod driver_tests;

#[cfg(test)]
#[path = "engine_tests.rs"]
mod engine_tests;

#[derive(Clone, Copy, Debug)]
struct Execution {
    n: i64,
    lo: i64,
    hi: i64,
    done: i64,
    busy: i64,
    limit: u32,
    failed: bool,
    cancelled: bool,
    interrupted: bool,
}

impl Execution {
    fn new(n: i64, lo: i64, hi: i64, accepted: i64, limit: i64) -> Option<Self> {
        if !(1..=8).contains(&n) || !(2..=3).contains(&limit) {
            return None;
        }
        let lanes = (1_i64 << n as u32) - 1;
        if accepted < 0 || accepted & !lanes != 0 {
            return None;
        }
        let state = Self {
            n,
            lo,
            hi,
            done: accepted,
            busy: 0,
            limit: limit as u32,
            failed: false,
            cancelled: false,
            interrupted: false,
        };
        state.next()?;
        Some(state)
    }

    fn next(&self) -> Option<i64> {
        let ready = crate::planning::ccc_ready(self.n, self.lo, self.hi, self.done, self.busy);
        if ready < 0 {
            return None;
        }
        if self.failed
            || self.interrupted
            || self.cancelled
            || self.busy.count_ones() >= self.limit
            || ready == 0
        {
            Some(0)
        } else {
            Some(i64::from(ready.trailing_zeros()) + 1)
        }
    }

    fn apply(&mut self, event: u8) -> Option<()> {
        match event {
            1..=8 => {
                if i64::from(event) != self.next()? {
                    return None;
                }
                self.busy |= 1_i64 << u32::from(event - 1);
            }
            17..=24 | 33..=40 => {
                let success = event < 32;
                let lane = if success { event - 16 } else { event - 32 };
                let bit = 1_i64 << u32::from(lane - 1);
                if self.busy & bit == 0 {
                    return None;
                }
                self.busy &= !bit;
                if success {
                    self.done |= bit;
                } else {
                    self.failed = true;
                }
            }
            48 if !self.cancelled => self.cancelled = true,
            49 if !self.interrupted => self.interrupted = true,
            _ => return None,
        }
        Some(())
    }

    fn encoded(&self) -> Option<i64> {
        let next = self.next()?;
        let status = if self.failed {
            2_i64
        } else if self.interrupted {
            4
        } else if self.cancelled {
            3
        } else if self.done == (1_i64 << self.n as u32) - 1 {
            1
        } else if self.busy == 0 && next == 0 {
            5
        } else {
            0
        };
        Some(self.done | (self.busy << 8) | (next << 16) | (status << 20))
    }
}

fn restore(fields: [i64; 5], events: &[u8]) -> Option<Execution> {
    let [n, lo, hi, accepted, limit] = fields;
    let mut state = Execution::new(n, lo, hi, accepted, limit)?;
    for &event in events {
        state.apply(event)?;
    }
    Some(state)
}

pub(crate) fn replay(
    n: i64,
    lo: i64,
    hi: i64,
    accepted: i64,
    limit: i64,
    events: &[u8],
) -> Option<i64> {
    restore([n, lo, hi, accepted, limit], events)?.encoded()
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_queue_replay(
    n: i64,
    lo: i64,
    hi: i64,
    accepted: i64,
    limit: i64,
    first: i64,
    second: i64,
    third: i64,
) -> i64 {
    let mut bytes = [0_u8; 24];
    for (index, word) in [first, second, third].into_iter().enumerate() {
        let start = index * 8;
        bytes[start..start + 8].copy_from_slice(&word.to_le_bytes());
    }
    let length = bytes
        .iter()
        .position(|&event| event == 0)
        .unwrap_or(bytes.len());
    if bytes[length..].iter().any(|&event| event != 0) {
        return -1;
    }
    replay(n, lo, hi, accepted, limit, &bytes[..length]).unwrap_or(-1)
}

#[cfg(test)]
mod abi_tests {
    use super::{ccc_queue_replay, replay};

    fn packed(args: [i64; 5], events: &[u8]) -> i64 {
        let mut bytes = [0_u8; 24];
        bytes[..events.len()].copy_from_slice(events);
        let first = i64::from_le_bytes(bytes[..8].try_into().unwrap());
        let second = i64::from_le_bytes(bytes[8..16].try_into().unwrap());
        let third = i64::from_le_bytes(bytes[16..].try_into().unwrap());
        let [n, lo, hi, accepted, limit] = args;
        ccc_queue_replay(n, lo, hi, accepted, limit, first, second, third)
    }

    #[test]
    fn abi_decodes_little_endian_events_across_both_word_boundaries() {
        let events = [
            1, 17, 2, 18, 3, 19, 4, 20, 5, 21, 6, 22, 7, 23, 8, 24, 48, 49,
        ];
        for limit in [2, 3] {
            for length in [0, 1, 7, 8, 9, 15, 16, 17, 18] {
                let prefix = &events[..length];
                let expected = replay(8, 0, 0, 0, limit, prefix).unwrap();
                assert_eq!(packed([8, 0, 0, 0, limit], prefix), expected);
            }
        }
        assert_eq!(
            ccc_queue_replay(
                8,
                0,
                0,
                0,
                2,
                0x1404_1303_1202_1101,
                0x1808_1707_1606_1505,
                0x3130,
            ),
            255 | (4 << 20)
        );
    }

    #[test]
    fn abi_rejects_nonzero_bytes_after_padding_in_any_word() {
        for (first, second, third) in [
            (1 << 8, 0, 0),
            (1, 17, 0),
            (0, 1 << 56, 0),
            (0, 0, 49),
            (0, 0, i64::MIN),
        ] {
            assert_eq!(ccc_queue_replay(8, 0, 0, 0, 2, first, second, third), -1);
        }
    }

    #[test]
    fn abi_rejects_invalid_arguments_consistently_with_replay() {
        let mut cases = Vec::new();
        for invalid in [i64::MIN, -1, 0, 9, i64::MAX] {
            cases.push([invalid, 0, 0, 0, 2]);
        }
        for invalid in [i64::MIN, -1, 0, 1, 4, i64::MAX] {
            cases.push([8, 0, 0, 0, invalid]);
        }
        for invalid in [i64::MIN, -1, 1_i64 << 32, i64::MAX] {
            cases.push([8, invalid, 0, 0, 2]);
            cases.push([8, 0, invalid, 0, 2]);
        }
        for n in 1..=8 {
            cases.push([n, 0, 0, -1, 2]);
            cases.push([n, 0, 0, 1 << n, 2]);
        }
        cases.extend([[1, 2, 0, 0, 2], [1, 0x0100, 0, 0, 2], [4, 0, 1, 0, 2]]);
        for args in cases {
            let [n, lo, hi, accepted, limit] = args;
            assert_eq!(replay(n, lo, hi, accepted, limit, &[]), None);
            assert_eq!(packed(args, &[]), -1);
        }
    }

    #[test]
    fn abi_preserves_replay_rejections_including_a_full_unpadded_buffer() {
        for events in [&[1, 1][..], &[17], &[48, 48], &[49, 49], &[48; 24]] {
            assert_eq!(replay(8, 0, 0, 0, 2, events), None);
            assert_eq!(packed([8, 0, 0, 0, 2], events), -1);
        }
    }
}
