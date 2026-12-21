//! Keep mask for fragmented commentary phases.

use super::phase_indices::ccc_phase_indices;

const INVALID: i64 = -1;

/// Writes a keep mask and returns the number of dropped messages, or -1
/// without any write.
///
/// Calls `ccc_phase_indices` once; only its `0` (fragmented commentary)
/// result permits writing. On success every frame byte is 1 except the
/// non-final message indices, which are 0. Invalid input, contiguous
/// phases, null pointers, overflowing or overlapping ranges return -1.
///
/// # Safety
/// After the guards pass (non-null pointers, accepted sizes, non-overflowing
/// and disjoint address ranges), `data` must reference `bytes` readable bytes
/// and `out` must reference `frames` writable bytes, each within one
/// allocation, with no mutation of `data` and no other access to `out` for
/// the duration of this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_phase_keep(
    data: *const u8,
    bytes: i64,
    frames: i64,
    out: *mut u8,
) -> i64 {
    if data.is_null()
        || out.is_null()
        || !(4..=16_384).contains(&bytes)
        || bytes % 2 != 0
        || !(1..=65_536).contains(&frames)
    {
        return INVALID;
    }
    let (Ok(len), Ok(frame_len)) = (usize::try_from(bytes), usize::try_from(frames)) else {
        return INVALID;
    };
    let (Some(data_end), Some(out_end)) = (
        data.addr().checked_add(len),
        out.addr().checked_add(frame_len),
    ) else {
        return INVALID;
    };
    if data.addr() < out_end && out.addr() < data_end {
        return INVALID;
    }
    // SAFETY: Guards passed; the caller guarantees `bytes` readable bytes.
    if unsafe { ccc_phase_indices(data, bytes, frames) } != 0 {
        return INVALID;
    }
    // SAFETY: Same guarantee as above; `data` is not mutated during the call.
    let indices = unsafe { std::slice::from_raw_parts(data, len) };
    let Some((messages, _final)) = indices.split_last_chunk::<2>() else {
        return INVALID;
    };
    let (pairs, rest) = messages.as_chunks::<2>();
    if !rest.is_empty()
        || pairs
            .iter()
            .any(|&pair| usize::from(u16::from_ne_bytes(pair)) >= frame_len)
    {
        return INVALID;
    }
    let Ok(dropped) = i64::try_from(pairs.len()) else {
        return INVALID;
    };
    // SAFETY: Non-null, non-overflowing and disjoint from `data`; the caller
    // guarantees exclusive writable access to `frames` bytes.
    let mask = unsafe { std::slice::from_raw_parts_mut(out, frame_len) };
    mask.fill(1);
    for &pair in pairs {
        mask[usize::from(u16::from_ne_bytes(pair))] = 0;
    }
    dropped
}

#[cfg(test)]
mod tests {
    use super::super::phase_indices::ccc_phase_indices;
    use super::ccc_phase_keep;

    const GUARD: u8 = 0xA5;

    fn encode(indices: &[u16]) -> Vec<u8> {
        indices.iter().flat_map(|i| i.to_ne_bytes()).collect()
    }

    fn run(data: &[u8], bytes: i64, frames: usize) -> (i64, Vec<u8>) {
        assert!(usize::try_from(bytes).map_or(true, |b| b <= data.len()));
        let mut buf = vec![GUARD; frames + 2];
        // SAFETY: `data` holds at least `bytes` bytes; `buf` holds `frames`
        // bytes after the leading guard byte.
        let got =
            unsafe { ccc_phase_keep(data.as_ptr(), bytes, frames as i64, buf.as_mut_ptr().add(1)) };
        assert_eq!(buf[0], GUARD);
        assert_eq!(buf[frames + 1], GUARD);
        (got, buf[1..=frames].to_vec())
    }

    fn assert_untouched(data: &[u8], bytes: i64, frames: usize) {
        let (got, out) = run(data, bytes, frames);
        assert_eq!(got, -1);
        assert!(out.iter().all(|&b| b == GUARD));
    }

    /// Returns true when the sibling reported fragmented commentary.
    fn check(indices: &[u16], frames: usize) -> bool {
        let data = encode(indices);
        let bytes = data.len() as i64;
        // SAFETY: `data` holds `bytes` readable bytes.
        let status = unsafe { ccc_phase_indices(data.as_ptr(), bytes, frames as i64) };
        if status != 0 {
            assert_untouched(&data, bytes, frames);
            return false;
        }
        let (got, out) = run(&data, bytes, frames);
        let mut expected = vec![1u8; frames];
        for &i in &indices[..indices.len() - 1] {
            expected[usize::from(i)] = 0;
        }
        assert_eq!(got, (indices.len() - 1) as i64);
        assert_eq!(out, expected);
        true
    }

    #[test]
    fn fills_mask_for_fragmented_commentary() {
        let cases: [&[u16]; 4] = [&[2, 5], &[2, 4, 7], &[2, 3, 6, 9], &[3, 7, 12]];
        let fragmented = cases.iter().filter(|c| check(c, 16)).count();
        assert!(fragmented > 0);
    }

    #[test]
    fn contiguous_and_invalid_leave_output_untouched() {
        check(&[2, 3], 8);
        check(&[2, 3, 4, 5], 8);
        let data = encode(&[2, 5, 9]);
        assert_untouched(&data, 2, 16);
        assert_untouched(&data, 5, 16);
        assert_untouched(&data, 6, 0);
        assert_untouched(&encode(&[5, 2]), 4, 16);
        assert_untouched(&encode(&[2, 20]), 4, 16);
    }

    #[test]
    fn rejects_null_pointers() {
        let data = encode(&[2, 5]);
        let mut out = [GUARD; 16];
        // SAFETY: Null pointers are rejected before any dereference.
        unsafe {
            assert_eq!(
                ccc_phase_keep(std::ptr::null(), 4, 16, out.as_mut_ptr()),
                -1
            );
            assert_eq!(
                ccc_phase_keep(data.as_ptr(), 4, 16, std::ptr::null_mut()),
                -1
            );
        }
        assert!(out.iter().all(|&b| b == GUARD));
    }

    #[test]
    fn rejects_overlap_and_allows_adjacency() {
        let data = encode(&[2, 5]);
        let mut buf = vec![GUARD; 4 + 16 + 1];
        buf[..4].copy_from_slice(&data);
        let snapshot = buf.clone();
        let ptr = buf.as_mut_ptr();
        // SAFETY: Both pointers derive from `buf`; overlap is rejected before
        // any dereference, and the adjacent case uses disjoint ranges.
        unsafe {
            assert_eq!(ccc_phase_keep(ptr, 4, 16, ptr.add(2)), -1);
            assert_eq!(ccc_phase_keep(ptr.add(2), 4, 16, ptr), -1);
            assert_eq!(buf, snapshot);
            let status = ccc_phase_indices(ptr, 4, 16);
            let got = ccc_phase_keep(ptr, 4, 16, ptr.add(4));
            assert_eq!(got, if status == 0 { 1 } else { -1 });
        }
        assert_eq!(buf[20], GUARD);
    }

    #[test]
    fn handles_upper_bounds() {
        let indices: Vec<u16> = (0..8192u16).map(|i| 2 + i * 8).collect();
        check(&indices, 65_536);
        let data = encode(&indices);
        assert_untouched(&data, 6, 65_537);
        let mut over = data.clone();
        over.extend_from_slice(&65_534u16.to_ne_bytes());
        assert_untouched(&over, 16_386, 65_536);
    }

    #[test]
    fn fills_mask_for_scattered_gap_five() {
        for count in [256u16, 4096] {
            let indices: Vec<u16> = (0..count).map(|i| 2 + i * 5).collect();
            let frames = usize::from(count) * 5;
            assert!(check(&indices, frames));
            let data = encode(&indices);
            let (got, out) = run(&data, data.len() as i64, frames);
            assert_eq!(got, i64::from(count) - 1);
            let last = usize::from(indices[indices.len() - 1]);
            assert_eq!(out[last], 1);
            assert_eq!(
                out.iter().filter(|&&b| b == 0).count(),
                usize::from(count) - 1
            );
        }
    }

    #[test]
    fn scattered_invalid_tail_leaves_output_untouched() {
        let mut indices: Vec<u16> = (0..256u16).map(|i| 2 + i * 5).collect();
        let data = encode(&indices);
        assert_untouched(&data, data.len() as i64 - 1, 1280);
        for tail in [1u16, 1280] {
            if let Some(last) = indices.last_mut() {
                *last = tail;
            }
            assert_untouched(&encode(&indices), 512, 1280);
        }
    }
}
