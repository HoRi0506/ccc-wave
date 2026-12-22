#[cfg(test)]
use super::ccc_dispatch_state;

const RETRY_SHIFT: i64 = 32;
const CHECKPOINT_SHIFT: i64 = 35;
const END_SHIFT: i64 = 43;
const DISPATCH_FIELDS: i64 = dispatch_fields();

/// Return every dispatch and end decision packed into one non-negative integer.
///
/// Bits 0..=31 hold sixteen two-bit submit gate results without retry, by flags.
/// Bits 32..=34 hold the submit gate result for a denied slot with retry, the only
/// flags value for which retry changes the result.
/// Bits 35..=42 hold four two-bit blocked checkpoint results, by flags.
/// Bits 43..=58 hold eight two-bit `ccc_end` results, indexed by
/// `error + 2 * stopped + 4 * unresolved`. Higher bits are zero.
/// ABI 111 packs to 0x076F6564EDEDEDEC, with end field 0xEDEC.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_dispatch_rules() -> i64 {
    let end = pack_pairs(8, end_rule);
    DISPATCH_FIELDS | (end << END_SHIFT)
}

const fn dispatch_fields() -> i64 {
    let mut bits = 0;
    let mut flags = 0;
    while flags < 16 {
        bits |= super::submit_gate(flags, 0) << (2 * flags);
        flags += 1;
    }
    bits |= super::submit_gate(8, 1) << RETRY_SHIFT;
    flags = 0;
    while flags < 4 {
        bits |= super::blocked_checkpoint(flags) << (CHECKPOINT_SHIFT + 2 * flags);
        flags += 1;
    }
    bits
}

/// Pack `count` results low first; `rule` must return 0..=3 for every index.
fn pack_pairs(count: i64, rule: fn(i64) -> i64) -> i64 {
    let mut bits = 0;
    for index in 0..count {
        bits |= rule(index) << (2 * index);
    }
    bits
}

fn end_rule(index: i64) -> i64 {
    super::super::super::ccc_end(index & 1, (index >> 1) & 1, (index >> 2) & 1)
}

#[cfg(test)]
mod tests {
    use super::{ccc_dispatch_rules, ccc_dispatch_state};

    // Literal expectations, independent of the scalar functions.
    const SUBMIT: [i64; 16] = [0, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3, 1, 3, 2, 3];
    const CHECKPOINT: [i64; 4] = [0, 3, 2, 2];
    const END: [i64; 8] = [0, 3, 2, 3, 1, 3, 2, 3];

    fn pair(start: i64, index: i64) -> i64 {
        (ccc_dispatch_rules() >> (start + 2 * index)) & 3
    }

    fn slot_retry() -> i64 {
        (ccc_dispatch_rules() >> 32) & 7
    }

    #[test]
    fn fields_match_literal_tables() {
        for (flags, expected) in (0_i64..).zip(SUBMIT) {
            assert_eq!(pair(0, flags), expected, "submit {flags}");
        }
        assert_eq!(slot_retry(), 4);
        for (flags, expected) in (0_i64..).zip(CHECKPOINT) {
            assert_eq!(pair(35, flags), expected, "checkpoint {flags}");
        }
        for (index, expected) in (0_i64..).zip(END) {
            assert_eq!(pair(43, index), expected, "end {index}");
        }
    }

    #[test]
    fn submit_fields_match_scalar_for_both_retries() {
        for retry in 0..=1 {
            for flags in 0..=15 {
                let actual = if retry == 1 && flags == 8 {
                    slot_retry()
                } else {
                    pair(0, flags)
                };
                let expected = ccc_dispatch_state(0, flags, retry);
                assert_eq!(actual, expected, "flags {flags}, retry {retry}");
            }
        }
    }

    #[test]
    fn checkpoint_fields_match_scalar_for_both_retries() {
        for retry in 0..=1 {
            for flags in 0..=3 {
                let actual = pair(35, flags);
                let expected = ccc_dispatch_state(1, flags, retry);
                assert_eq!(actual, expected, "flags {flags}, retry {retry}");
            }
        }
    }

    #[test]
    fn end_fields_match_scalar() {
        for error in 0..=1 {
            for stopped in 0..=1 {
                for unresolved in 0..=1 {
                    let index = error + 2 * stopped + 4 * unresolved;
                    let actual = pair(43, index);
                    let expected = super::super::super::super::ccc_end(error, stopped, unresolved);
                    assert_eq!(actual, expected, "index {index}");
                }
            }
        }
    }

    #[test]
    fn no_high_bits_are_set() {
        // The arithmetic shift also exposes a negative result.
        assert_eq!(ccc_dispatch_rules() >> 59, 0);
    }
}
