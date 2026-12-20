/// Single-pass summary of the interior. Invalid tags do not stop the scan; only the
/// first unknown tag (> 7) does, because it outranks every other diagnosis.
#[derive(Default)]
pub(super) struct TagSummary {
    pub(super) unknown: bool,
    pub(super) invalid_interior: bool,
    pub(super) messages: usize,
}

impl TagSummary {
    pub(super) fn from_interior(interior: &[u8]) -> Self {
        let mut summary = Self::default();
        if interior.len() < 61 {
            summary.scan_scalar(interior);
            return summary;
        }

        const FIVES: u64 = 0x0505_0505_0505_0505;
        const LOW_BITS: u64 = 0x0101_0101_0101_0101;
        const LOW_TWO_BITS: u64 = 0x0303_0303_0303_0303;

        let (chunks, remainder) = interior.as_chunks::<16>();
        for chunk in chunks {
            let (words, _) = chunk.as_chunks::<8>();
            let first = u64::from_ne_bytes(words[0]) ^ FIVES;
            let second = u64::from_ne_bytes(words[1]) ^ FIVES;

            // XOR with 5 maps each valid byte to 0 (5) or 3 (6).
            // Reject higher bits and require the two low bits to agree.
            // These repeated-byte masks work with either native byte order.
            let outside = (first | second) & !LOW_TWO_BITS;
            let unequal = ((first ^ (first >> 1)) | (second ^ (second >> 1))) & LOW_BITS;
            if outside == 0 && unequal == 0 {
                summary.messages +=
                    ((first & LOW_BITS).count_ones() + (second & LOW_BITS).count_ones()) as usize;
            } else {
                // Count only the prefix before an unknown, even when another
                // invalid tag or additional messages occur in the same chunk.
                summary.scan_scalar(chunk);
                if summary.unknown {
                    return summary;
                }
            }
        }
        summary.scan_scalar(remainder);
        summary
    }

    fn scan_scalar(&mut self, tags: &[u8]) {
        for &tag in tags {
            match tag {
                5 => {}
                6 => self.messages += 1,
                0..=7 => self.invalid_interior = true,
                _ => {
                    self.unknown = true;
                    return;
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::TagSummary;

    fn reference(interior: &[u8]) -> TagSummary {
        let mut summary = TagSummary::default();
        for &tag in interior {
            if tag > 7 {
                summary.unknown = true;
                break;
            }
            if tag == 6 {
                summary.messages += 1;
            } else if tag != 5 {
                summary.invalid_interior = true;
            }
        }
        summary
    }

    fn assert_matches_reference(interior: &[u8]) {
        let actual = TagSummary::from_interior(interior);
        let expected = reference(interior);
        assert_eq!(
            (actual.unknown, actual.invalid_interior, actual.messages),
            (
                expected.unknown,
                expected.invalid_interior,
                expected.messages
            ),
            "interior length {}",
            interior.len()
        );
    }

    #[test]
    fn valid_patterns_across_chunk_and_scalar_thresholds() {
        let mut tags = [5; 8189];
        for len in [
            0, 1, 7, 8, 15, 16, 17, 31, 32, 33, 47, 48, 49, 59, 60, 61, 62, 63, 64, 65, 79, 80, 81,
            95, 96, 97, 127, 128, 129, 8189,
        ] {
            for pattern in 0..6 {
                for (index, tag) in tags[..len].iter_mut().enumerate() {
                    *tag = match pattern {
                        0 => 5,
                        1 => 6,
                        2 => 5 + (index % 2) as u8,
                        3 => 5 + ((index / 16) % 2) as u8,
                        4 => {
                            if index < len / 2 {
                                5
                            } else {
                                6
                            }
                        }
                        _ => {
                            if (index * 7 + 3) % 11 < 5 {
                                5
                            } else {
                                6
                            }
                        }
                    };
                }
                assert_matches_reference(&tags[..len]);
            }
        }
    }

    #[test]
    fn invalid_tags_at_chunk_transition_and_tail_boundaries() {
        let mut tags = [5; 8189];
        for len in [15, 16, 17, 60, 61, 62, 63, 64, 65, 79, 80, 81, 8189] {
            for parity in 0..2 {
                for (index, tag) in tags[..len].iter_mut().enumerate() {
                    *tag = 5 + ((index + parity) % 2) as u8;
                }
                for position in [
                    0,
                    1,
                    7,
                    8,
                    15,
                    16,
                    17,
                    31,
                    32,
                    33,
                    47,
                    48,
                    49,
                    59,
                    60,
                    61,
                    62,
                    63,
                    64,
                    65,
                    len - 3,
                    len - 2,
                    len - 1,
                ] {
                    if position >= len {
                        continue;
                    }
                    let original = tags[position];
                    for invalid in [0, 7, 8, 255] {
                        tags[position] = invalid;
                        assert_matches_reference(&tags[..len]);
                    }
                    tags[position] = original;
                }
            }
        }
    }

    #[test]
    fn ordinary_errors_do_not_hide_unknowns_or_count_their_suffix() {
        let mut tags = [6; 8189];
        for len in [60, 61, 62, 64, 65, 81, 8189] {
            for position in [
                1,
                7,
                8,
                15,
                16,
                17,
                31,
                32,
                47,
                48,
                59,
                60,
                61,
                62,
                63,
                64,
                len - 2,
                len - 1,
            ] {
                if position >= len {
                    continue;
                }
                for invalid in [0, 7] {
                    for unknown in [8, 255] {
                        tags[..len].fill(6);
                        tags[0] = invalid;
                        tags[position] = unknown;
                        assert_matches_reference(&tags[..len]);
                        let summary = TagSummary::from_interior(&tags[..len]);
                        assert!(summary.unknown);
                        assert!(summary.invalid_interior);
                        assert_eq!(summary.messages, position - 1);
                    }
                }
            }
        }
    }

    #[test]
    fn first_unknown_stops_before_later_errors_and_messages() {
        let mut tags = [6; 8189];
        for len in [1, 16, 60, 61, 64, 65, 8189] {
            for unknown in [8, 255] {
                tags[..len].fill(6);
                tags[0] = unknown;
                if len > 1 {
                    tags[len - 1] = 7;
                }
                if len > 2 {
                    tags[len - 2] = 255;
                }
                assert_matches_reference(&tags[..len]);
                let summary = TagSummary::from_interior(&tags[..len]);
                assert!(summary.unknown);
                assert!(!summary.invalid_interior);
                assert_eq!(summary.messages, 0);
            }
        }
    }
}
