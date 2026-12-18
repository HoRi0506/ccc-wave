//! Register exits without taking ownership of a borrowed event queue.

pub fn register(queue: i64, pid: i64, token: i64) -> i64 {
    if !(-1..=i64::from(i32::MAX)).contains(&queue)
        || !(2..=i64::from(i32::MAX)).contains(&pid)
        || token <= 0
    {
        return -1;
    }
    platform::register(queue, pid, token)
}

pub fn release(token: i64) -> i64 {
    if token <= 0 {
        return -1;
    }
    platform::release(token)
}

#[cfg(all(
    target_os = "linux",
    target_pointer_width = "64",
    any(target_arch = "aarch64", target_arch = "x86_64")
))]
mod platform {
    use std::collections::{BTreeMap, btree_map::Entry};
    use std::ffi::{c_int, c_long, c_uint};
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
    use std::sync::Mutex;

    static REGISTRATIONS: Mutex<BTreeMap<i64, OwnedFd>> = Mutex::new(BTreeMap::new());

    unsafe extern "C" {
        fn syscall(number: c_long, ...) -> c_long;
    }

    pub(super) fn register(queue: i64, pid: i64, token: i64) -> i64 {
        if queue != -1 {
            return -1;
        }
        let mut registrations = REGISTRATIONS
            .lock()
            .unwrap_or_else(|error| error.into_inner());
        let Entry::Vacant(slot) = registrations.entry(token) else {
            return -1;
        };
        // SAFETY: On these Linux targets syscall 434 is pidfd_open. The
        // validated PID and zero flags are scalar arguments, with no pointers.
        let descriptor = unsafe { syscall(434, pid as c_int, 0 as c_uint) };
        if descriptor < 0 {
            return if std::io::Error::last_os_error().raw_os_error() == Some(3) {
                -2
            } else {
                -1
            };
        }
        // SAFETY: Successful pidfd_open returns a fresh owned int descriptor.
        // Only this token's OwnedFd owns it; Python receives a borrowed number.
        let descriptor = unsafe { OwnedFd::from_raw_fd(descriptor as c_int) };
        let borrowed = i64::from(descriptor.as_raw_fd());
        slot.insert(descriptor);
        borrowed
    }

    pub(super) fn release(token: i64) -> i64 {
        REGISTRATIONS
            .lock()
            .unwrap_or_else(|error| error.into_inner())
            .remove(&token);
        0
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn owns_each_registration_until_its_token_is_released() {
            let pid = i64::from(std::process::id());
            let first = i64::MAX;
            let second = i64::MAX - 1;
            let a = super::super::register(-1, pid, first);
            let b = super::super::register(-1, pid, second);
            assert!(a >= 0);
            assert!(b >= 0);
            assert_ne!(a, b);
            assert_eq!(super::super::register(-1, pid, first), -1);
            assert_eq!(super::super::register(0, pid, second - 1), -1);
            assert_eq!(
                std::thread::spawn(move || release(first)).join().unwrap(),
                0
            );
            {
                let registrations = REGISTRATIONS.lock().unwrap();
                assert!(!registrations.contains_key(&first));
                assert_eq!(
                    registrations
                        .get(&second)
                        .map(|fd| i64::from(fd.as_raw_fd())),
                    Some(b)
                );
            }
            assert_eq!(release(first), 0);
            assert_eq!(release(second), 0);
            assert_eq!(release(second), 0);
            assert!(!REGISTRATIONS.lock().unwrap().contains_key(&second));
        }
    }
}

#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
mod platform {
    use std::ffi::{c_int, c_void};

    #[repr(C, packed(4))]
    struct Kevent {
        ident: usize,
        filter: i16,
        flags: u16,
        fflags: u32,
        data: isize,
        udata: *mut c_void,
    }

    unsafe extern "C" {
        fn kevent(
            queue: c_int,
            changes: *const Kevent,
            change_count: c_int,
            events: *mut Kevent,
            event_count: c_int,
            timeout: *const c_void,
        ) -> c_int;
    }

    pub(super) fn register(queue: i64, pid: i64, _token: i64) -> i64 {
        if queue < 0 {
            return -1;
        }
        let change = Kevent {
            ident: pid as usize,
            filter: -5,
            flags: 17,
            fflags: 0x8000_0000,
            data: 0,
            udata: std::ptr::null_mut(),
        };
        // SAFETY: The packed change matches the host kevent ABI. The kernel
        // reads one initialized change; no events or timeout are requested.
        // The queue is borrowed and is never closed here.
        let result = unsafe {
            kevent(
                queue as c_int,
                &change,
                1,
                std::ptr::null_mut(),
                0,
                std::ptr::null(),
            )
        };
        if result == 0 {
            0
        } else if std::io::Error::last_os_error().raw_os_error() == Some(3) {
            -2
        } else {
            -1
        }
    }

    pub(super) fn release(_token: i64) -> i64 {
        0
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn event_matches_host_layout() {
            assert_eq!(std::mem::size_of::<Kevent>(), 32);
            assert_eq!(std::mem::align_of::<Kevent>(), 4);
            assert_eq!(std::mem::offset_of!(Kevent, ident), 0);
            assert_eq!(std::mem::offset_of!(Kevent, filter), 8);
            assert_eq!(std::mem::offset_of!(Kevent, flags), 10);
            assert_eq!(std::mem::offset_of!(Kevent, fflags), 12);
            assert_eq!(std::mem::offset_of!(Kevent, data), 16);
            assert_eq!(std::mem::offset_of!(Kevent, udata), 24);
        }
    }
}

#[cfg(not(any(
    all(
        target_os = "linux",
        target_pointer_width = "64",
        any(target_arch = "aarch64", target_arch = "x86_64")
    ),
    all(target_os = "macos", target_arch = "aarch64")
)))]
mod platform {
    pub(super) fn register(_queue: i64, _pid: i64, _token: i64) -> i64 {
        -1
    }

    pub(super) fn release(_token: i64) -> i64 {
        -1
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn invalid_inputs_never_register() {
        for pid in [i64::MIN, -1, 0, 1, i64::from(i32::MAX) + 1, i64::MAX] {
            assert_eq!(register(-1, pid, 1), -1);
        }
        for queue in [i64::MIN, -2, i64::from(i32::MAX) + 1, i64::MAX] {
            assert_eq!(register(queue, 2, 1), -1);
        }
        for token in [i64::MIN, -1, 0] {
            assert_eq!(register(-1, 2, token), -1);
            assert_eq!(release(token), -1);
        }
    }
}
