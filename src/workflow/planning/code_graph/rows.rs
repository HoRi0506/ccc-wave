const MAX_BYTES: i64 = 1_048_576;
const KEY_BYTES: usize = 32;
const MAX_FILES: usize = 12;

/// Analyzes cache rows or file dependencies encoded in a bounded binary payload.
/// Returns -1 for rejected inputs.
///
/// # Safety
/// For inputs passing the initial null, length, isize, and address-wrap guards,
/// `data` must reference `n` initialized bytes within one readable allocation.
/// The allocation must remain alive and must not be mutated during this call.
/// The initial guards cannot establish whether a memory mapping is readable.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_graph_rows(data: *const u8, n: i64) -> i64 {
    if data.is_null() || !(1..=MAX_BYTES).contains(&n) {
        return -1;
    }
    let Ok(length) = usize::try_from(n) else {
        return -1;
    };
    if length > isize::MAX as usize || (data as usize).checked_add(length).is_none() {
        return -1;
    }
    // SAFETY: The numeric guards above hold; the caller guarantees readable,
    // initialized storage in one allocation without concurrent mutation.
    let input = unsafe { std::slice::from_raw_parts(data, length) };
    parse(input).unwrap_or(-1)
}

fn take<'a>(input: &mut &'a [u8], length: usize) -> Option<&'a [u8]> {
    if length > input.len() {
        return None;
    }
    let (head, tail) = input.split_at(length);
    *input = tail;
    Some(head)
}

fn keys<'a>(input: &mut &'a [u8], count: usize) -> Option<&'a [u8]> {
    take(input, count.checked_mul(KEY_BYTES)?)
}

fn counted_keys<'a>(input: &mut &'a [u8]) -> Option<&'a [u8]> {
    let count = u32::from_le_bytes(take(input, 4)?.try_into().ok()?);
    keys(input, usize::try_from(count).ok()?)
}

fn sorted_keys(bytes: &[u8]) -> Option<Vec<&[u8]>> {
    let mut result = Vec::new();
    result.try_reserve_exact(bytes.len() / KEY_BYTES).ok()?;
    result.extend(bytes.chunks_exact(KEY_BYTES));
    result.sort_unstable();
    Some(result)
}

fn incremental(input: &mut &[u8], files: usize, previous: u8) -> Option<i64> {
    let previous = usize::from(previous);
    if previous > MAX_FILES {
        return None;
    }
    let current = keys(input, files)?;
    let previous = keys(input, previous)?;
    let current_sorted = sorted_keys(current)?;
    let previous_sorted = sorted_keys(previous)?;
    if current_sorted.windows(2).any(|pair| pair[0] == pair[1])
        || previous_sorted.windows(2).any(|pair| pair[0] == pair[1])
    {
        return None;
    }
    let mut mask = if current_sorted == previous_sorted {
        0
    } else {
        1_i64 << MAX_FILES
    };
    for (index, key) in current.chunks_exact(KEY_BYTES).enumerate() {
        if previous_sorted.binary_search(&key).is_ok() {
            mask |= 1_i64 << index;
        }
    }
    Some(mask)
}

fn dependencies(input: &mut &[u8], files: usize, source: u8) -> Option<i64> {
    let source = usize::from(source);
    if source >= files {
        return None;
    }
    let mut references = sorted_keys(counted_keys(input)?)?;
    references.dedup();
    let mut mask = 0;
    for index in 0..files {
        let owners = counted_keys(input)?;
        if index != source
            && owners
                .chunks_exact(KEY_BYTES)
                .any(|key| references.binary_search(&key).is_ok())
        {
            mask |= 1_i64 << index;
        }
    }
    Some(mask)
}

fn parse(mut input: &[u8]) -> Option<i64> {
    let header = take(&mut input, 3)?;
    let files = usize::from(header[1]);
    if !(1..=MAX_FILES).contains(&files) {
        return None;
    }
    let mask = match header[0] {
        0 => incremental(&mut input, files, header[2])?,
        1 => dependencies(&mut input, files, header[2])?,
        _ => return None,
    };
    input.is_empty().then_some(mask)
}

#[cfg(test)]
#[path = "rows_tests.rs"]
mod tests;
