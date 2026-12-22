use super::ccc_graph_rows;

fn key(value: u32) -> [u8; 32] {
    let mut result = [0; 32];
    result[..4].copy_from_slice(&value.to_le_bytes());
    result
}

fn run(payload: &[u8]) -> i64 {
    // SAFETY: The slice supplies initialized, immutable storage for the call.
    unsafe { ccc_graph_rows(payload.as_ptr(), payload.len() as i64) }
}

fn cache(current: &[u32], previous: &[u32]) -> Vec<u8> {
    let mut payload = vec![0, current.len() as u8, previous.len() as u8];
    for value in current.iter().chain(previous) {
        payload.extend_from_slice(&key(*value));
    }
    payload
}

fn append_list(payload: &mut Vec<u8>, values: &[u32]) {
    payload.extend_from_slice(&(values.len() as u32).to_le_bytes());
    for value in values {
        payload.extend_from_slice(&key(*value));
    }
}

fn graph(source: u8, references: &[u32], owners: &[Vec<u32>]) -> Vec<u8> {
    let mut payload = vec![1, owners.len() as u8, source];
    append_list(&mut payload, references);
    for owner in owners {
        append_list(&mut payload, owner);
    }
    payload
}

#[test]
fn cache_boundary_sizes_and_every_reuse_bit() {
    let twelve: Vec<u32> = (0..12).collect();
    assert_eq!(run(&cache(&[3], &[])), 4096);
    assert_eq!(run(&cache(&[3], &[3])), 1);
    assert_eq!(run(&cache(&[3], &twelve)), 4097);
    assert_eq!(run(&cache(&twelve, &[])), 4096);
    assert_eq!(run(&cache(&twelve, &twelve)), 4095);
    let reversed: Vec<u32> = twelve.iter().rev().copied().collect();
    assert_eq!(run(&cache(&twelve, &reversed)), 4095);
    for index in 0..12 {
        assert_eq!(run(&cache(&twelve, &[index])), 4096 | (1_i64 << index));
    }
}

#[test]
fn cache_sets_order_and_duplicates() {
    assert_eq!(run(&cache(&[3, 1, 2], &[2, 3, 1])), 7);
    assert_eq!(run(&cache(&[3, 1, 2], &[8, 2])), 4100);
    assert_eq!(run(&cache(&[3, 1, 2], &[2, 3, 4])), 4101);
    assert_eq!(run(&cache(&[3, 1, 2], &[8, 9, 10])), 4096);
    assert_eq!(run(&cache(&[1, 2, 1], &[3])), -1);
    assert_eq!(run(&cache(&[1], &[3, 4, 3])), -1);
    assert_eq!(run(&cache(&[1, 1], &[1, 1])), -1);
}

#[test]
fn dependency_boundaries_and_each_source() {
    assert_eq!(run(&graph(0, &[], &[vec![]])), 0);
    assert_eq!(run(&graph(0, &[7], &[vec![7]])), 0);
    let owners = vec![vec![7]; 12];
    for source in 0..12 {
        let expected = 4095 & !(1_i64 << source);
        assert_eq!(run(&graph(source, &[7], &owners)), expected);
    }
    assert_eq!(run(&graph(0, &[], &owners)), 0);
    let mut sparse = vec![vec![]; 12];
    sparse[11] = vec![7];
    assert_eq!(run(&graph(0, &[7], &sparse)), 2048);
    sparse[0] = vec![7];
    assert_eq!(run(&graph(11, &[7], &sparse)), 1);
}

#[test]
fn dependency_lists_allow_unsorted_duplicates_and_empty_owners() {
    let owners = vec![vec![9], vec![2, 2], vec![8], vec![4, 9], vec![]];
    assert_eq!(run(&graph(0, &[9, 2, 9, 4], &owners)), 10);
    assert_eq!(run(&graph(3, &[9, 2, 9, 4], &owners)), 3);
    assert_eq!(run(&graph(0, &[99, 99], &owners)), 0);
}

#[test]
fn keys_compare_all_raw_bytes() {
    let mut payload = cache(&[1], &[1]);
    payload[3 + 31] = 255;
    assert_eq!(run(&payload), 4096);
    payload[3 + 32 + 31] = 255;
    assert_eq!(run(&payload), 1);
    let mut payload = graph(0, &[1], &[vec![], vec![1]]);
    payload[7 + 31] = 255;
    assert_eq!(run(&payload), 0);
    let last = payload.len() - 1;
    payload[last] = 255;
    assert_eq!(run(&payload), 2);
}

#[test]
fn invalid_header_guards_use_complete_payloads() {
    assert_eq!(run(&cache(&[], &[])), -1);
    assert_eq!(run(&graph(0, &[], &[])), -1);
    for count in [13_u32, 255] {
        let distinct: Vec<u32> = (0..count).collect();
        // N alone is invalid; every distinct current key is present.
        assert_eq!(run(&cache(&distinct, &[])), -1);
        // P alone is invalid; every distinct previous key is present.
        assert_eq!(run(&cache(&[999], &distinct)), -1);
        // N alone is invalid; the source and all N owner lists are present.
        let owners = vec![vec![]; count as usize];
        assert_eq!(run(&graph(0, &[], &owners)), -1);
    }
    for size in [1_usize, 12] {
        let owners = vec![vec![]; size];
        for source in [size as u8, 255] {
            // I alone is invalid; all 1+N lists are present.
            assert_eq!(run(&graph(source, &[], &owners)), -1);
        }
    }
    for payload in [cache(&[1], &[1]), graph(0, &[1], &[vec![], vec![1]])] {
        assert_ne!(run(&payload), -1);
        for mode in [2, 255] {
            let mut invalid = payload.clone();
            invalid[0] = mode;
            assert_eq!(run(&invalid), -1);
        }
    }
}

#[test]
fn every_truncated_prefix_and_trailing_bytes_are_rejected() {
    let payloads = [
        cache(&[1, 2], &[2, 3]),
        graph(0, &[1, 2], &[vec![3], vec![2, 1]]),
    ];
    for payload in payloads {
        assert_ne!(run(&payload), -1);
        for length in 0..payload.len() {
            assert_eq!(run(&payload[..length]), -1);
        }
        let mut trailing = payload;
        trailing.push(0);
        assert_eq!(run(&trailing), -1);
    }
}

#[test]
fn oversized_list_counts_are_rejected_at_every_list_position() {
    let payload = graph(0, &[], &[vec![], vec![]]);
    for offset in [3, 7, 11] {
        for count in [1_u32, 32_768, u32::MAX] {
            let mut invalid = payload.clone();
            invalid[offset..offset + 4].copy_from_slice(&count.to_le_bytes());
            assert_eq!(run(&invalid), -1);
        }
    }
}

#[test]
fn large_valid_lists_and_length_cap() {
    let large = vec![7; 32_767];
    let payload = graph(0, &large, &[vec![]]);
    assert_eq!(payload.len(), 1_048_555);
    assert_eq!(run(&payload), 0);
    let payload = graph(0, &[], &[vec![], large]);
    assert_eq!(payload.len(), 1_048_559);
    assert_eq!(run(&payload), 0);
    let repeated = vec![7; 16_383];
    let payload = graph(0, &repeated, &[vec![], repeated.clone()]);
    assert_eq!(run(&payload), 2);
    // Valid encodings have length 3 modulo 4, so exactly 1 MiB cannot be valid.
    let mut payload = cache(&[1], &[]);
    payload.resize(1_048_576, 0);
    assert_eq!(run(&payload), -1);
    payload.push(0);
    assert_eq!(run(&payload), -1);
}

#[test]
fn pointer_and_signed_length_guards_precede_slice_creation() {
    for length in [i64::MIN, -1, 0, 1, 1_048_576, 1_048_577, i64::MAX] {
        // SAFETY: Null pointers are rejected before creating a slice.
        assert_eq!(unsafe { ccc_graph_rows(std::ptr::null(), length) }, -1);
    }
    let byte = 0_u8;
    for length in [i64::MIN, -1, 0, 1_048_577, i64::MAX] {
        // SAFETY: Invalid lengths are rejected before accessing the pointer.
        assert_eq!(unsafe { ccc_graph_rows(&byte, length) }, -1);
    }
    for address in [usize::MAX, usize::MAX - 1] {
        // SAFETY: Each address plus three wraps and is rejected before access.
        let result = unsafe { ccc_graph_rows(address as *const u8, 3) };
        assert_eq!(result, -1);
    }
}
