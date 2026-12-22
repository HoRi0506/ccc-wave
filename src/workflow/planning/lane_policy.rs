#[unsafe(no_mangle)]
pub extern "C" fn ccc_lane_shape(n: i64, first_mask: i64) -> i64 {
    match (n, first_mask) {
        (1, 1) | (2, 3) => 0,
        (2, 1) => 1,
        (2, 2) => 2,
        _ => -1,
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_lane_predecessors(lo: i64, hi: i64, selected: i64) -> i64 {
    let (Ok(lo), Ok(hi)) = (u32::try_from(lo), u32::try_from(hi)) else {
        return -1;
    };
    let Ok(selected) = u8::try_from(selected) else {
        return -1;
    };
    let mut predecessors = 0_u32;
    for lane in 0..8 {
        if selected & (1 << lane) != 0 {
            let word = if lane < 4 { lo } else { hi };
            predecessors |= (word >> ((lane % 4) * 8)) & 0xff;
        }
    }
    i64::from(predecessors)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shapes_cover_valid_and_invalid_pairs() {
        for n in 0..=3 {
            for mask in 0..=4 {
                let expected = match (n, mask) {
                    (1, 1) | (2, 3) => 0,
                    (2, 1) => 1,
                    (2, 2) => 2,
                    _ => -1,
                };
                assert_eq!(ccc_lane_shape(n, mask), expected);
            }
        }
        for invalid in [i64::MIN, -1, i64::MAX] {
            assert_eq!(ccc_lane_shape(invalid, 1), -1);
            assert_eq!(ccc_lane_shape(2, invalid), -1);
        }
    }

    #[test]
    fn predecessors_select_each_little_endian_row() {
        let lo = 0x0804_0201;
        let hi = 0x8040_2010;
        for selected in 0..=255 {
            assert_eq!(ccc_lane_predecessors(lo, hi, selected), selected);
        }
        assert_eq!(ccc_lane_predecessors(0, 0, 255), 0);
        assert_eq!(ccc_lane_predecessors(0x80, 1 << 24, 129), 129);
    }

    #[test]
    fn predecessors_combine_overlapping_rows() {
        assert_eq!(ccc_lane_predecessors(0x0301, 0x0500_0000, 131), 7);
        let word = i64::from(u32::MAX);
        assert_eq!(ccc_lane_predecessors(word, word, 0), 0);
        for lane in 0..8 {
            assert_eq!(ccc_lane_predecessors(word, word, 1 << lane), 255);
        }
    }

    #[test]
    fn predecessors_reject_invalid_words_and_selection() {
        for invalid in [i64::MIN, -1, i64::from(u32::MAX) + 1, i64::MAX] {
            assert_eq!(ccc_lane_predecessors(invalid, 0, 0), -1);
            assert_eq!(ccc_lane_predecessors(0, invalid, 0), -1);
        }
        for invalid in [i64::MIN, -1, 256, i64::MAX] {
            assert_eq!(ccc_lane_predecessors(0, 0, invalid), -1);
        }
    }
}
