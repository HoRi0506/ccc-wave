use std::collections::{BTreeMap, BTreeSet};

const ABI1: &[(&str, &str)] = &[
    (">i", "version collect_actions dispatch_rules queue_cycle"),
    ("i>i", "collect_order exit_release group_exists state"),
    (
        "ii>i",
        "after carry_gap child_count child_pending collect diagnostic effort gaps interrupt lane_shape merge_count queue_next rank remove review_mode rollback",
    ),
    (
        "iii>i",
        "apply cache claude_cache cleanup_mask connection delivery dispatch_state end env exit_register exit_wait file handoff handoff_guard hit lane_predecessors lsp model queue_claim receipt_shape registration reply_body reply_boundary restore_guard resume_order route runner_status settle settle_effects stage_plan usage_input viewer_busy worker",
    ),
    (
        "iiii>i",
        "admit child_grace peer queue_recovery resume retry retryable reuse reuse_lane setup_ready turn",
    ),
    (
        "iiiii>i",
        "code_impact code_split dispatch_pair history poll_event queue_slot ready ready_pick recovery_gate retry_lanes settle_next setup_checks ticket_position",
    ),
    ("iiiiii>i", "cost"),
    ("iiiiiii>i", "fork_delta retry_plan"),
    ("iiiiiiii>i", "queue_replay"),
    ("iiiiiiiii>i", "exit_many"),
    ("iiiiif>i", "queue_drive"),
    ("iip>i", "cost_sum storage_groups sum"),
    (
        "bi>i",
        "child_lease graph_evict graph_rows inotify_removed message_phase phase_drop_mask phase_span py_plain queue_journal reply_thread turn_index turn_positions",
    ),
    ("bii>i", "inotify_watch phase_indices"),
    ("biui>i", "graph_decls graph_lex jsonl_ends"),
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

pub(crate) fn expected() -> BTreeMap<String, &'static str> {
    ABI1.iter()
        .flat_map(|&(signature, names)| {
            names
                .split_whitespace()
                .map(move |name| (format!("ccc_{name}"), signature))
        })
        .collect()
}

pub(super) fn validate(input: &str) -> Result<String, String> {
    validate_expected(input, expected(), "ABI1")
}

pub(super) fn validate_prior(input: &str, commit: &str) -> Result<String, String> {
    validate_expected(input, crate::profiles::prior_abi::expected(commit)?, commit)
}

fn validate_expected(
    input: &str,
    expected: BTreeMap<String, &'static str>,
    profile: &str,
) -> Result<String, String> {
    let mut seen = BTreeSet::new();
    let mut names = String::new();
    for line in input.lines() {
        let (name, signature) = line
            .split_once('\t')
            .ok_or_else(|| format!("missing signature separator: {line:?}"))?;
        let required = expected
            .get(name)
            .ok_or_else(|| format!("unknown or malformed binding: {name:?}"))?;
        if !seen.insert(name) {
            return Err(format!("duplicate {profile} binding: {name}"));
        }
        if signature != *required {
            return Err(format!(
                "signature mismatch for {name}: expected {required:?}, got {signature:?}"
            ));
        }
        names.push_str(name);
        names.push('\n');
    }
    let missing = expected
        .keys()
        .filter(|name| !seen.contains(name.as_str()))
        .cloned()
        .collect::<Vec<_>>();
    if !missing.is_empty() {
        return Err(format!(
            "missing {profile} bindings: {}",
            missing.join(", ")
        ));
    }
    Ok(names)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::profiles::FIXTURE;
    use crate::profiles::prior_abi::{self, ABI1_70, ABI1_71};

    fn render(map: &BTreeMap<String, &'static str>) -> String {
        map.iter()
            .map(|(name, signature)| format!("{name}\t{signature}\n"))
            .collect()
    }

    #[test]
    fn abi1_fixture_has_exactly_117_bindings() {
        assert_eq!(expected().len(), 117);
        assert_eq!(
            ABI1.iter()
                .map(|(_, names)| names.split_whitespace().count())
                .sum::<usize>(),
            117
        );
        let names = validate(FIXTURE).unwrap();
        assert_eq!(names.lines().count(), 117);
        for (wire, name) in FIXTURE.lines().zip(names.lines()) {
            assert_eq!(wire.split_once('\t').unwrap().0, name);
        }
        let reversed = FIXTURE.lines().rev().collect::<Vec<_>>().join("\n");
        assert_eq!(validate(&reversed).unwrap().lines().count(), 117);
    }

    #[test]
    fn inventories_are_exact() {
        for input in [
            FIXTURE.replacen("ccc_version\t>i\n", "", 1),
            format!("{FIXTURE}ccc_version\t>i\n"),
            format!("{FIXTURE}ccc_unknown\t>i\n"),
            String::new(),
        ] {
            assert!(validate(&input).is_err());
        }
    }

    #[test]
    fn malformed_wire_is_rejected() {
        for line in [
            "ccc_version",
            "version\t>i",
            "ccc_\t>i",
            "ccc_version\t",
            "ccc_version\t>i\textra",
            " ccc_version\t>i",
            "ccc_version\t>i ",
        ] {
            assert!(validate(&FIXTURE.replacen("ccc_version\t>i", line, 1)).is_err());
        }
        assert!(validate(&format!("{FIXTURE}\n")).is_err());
    }

    #[test]
    fn signature_and_field_drift_is_rejected() {
        for (before, after) in [
            ("biui>i", "buii>i"),
            ("biiv>i", "bivi>i"),
            ("iip>i", "ipi>i"),
            ("i>i", "i>b"),
            ("iiiiii>i", "iiiii>i"),
            ("iiiiif>i", "iiiiiv>i"),
            ("iiiiif>i", "iiiifi>i"),
            ("biui>i", "bixi>i"),
            ("state,uncached,fresh", "state,fresh,uncached"),
            ("iii>state,uncached,fresh", "iii>i"),
            ("input,output,cached,written", "input,output,cached"),
            ("actual,baseline", "baseline,actual"),
            ("ib>input,cached,output", "bi>input,cached,output"),
        ] {
            assert!(FIXTURE.contains(before));
            assert!(validate(&FIXTURE.replacen(before, after, 1)).is_err());
        }
    }

    #[test]
    fn simulated_current_changes_leave_prior_profiles_intact() {
        let mut current = expected();
        current.insert("ccc_fake_added".to_string(), "iiii>i");
        current.insert("ccc_version".to_string(), "i>i");
        current.remove("ccc_reply_boundary");
        let current_wire = render(&current);
        assert!(validate_expected(&current_wire, current.clone(), "simulated").is_ok());
        for (commit, count) in [(ABI1_70, 70), (ABI1_71, 71)] {
            let frozen = prior_abi::expected(commit).unwrap();
            assert_eq!(frozen.len(), count);
            assert_eq!(frozen.get("ccc_version"), Some(&">i"));
            assert_eq!(frozen.get("ccc_reply_boundary"), Some(&"iii>i"));
            assert!(!frozen.contains_key("ccc_fake_added"));
            assert!(!frozen.contains_key("ccc_collect_actions"));
            assert!(!frozen.contains_key("ccc_turn_positions"));
            assert!(!frozen.contains_key("ccc_review_mode"));
            assert!(!frozen.contains_key("ccc_registration"));
            assert!(!frozen.contains_key("ccc_resume_order"));
            assert!(!frozen.contains_key("ccc_cleanup_mask"));
            assert!(!frozen.contains_key("ccc_receipt_shape"));
            assert!(!frozen.contains_key("ccc_stage_plan"));
            assert!(!frozen.contains_key("ccc_code_impact"));
            assert!(!frozen.contains_key("ccc_code_split"));
            assert!(!frozen.contains_key("ccc_dispatch_pair"));
            assert!(!frozen.contains_key("ccc_retry_lanes"));
            assert!(!frozen.contains_key("ccc_retry_plan"));
            assert!(!frozen.contains_key("ccc_settle"));
            assert!(!frozen.contains_key("ccc_settle_effects"));
            assert!(!frozen.contains_key("ccc_dispatch_state"));
            assert!(!frozen.contains_key("ccc_dispatch_rules"));
            assert!(!frozen.contains_key("ccc_queue_cycle"));
            assert!(!frozen.contains_key("ccc_queue_journal"));
            assert!(!frozen.contains_key("ccc_queue_drive"));
            let with_retry_plan = format!("{}ccc_retry_plan\tiiiiiii>i\n", render(&frozen));
            assert!(validate_prior(&with_retry_plan, commit).is_err());
            let with_queue_drive = format!("{}ccc_queue_drive\tiiiiif>i\n", render(&frozen));
            assert!(validate_prior(&with_queue_drive, commit).is_err());
            assert!(!frozen.contains_key("ccc_settle_next"));
            assert!(!frozen.contains_key("ccc_lane_shape"));
            assert!(!frozen.contains_key("ccc_lane_predecessors"));
            assert!(!frozen.contains_key("ccc_graph_evict"));
            assert!(!frozen.contains_key("ccc_py_plain"));
            let wire = render(&frozen);
            assert_eq!(
                validate_prior(&wire, commit).unwrap().lines().count(),
                count
            );
            assert!(validate_prior(&current_wire, commit).is_err());
            assert!(validate_prior(&format!("{wire}ccc_fake_added\tiiii>i\n"), commit).is_err());
            assert!(
                validate_prior(
                    &wire.replacen("ccc_version\t>i", "ccc_version\ti>i", 1),
                    commit
                )
                .is_err()
            );
            assert_eq!(prior_abi::expected(commit).unwrap(), frozen);
        }
    }
}
