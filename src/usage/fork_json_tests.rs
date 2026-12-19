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

#[test]
fn realistic_escaped_items_and_reordered_fields() {
    let bytes = br#"{"type":"item.completed","item":{"type":"agent_message","text":"He said \"go\"; C:\\tmp\n\uD83D\uDE00","nested":[true,false,null,{"quoted":"\"type\":\"turn.completed\""}]}}
{"usage":{"output_tokens":5,"input_tokens":8,"cached_input_tokens":2},"extra":{"safe":[0,1]},"type":"turn.completed"}
"#;
    expect(bytes, [8, 2, 5]);
    let prefix = " \t\r\nnull\ntrue\nfalse\n42\n\"한글\"\n[]\n{}\n";
    let mut bytes = prefix.as_bytes().to_vec();
    bytes.extend_from_slice(GOOD);
    bytes.extend_from_slice(b"\r\n \t\n");
    expect(&bytes, [8, 2, 5]);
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
    let mut twice = GOOD.to_vec();
    twice.push(b'\n');
    twice.extend_from_slice(GOOD);
    fallback(&twice);
    expect(
        br#"{"type":"turn.completed","usage":{"input_tokens":0,"cached_input_tokens":0,"output_tokens":0}}"#,
        [0, 0, 0],
    );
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
fn duplicate_relevant_names_and_escaped_identifiers_request_replay() {
    for bytes in [
        br#"{"type":"other","type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#.as_slice(),
        br#"{"type":"turn.completed","usage":{},"usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":1,"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":0,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":0,"output_tokens":5}}"#,
        br#"{"ty\u0070e":"turn.completed","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
        br#"{"type":"turn\u002ecompleted","usage":{"input_tokens":8,"cached_input_tokens":2,"output_tokens":5}}"#,
    ] {
        fallback(bytes);
        let mut combined = bytes.to_vec();
        combined.push(b'\n');
        combined.extend_from_slice(GOOD);
        fallback(&combined);
    }
    let mut unrelated = br#"{"x":1,"x":2}
"#
    .to_vec();
    unrelated.extend_from_slice(GOOD);
    expect(&unrelated, [8, 2, 5]);
}

#[test]
fn only_supported_exact_integer_counts_are_accepted() {
    for number in [
        "-1",
        "-0",
        "01",
        "1.0",
        "1e0",
        "9223372036854775808",
        "true",
        "null",
        "\"8\"",
        "NaN",
        "Infinity",
        "-Infinity",
    ] {
        let bytes = format!(
            "{{\"type\":\"turn.completed\",\"usage\":{{\"input_tokens\":{number},\"cached_input_tokens\":0,\"output_tokens\":5}}}}"
        );
        fallback(bytes.as_bytes());
    }
    expect(
        br#"{"type":"turn.completed","usage":{"input_tokens":9223372036854775807,"cached_input_tokens":9223372036854775807,"output_tokens":9223372036854775807}}"#,
        [i64::MAX; 3],
    );
}

#[test]
fn nesting_is_bounded_and_nested_events_are_ignored() {
    for (depth, accepted) in [(8, true), (70, false)] {
        let mut bytes = format!("{}null{}\n", "[".repeat(depth), "]".repeat(depth)).into_bytes();
        bytes.extend_from_slice(GOOD);
        if accepted {
            expect(&bytes, [8, 2, 5]);
        } else {
            fallback(&bytes);
        }
        let mut bytes =
            format!("{}null{}\n", "{\"x\":".repeat(depth), "}".repeat(depth)).into_bytes();
        bytes.extend_from_slice(GOOD);
        if accepted {
            expect(&bytes, [8, 2, 5]);
        } else {
            fallback(&bytes);
        }
    }
}

#[test]
fn ffi_guards_and_inclusive_size_limit() {
    assert_eq!(
        std::mem::size_of::<ForkCounts>(),
        3 * std::mem::size_of::<i64>()
    );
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
