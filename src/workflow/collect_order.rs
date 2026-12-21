/// Pack selected lane numbers in ascending order, starting at the low nibble.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_collect_order(mask: i64) -> i64 {
    if !(0..=255).contains(&mask) {
        return -1;
    }
    let mut packed = 0_i64;
    let mut shift = 0_u32;
    for bit in 0..8_u32 {
        if mask & (1_i64 << bit) != 0 {
            packed |= i64::from(bit + 1) << shift;
            shift += 4;
        }
    }
    packed
}

#[cfg(test)]
mod tests {
    use super::ccc_collect_order;

    #[test]
    fn all_masks_pack_selected_lanes_densely_in_ascending_order() {
        for mask in 0_i64..=255 {
            let mut packed = ccc_collect_order(mask);
            for lane in 1..=8 {
                if mask & (1_i64 << (lane - 1)) != 0 {
                    assert_eq!(packed & 0xf, lane, "mask {mask}, lane {lane}");
                    packed >>= 4;
                }
            }
            assert_eq!(packed, 0, "mask {mask}: unexpected remaining nibbles");
        }
    }

    #[test]
    fn negative_and_overflowing_masks_are_rejected() {
        for mask in [i64::MIN, -256, -2, -1, 256, 257, i64::MAX] {
            assert_eq!(ccc_collect_order(mask), -1, "mask {mask}");
        }
    }
}
