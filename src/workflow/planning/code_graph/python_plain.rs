fn plain_name(name: &[u8]) -> bool {
    name.len() > 1
        && name[0] == b'_'
        && name[1..]
            .iter()
            .all(|&byte| byte.is_ascii_alphanumeric() || byte == b'_')
}

fn plain_constant(name: &[u8]) -> bool {
    name.first().is_some_and(u8::is_ascii_uppercase)
        && name
            .iter()
            .all(|&byte| byte.is_ascii_uppercase() || byte.is_ascii_digit() || byte == b'_')
}

fn plain_integer(value: &[u8]) -> bool {
    !value.is_empty()
        && value.len() <= 9
        && value.iter().all(u8::is_ascii_digit)
        && (value.len() == 1 || value[0] != b'0')
}

fn plain_line(line: &[u8]) -> bool {
    let line = match line.iter().position(|&byte| byte == b'#') {
        Some(index) => &line[..index],
        None => line,
    };
    let line = line.trim_ascii_end();
    if line.is_empty() || line == b"pass" {
        return true;
    }
    if let Some(definition) = line.strip_prefix(b"def ") {
        let Some(index) = definition.iter().position(|&byte| byte == b'(') else {
            return false;
        };
        let body = &definition[index..];
        return plain_name(&definition[..index])
            && (body == b"(): pass"
                || body.strip_prefix(b"(): return ").is_some_and(plain_integer));
    }
    if let Some(definition) = line.strip_prefix(b"class ") {
        return definition.strip_suffix(b": pass").is_some_and(plain_name);
    }
    let Some(index) = line.iter().position(|&byte| byte == b'=') else {
        return false;
    };
    let name = line[..index].trim_ascii_end();
    (plain_name(name) || plain_constant(name))
        && plain_integer(line[index + 1..].trim_ascii_start())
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
    // Scan without an early exit so the compiler can vectorize the loop.
    let mut allowed = true;
    for &byte in bytes {
        allowed &= matches!(byte, b'\t' | b'\n' | b' '..=b'~');
    }
    if !allowed {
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
    fn recognizes_plain_statements_and_definitions() {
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
            "def _a(): return 0",
            "def _1(): return 999999999",
            "def _Ab9_(): return 42 \t# ok",
            "class _a: pass",
            "class _1: pass\t",
            "class __: pass# import os",
            "def _a(): return 1\nclass _B9_: pass\n_a=2\npass\n",
            "A=0\nZ9_=999999999\nA_9\t= \t42 \t# ok",
            "def _a(): pass\ndef _1(): pass# ok\ndef __(): pass\t",
        ] {
            assert_eq!(recognize(source.as_bytes()), 1, "{source:?}");
        }
    }

    #[test]
    fn rejects_other_statements_and_near_misses() {
        for source in [
            " def _a(): return 1",
            "\tclass _a: pass",
            "def a(): return 1",
            "def _(): return 1",
            "def  _a(): return 1",
            "def\t_a(): return 1",
            "def _a (): return 1",
            "def _a( ): return 1",
            "def _a(x): return 1",
            "def _a():return 1",
            "def _a():  return 1",
            "def _a(): return\t1",
            "def _a(): return  1",
            "def _a(): return 01",
            "def _a(): return 1000000000",
            "def _a(): return -1",
            "def _a(): return +1",
            "def _a(): return 1.0",
            "def _a(): return 1_0",
            "def _a(): return 0x10",
            "def _a(): return f()",
            "def _a(): return",
            "def _a(): return 1; import os",
            "def _a(): return 1\r",
            "def _é(): return 1",
            "class a: pass",
            "class _: pass",
            "class  _a: pass",
            "class\t_a: pass",
            "class _a : pass",
            "class _a:pass",
            "class _a:  pass",
            "class _a:\tpass",
            "class _a(): pass",
            "class _a: pass; import os",
            "class _a: pass\0",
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
            "A_a=1",
            "A=01",
            "A=1000000000",
            " A=1",
            "A=1; import os",
            "A=other()",
            "1A=1",
            "def a(): pass",
            "def _(): pass",
            "def _a(x): pass",
            "def _a():pass",
            "def _a():  pass",
            "def _a(): pass; import os",
            "def _a(): pass extra",
        ] {
            assert_eq!(recognize(source.as_bytes()), 0, "{source:?}");
        }
    }

    #[test]
    fn enforces_boundaries_comments_and_byte_validation() {
        assert_eq!(recognize(b"_a=999999999"), 1);
        assert_eq!(recognize(b"_a=1000000000"), 0);
        assert_eq!(recognize(b"_a=0# anything = import os"), 1);
        assert_eq!(recognize(b"_a=# missing value"), 0);
        assert_eq!(recognize(b"pa#ss"), 0);
        for byte in 0_u8..=255 {
            let bytes = [b'#', byte];
            let allowed = matches!(byte, 9 | 10 | 32..=126);
            assert_eq!(recognize(&bytes), i64::from(allowed));
        }
        assert_eq!(recognize(b"pass\r\n"), 0);
        assert_eq!(recognize("_é=1".as_bytes()), 0);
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
