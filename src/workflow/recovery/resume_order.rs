/// Orders lanes 1..=n topologically, always taking the lowest ready lane next.
///
/// `lo` and `hi` hold one predecessor mask per lane as little-endian bytes.
/// The result packs lane numbers from the low nibble up; invalid input or a
/// cycle yields -1.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_resume_order(n: i64, lo: i64, hi: i64) -> i64 {
    let Ok(count @ 3..=8) = usize::try_from(n) else {
        return -1;
    };
    let (Ok(lo), Ok(hi)) = (u32::try_from(lo), u32::try_from(hi)) else {
        return -1;
    };
    let mut preds = [0_u8; 8];
    preds[..4].copy_from_slice(&lo.to_le_bytes());
    preds[4..].copy_from_slice(&hi.to_le_bytes());

    let limit = u8::MAX >> (8 - count);
    for (lane, &mask) in preds.iter().enumerate() {
        let allowed = if lane < count {
            limit & !(1_u8 << lane)
        } else {
            0
        };
        if mask & !allowed != 0 {
            return -1;
        }
    }

    let mut done = 0_u8;
    let mut order = 0_i64;
    for step in 0..count {
        let is_ready = |lane: &usize| done & (1_u8 << *lane) == 0 && preds[*lane] & !done == 0;
        let Some(lane) = (0..count).find(is_ready) else {
            return -1;
        };
        done |= 1_u8 << lane;
        order |= (lane as i64 + 1) << (4 * step);
    }
    order
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn independent_lanes_keep_numeric_order_and_zero_padding() {
        for (n, expected) in [
            (3, 0x321),
            (4, 0x4321),
            (5, 0x5_4321),
            (6, 0x65_4321),
            (7, 0x765_4321),
            (8, 0x8765_4321),
        ] {
            assert_eq!(ccc_resume_order(n, 0, 0), expected);
        }
    }

    #[test]
    fn predecessors_come_first_and_lowest_ready_lane_wins_each_step() {
        for (n, lo, hi, expected) in [
            (3, 0x0402, 0, 0x123),
            (4, 0x04, 0, 0x4132),
            (5, 0x18, 0, 0x1_5432),
            (8, 0x0402_0100, 0x4020_1008, 0x8765_4321),
            (8, 0x1008_0402, 0x0080_4020, 0x1234_5678),
            (8, 0x8000_0000, 0, 0x4876_5321),
            (8, 0, 0x7f00_0000, 0x8765_4321),
        ] {
            assert_eq!(ccc_resume_order(n, lo, hi), expected);
        }
    }

    #[test]
    fn rejects_counts_and_words_out_of_range() {
        for n in [i64::MIN, -1, 0, 2, 9, i64::MAX] {
            assert_eq!(ccc_resume_order(n, 0, 0), -1);
        }
        for word in [i64::MIN, -1, 1_i64 << 32, i64::MAX] {
            assert_eq!(ccc_resume_order(8, word, 0), -1);
            assert_eq!(ccc_resume_order(8, 0, word), -1);
        }
    }

    #[test]
    fn rejects_unused_bytes_and_predecessors_outside_n() {
        for (n, lo, hi) in [
            (3, 0x0100_0000, 0),
            (3, 0, 0x01),
            (4, 0, 0x01),
            (7, 0, 0x0100_0000),
            (3, 0x08, 0),
            (4, 0x10, 0),
            (7, 0x80, 0),
            (7, 0, 0x80),
        ] {
            assert_eq!(ccc_resume_order(n, lo, hi), -1);
        }
    }

    #[test]
    fn rejects_self_dependency_on_every_lane() {
        for byte in 0..4 {
            assert_eq!(ccc_resume_order(8, 1_i64 << (9 * byte), 0), -1);
            assert_eq!(ccc_resume_order(8, 0, 1_i64 << (9 * byte + 4)), -1);
        }
    }

    #[test]
    fn rejects_cycles_even_when_other_lanes_are_ready() {
        for (n, lo, hi) in [
            (3, 0x0102, 0),
            (3, 0x0002_0104, 0),
            (8, 0, 0x4080_0000),
            (8, 0x10, 0x01),
        ] {
            assert_eq!(ccc_resume_order(n, lo, hi), -1);
        }
    }
}
