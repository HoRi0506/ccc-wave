use super::parse;

type Counts = Option<(i64, i64, i64)>;

const OK: Counts = Some((11, 3, 7));
const USAGE: &str = r#"{"input_tokens":11,"cached_input_tokens":3,"output_tokens":7}"#;
const RESERVED: [&str; 5] = [
    "type",
    "usage",
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
];

fn counts(text: &str) -> Counts {
    parse(text.as_bytes()).map(|c| (c.input, c.cached, c.output))
}

fn completed(extra: &str) -> String {
    format!(r#"{{"type":"turn.completed","usage":{USAGE}{extra}}}"#)
}

fn with_key(key: &str) -> String {
    completed(&format!(r#","{key}":0"#))
}

fn with_type(value: &str) -> String {
    format!(r#"{{"type":"{value}"}}"#) + "\n" + &completed("")
}

fn key_positions(key: &str) -> [String; 4] {
    [
        with_key(key),
        completed(&format!(r#","meta":{{"a":[{{"{key}":0}}]}}"#)),
        format!(
            r#"{{"type":"turn.completed","usage":{{"{key}":1,{}}}"#,
            &USAGE[1..]
        ),
        format!(r#"{{"{key}":"x"}}"#) + "\n" + &completed(""),
    ]
}

fn escape_all(word: &str, upper: bool) -> String {
    word.bytes()
        .map(|b| {
            if upper {
                format!("\\u{b:04X}")
            } else {
                format!("\\u{b:04x}")
            }
        })
        .collect()
}

fn escape_at(word: &str, index: usize) -> String {
    let byte = word.as_bytes()[index];
    format!("{}\\u{byte:04x}{}", &word[..index], &word[index + 1..])
}

fn aliases(word: &str) -> Vec<String> {
    let mut all = vec![escape_all(word, false), escape_all(word, true)];
    all.extend((0..word.len()).map(|index| escape_at(word, index)));
    all
}

fn assert_unrelated(keys: &[&str], values: &[&str]) {
    for key in keys {
        for text in key_positions(key) {
            assert_eq!(counts(&text), OK, "{text}");
        }
    }
    for value in values {
        assert_eq!(counts(&with_type(value)), OK, "{value}");
    }
}

#[test]
fn reserved_key_aliases_match_plain_keys() {
    for word in RESERVED {
        let plain = key_positions(word);
        for key in aliases(word) {
            for (text, plain) in key_positions(&key).iter().zip(&plain) {
                assert_eq!(counts(text), counts(plain), "{text}");
            }
        }
    }
}

#[test]
fn completed_value_aliases_are_recognized() {
    for value in aliases("turn.completed") {
        assert_eq!(counts(&with_type(&value)), None, "{value}");
        let nested = completed(&format!(r#","meta":{{"type":"{value}"}}"#));
        assert_eq!(counts(&nested), OK, "{value}");
        let event = format!(r#"{{"type":"{value}","usage":{USAGE}}}"#);
        assert_eq!(counts(&event), OK, "{value}");
        assert_eq!(counts(&format!("{event}\n{}", completed(""))), None);
    }
}

#[test]
fn double_backslash_is_literal() {
    assert_unrelated(
        &[r"ty\\u0070e", r"\\u0074ype", r"usage\\", r"\\usage"],
        &[
            r"turn\\u002ecompleted",
            r"turn.completed\\",
            r"\\turn.completed",
        ],
    );
}

#[test]
fn non_ascii_surrogate_and_simple_escapes_are_unrelated() {
    assert_unrelated(
        &[
            r"typ\u00e9",
            r"\u0074yp\u00C9",
            r"type\ud83d\ude00",
            r"t\ud800ype",
            r"ty\/pe",
            r#"ty\"pe"#,
            r"type\n",
            r"\u0054ype",
            "typé",
            r"\uff54ype",
            r"usag\u0000e",
            r"input\btokens",
        ],
        &[
            r"turn\u2024completed",
            r"turn\ud800.completed",
            r"turn.completed\u00e9",
            r"turn\/completed",
            r"turn.\u0043ompleted",
            r"turn\tcompleted",
            r"turn\ud83d\ude00completed",
        ],
    );
}

#[test]
fn near_miss_prefix_and_suffix_are_unrelated() {
    assert_unrelated(
        &[
            r"typ\u0065s",
            r"x\u0074ype",
            r"\u00741ype",
            r"usage\u0073",
            r"input_tokens\u005f",
            r"\u0063ached_input_token",
            r"output\u005Ftokens_",
            r"\u0074yp",
            r"\u0020type",
            r"\u0075sage ",
        ],
        &[
            r"turn.complete\u0064s",
            r"\u0020turn.completed",
            r"turn.complet\u0065",
            r"xturn\u002ecompleted",
            r"turn\u002e",
            r"\u0074",
        ],
    );
}

#[test]
fn malformed_escapes_fail() {
    for key in [
        r"ty\u007",
        r"ty\u00zze",
        r"ty\qe",
        r"ty\u",
        r"ty\x41",
        r"x\u00g0",
        r"x\U0079",
        "a\\u0062\u{1}",
    ] {
        assert_eq!(counts(&with_key(key)), None, "{key}");
    }
    for value in [r"turn\u002", r"turn\u002Gcompleted", r"turn\.completed"] {
        assert_eq!(counts(&with_type(value)), None, "{value}");
    }
    let unterminated = completed("") + "\n" + r#"{"a\u0062"#;
    assert_eq!(counts(&unterminated), None);
    let mut raw = completed("").into_bytes();
    raw.extend_from_slice(b"\n{\"k\\u0061\xff\":0}");
    assert!(parse(&raw).is_none());
    let mut raw = b"{\"\\u0074ag\":\"\xc3\"}\n".to_vec();
    raw.extend_from_slice(completed("").as_bytes());
    assert!(parse(&raw).is_none());
}

#[test]
fn unrelated_escaped_values_keep_validation() {
    for extra in [
        r#","x\u0079":1.5e3"#,
        r#","x\u0079":-1"#,
        r#","x\u0079":[1,{"a":"\u0062"}]"#,
        r#","\u0074ag":"turn\u002ecompleted""#,
        r#","x\u0079":null"#,
        r#","x\u0079":{"type":"other\u0021"}"#,
    ] {
        assert_eq!(counts(&completed(extra)), OK, "{extra}");
    }
    for extra in [
        r#","x\u0079":NaN"#,
        r#","x\u0079":tru"#,
        r#","x\u0079":"#,
        r#","x\u0079"0"#,
        r#","x\u0079":[1,]"#,
        r#","x\u0079":{"input_tokens":"\u0031"}"#,
    ] {
        assert_eq!(counts(&completed(extra)), None, "{extra}");
    }
}

#[test]
fn nested_duplicate_and_trailing_errors() {
    assert_eq!(counts(&completed(r#","a\u0062":1,"a\u0062":2"#)), OK);
    assert_eq!(counts(&completed(r#","typ\u0065x":1,"type":"x""#)), None);
    assert_eq!(counts(&completed(r#","x\u0079":1,"usage":{}"#)), None);
    let deep = completed(r#","m":{"n":[{"x\u0079":{"t\u0079pe\u0021":"turn\u002ecomplete"}}]}"#);
    assert_eq!(counts(&deep), OK);
    let line = completed(r#","a\u0062":1"#);
    for text in [
        format!("{line} x"),
        format!("{line},"),
        format!("{line}\n{line}"),
    ] {
        assert_eq!(counts(&text), None, "{text}");
    }
    assert_eq!(counts(&format!("{line}\r\n\n")), OK);
}
