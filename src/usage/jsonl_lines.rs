use std::mem::{MaybeUninit, size_of};

/// Writes exclusive line ends: each LF's index, then `len` if unterminated.
/// Only LF separates lines; any CR is rejected. Other bytes are unrestricted.
/// Returns the line count, or -1 on invalid arguments, CR, or insufficient space.
/// On failure, disregard all output; some entries may already have been written.
/// Uses no allocation and skips separator-free eight-byte chunks.
///
/// # Safety
/// For arguments passing the size, null, alignment, address and overlap guards,
/// `raw` must reference `len` initialized readable bytes in one allocation, and
/// `ends` must reference space for `capacity` writable u32 values in one allocation.
/// Output may be uninitialized. Both allocations must remain valid throughout the
/// call, with no concurrent input mutation or other access to the output buffer.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_jsonl_ends(
    raw: *const u8,
    len: i64,
    ends: *mut u32,
    capacity: i64,
) -> i64 {
    if raw.is_null()
        || ends.is_null()
        || !(1..=8_388_608).contains(&len)
        || !(1..=8192).contains(&capacity)
        || !ends.is_aligned()
    {
        return -1;
    }
    let (Ok(len), Ok(capacity)) = (usize::try_from(len), usize::try_from(capacity)) else {
        return -1;
    };
    let Some(output_bytes) = capacity.checked_mul(size_of::<u32>()) else {
        return -1;
    };
    if len > isize::MAX as usize || output_bytes > isize::MAX as usize {
        return -1;
    }
    let (Some(input_end), Some(output_end)) = (
        raw.addr().checked_add(len),
        ends.addr().checked_add(output_bytes),
    ) else {
        return -1;
    };
    if raw.addr() < output_end && ends.addr() < input_end {
        return -1;
    }
    // SAFETY: Guards establish representable, aligned, disjoint ranges. The caller
    // guarantees accessible allocations, input initialization and exclusive output.
    let (bytes, output) = unsafe {
        (
            std::slice::from_raw_parts(raw, len),
            std::slice::from_raw_parts_mut(ends.cast::<MaybeUninit<u32>>(), capacity),
        )
    };
    line_ends(bytes, output).map_or(-1, |count| count as i64)
}

fn line_ends(bytes: &[u8], ends: &mut [MaybeUninit<u32>]) -> Option<usize> {
    const ONES: u64 = 0x0101_0101_0101_0101;
    const HIGHS: u64 = 0x8080_8080_8080_8080;
    let mut count = 0;
    for (chunk_index, chunk) in bytes.chunks(8).enumerate() {
        if let Ok(word) = <[u8; 8]>::try_from(chunk) {
            let word = u64::from_ne_bytes(word);
            let lf = word ^ u64::from_ne_bytes([b'\n'; 8]);
            let cr = word ^ u64::from_ne_bytes([b'\r'; 8]);
            // A zero byte makes (x.wrapping_sub(ONES) & !x & HIGHS) nonzero.
            // Borrows can also flag neighboring bytes: use only the existence
            // test, then inspect possible matches in byte order on either endian.
            let possible = (lf.wrapping_sub(ONES) & !lf) | (cr.wrapping_sub(ONES) & !cr);
            if possible & HIGHS == 0 {
                continue;
            }
        }
        for (offset, &byte) in chunk.iter().enumerate() {
            let index = chunk_index * 8 + offset;
            match byte {
                b'\r' => return None,
                b'\n' => {
                    ends.get_mut(count)?.write(u32::try_from(index).ok()?);
                    count += 1;
                }
                _ => {}
            }
        }
    }
    if bytes.last().is_some_and(|&byte| byte != b'\n') {
        ends.get_mut(count)?.write(u32::try_from(bytes.len()).ok()?);
        count += 1;
    }
    Some(count)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn assert_ends(bytes: &[u8], expected: &[u32]) {
        let mut ends = [u32::MAX; 8];
        let function: unsafe extern "C" fn(*const u8, i64, *mut u32, i64) -> i64 = ccc_jsonl_ends;
        // SAFETY: Both buffers are accessible, disjoint and correctly sized.
        let count = unsafe { function(bytes.as_ptr(), bytes.len() as i64, ends.as_mut_ptr(), 8) };
        assert_eq!(count, expected.len() as i64);
        assert_eq!(&ends[..expected.len()], expected);
    }

    fn assert_rejected(bytes: &[u8]) {
        let mut end = 0;
        // SAFETY: The buffers are valid even when scanning fails.
        assert_eq!(
            unsafe { ccc_jsonl_ends(bytes.as_ptr(), bytes.len() as i64, &mut end, 1) },
            -1
        );
    }

    #[test]
    fn abi_handles_empty_lines_terminators_and_binary() {
        assert_ends(b"x", &[1]);
        assert_ends(b"\n", &[0]);
        assert_ends(b"\n\n", &[0, 1]);
        assert_ends(b"\nx\n\ny", &[0, 2, 3, 5]);
        assert_ends(b"ab\ncd\n", &[2, 5]);
        assert_ends(b"ab\ncd", &[2, 5]);
        assert_ends(b"\0\xff\x0b\x0c\x85\nx\0", &[5, 8]);
        for len in 1..=25 {
            for index in 0..len {
                let mut bytes = [0xff; 25];
                bytes[..len].iter_mut().step_by(2).for_each(|b| *b = 0);
                bytes[index] = b'\n';
                let expected = [index as u32, len as u32];
                assert_ends(&bytes[..len], &expected[..1 + usize::from(index + 1 < len)]);
                bytes[index] = b'\r';
                assert_rejected(&bytes[..len]);
            }
        }
    }

    #[test]
    fn rejects_cr_and_insufficient_space() {
        for bytes in [
            b"\r".as_slice(),
            b"\r\n",
            b"x\ry",
            b"x\n\r",
            b"\n\n",
            b"\nx",
        ] {
            assert_rejected(bytes);
        }
    }

    #[test]
    fn accepts_maximum_length() {
        let mut bytes = vec![b'x'; 8_388_608];
        let mut end = 0;
        for (byte, expected) in [(b'x', 8_388_608), (b'\n', 8_388_607)] {
            bytes[8_388_607] = byte;
            // SAFETY: The input allocation and single output value cover the ranges.
            assert_eq!(
                unsafe { ccc_jsonl_ends(bytes.as_ptr(), 8_388_608, &mut end, 1) },
                1
            );
            assert_eq!(end, expected);
        }
    }

    #[test]
    fn accepts_maximum_capacity_and_rejects_one_more_line() {
        let mut bytes = vec![b'\n'; 8192];
        let mut ends = vec![0; 8192];
        // SAFETY: Both allocations cover the supplied lengths.
        assert_eq!(
            unsafe { ccc_jsonl_ends(bytes.as_ptr(), 8192, ends.as_mut_ptr(), 8192) },
            8192
        );
        assert_eq!(ends, (0..8192).collect::<Vec<_>>());
        for final_byte in [b'\n', b'x'] {
            bytes.truncate(8192);
            bytes.push(final_byte);
            // SAFETY: Output is valid for its full capacity; failure output is ignored.
            assert_eq!(
                unsafe { ccc_jsonl_ends(bytes.as_ptr(), 8193, ends.as_mut_ptr(), 8192) },
                -1
            );
        }
    }

    #[test]
    fn rejects_invalid_sizes_and_nulls_before_dereference() {
        let raw = std::ptr::NonNull::<u8>::dangling().as_ptr();
        let ends = std::ptr::NonNull::<u32>::dangling().as_ptr();
        for len in [i64::MIN, -1, 0, 8_388_609, i64::MAX] {
            // SAFETY: Invalid length rejects dangling pointers before dereference.
            assert_eq!(unsafe { ccc_jsonl_ends(raw, len, ends, 1) }, -1);
        }
        for capacity in [i64::MIN, -1, 0, 8193, i64::MAX] {
            // SAFETY: Invalid capacity rejects dangling pointers before dereference.
            assert_eq!(unsafe { ccc_jsonl_ends(raw, 1, ends, capacity) }, -1);
        }
        // SAFETY: Each null argument triggers rejection before either pointer is used.
        unsafe {
            assert_eq!(ccc_jsonl_ends(std::ptr::null(), 1, ends, 1), -1);
            assert_eq!(ccc_jsonl_ends(raw, 1, std::ptr::null_mut(), 1), -1);
        }
    }

    #[test]
    fn rejects_unaligned_and_overflowing_addresses_before_dereference() {
        let mut storage = [0u32; 2];
        let unaligned = storage
            .as_mut_ptr()
            .cast::<u8>()
            .wrapping_add(1)
            .cast::<u32>();
        let raw_overflow = std::ptr::without_provenance::<u8>(usize::MAX);
        let output_overflow = std::ptr::without_provenance_mut::<u32>(
            usize::MAX & !(std::mem::align_of::<u32>() - 1),
        );
        // SAFETY: Alignment or address overflow rejects each call before dereference.
        unsafe {
            assert_eq!(ccc_jsonl_ends(b"x".as_ptr(), 1, unaligned, 1), -1);
            assert_eq!(ccc_jsonl_ends(raw_overflow, 1, storage.as_mut_ptr(), 1), -1);
            assert_eq!(ccc_jsonl_ends(b"x".as_ptr(), 1, output_overflow, 1), -1);
        }
    }

    #[test]
    fn checks_full_output_overlap_and_accepts_adjacent_buffers() {
        let mut storage = [u32::from_ne_bytes([b'x'; 4]); 3];
        let ends = storage.as_mut_ptr();
        let raw = ends.cast::<u8>();
        // SAFETY: Overlapping ranges are rejected before any references or writes.
        unsafe {
            assert_eq!(ccc_jsonl_ends(raw, 1, ends, 2), -1);
            assert_eq!(ccc_jsonl_ends(raw.add(7), 1, ends, 2), -1);
        }
        // SAFETY: The input byte directly follows the disjoint eight-byte output.
        assert_eq!(unsafe { ccc_jsonl_ends(raw.add(8), 1, ends, 2) }, 1);
        assert_eq!(storage[0], 1);
    }
}
