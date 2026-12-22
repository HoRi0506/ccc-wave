use super::ccc_graph_lex;
use std::ptr;

fn check(src: &[u8], want: &[[u32; 3]]) {
    let n = src.len() as i64;
    let cap = (src.len() * 3).clamp(3, 122_880);
    let mut out = vec![u32::MAX; cap];
    let p = out.as_mut_ptr();
    let got = unsafe { ccc_graph_lex(src.as_ptr(), n, p, cap as i64) };
    assert_eq!(got, want.len() as i64);
    let used = want.len() * 3;
    for (actual, expected) in out[..used].chunks_exact(3).zip(want) {
        assert_eq!(actual, expected);
    }
    let clean = out[used..].iter().all(|&x| x == u32::MAX);
    assert!(clean);
}

#[test]
fn maximal_words_and_offsets() {
    check(b"x", &[[0, 1, 0]]);
    check(b"ab09_X", &[[0, 6, 0]]);
    let want = [[0, 1, 0], [2, 3, 0], [4, 7, 0]];
    check(b"a.b-c_d", &want);
    check(b"0 42", &[[0, 1, 0], [2, 4, 0]]);
    check(b"\0 \t!?", &[]);
    check(b"fn", &[[0, 2, 0]]);
}

#[test]
fn every_declaration_keyword() {
    let words = "class struct interface enum fn def trait type function";
    for word in words.split_ascii_whitespace() {
        let src = format!("{word} Name");
        let end = word.len() as u32;
        let want = [[0, end, 0], [end + 1, end + 5, 1]];
        check(src.as_bytes(), &want);
    }
    check(b"fn 123_", &[[0, 2, 0], [3, 7, 1]]);
}

#[test]
fn captures_consume_adjacent_keywords() {
    let want = [[0, 5, 0], [6, 12, 1], [13, 14, 0]];
    check(b"class struct X", &want);
    let want = [[0, 2, 0], [3, 6, 1], [7, 8, 0]];
    check(b"fn def Y", &want);
    let want = [[0, 2, 0], [3, 5, 1], [6, 8, 0], [9, 11, 1]];
    check(b"fn fn fn fn", &want);
}

#[test]
fn python_whitespace_and_punctuation() {
    for byte in 0_u8..=127 {
        if byte.is_ascii_alphanumeric() || byte == b'_' {
            continue;
        }
        let src = [b'f', b'n', byte, b'x'];
        let space = (9..=13).contains(&byte) || (28..=32).contains(&byte);
        let want = [[0, 2, 0], [3, 4, u32::from(space)]];
        check(&src, &want);
    }
    let src = b"fn \t\r\n\x0b\x0c\x1c\x1d\x1e\x1fx";
    let end = src.len() as u32;
    check(src, &[[0, 2, 0], [end - 1, end, 1]]);
    check(b"fn .x", &[[0, 2, 0], [4, 5, 0]]);
    check(b"fn. x", &[[0, 2, 0], [4, 5, 0]]);
}

#[test]
fn keywords_require_word_boundaries_and_case() {
    let want = [[0, 3, 0], [4, 5, 0]];
    for src in [b"xfn x", b"fn_ x", b"1fn x", b"fnx x"] {
        check(src, &want);
    }
    check(b"Fn x", &[[0, 2, 0], [3, 4, 0]]);
    check(b".fn x", &[[1, 3, 0], [4, 5, 1]]);
}

#[test]
fn invalid_lengths_and_capacities() {
    let src = b"x";
    let mut out = [u32::MAX; 3];
    let p = out.as_mut_ptr();
    let bad = [i64::MIN, -1, 0, 81_921, i64::MAX];
    for n in bad {
        let got = unsafe { ccc_graph_lex(src.as_ptr(), n, p, 3) };
        assert_eq!(got, -1);
    }
    let bad = [i64::MIN, -1, 0, 122_881, i64::MAX];
    for cap in bad {
        let got = unsafe { ccc_graph_lex(src.as_ptr(), 1, p, cap) };
        assert_eq!(got, -1);
    }
    assert_eq!(out, [u32::MAX; 3]);
}

#[test]
fn null_and_unaligned_pointers() {
    let src = b"x";
    let mut out = [u32::MAX; 4];
    let p = out.as_mut_ptr();
    let bad = p.cast::<u8>().wrapping_add(1).cast::<u32>();
    let a = unsafe { ccc_graph_lex(ptr::null(), 1, p, 3) };
    let b = unsafe { ccc_graph_lex(src.as_ptr(), 1, ptr::null_mut(), 3) };
    let c = unsafe { ccc_graph_lex(src.as_ptr(), 1, bad, 3) };
    assert_eq!(a, -1);
    assert_eq!(b, -1);
    assert_eq!(c, -1);
    assert_eq!(out, [u32::MAX; 4]);
}

#[test]
fn rejects_every_non_ascii_byte() {
    for byte in 128_u8..=255 {
        let src = [b'f', b'n', b' ', b'x', byte];
        let mut out = [u32::MAX; 6];
        let p = out.as_mut_ptr();
        let got = unsafe { ccc_graph_lex(src.as_ptr(), 5, p, 6) };
        assert_eq!(got, -1);
        assert_eq!(out, [u32::MAX; 6]);
    }
}

#[test]
fn capacity_failures_and_exact_fit_preserve_guards() {
    let src = b"a b";
    for cap in 1..=6 {
        let mut out = [u32::MAX; 8];
        let p = out.as_mut_ptr().wrapping_add(1);
        let got = unsafe { ccc_graph_lex(src.as_ptr(), 3, p, cap) };
        let want = if cap < 6 { -1 } else { 2 };
        assert_eq!(got, want);
        assert_eq!(out[0], u32::MAX);
        let used = if cap < 3 {
            0
        } else if cap < 6 {
            3
        } else {
            6
        };
        if used >= 3 {
            assert_eq!(&out[1..4], &[0, 1, 0]);
        }
        if used == 6 {
            assert_eq!(&out[4..7], &[2, 3, 0]);
        }
        let clean = out[used + 1..].iter().all(|&x| x == u32::MAX);
        assert!(clean);
    }
}

#[test]
fn minimum_capacity_accepts_no_words() {
    let src = b"!";
    let mut out = [u32::MAX; 1];
    let p = out.as_mut_ptr();
    let got = unsafe { ccc_graph_lex(src.as_ptr(), 1, p, 1) };
    assert_eq!(got, 0);
    assert_eq!(out, [u32::MAX; 1]);
}

#[test]
fn maximum_input_and_output_bounds() {
    let src = vec![b'x'; 81_920];
    let mut out = [u32::MAX; 3];
    let p = out.as_mut_ptr();
    let got = unsafe { ccc_graph_lex(src.as_ptr(), 81_920, p, 3) };
    assert_eq!(got, 1);
    assert_eq!(out, [0, 81_920, 0]);

    let src = b"x ".repeat(40_960);
    let mut out = vec![u32::MAX; 122_882];
    let p = out.as_mut_ptr().wrapping_add(1);
    let got = unsafe { ccc_graph_lex(src.as_ptr(), 81_920, p, 122_880) };
    assert_eq!(got, 40_960);
    assert_eq!(out[0], u32::MAX);
    assert_eq!(out[122_881], u32::MAX);
    for (i, row) in out[1..122_881].chunks_exact(3).enumerate() {
        let start = (i * 2) as u32;
        assert_eq!(row, &[start, start + 1, 0]);
    }
}
