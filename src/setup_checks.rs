/// Returns accepted provider bits, or -1 for an invalid scalar argument.
/// Provider bits encode dictionary presence, subscription true, and no failure.
pub fn checks(
    schema_ok: i64,
    scope_ok: i64,
    calls_zero: i64,
    codex_bits: i64,
    claude_bits: i64,
) -> i64 {
    for flag in [schema_ok, scope_ok, calls_zero] {
        if !(0..=1).contains(&flag) {
            return -1;
        }
    }
    for bits in [codex_bits, claude_bits] {
        if !(0..=7).contains(&bits) {
            return -1;
        }
    }
    if schema_ok == 0 || scope_ok == 0 || calls_zero == 0 {
        return 0;
    }
    i64::from(codex_bits == 7) | (i64::from(claude_bits == 7) << 1)
}

#[cfg(test)]
mod tests {
    use super::checks;

    #[test]
    fn exhausts_valid_headers_and_provider_bits() {
        for header in 0..8 {
            let schema_ok = header & 1;
            let scope_ok = (header >> 1) & 1;
            let calls_zero = (header >> 2) & 1;
            for codex_bits in 0..8 {
                for claude_bits in 0..8 {
                    let expected = if header != 7 {
                        0
                    } else {
                        match (codex_bits == 7, claude_bits == 7) {
                            (false, false) => 0,
                            (true, false) => 1,
                            (false, true) => 2,
                            (true, true) => 3,
                        }
                    };
                    assert_eq!(
                        checks(schema_ok, scope_ok, calls_zero, codex_bits, claude_bits),
                        expected,
                        "header={header}, codex={codex_bits}, claude={claude_bits}"
                    );
                }
            }
        }
    }

    #[test]
    fn rejects_out_of_range_arguments_even_with_invalid_headers() {
        for base in [[1, 1, 1, 7, 7], [0, 0, 0, 0, 0]] {
            for (index, limit) in [1, 1, 1, 7, 7].into_iter().enumerate() {
                for invalid in [i64::MIN, -1, limit + 1, i64::MAX] {
                    let mut args = base;
                    args[index] = invalid;
                    assert_eq!(
                        checks(args[0], args[1], args[2], args[3], args[4]),
                        -1,
                        "argument={index}, value={invalid}, base={base:?}"
                    );
                }
            }
        }
    }
}
