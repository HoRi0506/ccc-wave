/// Returns the sole completed tag's 1-based position, zero for none/multiple,
/// or -1 if any tag is outside 0/1.
pub(super) fn turn_index(tags: &[u8]) -> i64 {
    let mut position = 0;
    for (index, &tag) in tags.iter().enumerate() {
        match tag {
            0 => {}
            1 if position == 0 => position = index as i64 + 1,
            1 => {
                return if tags[index + 1..].iter().all(|&remaining| remaining <= 1) {
                    0
                } else {
                    -1
                };
            }
            _ => return -1,
        }
    }
    position
}

#[cfg(test)]
mod tests {
    use super::turn_index;

    fn oracle(tags: &[u8]) -> i64 {
        if tags.iter().any(|&tag| tag > 1) {
            return -1;
        }
        let positions: Vec<_> = tags
            .iter()
            .enumerate()
            .filter_map(|(index, &tag)| (tag == 1).then_some(index as i64 + 1))
            .collect();
        match positions.as_slice() {
            [position] => *position,
            _ => 0,
        }
    }

    #[test]
    fn exhaustive_short_inputs_match_independent_oracle() {
        for len in 0..=8_u32 {
            for encoded in 0..3_usize.pow(len) {
                let mut remaining = encoded;
                let mut tags = vec![0; len as usize];
                for tag in &mut tags {
                    *tag = (remaining % 3) as u8;
                    remaining /= 3;
                }
                assert_eq!(turn_index(&tags), oracle(&tags), "{tags:?}");
            }
        }
    }

    #[test]
    fn maximum_length_none_single_and_duplicates() {
        let mut tags = [0; 8192];
        assert_eq!(turn_index(&tags), 0);
        tags[8191] = 1;
        assert_eq!(turn_index(&tags), 8192);
        tags[0] = 1;
        assert_eq!(turn_index(&tags), 0);
        tags[8191] = 0;
        assert_eq!(turn_index(&tags), 1);
        tags[1] = 1;
        assert_eq!(turn_index(&tags), 0);
    }

    #[test]
    fn maximum_length_invalid_tags_always_win() {
        for invalid in [2, u8::MAX] {
            for index in [0, 1, 4096, 8191] {
                let mut tags = [0; 8192];
                tags[2] = 1;
                tags[3] = 1;
                tags[index] = invalid;
                assert_eq!(turn_index(&tags), -1);
            }
            let mut tags = [0; 8192];
            tags[0] = 1;
            tags[8191] = invalid;
            assert_eq!(turn_index(&tags), -1);
            tags[0] = 0;
            assert_eq!(turn_index(&tags), -1);
        }
    }
}
