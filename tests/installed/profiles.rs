#[path = "prior_abi.rs"]
pub(crate) mod prior_abi;

#[cfg(test)]
pub(super) const FIXTURE: &str = "\
ccc_version\t>i
ccc_collect_actions\t>i
ccc_collect_order\ti>i
ccc_exit_release\ti>i
ccc_group_exists\ti>i
ccc_state\ti>i
ccc_after\tii>i
ccc_carry_gap\tii>i
ccc_child_count\tii>i
ccc_child_pending\tii>i
ccc_collect\tii>i
ccc_diagnostic\tii>i
ccc_effort\tii>i
ccc_gaps\tii>i
ccc_interrupt\tii>i
ccc_merge_count\tii>i
ccc_queue_next\tii>i
ccc_rank\tii>i
ccc_remove\tii>i
ccc_rollback\tii>i
ccc_apply\tiii>i
ccc_cache\tiii>i
ccc_claude_cache\tiii>i
ccc_connection\tiii>i
ccc_delivery\tiii>i
ccc_end\tiii>i
ccc_env\tiii>i
ccc_exit_register\tiii>i
ccc_exit_wait\tiii>i
ccc_file\tiii>i
ccc_handoff\tiii>i
ccc_handoff_guard\tiii>i
ccc_hit\tiii>i
ccc_lsp\tiii>i
ccc_model\tiii>i
ccc_queue_claim\tiii>i
ccc_reply_body\tiii>i
ccc_reply_boundary\tiii>i
ccc_restore_guard\tiii>i
ccc_route\tiii>i
ccc_runner_status\tiii>i
ccc_usage_input\tiii>i
ccc_viewer_busy\tiii>i
ccc_worker\tiii>i
ccc_admit\tiiii>i
ccc_child_grace\tiiii>i
ccc_peer\tiiii>i
ccc_queue_recovery\tiiii>i
ccc_resume\tiiii>i
ccc_retry\tiiii>i
ccc_retryable\tiiii>i
ccc_reuse\tiiii>i
ccc_reuse_lane\tiiii>i
ccc_setup_ready\tiiii>i
ccc_turn\tiiii>i
ccc_history\tiiiii>i
ccc_poll_event\tiiiii>i
ccc_queue_slot\tiiiii>i
ccc_ready\tiiiii>i
ccc_ready_pick\tiiiii>i
ccc_recovery_gate\tiiiii>i
ccc_setup_checks\tiiiii>i
ccc_ticket_position\tiiiii>i
ccc_cost\tiiiiii>i
ccc_fork_delta\tiiiiiii>i
ccc_exit_many\tiiiiiiiii>i
ccc_cost_sum\tiip>i
ccc_storage_groups\tiip>i
ccc_sum\tiip>i
ccc_inotify_removed\tbi>i
ccc_message_phase\tbi>i
ccc_phase_drop_mask\tbi>i
ccc_phase_span\tbi>i
ccc_reply_thread\tbi>i
ccc_turn_index\tbi>i
ccc_turn_positions\tbi>i
ccc_inotify_watch\tbii>i
ccc_phase_indices\tbii>i
ccc_jsonl_ends\tbiui>i
ccc_phase_keep\tbiiv>i
ccc_reply_diagnostic\tbibi>i
ccc_session_listing\tbiii>i
ccc_cache_detail\tiii>state,uncached,fresh
ccc_cache_triples\tip>input,output,cached,written
ccc_provider_usage\tip>input,output,cached,written
ccc_report_pairs\tip>input,output,cached,written
ccc_sum_batch\tip>input,output,cached,written
ccc_cost_pair\tiiiiii>actual,baseline
ccc_fork_json\tib>input,cached,output
";

#[cfg(test)]
mod tests {
    use super::prior_abi::{ABI1_70, ABI1_71};
    use super::*;
    use crate::signatures::{validate, validate_prior};

    fn fixture(commit: &str) -> String {
        let wire = FIXTURE
            .replace("ccc_carry_gap\tii>i\n", "")
            .replace("ccc_queue_next\tii>i\n", "")
            .replace("ccc_restore_guard\tiii>i\n", "")
            .replace("ccc_child_count\tii>i\n", "")
            .replace("ccc_child_pending\tii>i\n", "")
            .replace("ccc_handoff_guard\tiii>i\n", "")
            .replace("ccc_reuse_lane\tiiii>i\n", "")
            .replace("ccc_collect_actions\t>i\n", "")
            .replace("ccc_collect_order\ti>i\n", "")
            .replace("ccc_queue_claim\tiii>i\n", "")
            .replace("ccc_queue_recovery\tiiii>i\n", "")
            .replace("ccc_queue_slot\tiiiii>i\n", "")
            .replace("ccc_ready_pick\tiiiii>i\n", "")
            .replace("ccc_recovery_gate\tiiiii>i\n", "")
            .replace("ccc_runner_status\tiii>i\n", "")
            .replace("ccc_ticket_position\tiiiii>i\n", "")
            .replace("ccc_reply_thread\tbi>i\n", "")
            .replace("ccc_turn_positions\tbi>i\n", "");
        if commit == ABI1_70 {
            wire.replace("ccc_reply_body\tiii>i\n", "")
        } else {
            assert_eq!(commit, ABI1_71);
            wire
        }
    }

    #[test]
    fn prior_fixtures_have_exact_counts_and_names() {
        for (commit, count) in [(ABI1_70, 70), (ABI1_71, 71)] {
            let wire = fixture(commit);
            let names = validate_prior(&wire, commit).unwrap();
            assert_eq!(names.lines().count(), count);
            assert!(!names.lines().any(|name| name == "ccc_carry_gap"));
            assert!(!names.lines().any(|name| name == "ccc_queue_next"));
            assert!(!names.lines().any(|name| name == "ccc_restore_guard"));
            assert!(!names.lines().any(|name| name == "ccc_collect_actions"));
            assert!(!names.lines().any(|name| name == "ccc_queue_slot"));
            assert!(!names.lines().any(|name| name == "ccc_reply_thread"));
            assert!(!names.lines().any(|name| name == "ccc_turn_positions"));
            assert_eq!(
                names.lines().any(|name| name == "ccc_reply_body"),
                count == 71
            );
            for (line, name) in wire.lines().zip(names.lines()) {
                assert_eq!(line.split_once('\t').unwrap().0, name);
            }
            let reversed = wire.lines().rev().collect::<Vec<_>>().join("\n");
            assert_eq!(
                validate_prior(&reversed, commit).unwrap().lines().count(),
                count
            );
        }
    }

    #[test]
    fn wrong_versions_are_rejected() {
        for commit in [ABI1_70, ABI1_71] {
            assert!(validate(&fixture(commit)).is_err());
            assert!(validate_prior(FIXTURE, commit).is_err());
        }
        assert!(validate_prior(&fixture(ABI1_70), ABI1_71).is_err());
        assert!(validate_prior(&fixture(ABI1_71), ABI1_70).is_err());
        assert_eq!(validate(FIXTURE).unwrap().lines().count(), 89);
    }

    #[test]
    fn prior_inventories_are_exact() {
        for commit in [ABI1_70, ABI1_71] {
            let wire = fixture(commit);
            for input in [
                wire.replacen("ccc_version\t>i\n", "", 1),
                format!("{wire}ccc_version\t>i\n"),
                format!("{wire}ccc_unknown\t>i\n"),
                String::new(),
            ] {
                assert!(validate_prior(&input, commit).is_err());
            }
        }
    }

    #[test]
    fn prior_malformed_wire_and_signature_drift_are_rejected() {
        for commit in [ABI1_70, ABI1_71] {
            let wire = fixture(commit);
            for line in [
                "ccc_version",
                "version\t>i",
                "ccc_\t>i",
                "ccc_version\t",
                "ccc_version\t>i\textra",
                " ccc_version\t>i",
                "ccc_version\t>i ",
            ] {
                assert!(
                    validate_prior(&wire.replacen("ccc_version\t>i", line, 1), commit).is_err()
                );
            }
            assert!(validate_prior(&format!("{wire}\n"), commit).is_err());
            for (before, after) in [
                ("biui>i", "buii>i"),
                ("biiv>i", "bivi>i"),
                ("iip>i", "ipi>i"),
                ("i>i", "i>b"),
                ("iiiiii>i", "iiiii>i"),
                ("biui>i", "bixi>i"),
                ("state,uncached,fresh", "state,fresh,uncached"),
                ("iii>state,uncached,fresh", "iii>i"),
                ("input,output,cached,written", "input,output,cached"),
                ("actual,baseline", "baseline,actual"),
                ("ib>input,cached,output", "bi>input,cached,output"),
            ] {
                assert!(wire.contains(before));
                assert!(validate_prior(&wire.replacen(before, after, 1), commit).is_err());
            }
        }
    }

    #[test]
    fn only_known_full_commits_are_accepted() {
        for commit in [
            "",
            "646d8d1",
            "86c38ba",
            "0000000000000000000000000000000000000000",
            "646D8D10FB294E0ADA9FF27715E7EF92B5A37136",
            "646d8d10fb294e0ada9ff27715e7ef92b5a37136 ",
        ] {
            for wire in [
                FIXTURE,
                fixture(ABI1_70).as_str(),
                fixture(ABI1_71).as_str(),
            ] {
                assert!(
                    validate_prior(wire, commit)
                        .unwrap_err()
                        .contains("unknown prior")
                );
            }
        }
    }
}
