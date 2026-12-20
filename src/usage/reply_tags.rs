/// Single-pass summary of the interior. Invalid tags do not stop the scan; only the
/// first unknown tag (> 7) does, because it outranks every other diagnosis.
#[derive(Default)]
struct TagSummary {
    unknown: bool,
    invalid_interior: bool,
    messages: usize,
}

impl TagSummary {
    fn from_interior(interior: &[u8]) -> Self {
        let mut summary = Self::default();
        for &tag in interior {
            match tag {
                5 => {}
                6 => summary.messages += 1,
                0..=7 => summary.invalid_interior = true,
                _ => {
                    summary.unknown = true;
                    return summary;
                }
            }
        }
        summary
    }
}

/// Scalar boundary decision: -1 when any tag is outside 0..=7, 1 for a bad header
/// (checked before the last tag) or a bad last tag, 2 for a failed turn after a
/// valid header, and 0 when a completed turn still requires full diagnosis.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_reply_boundary(first: i64, second: i64, last: i64) -> i64 {
    if ![first, second, last]
        .iter()
        .all(|tag| (0..=7).contains(tag))
    {
        return -1;
    }
    if first != 1 || second != 2 {
        return 1;
    }
    match last {
        4 => 2,
        3 => 0,
        _ => 1,
    }
}

/// Returns a tag diagnosis, or None when exactly one valid message needs UUID checks.
/// Unknown tags take precedence over every boundary and interior diagnosis.
pub(super) fn diagnostic(tags: &[u8]) -> Option<i64> {
    let [first, second, interior @ .., last] = tags else {
        return Some(if tags.iter().any(|&tag| tag > 7) {
            -1
        } else {
            1
        });
    };
    let summary = TagSummary::from_interior(interior);
    if *first > 7 || *second > 7 || *last > 7 || summary.unknown {
        return Some(-1);
    }
    match ccc_reply_boundary(i64::from(*first), i64::from(*second), i64::from(*last)) {
        0 => {}
        code => return Some(code),
    }
    super::reply_body::completed_diagnostic(summary.invalid_interior, summary.messages as u64)
}

#[cfg(test)]
mod tests {
    use super::{ccc_reply_boundary, diagnostic};

    fn reference(tags: &[u8]) -> Option<i64> {
        if tags.iter().any(|&tag| tag > 7) {
            return Some(-1);
        }
        if tags.len() < 3 || tags[0] != 1 || tags[1] != 2 {
            return Some(1);
        }
        let last = tags[tags.len() - 1];
        if last == 4 {
            return Some(2);
        }
        if last != 3 {
            return Some(1);
        }
        let interior = &tags[2..tags.len() - 1];
        if interior.iter().any(|&tag| !matches!(tag, 5 | 6)) {
            return Some(3);
        }
        match interior.iter().filter(|&&tag| tag == 6).count() {
            0 => Some(4),
            1 => None,
            _ => Some(5),
        }
    }

    #[test]
    fn priorities_and_short_sizes() {
        for (tags, expected) in [
            (&[][..], Some(1)),
            (&[1][..], Some(1)),
            (&[8][..], Some(-1)),
            (&[1, 2][..], Some(1)),
            (&[1, 8][..], Some(-1)),
            (&[1, 2, 3][..], Some(4)),
            (&[1, 2, 4][..], Some(2)),
            (&[0, 2, 4][..], Some(1)),
            (&[1, 2, 5, 3][..], Some(4)),
            (&[1, 2, 6, 3][..], None),
            (&[1, 2, 6, 6, 3][..], Some(5)),
            (&[1, 2, 6, 6, 0, 3][..], Some(3)),
            (&[1, 2, 0, 6, 8, 3][..], Some(-1)),
            (&[1, 2, 0, 4][..], Some(2)),
            (&[1, 2, 0, 8, 4][..], Some(-1)),
            (&[0, 2, 0, 8, 4][..], Some(-1)),
            (&[1, 2, 0, 7][..], Some(1)),
            (&[1, 2, 0, 8, 7][..], Some(-1)),
        ] {
            assert_eq!(diagnostic(tags), expected, "{tags:?}");
        }
    }

    #[test]
    fn completed_interior_scan_matches_reference() {
        let interiors: [&[u8]; 7] = [&[], &[5], &[6], &[5, 5], &[5, 6], &[6, 5], &[6, 6]];
        for interior in interiors {
            for last in [3, 4, 8] {
                let tags = [&[1, 2][..], interior, &[last]].concat();
                assert_eq!(diagnostic(&tags), reference(&tags), "{tags:?}");
            }
        }
    }

    #[test]
    fn unknown_after_multiple_invalid_tags_and_bad_header() {
        assert_eq!(diagnostic(&[0, 2, 0, 7, 1, 8, 3]), Some(-1));
        assert_eq!(diagnostic(&[1, 0, 0, 7, 1, 8, 4]), Some(-1));
        assert_eq!(diagnostic(&[7, 7, 0, 7, 0, 8, 6]), Some(-1));
    }

    #[test]
    fn differential_small_inputs() {
        let alphabet = [0, 1, 2, 3, 4, 5, 6, 7, 8, u8::MAX];
        for len in 0..=5 {
            for mut case in 0..alphabet.len().pow(len as u32) {
                let mut tags = [0; 5];
                for tag in &mut tags[..len] {
                    *tag = alphabet[case % alphabet.len()];
                    case /= alphabet.len();
                }
                let tags = &tags[..len];
                assert_eq!(diagnostic(tags), reference(tags), "{tags:?}");
            }
        }
    }

    #[test]
    fn all_unknown_tags_override_failed_boundaries() {
        for unknown in 8..=u8::MAX {
            for position in 0..6 {
                let mut tags = [1, 2, 0, 6, 5, 4];
                tags[position] = unknown;
                assert_eq!(diagnostic(&tags), Some(-1), "{tags:?}");
            }
        }
    }

    #[test]
    fn maximum_abi_length_and_late_invalid_tags() {
        let mut tags = [5; 8192];
        tags[0] = 1;
        tags[1] = 2;
        tags[8191] = 3;
        assert_eq!(diagnostic(&tags), Some(4));
        tags[4096] = 6;
        assert_eq!(diagnostic(&tags), None);
        tags[8190] = 6;
        assert_eq!(diagnostic(&tags), Some(5));
        tags[2] = 0;
        assert_eq!(diagnostic(&tags), Some(3));
        tags[8189] = 8;
        assert_eq!(diagnostic(&tags), Some(-1));
        tags[8191] = 4;
        assert_eq!(diagnostic(&tags), Some(-1));
        tags[8189] = 5;
        assert_eq!(diagnostic(&tags), Some(2));
        tags[0] = 0;
        assert_eq!(diagnostic(&tags), Some(1));
    }

    #[test]
    fn boundary_spot_checks() {
        for (first, second, last, expected) in [
            (1, 2, 3, 0),
            (1, 2, 4, 2),
            (1, 2, 7, 1),
            (0, 2, 4, 1),
            (1, 0, 3, 1),
            (1, 2, 8, -1),
            (8, 0, 0, -1),
            (-1, 2, 3, -1),
            (1, 2, i64::MAX, -1),
        ] {
            assert_eq!(ccc_reply_boundary(first, second, last), expected);
        }
    }

    #[test]
    fn boundary_all_triples() {
        let values: Vec<i64> = (-2..=9).chain([256, i64::MIN, i64::MAX]).collect();
        for &first in &values {
            for &second in &values {
                for &last in &values {
                    let in_range = [first, second, last]
                        .iter()
                        .all(|tag| (0..=7).contains(tag));
                    let expected = match (in_range, first == 1 && second == 2, last) {
                        (false, _, _) => -1,
                        (true, false, _) => 1,
                        (true, true, 4) => 2,
                        (true, true, 3) => 0,
                        (true, true, _) => 1,
                    };
                    assert_eq!(
                        ccc_reply_boundary(first, second, last),
                        expected,
                        "{first} {second} {last}"
                    );
                }
            }
        }
    }

    #[test]
    fn boundary_matches_diagnostic() {
        for first in 0..=9u8 {
            for second in 0..=9u8 {
                for last in 0..=9u8 {
                    let code = ccc_reply_boundary(first.into(), second.into(), last.into());
                    let expected = if code == 0 { None } else { Some(code) };
                    let tags = [first, second, 6, last];
                    assert_eq!(diagnostic(&tags), expected, "{tags:?}");
                }
            }
        }
    }
}
