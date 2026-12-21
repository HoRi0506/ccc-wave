use super::super::{ForkCounts, ccc_fork_json};
const GOOD: &[u8] = br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#;
fn call(bytes: &[u8]) -> ForkCounts {
    // SAFETY: This slice remains readable and unchanged throughout the call.
    unsafe { ccc_fork_json(bytes.len() as i64, bytes.as_ptr()) }
}
fn expect(bytes: &[u8], expected: [i64; 3]) {
    let counts = call(bytes);
    assert_eq!([counts.input, counts.cached, counts.output], expected);
}
fn fallback(bytes: &[u8]) {
    expect(bytes, [-1; 3]);
}
fn before_good(line: &str) -> Vec<u8> {
    [line.as_bytes(), b"\n".as_slice(), GOOD].concat()
}
fn usage([input, cached, output]: [&str; 3]) -> String {
    format!(
        "{{\"type\":\"turn.completed\",\"usage\":{{\"input_tokens\":{input},\"cached_input_tokens\":{cached},\"output_tokens\":{output}}}}}"
    )
}
#[test]
fn realistic_escaped_items_and_reordered_fields() {
    let bytes = br#"{"type":"item.completed","item":{"type":"agent_message","text":"He said \"go\"; C:\\tmp\n\uD83D\uDE00","nested":[true,false,null,{"quoted":"\"type\":\"turn.completed\""}]}}
{"usage":{"output_tokens":5,"input_tokens":8,"cached_input_tokens":2},"extra":{"safe":[0,1]},"type":"turn.completed"}
"#;
    expect(bytes, [8, 2, 5]);
    let prefix = " \t\r\nnull\ntrue\nfalse\n42\n\"한글\"\n[]\n{}\n";
    expect(&[prefix.as_bytes(), GOOD, b"\r\n \t\n"].concat(), [8, 2, 5]);
}
#[test]
fn requires_one_top_level_completion_with_valid_usage() {
    for bytes in [
        b"".as_slice(),
        b" \t\r\n",
        b"{}",
        br#"{"type":"item.completed"}"#,
        br#"[{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}]"#,
        br#"{"nested":{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}}"#,
        br#"{"type":"turn.completed"}"#,
        br#"{"type":"turn.completed","usage":null}"#,
        br#"{"type":"turn.completed","usage":[]}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":1,"cached_input_tokens":2,"output_tokens":5}}"#,
    ] {
        fallback(bytes);
    }
    fallback(&[GOOD, b"\n".as_slice(), GOOD].concat());
    expect(usage(["0"; 3]).as_bytes(), [0; 3]);
}
#[test]
fn validates_every_line_and_every_trailing_field() {
    for tail in [
        b" trailing".as_slice(),
        b" false",
        b"\n[",
        b"\n{\"x\":true,}",
        b"\n[1,]",
        b"\n{\"x\":tru}",
        b" \n{\"x\":\"\\x20\"}",
        b"\n{\"x\":\"\x01\"}",
        b"\n\xff",
    ] {
        let mut bytes = GOOD.to_vec();
        bytes.extend_from_slice(tail);
        fallback(&bytes);
    }
    let mut trailing_field = GOOD[..GOOD.len() - 1].to_vec();
    trailing_field.extend_from_slice(br#", "ignored":[true,]}"#);
    fallback(&trailing_field);
    let mut invalid_prefix = vec![0xff, b'\n'];
    invalid_prefix.extend_from_slice(GOOD);
    fallback(&invalid_prefix);
    fallback(br#"{"ignored":"unterminated}"#);
    fallback(br#"{"ignored":"\u12Q4"}"#);
}
#[test]
fn repeated_reserved_keys_preserve_one_completion_and_use_final_usage() {
    for bytes in [
        br#"{"type":"other","type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#.as_slice(),
        br#"{"type":"turn\u002ecompleted","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"ty\u0070e":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"other","ty\u0070e":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"ty\u0070e":"other","type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"ty\u0070e":"turn.completed","us\u0061ge":{"input_\u0074okens":8,"cached_input_\u0074okens":2,"output_\u0074okens":5}}"#,
        br#"{"type":"turn.completed","usage":{},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{},"us\u0061ge":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","us\u0061ge":{},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","us\u0061ge":{},"us\u0061ge":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":3,"cached_input_tokens":1,"output_tokens":4},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":null,"us\u0061ge":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":-1,"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":1,"cached_input_tokens":2,"output_tokens":5},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
    ] {
        expect(bytes, [8, 2, 5]);
        fallback(&[bytes, b"\n".as_slice(), GOOD].concat());
    }
    for bytes in [
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5},"us\u0061ge":null}"#.as_slice(),
        br#"{"type":"turn.completed","us\u0061ge":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5},"usage":"ignored"}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5},"usage":[]}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5},"us\u0061ge":{}}"#,
        br#"{"type":"turn.completed","us\u0061ge":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5},"usage":{"input_tokens":1,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":-1},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","us\u0061ge":{"input_tokens":null},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":01,"us\u0061ge":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":9223372036854775808,"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":[1,],"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":"bad\q","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
    ] {
        fallback(bytes);
        fallback(&[bytes, b"\n".as_slice(), GOOD].concat());
    }
    expect(&before_good(r#"{"x":1,"x":2}"#), [8, 2, 5]);
}
#[test]
fn only_supported_exact_integer_counts_are_accepted() {
    for number in [
        "-1",
        "-00",
        "-01",
        "-0.0",
        "-0e0",
        "01",
        "1.0",
        "1e0",
        "0.0",
        "8.0",
        "0E+0",
        "-0.5e-1",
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
        for position in 0..3 {
            let mut counts = ["8", "2", "5"];
            counts[position] = number;
            fallback(usage(counts).as_bytes());
        }
    }
    let maximum = i64::MAX.to_string();
    expect(usage([&maximum; 3]).as_bytes(), [i64::MAX; 3]);
}
#[test]
fn exact_negative_zero_is_a_zero_count() {
    for (counts, expected) in [
        (["-0", "0", "5"], [0, 0, 5]),
        (["-0", "-0", "-0"], [0, 0, 0]),
        (["8", "-0", "5"], [8, 0, 5]),
        (["8", "2", "-0"], [8, 2, 0]),
    ] {
        expect(usage(counts).as_bytes(), expected);
    }
    fallback(usage(["-0", "2", "5"]).as_bytes());
}
#[test]
fn nesting_is_bounded_even_in_overwritten_usage_and_nested_events_are_ignored() {
    for (depth, accepted) in [(8, true), (70, false)] {
        for (open, close) in [("[", "]"), (r#"{"x":"#, "}")] {
            let line = format!("{}null{}", open.repeat(depth), close.repeat(depth));
            let overwritten = format!(
                "{{\"type\":\"turn.completed\",\"usage\":{}null{},\"usage\":{{\"input_tokens\":8,\"cached_input_tokens\":2,\"output_tokens\":5}}}}",
                open.repeat(depth),
                close.repeat(depth)
            );
            for bytes in [before_good(&line), overwritten.into_bytes()] {
                if accepted {
                    expect(&bytes, [8, 2, 5]);
                } else {
                    fallback(&bytes);
                }
            }
        }
    }
}
#[test]
fn ffi_guards_and_inclusive_size_limit() {
    assert_eq!(std::mem::size_of::<ForkCounts>(), 24);
    assert_eq!(std::mem::offset_of!(ForkCounts, input), 0);
    assert_eq!(std::mem::offset_of!(ForkCounts, cached), 8);
    assert_eq!(std::mem::offset_of!(ForkCounts, output), 16);
    for n in [i64::MIN, -1, 0, 8_388_609, i64::MAX] {
        // SAFETY: Rejected lengths cause no memory access.
        let counts = unsafe { ccc_fork_json(n, GOOD.as_ptr()) };
        assert_eq!([counts.input, counts.cached, counts.output], [-1; 3]);
    }
    for ptr in [std::ptr::null(), std::ptr::without_provenance(usize::MAX)] {
        // SAFETY: Null and overflowing ranges are rejected before memory access.
        let counts = unsafe { ccc_fork_json(1, ptr) };
        assert_eq!([counts.input, counts.cached, counts.output], [-1; 3]);
    }
    let mut maximum = vec![b' '; 8_388_608];
    maximum[..GOOD.len()].copy_from_slice(GOOD);
    expect(&maximum, [8, 2, 5]);
    maximum.push(b' ');
    fallback(&maximum);
}
#[test]
fn unrelated_signed_fraction_and_exponent_numbers_stay_native() {
    for n in ["-1", "-0", "1.5", "1e-2", "-0.0E+0", "12E3", "-12e+3"] {
        for line in [n.to_owned(), format!("[{n},{{\"v\":[{n}]}}]")] {
            expect(&before_good(&line), [8, 2, 5]);
        }
        let inline = usage(["8", "2", &*format!("5,\"extra\":[{n}]")]);
        let inline = inline.replacen('{', &format!("{{\"m\":{n},"), 1);
        expect(inline.as_bytes(), [8, 2, 5]);
    }
}
#[test]
fn malformed_or_oversized_numbers_request_replay() {
    let reject = |n: &str| {
        fallback(&before_good(n));
        fallback(&before_good(&format!("{{\"meta\":[{n}]}}")));
        fallback(&[GOOD, b"\n".as_slice(), n.as_bytes()].concat());
    };
    for n in [
        "-", "--1", "+1", "1.", ".5", "1e", "1e+", "1.e2", "-01", "1.5.2", "1e2e3", "0x1", "-a",
    ] {
        reject(n);
    }
    let big = "9".repeat(19);
    for n in [big.clone(), format!("-{big}"), format!("{big}.5e-1")] {
        reject(&n);
    }
    for (len, accepted) in [(128, true), (129, false)] {
        let fraction = format!("0.{}", "0".repeat(len - 2));
        for n in [fraction, format!("-1E+{}", "0".repeat(len - 4))] {
            assert_eq!(n.len(), len);
            let bytes = before_good(&format!("{{\"m\":[{n}]}}"));
            if accepted {
                expect(&bytes, [8, 2, 5]);
            } else {
                fallback(&bytes);
            }
        }
    }
}
