//! Legacy single-message packing rules and their generated Python helper.
//!
//! The checked-in `_pack_single` section in `wave/usage/reply_body.py` must
//! equal `python_rules`; the drift test rejects missing, duplicate or
//! reversed markers.

use std::path::PathBuf;

const HEAD: [u8; 2] = [1, 2];
const REASONING: u8 = 5;
const MESSAGE: u8 = 6;
const END: u8 = 3;
const BLOCK: usize = 1024;
const MIN_TOTAL: usize = 2048;
const MAX_TOTAL: usize = 8192;
const FIXED: usize = HEAD.len() + 2;
const TOTALS: [usize; 8] = [4, 64, 2047, 2048, 2049, 8191, 8192, 8193];
const BEGIN: &str = "# BEGIN PACKING RULES by src/usage/packing_rules.rs; do not edit.";
const FINISH: &str = "# END PACKING RULES";
const MISSING: &str = "missing packing marker";
const DUPLICATE: &str = "duplicate packing marker";
const REVERSED: &str = "reversed packing markers";

fn byte_literal(bytes: &[u8]) -> String {
    let body: String = bytes.iter().map(|byte| format!("\\x{byte:02x}")).collect();
    format!("b'{body}'")
}

/// Renders the Python helper section, markers included.
fn python_rules() -> String {
    let head = byte_literal(&HEAD);
    let reasoning = byte_literal(&[REASONING]);
    let message = byte_literal(&[MESSAGE]);
    let end = byte_literal(&[END]);
    let quote = "\"\"\"";
    [
        BEGIN.to_owned(),
        format!("_PACK_BLOCK = {reasoning} * {BLOCK}"),
        String::new(),
        String::new(),
        "def _pack_single(before, after):".to_owned(),
        format!("    {quote}Return legacy single-message tags with shared blocks.{quote}"),
        format!("    total = before + after + {FIXED}"),
        format!("    if not {MIN_TOTAL} <= total <= {MAX_TOTAL}:"),
        format!("        return b''.join(({head}, {reasoning} * before, {message},"),
        format!("                         {reasoning} * after, {end}))"),
        format!("    parts = [{head}]"),
        format!("    parts.extend((_PACK_BLOCK,) * (before // {BLOCK}))"),
        format!("    parts.append(_PACK_BLOCK[:before % {BLOCK}])"),
        format!("    parts.append({message})"),
        format!("    parts.extend((_PACK_BLOCK,) * (after // {BLOCK}))"),
        format!("    parts.append(_PACK_BLOCK[:after % {BLOCK}])"),
        format!("    parts.append({end})"),
        "    return b''.join(parts)".to_owned(),
        FINISH.to_owned(),
    ]
    .join("\n")
}

fn unique(text: &str, marker: &str) -> Result<usize, &'static str> {
    let mut found = text.match_indices(marker).map(|(index, _)| index);
    match (found.next(), found.next()) {
        (Some(index), None) => Ok(index),
        (None, _) => Err(MISSING),
        _ => Err(DUPLICATE),
    }
}

fn section(text: &str) -> Result<&str, &'static str> {
    let begin = unique(text, BEGIN)?;
    let finish = unique(text, FINISH)?;
    if finish < begin {
        return Err(REVERSED);
    }
    Ok(&text[begin..finish + FINISH.len()])
}

fn split(length: usize) -> (usize, usize) {
    (length / BLOCK, length % BLOCK)
}

fn legacy(before: usize, after: usize) -> Vec<u8> {
    let mut tags = HEAD.to_vec();
    tags.resize(HEAD.len() + before, REASONING);
    tags.push(MESSAGE);
    tags.resize(tags.len() + after, REASONING);
    tags.push(END);
    tags
}

/// Mirrors the generated block path; `None` selects the legacy assembly.
fn blocked(before: usize, after: usize) -> Option<Vec<u8>> {
    let total = before.checked_add(after)?.checked_add(FIXED)?;
    if !(MIN_TOTAL..=MAX_TOTAL).contains(&total) {
        return None;
    }
    let block = [REASONING; BLOCK];
    let mut tags = HEAD.to_vec();
    for (index, length) in [before, after].into_iter().enumerate() {
        let (blocks, rest) = split(length);
        for _ in 0..blocks {
            tags.extend_from_slice(&block);
        }
        tags.extend_from_slice(&block[..rest]);
        tags.push(if index == 0 { MESSAGE } else { END });
    }
    Some(tags)
}

fn befores(body: usize) -> Vec<usize> {
    let mut values: Vec<usize> = [0, 1, BLOCK - 1, BLOCK, BLOCK + 1, body / 2, body]
        .into_iter()
        .filter(|&before| before <= body)
        .flat_map(|before| [before, body - before])
        .collect();
    values.sort_unstable();
    values.dedup();
    values
}

fn root() -> PathBuf {
    option_env!("CARGO_MANIFEST_DIR").map_or_else(
        || std::env::current_dir().expect("current directory"),
        PathBuf::from,
    )
}

#[test]
fn split_keeps_quotient_and_remainder_invariants() {
    for length in 0..=MAX_TOTAL {
        let (blocks, rest) = split(length);
        assert_eq!(blocks * BLOCK + rest, length);
        assert!(rest < BLOCK);
    }
    assert_eq!(split(BLOCK - 1), (0, BLOCK - 1));
    assert_eq!(split(BLOCK), (1, 0));
    assert_eq!(split(BLOCK + 1), (1, 1));
    assert_eq!(split(MAX_TOTAL - FIXED), (7, BLOCK - FIXED));
    for before in 0..=MAX_TOTAL - FIXED {
        let after = MAX_TOTAL - FIXED - before;
        assert!(split(before).1 + split(after).1 <= 2 * BLOCK - FIXED);
    }
}

#[test]
fn blocked_packing_matches_legacy_bytes_at_bounds() {
    for total in TOTALS {
        for before in befores(total - FIXED) {
            let after = total - FIXED - before;
            let expected = legacy(before, after);
            assert_eq!(expected.len(), total);
            let actual = blocked(before, after);
            if (MIN_TOTAL..=MAX_TOTAL).contains(&total) {
                assert_eq!(actual.as_deref(), Some(expected.as_slice()));
            } else {
                assert_eq!(actual, None);
            }
        }
    }
    assert_eq!(blocked(usize::MAX, 1), None);
    assert_eq!(blocked(1, usize::MAX - 2), None);
}

#[test]
fn section_rejects_missing_duplicate_and_reversed_markers() {
    let rules = python_rules();
    assert_eq!(section(&rules), Ok(rules.as_str()));
    assert_eq!(section(""), Err(MISSING));
    assert_eq!(section(BEGIN), Err(MISSING));
    assert_eq!(section(FINISH), Err(MISSING));
    assert_eq!(section(&format!("{rules}\n{rules}")), Err(DUPLICATE));
    assert_eq!(section(&format!("{rules}\n{BEGIN}")), Err(DUPLICATE));
    assert_eq!(section(&format!("{rules}\n{FINISH}")), Err(DUPLICATE));
    assert_eq!(section(&format!("{FINISH}\n{BEGIN}")), Err(REVERSED));
}

#[test]
fn checked_in_helper_matches_generator() {
    let root = root();
    if root.join("Cargo.toml.orig").is_file() && !root.join("wave/usage").is_dir() {
        return;
    }
    let path = root.join("wave/usage/reply_body.py");
    let text = std::fs::read_to_string(path).expect("read wave/usage/reply_body.py");
    let expected = python_rules();
    assert_eq!(section(&text), Ok(expected.as_str()));
}
