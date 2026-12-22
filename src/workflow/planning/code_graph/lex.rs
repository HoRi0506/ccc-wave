/// Emits [start, end_exclusive, declaration_flag] triples for ASCII words.
/// Returns the word count, or -1 for invalid arguments, non-ASCII input, or
/// insufficient output capacity. Capacity is measured in u32 elements.
/// The caller must discard output when -1 is returned.
///
/// # Safety
/// For accepted lengths, non-null input must reference n readable bytes and
/// non-null, aligned output must reference cap writable u32 elements. These
/// buffers must not overlap and must remain valid throughout the call, with
/// no concurrent mutation of input or concurrent access to output.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_graph_lex(src: *const u8, n: i64, out: *mut u32, cap: i64) -> i64 {
    // SAFETY: The caller supplies the buffers required by scan_abi.
    unsafe { scan_abi(src, n, out, cap, false) }
}

/// Emits [start, end_exclusive] pairs for declared ASCII words only.
/// Returns the declaration count, or -1 for invalid arguments, non-ASCII
/// input, or insufficient output capacity. Input length must be 1..=81_920;
/// capacity is measured in u32 elements and must be 1..=122_880.
/// The caller must discard output when -1 is returned.
///
/// # Safety
/// For accepted lengths, non-null input must reference n readable bytes and
/// non-null, aligned output must reference cap writable u32 elements. These
/// buffers must not overlap and must remain valid throughout the call, with
/// no concurrent mutation of input or concurrent access to output.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_graph_decls(src: *const u8, n: i64, out: *mut u32, cap: i64) -> i64 {
    // SAFETY: The caller supplies the buffers required by scan_abi.
    unsafe { scan_abi(src, n, out, cap, true) }
}

// SAFETY: For accepted lengths and pointers, the caller must supply readable
// input and exclusive writable output of the stated sizes, without overlap.
unsafe fn scan_abi(
    src: *const u8,
    n: i64,
    out: *mut u32,
    cap: i64,
    declarations_only: bool,
) -> i64 {
    if !(1..=81_920).contains(&n)
        || !(1..=122_880).contains(&cap)
        || src.is_null()
        || out.is_null()
        || !out.is_aligned()
    {
        return -1;
    }
    // SAFETY: Bounds were checked; the caller supplies a valid input buffer.
    let bytes = unsafe { std::slice::from_raw_parts(src, n as usize) };
    if !bytes.is_ascii() {
        return -1;
    }
    // SAFETY: Alignment and bounds were checked; the caller supplies a valid,
    // exclusive output buffer that does not overlap input.
    let out = unsafe { std::slice::from_raw_parts_mut(out, cap as usize) };
    scan_words(bytes, out, declarations_only)
}

fn scan_words(bytes: &[u8], out: &mut [u32], declarations_only: bool) -> i64 {
    let width = if declarations_only { 2 } else { 3 };
    let limit = out.len() / width;
    let mut pos = 0;
    let mut count = 0;
    let mut pending = false;
    while pos < bytes.len() {
        if !word(bytes[pos]) {
            if !space(bytes[pos]) {
                pending = false;
            }
            pos += 1;
            continue;
        }
        let start = pos;
        while pos < bytes.len() && word(bytes[pos]) {
            pos += 1;
        }
        if !declarations_only || pending {
            if count >= limit {
                return -1;
            }
            let base = count * width;
            out[base] = start as u32;
            out[base + 1] = pos as u32;
            if !declarations_only {
                out[base + 2] = u32::from(pending);
            }
            count += 1;
        }
        // A captured keyword is consumed by the preceding regex match.
        pending = !pending && keyword(&bytes[start..pos]);
    }
    count as i64
}

fn word(byte: u8) -> bool {
    byte.is_ascii_alphanumeric() || byte == b'_'
}

fn space(byte: u8) -> bool {
    (9..=13).contains(&byte) || (28..=32).contains(&byte)
}

fn keyword(bytes: &[u8]) -> bool {
    matches!(
        bytes,
        b"class"
            | b"struct"
            | b"interface"
            | b"enum"
            | b"fn"
            | b"def"
            | b"trait"
            | b"type"
            | b"function"
    )
}

#[cfg(test)]
#[path = "decl_tests.rs"]
mod decl_tests;
#[cfg(test)]
#[path = "lex_tests.rs"]
mod tests;
