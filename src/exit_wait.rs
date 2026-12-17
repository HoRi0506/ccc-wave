//! Blocking waits on borrowed exit-notification descriptors.

pub fn wait(queue: i64, a: i64, b: i64) -> i64 {
    #[cfg(any(
        all(target_os = "linux", target_pointer_width = "64"),
        all(target_os = "macos", target_arch = "aarch64")
    ))]
    {
        platform::wait(queue, a, b)
    }
    #[cfg(not(any(
        all(target_os = "linux", target_pointer_width = "64"),
        all(target_os = "macos", target_arch = "aarch64")
    )))]
    {
        let _ = (queue, a, b);
        -1
    }
}

#[cfg(any(
    all(target_os = "linux", target_pointer_width = "64"),
    all(target_os = "macos", target_arch = "aarch64")
))]
fn pair(a: i64, b: i64, minimum: i32) -> Option<([i32; 2], usize)> {
    let a = i32::try_from(a).ok().filter(|value| *value >= minimum)?;
    if b == -1 {
        return Some(([a, -1], 1));
    }
    let b = i32::try_from(b)
        .ok()
        .filter(|value| *value >= minimum && *value != a)?;
    Some(([a, b], 2))
}

#[cfg(all(target_os = "linux", target_pointer_width = "64"))]
mod platform {
    #[repr(C)]
    struct PollFd {
        fd: i32,
        events: i16,
        revents: i16,
    }

    unsafe extern "C" {
        fn poll(fds: *mut PollFd, nfds: usize, timeout: i32) -> i32;
    }

    pub(super) fn wait(queue: i64, a: i64, b: i64) -> i64 {
        if queue != -1 {
            return -1;
        }
        let Some((descriptors, count)) = super::pair(a, b, 0) else {
            return -1;
        };
        let mut fds = descriptors.map(|fd| PollFd {
            fd,
            events: 1,
            revents: 0,
        });
        // SAFETY: The array contains count initialized pollfd records. poll
        // borrows the descriptors and neither closes nor consumes them.
        if unsafe { poll(fds.as_mut_ptr(), count, -1) } <= 0 {
            // Includes EINTR: Python resumes its interrupt-aware legacy wait.
            return -1;
        }
        let mut ready = 0;
        for (index, fd) in fds[..count].iter().enumerate() {
            // Preserve the Python classifier's POLLIN/POLLERR/POLLHUP rules.
            if fd.revents & !(1 | 8 | 16) != 0 {
                return -1;
            }
            if fd.revents != 0 {
                ready |= 1 << index;
            }
        }
        if ready == 0 { -1 } else { ready }
    }
}

#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
mod platform {
    use std::ffi::c_void;

    // Darwin SDK sys/event.h: struct kevent uses four-byte packing.
    #[repr(C, packed(4))]
    #[derive(Clone, Copy)]
    struct Event {
        ident: usize,
        filter: i16,
        flags: u16,
        fflags: u32,
        data: isize,
        udata: *mut c_void,
    }

    unsafe extern "C" {
        fn kevent(
            queue: i32,
            changes: *const Event,
            nchanges: i32,
            events: *mut Event,
            nevents: i32,
            timeout: *const c_void,
        ) -> i32;
    }

    pub(super) fn wait(queue: i64, a: i64, b: i64) -> i64 {
        let Ok(queue) = i32::try_from(queue) else {
            return -1;
        };
        if queue < 0 {
            return -1;
        }
        let Some((identifiers, count)) = super::pair(a, b, 2) else {
            return -1;
        };
        let mut events = [Event {
            ident: 0,
            filter: 0,
            flags: 0,
            fflags: 0,
            data: 0,
            udata: std::ptr::null_mut(),
        }; 2];
        // SAFETY: No changes are submitted. The output array holds count
        // correctly laid-out records, and a null timeout requests a wait.
        let received = unsafe {
            kevent(
                queue,
                std::ptr::null(),
                0,
                events.as_mut_ptr(),
                count as i32,
                std::ptr::null(),
            )
        };
        if received <= 0 {
            return -1;
        }
        if received as usize > count {
            return -2;
        }
        let mut ready = 0;
        for event in &events[..received as usize] {
            // Copy packed fields; never form potentially unaligned references.
            let ident = event.ident;
            let filter = event.filter;
            let flags = event.flags;
            let fflags = event.fflags;
            if filter != -5 || flags & 0x4000 != 0 || fflags & 0x8000_0000 == 0 {
                return -2;
            }
            let bit = if ident == identifiers[0] as usize {
                1
            } else if count == 2 && ident == identifiers[1] as usize {
                2
            } else {
                return -2;
            };
            if ready & bit != 0 {
                return -2;
            }
            ready |= bit;
        }
        ready
    }
}

#[cfg(test)]
mod tests {
    use super::wait;

    #[test]
    fn invalid_arguments_never_block() {
        for (queue, a, b) in [
            (-2, 2, -1),
            (i64::MAX, 2, -1),
            (-1, -1, -1),
            (-1, i64::MAX, -1),
            (-1, 2, -2),
            (-1, 2, 2),
            (-1, 2, i64::MAX),
            (0, 1, -1),
            (0, i64::MAX, -1),
            (0, 2, -2),
            (0, 2, 2),
            (0, 2, i64::MAX),
        ] {
            assert_eq!(wait(queue, a, b), -1);
        }
    }
}
