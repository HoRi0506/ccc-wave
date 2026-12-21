#[path = "event_summary.rs"]
mod event_summary;
#[path = "json/fork_json.rs"]
mod fork_json;
#[path = "json/jsonl_lines.rs"]
mod jsonl_lines;
#[path = "phase/message_phase.rs"]
mod message_phase;
#[path = "phase/phase_indices.rs"]
mod phase_indices;
#[path = "phase/phase_keep.rs"]
mod phase_keep;
#[path = "phase/phase_mask.rs"]
mod phase_mask;
#[path = "phase/phase_span.rs"]
mod phase_span;

#[repr(C)]
pub struct ForkCounts {
    pub input: i64,
    pub cached: i64,
    pub output: i64,
}

const FORK_JSON_FALLBACK: ForkCounts = ForkCounts {
    input: -1,
    cached: -1,
    output: -1,
};

/// Returns counts or three -1 values requiring replay of the entire original in Python.
/// The fallback never authoritatively identifies invalid input.
///
/// # Safety
/// For non-null pointers, accepted lengths, and non-overflowing address ranges,
/// `ptr` must reference `n` readable bytes in one allocation, without concurrent
/// mutation, for the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_fork_json(n: i64, ptr: *const u8) -> ForkCounts {
    if ptr.is_null() || !(1..=8_388_608).contains(&n) {
        return FORK_JSON_FALLBACK;
    }
    let Ok(len) = usize::try_from(n) else {
        return FORK_JSON_FALLBACK;
    };
    if len > isize::MAX as usize || ptr.addr().checked_add(len).is_none() {
        return FORK_JSON_FALLBACK;
    }
    // SAFETY: The caller guarantees the allocation and lifetime after these guards.
    let bytes = unsafe { std::slice::from_raw_parts(ptr, len) };
    fork_json::parse(bytes).unwrap_or(FORK_JSON_FALLBACK)
}

pub fn delta(
    parent_input: i64,
    parent_cached: i64,
    parent_output: i64,
    child_input: i64,
    child_cached: i64,
    child_output: i64,
    index: i64,
) -> i64 {
    if !(0..=2).contains(&index)
        || [
            parent_input,
            parent_cached,
            parent_output,
            child_input,
            child_cached,
            child_output,
        ]
        .iter()
        .any(|&count| count < 0)
        || parent_cached > parent_input
        || child_cached > child_input
    {
        return -1;
    }
    let (Some(input), Some(cached), Some(output)) = (
        child_input.checked_sub(parent_input),
        child_cached.checked_sub(parent_cached),
        child_output.checked_sub(parent_output),
    ) else {
        return -1;
    };
    if input <= 0 || output <= 0 || cached < 0 || cached > input {
        return -1;
    }
    match index {
        0 => input,
        1 => cached,
        2 => output,
        _ => -1,
    }
}

#[cfg(test)]
mod tests {
    use super::delta;

    fn at(counts: [i64; 6], index: i64) -> i64 {
        delta(
            counts[0], counts[1], counts[2], counts[3], counts[4], counts[5], index,
        )
    }

    fn assert_invalid(counts: [i64; 6]) {
        for index in 0..=2 {
            assert_eq!(at(counts, index), -1);
        }
    }

    #[test]
    fn returns_each_validated_delta() {
        for (index, expected) in [8, 2, 5].into_iter().enumerate() {
            assert_eq!(at([10, 4, 3, 18, 6, 8], index as i64), expected);
        }
        assert_eq!(at([10, 4, 3, 18, 4, 8], 1), 0);
    }

    #[test]
    fn rejects_negative_counts_and_invalid_indices() {
        for position in 0..6 {
            let mut counts = [10, 4, 3, 18, 6, 8];
            counts[position] = -1;
            assert_invalid(counts);
            counts[position] = i64::MIN;
            assert_invalid(counts);
        }
        for index in [i64::MIN, -1, 3, i64::MAX] {
            assert_eq!(at([10, 4, 3, 18, 6, 8], index), -1);
        }
    }

    #[test]
    fn rejects_invalid_totals_and_deltas_for_every_index() {
        for counts in [
            [10, 11, 3, 18, 12, 8],
            [10, 4, 3, 18, 19, 8],
            [10, 4, 3, 18, 3, 8],
            [10, 4, 3, 12, 7, 8],
            [10, 4, 3, 10, 4, 8],
            [10, 4, 3, 9, 4, 8],
            [10, 4, 3, 18, 6, 3],
            [10, 4, 3, 18, 6, 2],
        ] {
            assert_invalid(counts);
        }
    }

    #[test]
    fn handles_i64_max_without_overflow() {
        let max = i64::MAX;
        for index in 0..=2 {
            assert_eq!(at([0, 0, 0, max, max, max], index), max);
        }
        for (index, expected) in [2, 1, 4].into_iter().enumerate() {
            assert_eq!(
                at([max - 2, max - 3, max - 4, max, max - 2, max], index as i64),
                expected
            );
        }
        assert_invalid([max, max, max, 0, 0, 0]);
        assert_invalid([max, 0, 0, max, 0, max]);
        assert_invalid([0, 0, max, max, 0, max]);
        assert_invalid([max, max, 0, max, 0, max]);
    }
}
