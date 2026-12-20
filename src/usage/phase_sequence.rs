//! Allocation-free classification of caller-tagged agent_message sequences.

/// Classifies tags without allocating or parsing JSON.
///
/// Tags are 0 (absent phase), 1 (commentary), 2 (final_answer), and 3 (invalid).
/// Returns 0 when every tag is 0, the length when the last tag is 2 and all
/// earlier tags are 1, and -2 for any other sequence of defined tags. Any tag
/// above 3 returns -1 even when the sequence would otherwise be rejected.
/// Empty input returns -1. Callers keep their own length guards.
pub(super) fn classify(tags: &[u8]) -> i64 {
    // Unknown tags win over rejection regardless of their position.
    if tags.iter().any(|&tag| tag > 3) {
        return -1;
    }
    let Some((&last, head)) = tags.split_last() else {
        return -1;
    };
    if last == 0 && head.iter().all(|&tag| tag == 0) {
        0
    } else if last == 2 && head.iter().all(|&tag| tag == 1) {
        // Slice lengths never exceed isize::MAX, so this cannot fail.
        i64::try_from(tags.len()).unwrap_or(-1)
    } else {
        -2
    }
}

#[cfg(test)]
mod tests {
    use super::super::{MAX_TAGS, select_phase};
    use super::classify;

    /// Independent count-based oracle for the classification rules.
    fn oracle(tags: &[u8]) -> i64 {
        if tags.is_empty() || tags.iter().any(|&tag| tag >= 4) {
            return -1;
        }
        let count = |wanted: u8| tags.iter().filter(|&&tag| tag == wanted).count();
        let len = tags.len();
        if count(0) == len {
            0
        } else if count(2) == 1 && count(1) == len - 1 && tags[len - 1] == 2 {
            len as i64
        } else {
            -2
        }
    }

    fn check(tags: &[u8]) {
        let expected = oracle(tags);
        assert_eq!(classify(tags), expected, "classify: {tags:?}");
        assert_eq!(select_phase(tags), expected, "select_phase: {tags:?}");
    }

    fn for_each_sequence(len: usize, mut visit: impl FnMut(&[u8])) {
        let mut tags = vec![0u8; len];
        loop {
            visit(&tags);
            let mut position = 0;
            loop {
                if position == len {
                    return;
                }
                tags[position] += 1;
                if tags[position] < 5 {
                    break;
                }
                tags[position] = 0;
                position += 1;
            }
        }
    }

    #[test]
    fn short_sequences_over_tags_zero_to_four_match_the_oracle() {
        for len in 0..=5 {
            for_each_sequence(len, check);
        }
    }

    #[test]
    fn boundary_sequences_match_the_oracle() {
        let mut tags = [0u8; MAX_TAGS];
        check(&tags);
        assert_eq!(classify(&tags), 0);
        tags.fill(1);
        check(&tags);
        assert_eq!(classify(&tags), -2);
        tags[MAX_TAGS - 1] = 2;
        check(&tags);
        assert_eq!(classify(&tags), MAX_TAGS as i64);
        check(&tags[1..]);
        assert_eq!(classify(&tags[1..]), MAX_TAGS as i64 - 1);
        tags[0] = 2;
        check(&tags);
        assert_eq!(classify(&tags), -2);
        tags[0] = 4;
        check(&tags);
        assert_eq!(classify(&tags), -1);
        tags[0] = 1;
        tags[MAX_TAGS - 1] = u8::MAX;
        check(&tags);
        assert_eq!(classify(&tags), -1);
    }

    #[test]
    fn length_guards_stay_in_select_phase() {
        let tags = [0u8; MAX_TAGS + 1];
        assert_eq!(classify(&tags), 0);
        assert_eq!(select_phase(&tags), -1);
        assert_eq!(classify(&[]), -1);
        assert_eq!(select_phase(&[]), -1);
    }

    #[test]
    fn unknown_tags_outrank_rejection_everywhere() {
        for tag in 4..=u8::MAX {
            for tags in [
                [tag, 2, 2],
                [3, tag, 0],
                [1, 2, tag],
                [0, 0, tag],
                [2, 1, tag],
            ] {
                check(&tags);
                assert_eq!(classify(&tags), -1, "{tags:?}");
            }
        }
    }
}
