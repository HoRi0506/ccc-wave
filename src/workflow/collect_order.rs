#[path = "scheduling/dispatch_state.rs"]
mod dispatch_state;
#[path = "completion/effects.rs"]
mod effects;
#[path = "completion/settle.rs"]
mod settle;
#[path = "completion/settle_next.rs"]
mod settle_next;

/// Pack selected lane numbers in ascending order, starting at the low nibble.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_collect_order(mask: i64) -> i64 {
    if !(0..=255).contains(&mask) {
        return -1;
    }
    let mut packed = 0_i64;
    let mut shift = 0_u32;
    let mut remaining = mask;
    while remaining != 0 {
        let bit = remaining.trailing_zeros();
        packed |= i64::from(bit + 1) << shift;
        shift += 4;
        remaining &= remaining - 1;
    }
    packed
}

/// Pack collect decisions in two-bit fields at index 2 * failed + prior.
#[unsafe(no_mangle)]
pub extern "C" fn ccc_collect_actions() -> i64 {
    let mut packed = 0_i64;
    for failed in 0..=1 {
        for prior in 0..=1 {
            let index = 2 * failed + prior;
            packed |= super::ccc_collect(failed, prior) << (2 * index);
        }
    }
    packed
}

#[cfg(test)]
mod tests {
    use super::{ccc_collect_actions, ccc_collect_order};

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

    #[test]
    fn all_collect_actions_match_individual_decisions_without_extra_bits() {
        let packed = ccc_collect_actions();
        assert_eq!(packed, 37);
        for (index, (failed, prior)) in [(0, 0), (0, 1), (1, 0), (1, 1)].into_iter().enumerate() {
            assert_eq!(
                (packed >> (2 * index)) & 0b11,
                super::super::ccc_collect(failed, prior),
                "failed {failed}, prior {prior}"
            );
        }
        assert_eq!(packed >> 8, 0, "unexpected remaining bits");
    }
}
