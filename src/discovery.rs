fn is_flag(value: i64) -> bool {
    matches!(value, 0 | 1)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_file(hidden: i64, ignored: i64, cmake: i64) -> i64 {
    if !is_flag(hidden) || !is_flag(ignored) || !is_flag(cmake) {
        return -1;
    }
    i64::from(hidden == 0 && ignored == 0 && cmake == 0)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_gaps(groups: i64, files: i64) -> i64 {
    if !(0..=15).contains(&groups) || !(0..=31).contains(&files) {
        return -1;
    }
    let mut required = 0;
    for (group, needed) in [(1, 1), (2, 2), (4, 12), (8, 16)] {
        if groups & group != 0 {
            required |= needed;
        }
    }
    required & !files
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_lsp(depth: i64, kind: i64, length: i64) -> i64 {
    if depth < 0 || !(0..=2).contains(&kind) || length < 0 {
        return -1;
    }
    if depth > 8 {
        return -2;
    }
    match kind {
        0 => length.min(100),
        1 => length.min(4096),
        _ => 0,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_env(dot: i64, plain: i64, uv: i64) -> i64 {
    if !(0..=2).contains(&dot) || !(0..=2).contains(&plain) || !is_flag(uv) {
        return -1;
    }
    if dot == 2 || plain == 2 {
        return 0;
    }
    if dot == 1 {
        return 1;
    }
    if plain == 1 {
        return 2;
    }
    if uv == 1 { 3 } else { 4 }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_resume(stage: i64, owned: i64, valid: i64, busy: i64) -> i64 {
    if !(0..=3).contains(&stage) || !is_flag(owned) || !is_flag(valid) || !is_flag(busy) {
        return -1;
    }
    if busy == 1 || owned == 0 || stage == 0 {
        return 0;
    }
    if valid == 1 {
        return 1;
    }
    if stage == 3 { 2 } else { 3 }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn file_flags_and_invalid_precedence() {
        for hidden in 0..=1 {
            for ignored in 0..=1 {
                for cmake in 0..=1 {
                    let expected = i64::from((hidden, ignored, cmake) == (0, 0, 0));
                    assert_eq!(ccc_file(hidden, ignored, cmake), expected);
                }
            }
        }
        for bad in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_file(bad, 1, 1), -1);
            assert_eq!(ccc_file(1, bad, 1), -1);
            assert_eq!(ccc_file(1, 1, bad), -1);
        }
    }

    #[test]
    fn gaps_requirements_and_partial_rust_files() {
        for (groups, files, expected) in [
            (0, 0, 0),
            (0, 31, 0),
            (1, 0, 1),
            (2, 0, 2),
            (4, 0, 12),
            (4, 4, 8),
            (4, 8, 4),
            (4, 12, 0),
            (8, 0, 16),
            (15, 0, 31),
            (15, 21, 10),
            (15, 31, 0),
            (3, 28, 3),
        ] {
            assert_eq!(ccc_gaps(groups, files), expected);
        }
        for bad in [i64::MIN, -1, 16, 32, i64::MAX] {
            assert_eq!(ccc_gaps(bad, 31), -1);
        }
        for bad in [i64::MIN, -1, 32, 64, i64::MAX] {
            assert_eq!(ccc_gaps(0, bad), -1);
        }
    }

    #[test]
    fn lsp_limits_and_invalid_precedence() {
        for depth in [0, 8] {
            for length in [0, 99, 100, 101, 4095, 4096, 4097, i64::MAX] {
                assert_eq!(ccc_lsp(depth, 0, length), length.min(100));
                assert_eq!(ccc_lsp(depth, 1, length), length.min(4096));
                assert_eq!(ccc_lsp(depth, 2, length), 0);
            }
        }
        for depth in [9, i64::MAX] {
            for kind in 0..=2 {
                assert_eq!(ccc_lsp(depth, kind, 0), -2);
            }
            assert_eq!(ccc_lsp(depth, 0, -1), -1);
            assert_eq!(ccc_lsp(depth, 3, 0), -1);
        }
        for bad in [i64::MIN, -1] {
            assert_eq!(ccc_lsp(bad, 0, 0), -1);
            assert_eq!(ccc_lsp(0, 2, bad), -1);
        }
        for bad in [i64::MIN, -1, 3, i64::MAX] {
            assert_eq!(ccc_lsp(9, bad, 0), -1);
        }
    }

    #[test]
    fn env_selection_and_unsafe_precedence() {
        for uv in 0..=1 {
            assert_eq!(ccc_env(0, 0, uv), if uv == 1 { 3 } else { 4 });
            assert_eq!(ccc_env(1, 0, uv), 1);
            assert_eq!(ccc_env(1, 1, uv), 1);
            assert_eq!(ccc_env(0, 1, uv), 2);
            for state in 0..=2 {
                assert_eq!(ccc_env(2, state, uv), 0);
                assert_eq!(ccc_env(state, 2, uv), 0);
            }
        }
        for bad in [i64::MIN, -1, 3, i64::MAX] {
            assert_eq!(ccc_env(bad, 2, 0), -1);
            assert_eq!(ccc_env(2, bad, 0), -1);
        }
        for bad in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_env(2, 2, bad), -1);
        }
    }

    #[test]
    fn resume_holds_verifies_retries_and_preserves() {
        for stage in 0..=3 {
            for valid in 0..=1 {
                assert_eq!(ccc_resume(stage, 0, valid, 0), 0);
                assert_eq!(ccc_resume(stage, 0, valid, 1), 0);
                assert_eq!(ccc_resume(stage, 1, valid, 1), 0);
            }
        }
        assert_eq!(ccc_resume(0, 1, 0, 0), 0);
        assert_eq!(ccc_resume(0, 1, 1, 0), 0);
        for stage in 1..=3 {
            assert_eq!(ccc_resume(stage, 1, 1, 0), 1);
            let expected = if stage == 3 { 2 } else { 3 };
            assert_eq!(ccc_resume(stage, 1, 0, 0), expected);
        }
        for bad in [i64::MIN, -1, 4, i64::MAX] {
            assert_eq!(ccc_resume(bad, 0, 0, 1), -1);
        }
        for bad in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(ccc_resume(0, bad, 0, 1), -1);
            assert_eq!(ccc_resume(0, 0, bad, 1), -1);
            assert_eq!(ccc_resume(0, 0, 0, bad), -1);
        }
    }
}
