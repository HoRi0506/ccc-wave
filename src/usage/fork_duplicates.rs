const GOOD: &[u8] = br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#;
const COUNTS: &str = r#""input_tokens":8,"cached_input_tokens":2,"output_tokens":5"#;
fn expect(bytes: &[u8], expected: [i64; 3]) {
    let counts = super::parse(bytes).expect("supported duplicate counters");
    assert_eq!([counts.input, counts.cached, counts.output], expected);
}
fn fallback(bytes: &[u8]) {
    assert!(super::parse(bytes).is_none());
}
fn with_good(line: &[u8]) -> Vec<u8> {
    [line, b"\n".as_slice(), GOOD].concat()
}
fn completed(fields: &str) -> String {
    format!("{{\"type\":\"turn.completed\",\"usage\":{{{fields}}}}}")
}
#[test]
fn duplicate_counter_samples_use_last_value_but_still_require_one_completion() {
    for bytes in [
        br#"{"type":"turn.completed","usage":{"input_tokens":1,"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#.as_slice(),
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":0,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":0,"output_tokens":5}}"#,
    ] {
        expect(bytes, [8, 2, 5]);
        fallback(&with_good(bytes));
    }
}
#[test]
fn repeated_counters_validate_only_the_final_ratio() {
    let bytes = completed(concat!(
        "\"input_tokens\":0,\"cached_input_tokens\":9223372036854775807,",
        "\"output_tokens\":9223372036854775807,\"input_tokens\":1,",
        "\"cached_input_tokens\":9,\"output_tokens\":0,",
        "\"input_tokens\":8,\"cached_input_tokens\":2,\"output_tokens\":5"
    ));
    expect(bytes.as_bytes(), [8, 2, 5]);
    for suffix in [
        r#""input_tokens":1"#,
        r#""cached_input_tokens":9"#,
        r#""input_\u0074okens":1"#,
        r#""cached_input_\u0074okens":9"#,
    ] {
        fallback(completed(&format!("{COUNTS},{suffix}")).as_bytes());
    }
    let bytes = completed(&format!(
        "{COUNTS},\"input_tokens\":0,\"cached_input_tokens\":0,\"output_tokens\":0"
    ));
    expect(bytes.as_bytes(), [0, 0, 0]);
    let maximum = i64::MAX;
    let bytes = completed(&format!(
        "{COUNTS},\"input_tokens\":{maximum},\"cached_input_tokens\":{maximum},\"output_tokens\":{maximum}"
    ));
    expect(bytes.as_bytes(), [maximum; 3]);
    fallback(completed(r#""input_tokens":1,"input_tokens":8,"output_tokens":5"#).as_bytes());
}
#[test]
fn negative_zero_duplicates_use_last_value_and_final_ratio() {
    for (key, alias, index) in [
        ("input_tokens", r"input_\u0074okens", 0),
        ("cached_input_tokens", r"cached_input_\u0074okens", 1),
        ("output_tokens", r"output_\u0074okens", 2),
    ] {
        let mut expected = [8_i64, 2, 5];
        let value = std::mem::take(&mut expected[index]);
        for (first, last) in [(key, key), (key, alias), (alias, key)] {
            let fields = format!("{COUNTS},\"{first}\":-0,\"{last}\":{value}");
            expect(completed(&fields).as_bytes(), [8, 2, 5]);
            let event = completed(&format!("{COUNTS},\"{first}\":{value},\"{last}\":-0"));
            if index == 0 {
                fallback(event.as_bytes());
            } else {
                expect(event.as_bytes(), expected);
            }
            let line = format!("{{\"nested\":{event}}}");
            expect(&with_good(line.as_bytes()), [8, 2, 5]);
        }
    }
}
#[test]
fn unsupported_values_cannot_be_hidden_before_or_after_valid_duplicates() {
    for (key, alias, valid) in [
        ("input_tokens", r"input_\u0074okens", "8"),
        ("cached_input_tokens", r"cached_input_\u0074okens", "2"),
        ("output_tokens", r"output_\u0074okens", "5"),
    ] {
        for bad in [
            "-1",
            "-01",
            "-0.0",
            "-0e0",
            "01",
            "1.0",
            "1e0",
            "9223372036854775808",
            "true",
            "null",
            "\"8\"",
            "[]",
            "{}",
            "NaN",
            "Infinity",
            "-Infinity",
        ] {
            for (first_key, last_key) in [(key, key), (key, alias), (alias, key)] {
                for (first, last) in [(bad, valid), (valid, bad)] {
                    let fields = format!("{COUNTS},\"{first_key}\":{first},\"{last_key}\":{last}");
                    fallback(completed(&fields).as_bytes());
                    let unrelated = format!("{{\"nested\":[{{{fields}}}]}}");
                    fallback(&with_good(unrelated.as_bytes()));
                }
            }
        }
    }
}
#[test]
fn nested_and_unrelated_objects_apply_the_same_counter_rules() {
    for line in [
        r#"{"input_tokens":1,"input_tokens":8}"#,
        r#"{"cached_input_tokens":0,"cached_input_tokens":2}"#,
        r#"{"output_tokens":0,"output_tokens":5}"#,
        r#"{"meta":[{"input_tokens":0,"input_tokens":8,"cached_input_tokens":9,"cached_input_tokens":2,"output_tokens":0,"output_tokens":5}]}"#,
        r#"{"input_tokens":1,"input_tokens":2,"\u0078":0,"x":1}"#,
    ] {
        expect(&with_good(line.as_bytes()), [8, 2, 5]);
        let bytes = completed(&format!("{COUNTS},\"extra\":{line}"));
        expect(bytes.as_bytes(), [8, 2, 5]);
    }
    let nested =
        completed(r#""input_tokens":1,"input_tokens":8,"cached_input_tokens":2,"output_tokens":5"#);
    let line = format!("{{\"nested\":{nested}}}");
    fallback(line.as_bytes());
    expect(&with_good(line.as_bytes()), [8, 2, 5]);
    let line = r#"{"meta":{"input_tokens":null,"input_tokens":8},"meta":{}}"#;
    fallback(&with_good(line.as_bytes()));
    let bytes = completed(&format!("{COUNTS},\"extra\":{line}"));
    fallback(bytes.as_bytes());
}
#[test]
fn escaped_counter_aliases_use_last_supported_value_in_either_order() {
    for (key, alias, value) in [
        ("input_tokens", r"input_\u0074okens", "8"),
        ("cached_input_tokens", r"cached_input_\u0074okens", "2"),
        ("output_tokens", r"output_\u0074okens", "5"),
    ] {
        for (first, last) in [(key, alias), (alias, key)] {
            let fields = format!("{COUNTS},\"{first}\":0,\"{last}\":{value}");
            let event = completed(&fields);
            expect(event.as_bytes(), [8, 2, 5]);
            fallback(&with_good(event.as_bytes()));
            let line = format!("{{\"nested\":[{{{fields}}}]}}");
            expect(&with_good(line.as_bytes()), [8, 2, 5]);
        }
    }
}
#[test]
fn counter_overwrites_preserve_reserved_key_semantics() {
    for fields in [
        r#""usage":{},"usage":{}"#,
        r#""usage":{},"us\u0061ge":{}"#,
        r#""us\u0061ge":{},"usage":{}"#,
        r#""ty\u0070e":"other""#,
        r#""us\u0061ge":{}"#,
    ] {
        let line = format!("{{\"input_tokens\":1,\"input_tokens\":8,{fields}}}");
        let bytes = completed(&format!("{COUNTS},\"extra\":{line}"));
        expect(&with_good(line.as_bytes()), [8, 2, 5]);
        expect(bytes.as_bytes(), [8, 2, 5]);
    }
    let line = r#"{"input_tokens":1,"input_tokens":8,"type":"other","type":"turn.completed"}"#;
    fallback(&with_good(line.as_bytes()));
    let bytes = completed(&format!("{COUNTS},\"extra\":{line}"));
    expect(bytes.as_bytes(), [8, 2, 5]);
}
#[test]
fn unrelated_duplicate_usage_allows_a_final_value_without_counts() {
    for last in [
        "null",
        r#""ignored""#,
        "[]",
        "{}",
        r#"{"input_tokens":1,"cached_input_tokens":2,"output_tokens":5}"#,
    ] {
        let line = format!(r#"{{"usage":{{{COUNTS}}},"us\u0061ge":{last}}}"#);
        expect(&with_good(line.as_bytes()), [8, 2, 5]);
        let bytes = completed(&format!("{COUNTS},\"extra\":{line}"));
        expect(bytes.as_bytes(), [8, 2, 5]);
    }
}
#[test]
fn repeated_types_apply_only_the_last_value_in_either_order() {
    let values = [
        (r#""other""#, false),
        (r#""turn.completed""#, true),
        (r#""turn\u002ecompleted""#, true),
        (r#""other\u0021""#, false),
        ("null", false),
        ("true", false),
        ("false", false),
        ("0", false),
        ("[]", false),
        ("{}", false),
    ];
    for (first_key, last_key) in [
        ("type", "type"),
        ("type", r"ty\u0070e"),
        (r"ty\u0070e", "type"),
    ] {
        for (first, _) in values {
            for (last, is_completed) in values {
                let line = format!(
                    "{{\"{first_key}\":{first},\"{last_key}\":{last},\"usage\":{{{COUNTS}}}}}"
                );
                if is_completed {
                    expect(line.as_bytes(), [8, 2, 5]);
                    fallback(&with_good(line.as_bytes()));
                } else {
                    fallback(line.as_bytes());
                    expect(&with_good(line.as_bytes()), [8, 2, 5]);
                }
                let nested = format!(r#"{{"nested":{line}}}"#);
                expect(&with_good(nested.as_bytes()), [8, 2, 5]);
                let missing = format!("{{\"{first_key}\":{first},\"{last_key}\":{last}}}");
                fallback(missing.as_bytes());
                if is_completed {
                    fallback(&with_good(missing.as_bytes()));
                } else {
                    expect(&with_good(missing.as_bytes()), [8, 2, 5]);
                }
            }
        }
    }
}
#[test]
fn type_overwrites_do_not_hide_malformed_values() {
    for bad in ["tru", "[1,]", r#""bad\q""#] {
        for (first_key, last_key) in [
            ("type", "type"),
            ("type", r"ty\u0070e"),
            (r"ty\u0070e", "type"),
        ] {
            for (first, last) in [(bad, r#""turn.completed""#), (r#""turn.completed""#, bad)] {
                let line = format!(
                    "{{\"{first_key}\":{first},\"{last_key}\":{last},\"usage\":{{{COUNTS}}}}}"
                );
                fallback(line.as_bytes());
                fallback(&with_good(line.as_bytes()));
            }
        }
    }
}
