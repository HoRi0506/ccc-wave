//! Completed-reply body diagnostics from validated interior tag counts.

/// Classifies completed-body content after boundary and count validation.
pub(super) fn completed_diagnostic(invalid: bool, messages: u64) -> Option<i64> {
    if invalid {
        return Some(3);
    }
    match messages {
        0 => Some(4),
        1 => None,
        _ => Some(5),
    }
}

/// Classifies a completed reply body after the host validated its header.
///
/// `total` is the interior length (61..=8189, matching 64..=8192 events), and
/// `reasoning` and `messages` count the valid interior prefix that ends at the
/// first invalid tag. Returns -1 for out-of-range totals, negative counts or a
/// sum above `total`. Returns 3 when the scan stopped early, even with multiple
/// messages. Otherwise returns 4 for no messages or 5 for multiple messages.
/// Returns 0 for exactly one message because the host keeps its UUID path.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_reply_body(total: i64, reasoning: i64, messages: i64) -> i64 {
    if !(61..=8189).contains(&total) || reasoning < 0 || messages < 0 {
        return -1;
    }
    match reasoning.checked_add(messages) {
        Some(sum) if sum <= total => {
            completed_diagnostic(sum < total, messages as u64).unwrap_or(0)
        }
        _ => -1,
    }
}

#[cfg(test)]
#[path = "reply_patterns.rs"]
mod patterns;

#[cfg(test)]
#[path = "packing_rules.rs"]
mod packing_rules;

#[cfg(test)]
mod tests {
    use super::ccc_reply_body;

    #[test]
    fn rejects_out_of_range_totals() {
        for total in [i64::MIN, -1, 0, 60, 8190, i64::MAX] {
            assert_eq!(ccc_reply_body(total, 0, 0), -1);
            assert_eq!(ccc_reply_body(total, 61, 0), -1);
            assert_eq!(ccc_reply_body(total, 60, 1), -1);
        }
    }

    #[test]
    fn rejects_negative_or_excess_counts_without_overflow() {
        for total in [61, 8189] {
            for (reasoning, messages) in [
                (-1, 0),
                (0, -1),
                (-1, total + 1),
                (i64::MIN, i64::MIN),
                (i64::MIN, total),
                (total, i64::MIN),
                (i64::MAX, i64::MAX),
                (i64::MAX, 1),
                (1, i64::MAX),
                (total + 1, 0),
                (0, total + 1),
                (total, 1),
            ] {
                assert_eq!(ccc_reply_body(total, reasoning, messages), -1);
            }
        }
    }

    #[test]
    fn complete_bodies_count_messages() {
        for total in [61, 8189] {
            assert_eq!(ccc_reply_body(total, total, 0), 4);
            assert_eq!(ccc_reply_body(total, total - 1, 1), 0);
            assert_eq!(ccc_reply_body(total, 0, 1 + total - 1), 5);
            assert_eq!(ccc_reply_body(total, total - 2, 2), 5);
        }
    }

    #[test]
    fn stopped_scans_report_the_invalid_tag() {
        for total in [61, 8189] {
            for (reasoning, messages) in [
                (0, 0),
                (total - 1, 0),
                (0, 1),
                (total - 2, 1),
                (total - 3, 2),
                (0, total - 1),
            ] {
                assert_eq!(ccc_reply_body(total, reasoning, messages), 3);
            }
        }
    }

    #[test]
    fn body_and_tag_routes_agree_at_abi_bounds() {
        for total in [61_i64, 8189] {
            for (invalid, reasoning, messages, expected) in [
                (false, total, 0, Some(4)),
                (false, total - 1, 1, None),
                (false, total - 2, 2, Some(5)),
                (true, total - 4, 2, Some(3)),
            ] {
                let mut tags = vec![5; total as usize + 3];
                tags[0] = 1;
                tags[1] = 2;
                let last = tags.len() - 1;
                tags[last] = 3;
                tags[2..2 + messages as usize].fill(6);
                let prefix_end = 2 + (reasoning + messages) as usize;
                if invalid {
                    tags[prefix_end] = 0;
                }
                assert_eq!(
                    ccc_reply_body(total, reasoning, messages),
                    expected.unwrap_or(0)
                );
                assert_eq!(super::super::reply_tags::diagnostic(&tags), expected);
                if invalid {
                    tags[prefix_end + 1] = 8;
                    assert_eq!(super::super::reply_tags::diagnostic(&tags), Some(-1));
                }
            }
        }
    }
}
