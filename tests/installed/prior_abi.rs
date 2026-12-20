use std::collections::BTreeMap;

pub(crate) const ABI1_70: &str = "646d8d10fb294e0ada9ff27715e7ef92b5a37136";
pub(crate) const ABI1_71: &str = "86c38ba08b05371cf9fdace22cdc5e6512959308";

// Frozen ABI1 inventory shared by both prior commits. Do not derive this from
// the current ABI1 table: later current changes must not alter prior profiles.
const PRIOR_70: &[(&str, &str)] = &[
    (">i", "version"),
    ("i>i", "exit_release group_exists state"),
    (
        "ii>i",
        "after collect diagnostic effort gaps interrupt merge_count rank remove rollback",
    ),
    (
        "iii>i",
        "apply cache claude_cache connection delivery end env exit_register exit_wait file handoff hit lsp model reply_boundary route usage_input viewer_busy worker",
    ),
    (
        "iiii>i",
        "admit child_grace peer resume retry retryable reuse setup_ready turn",
    ),
    ("iiiii>i", "history poll_event ready setup_checks"),
    ("iiiiii>i", "cost"),
    ("iiiiiii>i", "fork_delta"),
    ("iiiiiiiii>i", "exit_many"),
    ("iip>i", "cost_sum storage_groups sum"),
    (
        "bi>i",
        "inotify_removed message_phase phase_drop_mask phase_span turn_index",
    ),
    ("bii>i", "inotify_watch phase_indices"),
    ("biui>i", "jsonl_ends"),
    ("biiv>i", "phase_keep"),
    ("bibi>i", "reply_diagnostic"),
    ("biii>i", "session_listing"),
    ("iii>state,uncached,fresh", "cache_detail"),
    (
        "ip>input,output,cached,written",
        "cache_triples provider_usage report_pairs sum_batch",
    ),
    ("iiiiii>actual,baseline", "cost_pair"),
    ("ib>input,cached,output", "fork_json"),
];

// Bindings present only in ABI1_71 on top of the frozen 70.
const ABI1_71_EXTRA: &[(&str, &str)] = &[("iii>i", "reply_body")];

pub(crate) fn expected(commit: &str) -> Result<BTreeMap<String, &'static str>, String> {
    let (extra, count): (&[(&str, &str)], usize) = match commit {
        ABI1_70 => (&[], 70),
        ABI1_71 => (ABI1_71_EXTRA, 71),
        _ => return Err(format!("unknown prior ABI1 commit: {commit:?}")),
    };
    let mut map = BTreeMap::new();
    for &(signature, names) in PRIOR_70.iter().chain(extra) {
        for name in names.split_whitespace() {
            if map.insert(format!("ccc_{name}"), signature).is_some() {
                return Err(format!(
                    "invalid ABI1 profile for {commit}: duplicate ccc_{name}"
                ));
            }
        }
    }
    if map.len() != count {
        return Err(format!(
            "invalid ABI1 profile for {commit}: expected {count} bindings, got {}",
            map.len()
        ));
    }
    Ok(map)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frozen_profiles_are_exact() {
        assert_eq!(
            PRIOR_70
                .iter()
                .map(|(_, names)| names.split_whitespace().count())
                .sum::<usize>(),
            70
        );
        let old = expected(ABI1_70).unwrap();
        let new = expected(ABI1_71).unwrap();
        assert_eq!(old.len(), 70);
        assert_eq!(new.len(), 71);
        assert!(!old.contains_key("ccc_reply_thread"));
        assert!(!new.contains_key("ccc_reply_thread"));
        assert!(!old.contains_key("ccc_reply_body"));
        assert_eq!(new.get("ccc_reply_body"), Some(&"iii>i"));
        let mut trimmed = new.clone();
        trimmed.remove("ccc_reply_body");
        assert_eq!(trimmed, old);
        assert_eq!(old.get("ccc_version"), Some(&">i"));
    }

    #[test]
    fn unknown_commits_are_rejected_with_message() {
        for commit in [
            "",
            "646d8d1",
            "86c38ba",
            "0000000000000000000000000000000000000000",
            "646D8D10FB294E0ADA9FF27715E7EF92B5A37136",
            "646d8d10fb294e0ada9ff27715e7ef92b5a37136 ",
            " 86c38ba08b05371cf9fdace22cdc5e6512959308",
        ] {
            assert_eq!(
                expected(commit).unwrap_err(),
                format!("unknown prior ABI1 commit: {commit:?}")
            );
        }
    }
}
