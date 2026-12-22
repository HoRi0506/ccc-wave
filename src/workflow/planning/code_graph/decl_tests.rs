use super::{ccc_graph_decls, ccc_graph_lex};

const SENTINEL: u32 = u32::MAX;

fn declarations(src: &[u8], out: &mut [u32]) -> i64 {
    let n = src.len() as i64;
    let cap = out.len() as i64;
    // SAFETY: Both slices are valid, disjoint, and exclusively borrowed as needed.
    unsafe { ccc_graph_decls(src.as_ptr(), n, out.as_mut_ptr(), cap) }
}

#[test]
fn rejects_invalid_arguments() {
    let src = b"x";
    let mut out = [SENTINEL; 3];
    let src_ptr = src.as_ptr();
    let out_ptr = out.as_mut_ptr();
    for n in [i64::MIN, -1, 0, 81_921, i64::MAX] {
        // SAFETY: Invalid lengths are rejected before buffer access.
        let result = unsafe { ccc_graph_decls(src_ptr, n, out_ptr, 3) };
        assert_eq!(result, -1);
    }
    for cap in [i64::MIN, -1, 0, 122_881, i64::MAX] {
        // SAFETY: Invalid capacities are rejected before buffer access.
        let result = unsafe { ccc_graph_decls(src_ptr, 1, out_ptr, cap) };
        assert_eq!(result, -1);
    }
    // SAFETY: Null pointers are rejected before buffer access.
    let result = unsafe { ccc_graph_decls(std::ptr::null(), 1, out_ptr, 3) };
    assert_eq!(result, -1);
    // SAFETY: Null pointers are rejected before buffer access.
    let result = unsafe { ccc_graph_decls(src_ptr, 1, std::ptr::null_mut(), 3) };
    assert_eq!(result, -1);
    let misaligned = out_ptr.cast::<u8>().wrapping_add(1).cast::<u32>();
    // SAFETY: Misaligned output is rejected before buffer access.
    let result = unsafe { ccc_graph_decls(src_ptr, 1, misaligned, 3) };
    assert_eq!(result, -1);
    assert_eq!(out, [SENTINEL; 3]);
}

#[test]
fn accepts_length_and_capacity_limits() {
    let mut tiny = [SENTINEL; 1];
    let result = declarations(b"x", &mut tiny);
    assert_eq!(result, 0);
    assert_eq!(tiny, [SENTINEL]);

    let mut src = vec![b' '; 81_920];
    src[..4].copy_from_slice(b"fn x");
    let mut out = vec![SENTINEL; 122_880];
    let result = declarations(&src, &mut out);
    assert_eq!(result, 1);
    assert_eq!(&out[..2], &[3, 4]);
    assert!(out[2..].iter().all(|&value| value == SENTINEL));
}

#[test]
fn checks_pair_capacity_without_overrun() {
    let src = b"fn x fn y";
    let mut exact = [SENTINEL; 4];
    let result = declarations(src, &mut exact);
    assert_eq!(result, 2);
    assert_eq!(exact, [3, 4, 8, 9]);

    let mut guarded = [SENTINEL; 5];
    let result = declarations(src, &mut guarded[1..4]);
    assert_eq!(result, -1);
    assert_eq!(guarded[0], SENTINEL);
    assert_eq!(guarded[4], SENTINEL);

    let mut odd = [SENTINEL; 5];
    let result = declarations(src, &mut odd);
    assert_eq!(result, 2);
    assert_eq!(odd, [3, 4, 8, 9, SENTINEL]);

    let mut tiny = [SENTINEL; 1];
    let result = declarations(b"fn x", &mut tiny);
    assert_eq!(result, -1);
    assert_eq!(tiny, [SENTINEL]);
}

#[test]
fn rejects_non_ascii_before_emitting_output() {
    for byte in [0x80, 0xff] {
        let src = [b'f', b'n', b' ', b'x', b' ', byte];
        let mut out = [SENTINEL; 4];
        let result = declarations(&src, &mut out);
        assert_eq!(result, -1);
        assert_eq!(out, [SENTINEL; 4]);
    }
}

#[test]
fn matches_python_ascii_whitespace() {
    for separator in [9, 10, 11, 12, 13, 28, 29, 30, 31, 32] {
        let src = [b'f', b'n', separator, b'x'];
        let mut out = [SENTINEL; 2];
        let result = declarations(&src, &mut out);
        assert_eq!(result, 1);
        assert_eq!(out, [3, 4]);
    }
    for separator in [0, 8, 14, 27, 33, 127] {
        let src = [b'f', b'n', separator, b'x'];
        let mut out = [SENTINEL; 2];
        let result = declarations(&src, &mut out);
        assert_eq!(result, 0);
        assert_eq!(out, [SENTINEL; 2]);
    }
}

#[test]
fn consumes_repeated_keywords_in_pairs() {
    let mut out = [SENTINEL; 4];
    let result = declarations(b"fn fn fn name", &mut out);
    assert_eq!(result, 2);
    assert_eq!(out, [3, 5, 9, 13]);
}

#[test]
fn recognizes_each_declaration_keyword() {
    for keyword in [
        "class",
        "struct",
        "interface",
        "enum",
        "fn",
        "def",
        "trait",
        "type",
        "function",
    ] {
        let src = format!("{keyword} name");
        let mut out = [SENTINEL; 2];
        let result = declarations(src.as_bytes(), &mut out);
        let start = keyword.len() as u32 + 1;
        assert_eq!(result, 1);
        assert_eq!(out, [start, start + 4]);
    }
}

#[test]
fn matches_filtered_legacy_triples() {
    let samples: &[&[u8]] = &[
        b"x",
        b"fn thing",
        b"fn fn fn name",
        b"class A;struct B",
        b"def\tx type_y function z",
        b"fn\x1cvalue",
        b"type\n9_name",
        b"fn/*x*/value",
        b"function function def def",
        b"fn",
        b"classy x FN y _fn z",
        b" \t\n",
    ];
    for &src in samples {
        let mut triples = [SENTINEL; 192];
        let n = src.len() as i64;
        let cap = triples.len() as i64;
        // SAFETY: The input and output are valid, disjoint buffers.
        let words = unsafe { ccc_graph_lex(src.as_ptr(), n, triples.as_mut_ptr(), cap) };
        assert!(words >= 0);
        let expected: Vec<u32> = triples[..words as usize * 3]
            .chunks_exact(3)
            .filter(|triple| triple[2] == 1)
            .flat_map(|triple| triple[..2].iter().copied())
            .collect();
        let mut pairs = [SENTINEL; 128];
        let result = declarations(src, &mut pairs);
        assert_eq!(result, (expected.len() / 2) as i64);
        assert_eq!(&pairs[..expected.len()], expected.as_slice());
        assert!(pairs[expected.len()..].iter().all(|&v| v == SENTINEL));
    }
}
