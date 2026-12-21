use std::{fs, path::PathBuf};

// Ordered by capacity: choose the smallest width covering the maximum position.
const WIDTHS: [(char, u64); 3] = [
    ('H', u16::MAX as u64),
    ('I', u32::MAX as u64),
    ('Q', u64::MAX),
];

fn code_for_position(position: u64) -> char {
    WIDTHS
        .iter()
        .find(|(_, maximum)| position <= *maximum)
        .expect("the u64 width covers every u64 position")
        .0
}

fn code_for_length(length: u128) -> Option<char> {
    // Empty input needs no positions and retains the smallest width.
    u64::try_from(length.saturating_sub(1))
        .ok()
        .map(code_for_position)
}

fn python_selection() -> String {
    let [(small, _), (middle, middle_max), (large, _)] = WIDTHS;
    let middle_length = u128::from(middle_max) + 1;
    format!(
        "            code = \"{small}\" if (length := len(frames)) <= _UINT16_FRAMES else (\"{middle}\" if length <= {middle_length} else \"{large}\")"
    )
}

fn assignments<'a>(source: &'a str, name: &str) -> Vec<&'a str> {
    source
        .lines()
        .filter(|line| {
            line.trim_start()
                .strip_prefix(name)
                .is_some_and(|tail| tail.trim_start().starts_with('='))
        })
        .collect()
}

#[test]
fn maximum_position_selects_the_smallest_unsigned_width() {
    let small_end = u64::from(u16::MAX);
    let middle_end = u64::from(u32::MAX);
    for (position, expected) in [
        (0, 'H'),
        (small_end - 1, 'H'),
        (small_end, 'H'),
        (small_end + 1, 'I'),
        (small_end + 2, 'I'),
        (middle_end - 1, 'I'),
        (middle_end, 'I'),
        (middle_end + 1, 'Q'),
        (middle_end + 2, 'Q'),
        (u64::MAX - 1, 'Q'),
        (u64::MAX, 'Q'),
    ] {
        assert_eq!(code_for_position(position), expected, "position {position}");
    }
}

#[test]
fn total_length_includes_the_last_position() {
    let small_end = u128::from(u16::MAX);
    let middle_end = u128::from(u32::MAX);
    let large_end = u128::from(u64::MAX);
    for (length, expected) in [
        (0, Some('H')),
        (1, Some('H')),
        (small_end, Some('H')),
        (small_end + 1, Some('H')),
        (small_end + 2, Some('I')),
        (small_end + 3, Some('I')),
        (middle_end - 1, Some('I')),
        (middle_end, Some('I')),
        (middle_end + 1, Some('I')),
        (middle_end + 2, Some('Q')),
        (middle_end + 3, Some('Q')),
        (large_end, Some('Q')),
        (large_end + 1, Some('Q')),
        (large_end + 2, None),
        (u128::MAX, None),
    ] {
        assert_eq!(code_for_length(length), expected, "length {length}");
    }
}

#[test]
fn python_selection_matches_the_width_policy_exactly_once() {
    let root = option_env!("CARGO_MANIFEST_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::current_dir().expect("current directory must be readable"));
    // Packaged crates may omit the Python tree.
    if root.join("Cargo.toml.orig").exists() && !root.join("wave/usage").is_dir() {
        return;
    }
    let path = root.join("wave/usage/message_phase.py");
    let source = fs::read_to_string(&path)
        .unwrap_or_else(|error| panic!("cannot read {}: {error}", path.display()));
    let expected = python_selection();
    assert_eq!(
        assignments(&source, "code"),
        vec![expected.as_str()],
        "the width selection must be one unique, exact physical line"
    );
    let constant = format!("_UINT16_FRAMES = {}", u128::from(WIDTHS[0].1) + 1);
    assert_eq!(
        assignments(&source, "_UINT16_FRAMES"),
        vec![constant.as_str()],
        "the existing uint16 frame limit and its spacing must remain unchanged"
    );
    assert!(source.lines().count() <= 250, "Python exceeds 250 lines");
}
