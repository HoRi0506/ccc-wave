#[path = "prior_abi.rs"]
pub(crate) mod prior_abi;
#[cfg(test)]
pub(super) const FIXTURE: &str = "\
ccc_version\t>i
ccc_collect_actions\t>i
ccc_dispatch_rules\t>i\nccc_queue_cycle\t>i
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
ccc_interrupt\tii>i\nccc_lane_shape\tii>i
ccc_merge_count\tii>i
ccc_queue_next\tii>i
ccc_rank\tii>i
ccc_remove\tii>i
ccc_review_mode\tii>i
ccc_rollback\tii>i
ccc_apply\tiii>i
ccc_cache\tiii>i
ccc_claude_cache\tiii>i
ccc_cleanup_mask\tiii>i
ccc_connection\tiii>i
ccc_delivery\tiii>i
ccc_dispatch_state\tiii>i
ccc_end\tiii>i
ccc_env\tiii>i
ccc_exit_register\tiii>i
ccc_exit_wait\tiii>i
ccc_file\tiii>i
ccc_handoff\tiii>i
ccc_handoff_guard\tiii>i
ccc_hit\tiii>i\nccc_lane_predecessors\tiii>i
ccc_lsp\tiii>i
ccc_model\tiii>i
ccc_queue_claim\tiii>i
ccc_receipt_shape\tiii>i
ccc_registration\tiii>i
ccc_reply_body\tiii>i
ccc_reply_boundary\tiii>i
ccc_restore_guard\tiii>i
ccc_resume_order\tiii>i
ccc_route\tiii>i
ccc_runner_status\tiii>i
ccc_settle\tiii>i
ccc_settle_effects\tiii>i
ccc_stage_plan\tiii>i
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
ccc_code_impact\tiiiii>i
ccc_code_split\tiiiii>i
ccc_dispatch_pair\tiiiii>i
ccc_history\tiiiii>i
ccc_poll_event\tiiiii>i
ccc_queue_slot\tiiiii>i
ccc_ready\tiiiii>i
ccc_ready_pick\tiiiii>i
ccc_recovery_gate\tiiiii>i
ccc_retry_lanes\tiiiii>i
ccc_settle_next\tiiiii>i
ccc_setup_checks\tiiiii>i
ccc_ticket_position\tiiiii>i
ccc_cost\tiiiiii>i
ccc_fork_delta\tiiiiiii>i
ccc_retry_plan\tiiiiiii>i
ccc_queue_replay\tiiiiiiii>i
ccc_exit_many\tiiiiiiiii>i
ccc_cost_sum\tiip>i
ccc_storage_groups\tiip>i
ccc_sum\tiip>i
ccc_graph_evict\tbi>i\nccc_graph_rows\tbi>i
ccc_inotify_removed\tbi>i
ccc_message_phase\tbi>i
ccc_phase_drop_mask\tbi>i
ccc_phase_span\tbi>i\nccc_py_plain\tbi>i\nccc_queue_journal\tbi>i
ccc_reply_thread\tbi>i
ccc_turn_index\tbi>i
ccc_turn_positions\tbi>i
ccc_inotify_watch\tbii>i
ccc_phase_indices\tbii>i
ccc_graph_decls\tbiui>i
ccc_graph_lex\tbiui>i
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
ccc_fork_json\tib>input,cached,output\nccc_queue_drive\tiiiiif>i\nccc_child_lease\tbi>i
";
#[cfg(test)]
mod tests {
    use super::prior_abi::{ABI1_70, ABI1_71};
    use super::*;
    use crate::signatures::{validate, validate_prior};
    // Bindings added after both frozen prior profiles.
    const LATER: &str = "\
ccc_carry_gap ccc_queue_next ccc_restore_guard ccc_resume_order ccc_child_count ccc_child_pending
ccc_handoff_guard ccc_reuse_lane ccc_collect_actions ccc_collect_order ccc_queue_claim ccc_graph_lex
ccc_queue_recovery ccc_queue_slot ccc_ready_pick ccc_recovery_gate ccc_runner_status ccc_graph_rows
ccc_ticket_position ccc_reply_thread ccc_turn_positions ccc_review_mode ccc_registration ccc_graph_decls
ccc_cleanup_mask ccc_receipt_shape ccc_stage_plan ccc_code_impact ccc_code_split ccc_dispatch_pair ccc_settle ccc_settle_effects ccc_dispatch_state ccc_dispatch_rules ccc_queue_cycle ccc_settle_next ccc_retry_lanes ccc_retry_plan ccc_lane_shape ccc_lane_predecessors ccc_graph_evict ccc_py_plain ccc_queue_replay ccc_queue_journal ccc_queue_drive ccc_child_lease
";
    fn fixture(commit: &str) -> String {
        let wire: String = FIXTURE
            .split_inclusive('\n')
            .filter(|line| {
                let name = line.split('\t').next().unwrap();
                !LATER.split_whitespace().any(|later| later == name)
            })
            .collect();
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
            for later in LATER.split_whitespace() {
                assert!(!names.lines().any(|name| name == later));
            }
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
        assert_eq!(validate(FIXTURE).unwrap().lines().count(), 117);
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
