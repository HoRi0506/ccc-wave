/// Validates packed native-endian u16 physical indices, ending with the final.
/// The host must validate the commentary and final message tags.
/// Returns -1 for invalid input, 0 for nonconsecutive commentary indices, or
/// `(first_index << 32) | (last_commentary_index + 1)` otherwise.
/// A gap before the final does not fragment the commentary range.
///
/// # Safety
/// For non-null pointers, accepted byte and frame counts, and non-wrapping
/// address ranges, `data` must reference `bytes` initialized, readable bytes in
/// one allocation, without concurrent mutation, for the duration of this call.
/// The pointer need not be aligned for u16.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_phase_indices(data: *const u8, bytes: i64, frames: i64) -> i64 {
    if data.is_null()
        || !(4..=16_384).contains(&bytes)
        || bytes % 2 != 0
        || !(1..=65_536).contains(&frames)
    {
        return -1;
    }
    let len = bytes as usize;
    if data.addr().checked_add(len).is_none() {
        return -1;
    }
    // SAFETY: The caller guarantees readable storage and its lifetime after the guards.
    let data = unsafe { std::slice::from_raw_parts(data, len) };
    let commentary_count = len / 2 - 1;
    let mut first_index = 0;
    let mut last_commentary_index = 0;
    let mut previous = 0;
    let mut fragmented = false;

    for (position, pair) in data.chunks_exact(2).enumerate() {
        let index = i64::from(u16::from_ne_bytes([pair[0], pair[1]]));
        if index < 2 || index >= frames - 1 || (position > 0 && index <= previous) {
            return -1;
        }
        if position < commentary_count {
            if position == 0 {
                first_index = index;
            } else if index != previous + 1 {
                fragmented = true;
            }
            last_commentary_index = index;
        }
        previous = index;
    }

    if fragmented {
        0
    } else {
        (first_index << 32) | (last_commentary_index + 1)
    }
}

#[cfg(test)]
mod tests {
    use super::ccc_phase_indices;

    fn call(indices: &[u16], frames: i64) -> i64 {
        let data: Vec<u8> = indices
            .iter()
            .flat_map(|index| index.to_ne_bytes())
            .collect();
        // SAFETY: The vector owns the complete, immutable input for this call.
        unsafe { ccc_phase_indices(data.as_ptr(), data.len() as i64, frames) }
    }

    fn packed(first: u16, end: u16) -> i64 {
        (i64::from(first) << 32) | i64::from(end)
    }

    #[test]
    fn valid_ranges_ignore_the_gap_before_final() {
        assert_eq!(call(&[2, 3], 5), packed(2, 3));
        assert_eq!(call(&[2, 9], 11), packed(2, 3));
        assert_eq!(call(&[2, 3, 4, 9], 11), packed(2, 5));
        assert_eq!(call(&[7, 8, 21], 23), packed(7, 9));
        assert_eq!(call(&[7, 21], 23), packed(7, 8));
    }

    #[test]
    fn fragmented_commentaries_return_zero() {
        assert_eq!(call(&[2, 4, 5], 7), 0);
        assert_eq!(call(&[2, 4, 8], 10), 0);
        assert_eq!(call(&[2, 3, 5, 8], 10), 0);
        assert_eq!(call(&[2, 4, 6, 8], 10), 0);
    }

    #[test]
    fn rejects_malformed_indices_even_after_fragmentation() {
        for indices in [
            &[][..],
            &[2][..],
            &[0, 3][..],
            &[1, 3][..],
            &[2, 2][..],
            &[3, 2][..],
            &[2, 9][..],
            &[2, 10][..],
            &[2, 4, 4][..],
            &[2, 4, 3][..],
            &[2, 4, 0][..],
            &[2, 4, 1][..],
            &[2, 4, 9][..],
            &[2, 4, 10][..],
            &[2, 4, 4, 8][..],
            &[2, 4, 1, 8][..],
            &[2, 4, 6, 6][..],
            &[2, 4, 6, 5][..],
            &[2, 4, 6, 9][..],
        ] {
            assert_eq!(call(indices, 10), -1, "indices: {indices:?}");
        }
    }

    #[test]
    fn rejects_invalid_arguments_before_reading() {
        let data = [2_u16, 3];
        let ptr = data.as_ptr().cast::<u8>();
        for bytes in [
            i64::MIN,
            -2,
            0,
            1,
            2,
            3,
            5,
            16_383,
            16_385,
            16_386,
            i64::MAX,
        ] {
            // SAFETY: Invalid byte counts must be rejected before reading storage.
            assert_eq!(unsafe { ccc_phase_indices(ptr, bytes, 10) }, -1);
        }
        for frames in [i64::MIN, -1, 0, 65_537, i64::MAX] {
            // SAFETY: The storage is readable; invalid frame counts are rejected.
            assert_eq!(unsafe { ccc_phase_indices(ptr, 4, frames) }, -1);
        }
        // SAFETY: A null pointer must be rejected before reading storage.
        assert_eq!(unsafe { ccc_phase_indices(std::ptr::null(), 4, 10) }, -1);
    }

    #[test]
    fn accepts_unaligned_native_endian_input() {
        #[repr(align(2))]
        struct Aligned([u8; 8]);

        let mut storage = Aligned([0; 8]);
        for (chunk, index) in storage.0[1..7].chunks_exact_mut(2).zip([2_u16, 3, 7]) {
            chunk.copy_from_slice(&index.to_ne_bytes());
        }
        let ptr = storage.0[1..].as_ptr();
        assert_eq!(ptr.addr() % 2, 1);
        // SAFETY: Six initialized bytes follow the deliberately unaligned pointer.
        assert_eq!(unsafe { ccc_phase_indices(ptr, 6, 9) }, packed(2, 4));
    }

    #[test]
    fn rejects_wrapping_address_ranges_before_reading() {
        for address in [usize::MAX, usize::MAX - 1, usize::MAX - 3] {
            let ptr = std::ptr::without_provenance::<u8>(address);
            // SAFETY: Wrapping address ranges must be rejected before dereferencing.
            assert_eq!(unsafe { ccc_phase_indices(ptr, 4, 10) }, -1);
        }
    }

    #[test]
    fn checks_frame_and_index_boundaries() {
        for frames in 1..=4 {
            assert_eq!(call(&[2, 3], frames), -1);
        }
        assert_eq!(call(&[2, 3], 5), packed(2, 3));
        assert_eq!(call(&[65_533, 65_534], 65_536), packed(65_533, 65_534));
        assert_eq!(
            call(&[65_532, 65_533, 65_534], 65_536),
            packed(65_532, 65_534)
        );
        assert_eq!(call(&[2, 65_534], 65_536), packed(2, 3));
        assert_eq!(call(&[2, 65_535], 65_536), -1);
        assert_eq!(call(&[65_534, 65_535], 65_536), -1);
        assert_eq!(call(&[65_532, 65_533], 65_535), packed(65_532, 65_533));
        assert_eq!(call(&[65_533, 65_534], 65_535), -1);
    }

    #[test]
    fn accepts_the_maximum_byte_count() {
        let mut indices: Vec<u16> = (2..=8193).collect();
        assert_eq!(call(&indices, 8195), packed(2, 8193));
        indices[8191] = 0;
        assert_eq!(call(&indices, 8195), -1);
        indices[8191] = 8193;
        indices.push(8194);
        assert_eq!(call(&indices, 8196), -1);
    }
}
