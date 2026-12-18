use std::io::{Error, ErrorKind};

#[cfg(unix)]
unsafe extern "C" {
    fn killpg(group: i32, signal: i32) -> i32;
    #[cfg(test)]
    fn getpgrp() -> i32;
}

pub fn exists(group: i64) -> i64 {
    if !cfg!(any(target_os = "linux", target_os = "macos")) {
        return -1;
    }
    let Ok(group) = i32::try_from(group) else {
        return -1;
    };
    if group <= 1 {
        return -1;
    }
    // SAFETY: The validated group is positive and signal zero only observes it.
    if unsafe { killpg(group, 0) } == 0 {
        return 1;
    }
    let error = Error::last_os_error();
    if error.kind() == ErrorKind::PermissionDenied || error.raw_os_error() == Some(1) {
        1
    } else if error.raw_os_error() == Some(3) {
        0
    } else {
        -1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn invalid_groups_are_rejected() {
        for group in [i64::MIN, -2, -1, 0, 1, i64::from(i32::MAX) + 1, i64::MAX] {
            assert_eq!(exists(group), -1);
        }
    }

    #[test]
    fn current_process_group_exists() {
        // SAFETY: getpgrp takes no arguments and only observes the current group.
        let group = unsafe { getpgrp() };
        if group <= 1 {
            return;
        }
        let expected = if cfg!(any(target_os = "linux", target_os = "macos")) {
            1
        } else {
            -1
        };
        assert_eq!(exists(i64::from(group)), expected);
    }
}
