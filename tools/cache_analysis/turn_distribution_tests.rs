use super::*;

const ZERO_TABLE: &str = "events\tzero\tone\ttwo_to_four\tfive_plus\n\
0-16\t0\t0\t0\t0\n\
17-64\t0\t0\t0\t0\n\
65-1023\t0\t0\t0\t0\n\
1024-8192\t0\t0\t0\t0\n\
8193+\t0\t0\t0\t0\n";

struct FailingReader;

impl Read for FailingReader {
    fn read(&mut self, _buf: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::other("boom"))
    }
}

/// Yields one byte per call, with an interruption before each byte.
struct TrickleReader<'a> {
    data: &'a [u8],
    interrupt: bool,
}

impl Read for TrickleReader<'_> {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.interrupt = !self.interrupt;
        if self.interrupt {
            return Err(io::Error::from(ErrorKind::Interrupted));
        }
        match (self.data.split_first(), buf.first_mut()) {
            (Some((&byte, rest)), Some(slot)) => {
                *slot = byte;
                self.data = rest;
                Ok(1)
            }
            _ => Ok(0),
        }
    }
}

struct FailingWriter;

impl Write for FailingWriter {
    fn write(&mut self, _buf: &[u8]) -> io::Result<usize> {
        Err(io::Error::other("boom"))
    }

    fn flush(&mut self) -> io::Result<()> {
        Ok(())
    }
}

fn output(input: &[u8]) -> (Result<(), Error>, Vec<u8>) {
    let mut out = Vec::new();
    let result = execute(input, &mut out);
    (result, out)
}

#[test]
fn empty_input_yields_zero_table() {
    let (result, out) = output(b"");
    assert_eq!(result, Ok(()));
    assert_eq!(out, ZERO_TABLE.as_bytes());
}

#[test]
fn aggregates_bucket_boundaries() {
    let input =
        b"16 0 1\n17 1 2\n64 2 4\n65 4 8\n1023 5 16\n1024 0 32\n8192 1 64\n8193 2 128\n0 0 256\n";
    let table = collect(&input[..]).expect("valid input");
    let expected = [
        [257, 0, 0, 0],
        [0, 2, 4, 0],
        [0, 0, 8, 16],
        [32, 64, 0, 0],
        [0, 0, 128, 0],
    ];
    assert_eq!(table.cells, expected);
}

#[test]
fn renders_fixed_order_tsv() {
    let (result, out) = output(b"3 0 2\n3 0 5\n100 7 1\n9000 3 4");
    assert_eq!(result, Ok(()));
    let expected = "events\tzero\tone\ttwo_to_four\tfive_plus\n\
0-16\t7\t0\t0\t0\n\
17-64\t0\t0\t0\t0\n\
65-1023\t0\t0\t0\t1\n\
1024-8192\t0\t0\t0\t0\n\
8193+\t0\t0\t4\t0\n";
    assert_eq!(String::from_utf8(out).expect("utf8"), expected);
}

#[test]
fn final_lf_is_optional() {
    assert_eq!(collect(&b"1 0 1"[..]), collect(&b"1 0 1\n"[..]));
    assert_eq!(collect(&b"1 0 1"[..]).expect("valid").cells[0][0], 1);
}

#[test]
fn leading_zeros_allowed() {
    let table = collect(&b"0017 0001 0003\n"[..]).expect("valid");
    assert_eq!(table.cells[1][1], 3);
}

#[test]
fn line_of_62_bytes_accepted_and_63_rejected() {
    let ok = format!("{}5 0 1", "0".repeat(57));
    assert_eq!(ok.len(), MAX_LINE);
    assert_eq!(collect(ok.as_bytes()).expect("valid").cells[0][0], 1);
    let ok_lf = format!("{ok}\n{ok}\n");
    assert_eq!(collect(ok_lf.as_bytes()).expect("valid").cells[0][0], 2);
    let bad = format!("{}5 0 1", "0".repeat(58));
    assert_eq!(bad.len(), MAX_LINE + 1);
    assert_eq!(collect(bad.as_bytes()), Err(Error::LineTooLong));
    assert_eq!(
        collect(format!("{bad}\n").as_bytes()),
        Err(Error::LineTooLong)
    );
}

#[test]
fn very_long_line_rejected_without_buffering() {
    let long = vec![b'1'; 100_000];
    assert_eq!(collect(&long[..]), Err(Error::LineTooLong));
}

#[test]
fn maximum_values_fill_exactly_62_bytes() {
    let line = b"18446744073709551615 18446744073709551615 18446744073709551615";
    assert_eq!(line.len(), MAX_LINE);
    assert_eq!(collect(&line[..]).expect("valid").cells[4][3], u64::MAX);
}

#[test]
fn rejects_grammar_violations() {
    let cases: &[&[u8]] = &[
        b"+1 0 1",
        b"-1 0 1",
        b"1  0 1",
        b" 1 0 1",
        b"1 0 1 ",
        b"1 0",
        b"1",
        b"1 0 1 1",
        b"1\t0 1",
        b"1 0 1\r",
        b"1 0 1\r\n",
        b"\n",
        b" ",
        b"1 0 1\n\n",
        b"1 0 1\n\n2 0 1",
        b"a 0 1",
        b"1 0 1x",
        b"1 0 \xff",
        b"1 0 1\n2 0",
    ];
    for case in cases {
        assert_eq!(collect(*case), Err(Error::Syntax), "case {case:?}");
    }
}

#[test]
fn rejects_out_of_range_values() {
    assert_eq!(collect(&b"18446744073709551616 0 1"[..]), Err(Error::Range));
    assert_eq!(collect(&b"1 0 18446744073709551616"[..]), Err(Error::Range));
    assert_eq!(collect(&b"1 0 99999999999999999999"[..]), Err(Error::Range));
}

#[test]
fn rejects_constraint_violations() {
    assert_eq!(collect(&b"1 2 1"[..]), Err(Error::Constraint));
    assert_eq!(collect(&b"1 0 0"[..]), Err(Error::Constraint));
    assert_eq!(collect(&b"5 5 1"[..]).expect("valid").cells[0][3], 1);
}

#[test]
fn detects_cell_sum_overflow() {
    let same_cell = b"1 0 18446744073709551615\n2 0 1\n";
    assert_eq!(collect(&same_cell[..]), Err(Error::Overflow));
    let other_cells = b"1 0 18446744073709551615\n2 1 1\n";
    let table = collect(&other_cells[..]).expect("no overflow across cells");
    assert_eq!((table.cells[0][0], table.cells[0][1]), (u64::MAX, 1));
}

#[test]
fn read_error_fails() {
    assert_eq!(collect(FailingReader), Err(Error::Read));
    let mut out = Vec::new();
    assert_eq!(execute(FailingReader, &mut out), Err(Error::Read));
    assert!(out.is_empty());
}

#[test]
fn interrupted_and_byte_wise_reads_stream_correctly() {
    let reader = TrickleReader {
        data: b"17 1 2\n8193 9 3",
        interrupt: false,
    };
    let table = collect(reader).expect("valid");
    assert_eq!((table.cells[1][1], table.cells[4][3]), (2, 3));
}

#[test]
fn write_error_fails() {
    assert_eq!(
        execute(&b"1 0 1"[..], &mut FailingWriter),
        Err(Error::Write)
    );
}

#[test]
fn invalid_input_produces_no_table() {
    for case in [
        &b"1 0 1\nx"[..],
        b"1 0 1\n2 3 1",
        b"1 0 1\n1 0 18446744073709551615",
    ] {
        let (result, out) = output(case);
        assert!(result.is_err());
        assert!(out.is_empty());
    }
}

#[test]
fn error_reports_do_not_leak_input() {
    let secret = b"987654321 0 1\n987654321 secret 1\n";
    let error = collect(&secret[..]).expect_err("invalid");
    let mut err = Vec::new();
    report(&mut err, error).expect("report");
    let text = String::from_utf8(err).expect("utf8");
    assert_eq!(text, "turn_distribution: invalid input syntax\n");
    assert!(!text.contains("987654321") && !text.contains("secret"));
    let all = [
        Error::Syntax,
        Error::LineTooLong,
        Error::Range,
        Error::Constraint,
        Error::Overflow,
        Error::Read,
        Error::Write,
    ];
    for error in all {
        assert!(!error.message().bytes().any(|b| b.is_ascii_digit()));
    }
}
