/// Return the bounded post-event bookkeeping grace in milliseconds.
pub fn grace(linux_or_mac: i64, had_leaders: i64, remaining: i64, index: i64) -> i64 {
    if [linux_or_mac, had_leaders, remaining]
        .iter()
        .any(|flag| !(0..=1).contains(flag))
        || !(0..=5).contains(&index)
    {
        return -1;
    }
    if linux_or_mac == 0 || had_leaders == 0 || remaining == 0 || index == 5 {
        return 0;
    }
    [10, 20, 40, 80, 160][index as usize]
}

#[cfg(test)]
mod tests {
    use super::grace;

    #[test]
    fn valid_flags_and_indices() {
        let delays = [10, 20, 40, 80, 160, 0];
        for linux_or_mac in 0..=1 {
            for had_leaders in 0..=1 {
                for remaining in 0..=1 {
                    for (index, delay) in delays.iter().enumerate() {
                        let expected = if linux_or_mac == 1 && had_leaders == 1 && remaining == 1 {
                            *delay
                        } else {
                            0
                        };
                        assert_eq!(
                            grace(linux_or_mac, had_leaders, remaining, index as i64),
                            expected
                        );
                    }
                }
            }
        }
    }

    #[test]
    fn invalid_flags_are_rejected_before_short_circuiting() {
        for invalid in [i64::MIN, -1, 2, i64::MAX] {
            for index in [0, 5] {
                assert_eq!(grace(invalid, 1, 1, index), -1);
                assert_eq!(grace(1, invalid, 1, index), -1);
                assert_eq!(grace(1, 1, invalid, index), -1);
                assert_eq!(grace(invalid, 0, 0, index), -1);
                assert_eq!(grace(0, invalid, 0, index), -1);
                assert_eq!(grace(0, 0, invalid, index), -1);
            }
        }
    }

    #[test]
    fn invalid_indices_are_rejected_even_when_disabled() {
        for index in [i64::MIN, -1, 6, i64::MAX] {
            assert_eq!(grace(1, 1, 1, index), -1);
            assert_eq!(grace(0, 0, 0, index), -1);
        }
    }
}
