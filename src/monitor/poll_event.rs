const MAX_FD: i64 = i32::MAX as i64;
const POLLIN: i64 = 1;
const VALID_MASK: i64 = POLLIN | 8 | 16;

fn valid_fd(fd: i64) -> bool {
    (0..=MAX_FD).contains(&fd)
}

pub(crate) fn classify(fd: i64, mask: i64, directory: i64, owner: i64, known: i64) -> i64 {
    if !valid_fd(fd)
        || !(directory == -1 || valid_fd(directory))
        || !(owner == -1 || valid_fd(owner))
        || (directory != -1 && directory == owner)
        || !matches!(known, 0 | 1)
        || mask <= 0
        || mask & !VALID_MASK != 0
    {
        return 0;
    }
    if fd == directory {
        return if mask == POLLIN { 1 } else { 0 };
    }
    if fd == owner {
        return 2;
    }
    if known == 1 { 3 } else { 0 }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn masks_and_role_priority() {
        for mask in 1..=VALID_MASK {
            let valid = mask & !VALID_MASK == 0;
            for known in [0, 1] {
                assert_eq!(classify(2, mask, 2, 3, known), i64::from(mask == 1));
                assert_eq!(classify(3, mask, 2, 3, known), if valid { 2 } else { 0 });
                assert_eq!(
                    classify(4, mask, 2, 3, known),
                    if valid && known == 1 { 3 } else { 0 }
                );
            }
        }
    }

    #[test]
    fn descriptor_bounds_and_absence() {
        assert_eq!(classify(0, 1, -1, -1, 1), 3);
        assert_eq!(classify(MAX_FD, 25, -1, -1, 1), 3);
        assert_eq!(classify(0, 1, 0, MAX_FD, 1), 1);
        assert_eq!(classify(MAX_FD, 8, 0, MAX_FD, 1), 2);
        assert_eq!(classify(0, 1, -1, -1, 0), 0);
        for fd in [i64::MIN, -2, -1, MAX_FD + 1, i64::MAX] {
            assert_eq!(classify(fd, 1, -1, -1, 1), 0);
        }
        for role_fd in [i64::MIN, -2, MAX_FD + 1, i64::MAX] {
            assert_eq!(classify(0, 1, role_fd, -1, 1), 0);
            assert_eq!(classify(0, 1, -1, role_fd, 1), 0);
        }
        for shared in [0, 2, MAX_FD] {
            assert_eq!(classify(0, 1, shared, shared, 1), 0);
        }
    }

    #[test]
    fn invalid_masks_and_membership() {
        for mask in [i64::MIN, -1, 0, 2, 4, 26, 32, i64::MAX] {
            assert_eq!(classify(2, mask, 2, 3, 1), 0);
            assert_eq!(classify(3, mask, 2, 3, 1), 0);
            assert_eq!(classify(4, mask, 2, 3, 1), 0);
        }
        for known in [i64::MIN, -1, 2, i64::MAX] {
            assert_eq!(classify(2, 1, 2, 3, known), 0);
            assert_eq!(classify(3, 1, 2, 3, known), 0);
            assert_eq!(classify(4, 1, 2, 3, known), 0);
        }
    }
}
