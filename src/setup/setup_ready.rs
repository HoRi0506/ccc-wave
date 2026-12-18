/// Return the CLI exit code for subscription, model, and session readiness.
/// Flags must equal one, and session codes one and two mean connected.
pub fn ready(codex_ok: i64, claude_ok: i64, model_ok: i64, session_code: i64) -> i64 {
    if codex_ok == 1 && claude_ok == 1 && model_ok == 1 && matches!(session_code, 1 | 2) {
        0
    } else {
        1
    }
}

#[cfg(test)]
mod tests {
    use super::ready;

    #[test]
    fn exhaustive_readiness_and_malformed_small_values() {
        for codex in -2..=3 {
            for claude in -2..=3 {
                for model in -2..=3 {
                    for session in -2..=4 {
                        let expected = match (codex, claude, model, session) {
                            (1, 1, 1, 1 | 2) => 0,
                            _ => 1,
                        };
                        assert_eq!(
                            ready(codex, claude, model, session),
                            expected,
                            "codex={codex}, claude={claude}, model={model}, session={session}"
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn rejects_extreme_values_in_every_argument() {
        for session in [1, 2] {
            for index in 0..4 {
                for invalid in [i64::MIN, i64::MIN + 1, i64::MAX - 1, i64::MAX] {
                    let mut args = [1, 1, 1, session];
                    args[index] = invalid;
                    assert_eq!(ready(args[0], args[1], args[2], args[3]), 1);
                }
            }
        }
    }
}
