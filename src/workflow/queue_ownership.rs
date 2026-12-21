#[unsafe(no_mangle)]
pub extern "C" fn ccc_queue_claim(resume: i64, pending: i64, held: i64) -> i64 {
    if !super::valid_flags(&[resume, pending, held]) {
        return -1;
    }
    i64::from(held == 0 && resume == pending)
}

#[unsafe(no_mangle)]
pub extern "C" fn ccc_recovery_gate(
    addition: i64,
    transfer: i64,
    exited: i64,
    clear: i64,
    next: i64,
) -> i64 {
    if !super::valid_flags(&[addition, transfer, exited, clear, next]) {
        return -1;
    }
    if addition == 1 && transfer == 0 {
        2
    } else {
        i64::from(exited == 1 && clear == 1 && (next == 1 || transfer == 1))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn queue_claim_checks_all_eight_flag_combinations() {
        for (bits, expected) in [1, 0, 0, 0, 0, 0, 1, 0].into_iter().enumerate() {
            let resume = ((bits >> 2) & 1) as i64;
            let pending = ((bits >> 1) & 1) as i64;
            let held = (bits & 1) as i64;
            assert_eq!(ccc_queue_claim(resume, pending, held), expected);
        }
    }

    #[test]
    fn recovery_gate_checks_all_32_combinations_and_deferral_priority() {
        let outcomes = [
            0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 0, 0, 0, 0, 0,
            0, 1, 1,
        ];
        for (bits, expected) in outcomes.into_iter().enumerate() {
            let addition = ((bits >> 4) & 1) as i64;
            let transfer = ((bits >> 3) & 1) as i64;
            let exited = ((bits >> 2) & 1) as i64;
            let clear = ((bits >> 1) & 1) as i64;
            let next = (bits & 1) as i64;
            assert_eq!(
                ccc_recovery_gate(addition, transfer, exited, clear, next),
                expected
            );
        }
    }

    #[test]
    fn queue_claim_validates_every_argument_before_deciding() {
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            for bits in 0_i64..8 {
                let flags: [i64; 3] = std::array::from_fn(|index| (bits >> (2 - index)) & 1);
                for index in 0..flags.len() {
                    let mut args = flags;
                    args[index] = invalid;
                    assert_eq!(ccc_queue_claim(args[0], args[1], args[2]), -1);
                }
            }
        }
    }

    #[test]
    fn recovery_gate_validates_every_argument_before_deciding() {
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            for bits in 0_i64..32 {
                let flags: [i64; 5] = std::array::from_fn(|index| (bits >> (4 - index)) & 1);
                for index in 0..flags.len() {
                    let mut args = flags;
                    args[index] = invalid;
                    assert_eq!(
                        ccc_recovery_gate(args[0], args[1], args[2], args[3], args[4]),
                        -1
                    );
                }
            }
        }
    }
}
