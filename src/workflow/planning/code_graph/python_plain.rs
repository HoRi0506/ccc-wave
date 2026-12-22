fn plain_line(line: &[u8]) -> bool {
    let line = match line.iter().position(|&byte| byte == b'#') {
        Some(index) => &line[..index],
        None => line,
    };
    let mut end = line.len();
    while end > 0 && matches!(line[end - 1], b' ' | b'\t') {
        end -= 1;
    }
    let line = &line[..end];
    if line.is_empty() || line == b"pass" {
        return true;
    }
    if line.first() != Some(&b'_') {
        return false;
    }
    let mut index = 1;
    while index < line.len() && (line[index].is_ascii_alphanumeric() || line[index] == b'_') {
        index += 1;
    }
    if index == 1 {
        return false;
    }
    while index < line.len() && matches!(line[index], b' ' | b'\t') {
        index += 1;
    }
    if line.get(index) != Some(&b'=') {
        return false;
    }
    index += 1;
    while index < line.len() && matches!(line[index], b' ' | b'\t') {
        index += 1;
    }
    let value = &line[index..];
    !value.is_empty()
        && value.len() <= 9
        && value.iter().all(u8::is_ascii_digit)
        && (value.len() == 1 || value[0] != b'0')
}

/// Recognizes a conservative ASCII subset of Python, not a full Python parser.
///
/// Returns 1 for recognized input, 0 for other content, and -1 for a null
/// pointer or a length outside 1 through 81920 bytes.
///
/// # Safety
///
/// For a non-null pointer and a length accepted by this function, `src` must
/// reference `n` initialized, readable bytes in one allocation. Those bytes
/// must remain valid and must not be mutated for the duration of the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn ccc_py_plain(src: *const u8, n: i64) -> i64 {
    if src.is_null() || !(1..=81920).contains(&n) {
        return -1;
    }
    // SAFETY: The caller guarantees readable storage for the validated length.
    let bytes = unsafe { std::slice::from_raw_parts(src, n as usize) };
    if !bytes
        .iter()
        .all(|&byte| matches!(byte, b'\t' | b'\n' | b' '..=b'~'))
    {
        return 0;
    }
    i64::from(bytes.split(|&byte| byte == b'\n').all(plain_line))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn recognize(bytes: &[u8]) -> i64 {
        // SAFETY: The slice supplies initialized storage throughout the call.
        unsafe { ccc_py_plain(bytes.as_ptr(), bytes.len() as i64) }
    }

    #[test]
    fn recognizes_blank_lines_comments_pass_and_assignments() {
        for source in [
            " ",
            "\t",
            "\n",
            "#import os",
            " \t# comment",
            "pass",
            "pass # ok",
            "_a=0",
            "_1=9",
            "__=123456789",
            "_Ab9_\t= \t42\t",
            "pass\n_a = 10\n\n# done\n",
        ] {
            assert_eq!(recognize(source.as_bytes()), 1, "{source:?}");
        }
    }

    #[test]
    fn rejects_indentation_imports_and_other_statements() {
        for source in [
            " pass",
            "\tpass",
            " _a=0",
            "pass;",
            "pass extra",
            "import os",
            "from x import y",
            "print(1)",
            "_a=1\nimport os",
            "_a=1\n import os",
        ] {
            assert_eq!(recognize(source.as_bytes()), 0, "{source:?}");
        }
    }

    #[test]
    fn rejects_malformed_identifiers_operators_and_values() {
        for source in [
            "_",
            "_ = 0",
            "a=1",
            "_a.b=1",
            "_a-b=1",
            "_a==1",
            "_a+=1",
            "_a=",
            "_a=-1",
            "_a=+1",
            "_a=01",
            "_a=00",
            "_a=1.0",
            "_a=1_0",
            "_a=1234567890",
            "_a=1 2",
            "_a=1; pass",
            "_a='1'",
            "_a=0x10",
        ] {
            assert_eq!(recognize(source.as_bytes()), 0, "{source:?}");
        }
    }

    #[test]
    fn enforces_decimal_boundaries_and_comment_removal() {
        assert_eq!(recognize(b"_a=999999999"), 1);
        assert_eq!(recognize(b"_a=1000000000"), 0);
        assert_eq!(recognize(b"_a=0# anything = import os"), 1);
        assert_eq!(recognize(b"_a=# missing value"), 0);
        assert_eq!(recognize(b"pa#ss"), 0);
    }

    #[test]
    fn validates_every_byte_even_inside_comments() {
        for byte in 0_u8..=255 {
            let bytes = [b'#', byte];
            let allowed = matches!(byte, 9 | 10 | 32..=126);
            assert_eq!(recognize(&bytes), i64::from(allowed));
        }
        assert_eq!(recognize(b"pass\r\n"), 0);
        assert_eq!(recognize("_é=1".as_bytes()), 0);
    }

    #[test]
    fn handles_minimum_and_maximum_lengths() {
        assert_eq!(recognize(b""), -1);
        assert_eq!(recognize(b" "), 1);
        assert_eq!(recognize(b"_"), 0);
        let mut bytes = vec![b'#'; 81920];
        assert_eq!(recognize(&bytes), 1);
        bytes[81919] = 0;
        assert_eq!(recognize(&bytes), 0);
        bytes[81919] = b'#';
        bytes.push(b'#');
        assert_eq!(recognize(&bytes), -1);
    }

    #[test]
    fn rejects_invalid_lengths_and_null() {
        for n in [i64::MIN, -1, 0, 81921, i64::MAX] {
            // SAFETY: Invalid lengths are rejected before accessing storage.
            let result = unsafe { ccc_py_plain(b"pass".as_ptr(), n) };
            assert_eq!(result, -1);
        }
        for n in [0, 1, 81920] {
            // SAFETY: Null pointers are rejected before accessing storage.
            let result = unsafe { ccc_py_plain(std::ptr::null(), n) };
            assert_eq!(result, -1);
        }
    }
}
