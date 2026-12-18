const MAX_BYTES: i64 = 65_536;
const REMOVAL_FLAGS: u32 = 0x0400 | 0x0800 | 0x2000 | 0x4000 | 0x8000;

/// Parse a bounded inotify stream, returning -1 for invalid arguments.
///
/// # Safety
/// When `ptr` is non-null and `byte_len` is in `1..=65536`, it must reference
/// that many initialized bytes in one live allocation. The memory must remain
/// readable and must not be mutated for the duration of this call.
pub(crate) unsafe fn removed(ptr: *const u8, byte_len: i64) -> i64 {
    if ptr.is_null() || !(0..=MAX_BYTES).contains(&byte_len) {
        return -1;
    }
    if byte_len == 0 {
        return 2;
    }
    let Ok(length) = usize::try_from(byte_len) else {
        return -1;
    };
    // SAFETY: Argument checks and the caller's contract establish this slice.
    let data = unsafe { std::slice::from_raw_parts(ptr, length) };
    parse(data)
}

fn parse(data: &[u8]) -> i64 {
    let mut offset: usize = 0;
    let mut found_removal = false;
    while offset < data.len() {
        let Some(header_end) = offset.checked_add(16).filter(|&end| end <= data.len()) else {
            return 3;
        };
        let header = &data[offset..header_end];
        let mask = u32::from_le_bytes([header[4], header[5], header[6], header[7]]);
        let name_length = u32::from_le_bytes([header[12], header[13], header[14], header[15]]);
        let Ok(name_length) = usize::try_from(name_length) else {
            return 4;
        };
        let Some(record_end) = header_end
            .checked_add(name_length)
            .filter(|&end| end <= data.len())
        else {
            return 4;
        };
        found_removal |= mask & REMOVAL_FLAGS != 0;
        offset = record_end;
    }
    i64::from(found_removal)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn event(mask: u32, name: &[u8]) -> Vec<u8> {
        let mut data = Vec::new();
        data.extend_from_slice(&1_i32.to_le_bytes());
        data.extend_from_slice(&mask.to_le_bytes());
        data.extend_from_slice(&0_u32.to_le_bytes());
        data.extend_from_slice(&(name.len() as u32).to_le_bytes());
        data.extend_from_slice(name);
        data
    }

    fn classify(data: &[u8]) -> i64 {
        // SAFETY: The borrowed slice provides all bytes for the duration of the call.
        unsafe { removed(data.as_ptr(), data.len() as i64) }
    }

    #[test]
    fn recognizes_each_removal_flag_and_little_endian_masks() {
        for mask in [0x0400, 0x0800, 0x2000, 0x4000, 0x8000] {
            assert_eq!(classify(&event(mask, &[])), 1);
        }
        assert_eq!(classify(&event(0, &[])), 0);
        assert_eq!(classify(&event(0x0004_0000, &[])), 0);
    }

    #[test]
    fn handles_embedded_zeroes_and_unaligned_mixed_records() {
        let mut data = event(0x0100, b"a\0b");
        data.extend(event(0x0400, b"\0x\0y\0"));
        data.extend(event(0x0002, &[]));
        assert_eq!(classify(&data), 1);
        assert_eq!(classify(&event(0x0100, b"a\0b\0")), 0);
    }

    #[test]
    fn rejects_truncation_including_huge_names() {
        assert_eq!(classify(&[0; 15]), 3);
        let mut truncated = event(0, b"name");
        truncated.pop();
        assert_eq!(classify(&truncated), 4);
        let mut huge = event(0, &[]);
        huge[12..16].copy_from_slice(&u32::MAX.to_le_bytes());
        assert_eq!(classify(&huge), 4);
    }

    #[test]
    fn validates_the_tail_after_a_removal() {
        let first = event(0x0400, &[]);
        let mut header_tail = first.clone();
        header_tail.extend_from_slice(&[0; 15]);
        assert_eq!(classify(&header_tail), 3);
        let mut name_tail = first;
        let mut truncated = event(0x0400, b"x");
        truncated.pop();
        name_tail.extend(truncated);
        assert_eq!(classify(&name_tail), 4);
    }

    #[test]
    fn enforces_size_boundaries() {
        assert_eq!(classify(&[]), 2);
        assert_eq!(classify(&[0; 16]), 0);
        assert_eq!(classify(&vec![0; 65_535]), 3);
        assert_eq!(classify(&vec![0; 65_536]), 0);
        assert_eq!(classify(&event(0x0400, &vec![0; 65_520])), 1);
        assert_eq!(classify(&vec![0; 65_537]), -1);
    }

    #[test]
    fn rejects_invalid_arguments_before_reading() {
        for length in [0, 1, 16, 65_536] {
            // SAFETY: Null pointers are rejected before any memory access.
            assert_eq!(unsafe { removed(std::ptr::null(), length) }, -1);
        }
        let byte = 0_u8;
        for length in [-1, i64::MIN, 65_537, i64::MAX] {
            // SAFETY: Invalid lengths are rejected before any memory access.
            assert_eq!(unsafe { removed(&byte, length) }, -1);
        }
    }
}
