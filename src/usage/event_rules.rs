//! Owns the interior event classification rules for long rejected replies.
//!
//! The rules below deterministically generate the Python-only
//! `_interior_tag(event)` checked into `wave/usage/reply_body.py` between
//! dedicated `EVENT RULES` markers, so Python tags each event once without
//! per-event FFI calls or re-serialization. This module only generates and
//! verifies; wiring into long replies happens in a later module.

const BEGIN_PREFIX: &str = "# BEGIN EVENT RULES";
const BEGIN: &str = "# BEGIN EVENT RULES by src/usage/event_rules.rs; do not edit.";
const END: &str = "# END EVENT RULES";
const CHECKED_IN: &str = "wave/usage/reply_body.py";

/// Tag for events that are not exact dicts.
const NON_OBJECT_TAG: u8 = 0;
/// Item type and allowed event kinds for reasoning events.
const REASONING_TYPE: &str = "reasoning";
const REASONING_KINDS: [&str; 3] = ["item.started", "item.updated", "item.completed"];
const REASONING_TAG: u8 = 5;
/// Item type, required text key and event kind for agent messages.
const MESSAGE_TYPE: &str = "agent_message";
const MESSAGE_TEXT_KEY: &str = "text";
const MESSAGE_KIND: &str = "item.completed";
const MESSAGE_TAG: u8 = 6;
/// Tag for any other exact-dict interior event.
const OTHER_TAG: u8 = 7;

/// Quotes a rule string as a Python literal; rejects anything needing escapes.
fn py_str(value: &str) -> String {
    assert!(
        !value.is_empty()
            && value
                .bytes()
                .all(|byte| byte.is_ascii_graphic() && byte != b'\'' && byte != b'\\'),
        "rule string needs escaping: {value:?}"
    );
    format!("'{value}'")
}

/// Generates the marked Python section, preserving `_reply_tag`'s interior
/// order: exact dict check, `type` then `item` lookups, then repeated
/// `item.get('type')` comparisons.
fn generate() -> String {
    let mut lines = vec![
        BEGIN.to_owned(),
        "def _interior_tag(event):".to_owned(),
        format!(
            "    \"\"\"Return {REASONING_TAG} reasoning, {MESSAGE_TAG} message, \
             {OTHER_TAG} other or {NON_OBJECT_TAG} non-dict.\"\"\""
        ),
        "    if type(event) is not dict:".to_owned(),
        format!("        return {NON_OBJECT_TAG}"),
        "    kind = event.get('type')".to_owned(),
        "    item = event.get('item')".to_owned(),
        "    if type(item) is dict:".to_owned(),
        format!(
            "        if item.get('type') == {} and kind in (",
            py_str(REASONING_TYPE)
        ),
    ];
    lines.extend(
        REASONING_KINDS
            .iter()
            .map(|kind| format!("            {},", py_str(kind))),
    );
    lines.extend([
        "        ):".to_owned(),
        format!("            return {REASONING_TAG}"),
        format!(
            "        if (item.get('type') == {} and {} in item",
            py_str(MESSAGE_TYPE),
            py_str(MESSAGE_TEXT_KEY)
        ),
        format!("                and kind == {}):", py_str(MESSAGE_KIND)),
        format!("            return {MESSAGE_TAG}"),
        format!("    return {OTHER_TAG}"),
        END.to_owned(),
    ]);
    let mut out = lines.join("\n");
    out.push('\n');
    out
}

/// Finds the only line starting with `prefix`, returning its byte range.
fn marker(source: &str, prefix: &str) -> Result<(usize, usize), String> {
    let mut found = None;
    let mut start = 0;
    for line in source.split_inclusive('\n') {
        let end = start + line.len();
        if line.trim_start().starts_with(prefix) && found.replace((start, end)).is_some() {
            return Err(format!("duplicate marker: {prefix}"));
        }
        start = end;
    }
    found.ok_or_else(|| format!("missing marker: {prefix}"))
}

/// Returns the checked-in section from its BEGIN line through its END line.
fn section(source: &str) -> Result<&str, String> {
    let (begin, _) = marker(source, BEGIN_PREFIX)?;
    let (end_start, end) = marker(source, END)?;
    if end_start < begin {
        return Err(format!("{END} precedes {BEGIN_PREFIX}"));
    }
    Ok(&source[begin..end])
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn checked_in_section_matches_generator() {
        let root = option_env!("CARGO_MANIFEST_DIR")
            .map_or_else(|| std::env::current_dir().expect("cwd"), PathBuf::from);
        if root.join("Cargo.toml.orig").is_file() && !root.join("wave/usage").exists() {
            return;
        }
        let path = root.join(CHECKED_IN);
        let source = std::fs::read_to_string(&path)
            .unwrap_or_else(|error| panic!("{}: {error}", path.display()));
        let expected = generate();
        assert_eq!(section(&source), Ok(expected.as_str()));
    }

    #[test]
    fn generator_is_deterministic_and_uses_rules() {
        let body = generate();
        assert_eq!(body, generate());
        assert!(BEGIN.starts_with(BEGIN_PREFIX));
        assert!(body.starts_with(BEGIN) && body.ends_with(&format!("{END}\n")));
        for text in REASONING_KINDS.iter().chain(&[
            REASONING_TYPE,
            MESSAGE_TYPE,
            MESSAGE_TEXT_KEY,
            MESSAGE_KIND,
        ]) {
            assert!(body.contains(&py_str(text)), "{text}");
        }
        for tag in [NON_OBJECT_TAG, REASONING_TAG, MESSAGE_TAG, OTHER_TAG] {
            assert!(body.contains(&format!("return {tag}\n")), "{tag}");
        }
        let mut tags = [NON_OBJECT_TAG, REASONING_TAG, MESSAGE_TAG, OTHER_TAG];
        tags.sort_unstable();
        assert!(tags.windows(2).all(|pair| pair[0] != pair[1]));
    }

    #[test]
    fn markers_must_appear_once_in_order() {
        let body = generate();
        assert_eq!(section(&body), Ok(body.as_str()));
        let wrapped = format!("before\n{body}after\n");
        assert_eq!(section(&wrapped), Ok(body.as_str()));
        let legacy = format!(
            "# BEGIN GENERATED by src/usage/reply_patterns.rs; do not edit.\n{body}# END GENERATED\n"
        );
        assert_eq!(section(&legacy), Ok(body.as_str()));
        let missing_begin = body.replacen(BEGIN, "# moved", 1);
        let missing_end = body.replacen(END, "# moved", 1);
        for (source, error) in [
            (missing_begin, "missing marker"),
            (missing_end, "missing marker"),
            (format!("{BEGIN}\n{body}"), "duplicate marker"),
            (format!("{body}{END}\n"), "duplicate marker"),
            (format!("    {BEGIN}\n{body}"), "duplicate marker"),
            (format!("{END}\n{BEGIN}\n"), "precedes"),
            (String::new(), "missing marker"),
        ] {
            let result = section(&source);
            assert!(
                result
                    .as_ref()
                    .is_err_and(|message| message.contains(error)),
                "{source:?} -> {result:?}"
            );
        }
    }

    #[test]
    #[should_panic(expected = "rule string needs escaping")]
    fn python_literals_reject_escapes() {
        let _ = py_str("a'b");
    }
}
