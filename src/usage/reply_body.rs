//! Completed-reply body diagnostics from validated interior tag counts.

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
        Some(sum) if sum == total => match messages {
            0 => 4,
            1 => 0,
            _ => 5,
        },
        Some(sum) if sum < total => 3,
        _ => -1,
    }
}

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
}
