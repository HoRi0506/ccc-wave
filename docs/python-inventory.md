# Python 의존성 전환 목록

기준 커밋 `4b2ac04`과 비교한 개발 트리다. 파일명은 각 폴더 기준이다. 분류는 다음 작업의 담당 범위이며, 외부 연결 파일 안에도 아직 옮겨야 할 정책이 남아 있다. 실행 경로에 포함되지 않는 도구는 별도 집계한다.

## 전환 순서

1. 실행·복구에서 작업자 종료 증거와 승인 계약 대조를 Rust로 옮긴다. 상태가 불명확한 외부 호출은 다시 제출하지 않는다.
2. 공급자 프로세스, 자원 감시, 검수 알림을 Rust가 관리한 뒤 CLI 연결부를 제거한다. 이전 설치본에는 해당 설치본과 짝을 이루는 실행기를 유지한다.
3. 계획·검수·저장·비용·상황판의 실행 경로를 이전한다. 언어별 프로젝트에서 필요한 Python과 CCC 자체의 의존성을 별도 검사한다.
4. 설치 및 패키징의 Python 부트스트랩을 제거하고 Python 없는 환경에서 설치, 계획, 실행, 복구, 삭제를 검증한다. 오프라인 도구와 시험은 별도로 유지할 수 있다.

## 실행 경로에서 제거한 모듈

- `wave/recovery/multi_reuse.py`
- `wave/recovery/policy/resume_order.py`
- `wave/recovery/policy/retry_lanes.py`
- `wave/recovery/reuse.py`

## 남은 파일

Rust 이전 232개 · 빌드·운영 도구 27개 · 시험 전용 7개 · 외부 연결·호환 16개

src의 Python 파일 수는 0개다. 단순 참조 수만으로 제거 대상을 판정하지 않는다. 설치 시 동적으로 불러오는 코드와 패키지에서도 참조가 없는지 대조한다.

### Rust 이전

**`wave/`**

- `controller.py`

**`wave/dashboard/`**

- `agent_profiles.py`, `board_health.py`, `completion.py`, `connection_action.py`, `delivery.py`
- `delivery_match.py`, `finish_receipt.py`, `focus_link.py`, `handoff_steps.py`, `orchestrator_profile.py`
- `pending_delivery.py`, `public_labels.py`, `pulse.py`, `queue_display.py`, `request_history.py`
- `resource_summary.py`, `retry_labels.py`, `setup_health.py`, `skill_labels.py`, `viewer_upgrade.py`
- `wait_display.py`

**`wave/execution/`**

- `assigned_run.py`, `assignment_summary.py`, `call_counts.py`, `extensions.py`, `flow.py`
- `frame_transport.py`, `provider_gate.py`, `run_gate.py`

**`wave/execution/capacity/`**

- `cgroup_path.py`, `cgroup_pressure.py`, `container_memory.py`, `memory_limit.py`, `memory_pressure.py`
- `session_capacity.py`

**`wave/execution/capacity/events/`**

- `linux_memory_wake.py`, `resource_child.py`

**`wave/execution/delivery/`**

- `apply_files.py`, `apply_verified.py`, `combined_checks.py`, `combined_scope.py`, `file_claim.py`
- `trusted_finish.py`

**`wave/execution/queue/`**

- `addition_queue.py`, `queue_claim.py`, `queue_cleanup.py`, `queue_events.py`, `queue_lease.py`
- `queue_policy.py`, `queue_recovery.py`, `queue_supervisor.py`, `queue_waiter.py`, `queue_watch.py`
- `resume_ticket.py`

**`wave/execution/review/`**

- `approval_match.py`, `approval_policy.py`, `approved_attempt.py`, `execution_check.py`, `plan_feedback.py`

**`wave/execution/review/repair/`**

- `repair_delta.py`, `repair_session.py`, `repair_transport.py`, `review_session.py`, `worker_delta.py`

**`wave/execution/scheduling/`**

- `dependencies.py`, `dispatch_route.py`, `handoff.py`, `lane_policy.py`, `queue_callbacks.py`

**`wave/execution/scheduling/policy/`**

- `dispatch_rules.py`, `lane_encoding.py`, `native_decision.py`

**`wave/github/`**

- `commit_subject.py`

**`wave/languages/`**

- `check_readiness.py`, `ctest_discovery.py`, `ctest_signals.py`, `environment_choice.py`, `language.py`
- `project_environment.py`, `setup_journal.py`, `setup_resume.py`, `test_readiness.py`, `tool_paths.py`

**`wave/planning/`**

- `agent_skills.py`, `assignment.py`, `assignment_rules.py`, `codex_catalog.py`, `context_preview.py`
- `context_reach.py`, `graph_preview.py`, `grouping.py`, `lane_order.py`, `map_budget.py`
- `model_eligibility.py`, `pair_capacity.py`, `plan.py`, `python_edges.py`, `repo_map.py`
- `request_profiles.py`, `requirements_map.py`, `role_catalog.py`, `role_hashes.py`, `role_refs.py`
- `skill_match.py`, `skill_metadata.py`, `skill_signals.py`, `symbol_preview.py`, `symbol_selection.py`
- `worker_choice.py`, `worker_policy.py`, `workload_hint.py`

**`wave/planning/code_graph/`**

- `analysis_cache.py`, `graph_advice.py`, `graph_cache.py`, `graph_lex.py`, `graph_policy.py`
- `impact_preview.py`, `native_rows.py`, `parallel_preview.py`, `python_decls.py`, `scip_evidence.py`
- `symbol_evidence.py`, `worker_graph.py`

**`wave/planning/routing/`**

- `sensitive_paths.py`, `worker_tier.py`

**`wave/recovery/`**

- `addition_resume.py`, `auto_recovery.py`, `child_hold.py`, `child_watch.py`, `combined_watch.py`
- `delegation_guard.py`, `delegation_rules.py`, `discovery.py`, `exit_notice.py`, `failure_signal.py`
- `handoff_order.py`, `pending_carry.py`, `queue_handoff.py`, `recovery.py`, `recovery_choice.py`
- `recovery_policy.py`, `recovery_preview.py`, `recovery_target.py`, `reuse_rule.py`, `review_gap.py`
- `runner_lock.py`, `runner_state.py`

**`wave/research/`**

- `doc_excerpt.py`, `github_docs.py`, `paper_sources.py`, `public_search.py`, `research.py`
- `research_search.py`

**`wave/review/`**

- `answer_format.py`, `bench.py`, `bench_contract.py`, `bench_paths.py`, `bench_scope.py`
- `bench_tests.py`, `lane_audit.py`, `linux_bench.py`, `linux_bench_args.py`, `ownership.py`
- `poly_review.py`, `review_inputs.py`, `review_instructions.py`, `review_order.py`, `structure_audit.py`

**`wave/sessions/`**

- `scope_paths.py`, `session_control.py`, `session_listing.py`, `session_scope.py`, `target_scope.py`

**`wave/storage/`**

- `archive_batch.py`, `archive_compact.py`, `archive_fit.py`, `archive_identity.py`, `archive_rotation.py`
- `archive_totals.py`, `auto_archive.py`, `build_lease.py`, `linux_events.py`, `linux_inotify.py`
- `linux_poll.py`, `retention_guard.py`, `retention_window.py`, `rss_tree.py`, `run_archive.py`
- `run_events.py`, `run_index.py`, `run_resources.py`, `run_snapshot.py`, `storage_policy.py`
- `storage_preview.py`, `storage_settings.py`

**`wave/usage/`**

- `agent_cost.py`, `batch_counts.py`, `cache_diagnosis.py`, `cache_report.py`, `cache_writes.py`
- `call_cost.py`, `cost_pair.py`, `event_summary.py`, `final_focus.py`, `fork_json.py`
- `fork_usage.py`, `jsonl_lines.py`, `message_phase.py`, `native_metrics.py`, `peer_context.py`
- `phase_filter.py`, `prompt_bytes.py`, `provider_cache.py`, `queue_binding.py`, `repeat_questions.py`
- `reply_body.py`, `reply_patterns.py`, `response_decode.py`, `role_cache.py`, `shared_question.py`
- `source_refs.py`, `source_suffix.py`, `stable_context.py`, `transport_order.py`, `turn_bulk.py`
- `turn_positions.py`, `usage_totals.py`, `worker_refs.py`

**`wave/usage/final/`**

- `prefix_order.py`, `unchanged_files.py`

**`wave/usage/pricing/`**

- `terra_rates.py`

### 빌드·운영 도구

**`tools/cache_analysis/`**

- `cache_delta.py`, `cache_matched.py`, `cache_report.py`, `cache_usage.py`, `paired_cache.py`
- `plan_reuse.py`, `transfer_report.py`

**`tools/dashboard/`**

- `refresh_dev_viewer.py`

**`tools/packaging/`**

- `archive_bytes.py`, `bundle.py`, `check_payload.py`, `claude_profile.py`, `cwd_overlay.py`
- `event_overlay.py`, `layout.py`, `light_workers.py`, `linux_bundle.py`, `linux_release.py`
- `metrics_build.py`, `payload_diff.py`, `phase_overlay.py`, `provider_overlay.py`, `response_overlay.py`
- `setup_overlay.py`, `skill_layout.py`

**`tools/storage/`**

- `storage_report.py`, `storage_totals.py`

### 시험 전용

**`tools/cache_analysis/`**

- `test_cache_matched.py`, `test_cache_provider.py`, `test_cache_report.py`, `test_paired_cache.py`, `test_plan_reuse.py`
- `test_stage.py`, `test_transfer_report.py`

### 외부 연결·호환

**`wave/dashboard/`**

- `linux_listener.py`, `presence.py`, `setup_viewer.py`

**`wave/execution/`**

- `codex_fork.py`, `entry_adapter.py`, `peers.py`

**`wave/execution/capacity/events/`**

- `resource_watch.py`

**`wave/execution/review/`**

- `candidate.py`

**`wave/execution/scheduling/`**

- `dispatch_signal.py`, `queue_host.py`

**`wave/execution/transport/`**

- `peer_cwd.py`

**`wave/languages/`**

- `checks.py`, `lsp_client.py`, `tool_probe.py`, `tool_setup.py`

**`wave/recovery/`**

- `carry_io.py`
