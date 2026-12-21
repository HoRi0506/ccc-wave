use super::valid_mask;

/// Selects eligible tickets that were not inherited; the lowest bit is the first ticket.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_cleanup_mask(width: i64, eligible: i64, inherited: i64) -> i64 {
    if !(0..=8).contains(&width) {
        return -1;
    }
    let limit = (1_i64 << width) - 1;
    if !valid_mask(eligible, limit) || !valid_mask(inherited, limit) {
        return -1;
    }
    eligible & !inherited
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_valid_combination_selects_only_uninherited_tickets() {
        for width in 0..=8 {
            for eligible in 0..1_i64 << width {
                for inherited in 0..1_i64 << width {
                    let mut expected = 0;
                    let mut ticket = 1;
                    for _ in 0..width {
                        if (eligible / ticket) % 2 == 1 && (inherited / ticket) % 2 == 0 {
                            expected += ticket;
                        }
                        ticket *= 2;
                    }
                    assert_eq!(ccc_cleanup_mask(width, eligible, inherited), expected);
                }
            }
        }
    }

    #[test]
    fn lowest_bit_is_the_first_ticket() {
        assert_eq!(ccc_cleanup_mask(3, 0b111, 0b110), 0b001);
        assert_eq!(ccc_cleanup_mask(3, 0b111, 0b001), 0b110);
        assert_eq!(ccc_cleanup_mask(8, 255, 127), 128);
    }

    #[test]
    fn invalid_width_is_rejected_for_any_masks() {
        for width in [i64::MIN, -1, 9, 63, 64, i64::MAX] {
            for mask in [i64::MIN, -1, 0, 1, i64::MAX] {
                assert_eq!(ccc_cleanup_mask(width, mask, 0), -1);
                assert_eq!(ccc_cleanup_mask(width, 0, mask), -1);
            }
        }
    }

    #[test]
    fn out_of_range_masks_are_rejected_before_selection() {
        for width in 0..=8 {
            let bound = 1_i64 << width;
            for invalid in [i64::MIN, -1, bound, bound + 1, i64::MAX] {
                for valid in [0, bound - 1] {
                    assert_eq!(ccc_cleanup_mask(width, invalid, valid), -1);
                    assert_eq!(ccc_cleanup_mask(width, valid, invalid), -1);
                }
                assert_eq!(ccc_cleanup_mask(width, invalid, invalid), -1);
            }
        }
    }
}
