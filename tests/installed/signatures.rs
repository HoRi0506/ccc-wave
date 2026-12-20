use std::collections::{BTreeMap, BTreeSet};

const ABI1: &[(&str, &str)] = &[
    (">i", "version"),
    ("i>i", "exit_release group_exists state"),
    (
        "ii>i",
        "after collect diagnostic effort gaps interrupt merge_count rank remove rollback",
    ),
    (
        "iii>i",
        "apply cache claude_cache connection delivery end env exit_register exit_wait file handoff hit lsp model reply_body reply_boundary route usage_input viewer_busy worker",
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
        "inotify_removed message_phase phase_drop_mask phase_span reply_thread turn_index",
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

fn expected() -> BTreeMap<String, &'static str> {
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
    let mut expected = expected();
    for &name in crate::profiles::excluded(commit)? {
        if expected.remove(name).is_none() {
            return Err(format!("invalid ABI1 profile for {commit}: {name}"));
        }
    }
    validate_expected(input, expected, commit)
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

    #[test]
    fn abi1_fixture_has_exactly_72_bindings() {
        assert_eq!(expected().len(), 72);
        assert_eq!(
            ABI1.iter()
                .map(|(_, names)| names.split_whitespace().count())
                .sum::<usize>(),
            72
        );
        let names = validate(FIXTURE).unwrap();
        assert_eq!(names.lines().count(), 72);
        for (wire, name) in FIXTURE.lines().zip(names.lines()) {
            assert_eq!(wire.split_once('\t').unwrap().0, name);
        }
        let reversed = FIXTURE.lines().rev().collect::<Vec<_>>().join("\n");
        assert_eq!(validate(&reversed).unwrap().lines().count(), 72);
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
}
