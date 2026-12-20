//! Turn distribution cross-tabulation tool (Rust standard library only).
//!
//! Reads lines of already-extracted numbers from stdin, each of the form
//! `events completions frequency`: three ASCII decimal `u64` values separated
//! by exactly one ASCII space. Constraints: `completions <= events` and
//! `frequency > 0`. Leading zeros are allowed. Signs, empty fields, extra
//! spaces, tabs, empty lines and CR/CRLF are rejected. Lines are separated by
//! LF, and the final LF is optional. A line may be at most 62 bytes long,
//! excluding the LF. There is no limit on the number of lines.
//!
//! Output is a TSV table with the header
//! `events zero one two_to_four five_plus` (tab separated), followed by rows
//! for the event buckets `0-16`, `17-64`, `65-1023`, `1024-8192` and `8193+`.
//! Each cell is the sum of frequencies for its completion bucket (0, 1, 2-4,
//! 5+). Empty stdin produces a table of zeros.
//!
//! The table is written only after the whole input has been validated. Any
//! invalid input, out-of-range value, sum overflow, read error or write error
//! exits with failure and prints only a fixed message to stderr. Input text is
//! never echoed.
//!
//! Usage:
//!
//! ```text
//! rustc --edition=2024 -O tools/cache_analysis/turn_distribution.rs -o turn_distribution
//! printf '12 1 3\n70 5 2\n' | ./turn_distribution
//! ```

use std::io::{self, ErrorKind, Read, Write};
use std::process::ExitCode;

/// Maximum line length in bytes, excluding the LF terminator.
const MAX_LINE: usize = 62;
const EVENT_BUCKETS: usize = 5;
const COMPLETION_BUCKETS: usize = 4;
const HEADER: &str = "events\tzero\tone\ttwo_to_four\tfive_plus\n";
const EVENT_LABELS: [&str; EVENT_BUCKETS] = ["0-16", "17-64", "65-1023", "1024-8192", "8193+"];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Error {
    Syntax,
    LineTooLong,
    Range,
    Constraint,
    Overflow,
    Read,
    Write,
}

impl Error {
    /// Fixed, input-independent message.
    const fn message(self) -> &'static str {
        match self {
            Self::Syntax => "invalid input syntax",
            Self::LineTooLong => "input line too long",
            Self::Range => "input value out of range",
            Self::Constraint => "input value violates constraints",
            Self::Overflow => "frequency sum overflow",
            Self::Read => "failed to read input",
            Self::Write => "failed to write output",
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Record {
    events: u64,
    completions: u64,
    frequency: u64,
}

#[derive(Debug, Default, PartialEq, Eq)]
struct Table {
    cells: [[u64; COMPLETION_BUCKETS]; EVENT_BUCKETS],
}

impl Table {
    fn add(&mut self, record: Record) -> Result<(), Error> {
        let row = event_bucket(record.events);
        let column = completion_bucket(record.completions);
        let cell = &mut self.cells[row][column];
        *cell = cell.checked_add(record.frequency).ok_or(Error::Overflow)?;
        Ok(())
    }
}

const fn event_bucket(events: u64) -> usize {
    match events {
        0..=16 => 0,
        17..=64 => 1,
        65..=1023 => 2,
        1024..=8192 => 3,
        _ => 4,
    }
}

const fn completion_bucket(completions: u64) -> usize {
    match completions {
        0 => 0,
        1 => 1,
        2..=4 => 2,
        _ => 3,
    }
}

fn parse_field(field: Option<&[u8]>) -> Result<u64, Error> {
    let digits = field.filter(|f| !f.is_empty()).ok_or(Error::Syntax)?;
    digits.iter().try_fold(0u64, |acc, &byte| {
        if !byte.is_ascii_digit() {
            return Err(Error::Syntax);
        }
        acc.checked_mul(10)
            .and_then(|value| value.checked_add(u64::from(byte - b'0')))
            .ok_or(Error::Range)
    })
}

fn parse_line(line: &[u8]) -> Result<Record, Error> {
    let mut fields = line.split(|&byte| byte == b' ');
    let events = parse_field(fields.next())?;
    let completions = parse_field(fields.next())?;
    let frequency = parse_field(fields.next())?;
    if fields.next().is_some() {
        return Err(Error::Syntax);
    }
    if completions > events || frequency == 0 {
        return Err(Error::Constraint);
    }
    Ok(Record {
        events,
        completions,
        frequency,
    })
}

/// Bounded streaming line assembler. Holds at most `MAX_LINE` bytes.
struct Parser {
    line: [u8; MAX_LINE],
    len: usize,
    table: Table,
}

impl Parser {
    fn new() -> Self {
        Self {
            line: [0; MAX_LINE],
            len: 0,
            table: Table::default(),
        }
    }

    fn push(&mut self, byte: u8) -> Result<(), Error> {
        if byte == b'\n' {
            return self.end_line();
        }
        if self.len == MAX_LINE {
            return Err(Error::LineTooLong);
        }
        self.line[self.len] = byte;
        self.len += 1;
        Ok(())
    }

    fn end_line(&mut self) -> Result<(), Error> {
        let record = parse_line(&self.line[..self.len])?;
        self.len = 0;
        self.table.add(record)
    }

    fn finish(mut self) -> Result<Table, Error> {
        if self.len > 0 {
            self.end_line()?;
        }
        Ok(self.table)
    }
}

fn collect<R: Read>(mut input: R) -> Result<Table, Error> {
    let mut parser = Parser::new();
    let mut chunk = [0u8; 8192];
    loop {
        let count = match input.read(&mut chunk) {
            Ok(0) => return parser.finish(),
            Ok(count) => count,
            Err(error) if error.kind() == ErrorKind::Interrupted => continue,
            Err(_) => return Err(Error::Read),
        };
        for &byte in &chunk[..count] {
            parser.push(byte)?;
        }
    }
}

fn render(table: &Table) -> String {
    let mut text = String::from(HEADER);
    for (label, row) in EVENT_LABELS.iter().zip(&table.cells) {
        text.push_str(label);
        for value in row {
            text.push('\t');
            text.push_str(&value.to_string());
        }
        text.push('\n');
    }
    text
}

/// Validates all input first, then writes the table.
fn execute<R: Read, W: Write>(input: R, out: &mut W) -> Result<(), Error> {
    let table = collect(input)?;
    out.write_all(render(&table).as_bytes())
        .and_then(|()| out.flush())
        .map_err(|_| Error::Write)
}

fn report<W: Write>(err: &mut W, error: Error) -> io::Result<()> {
    writeln!(err, "turn_distribution: {}", error.message())
}

fn main() -> ExitCode {
    match execute(io::stdin().lock(), &mut io::stdout().lock()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            // Exit status already signals failure if stderr is unavailable.
            let _ = report(&mut io::stderr().lock(), error);
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
#[path = "turn_distribution_tests.rs"]
mod tests;
