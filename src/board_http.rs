//! Bounded, read-only HTTP confirmation for the local dashboard.
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::time::{Duration, Instant};

const BODY_LIMIT: usize = 4096;

pub(super) fn version() -> Option<String> {
    let deadline = Instant::now() + Duration::from_secs(1);
    let address = SocketAddr::from(([127, 0, 0, 1], 49364));
    let mut stream = TcpStream::connect_timeout(&address, remaining(deadline).ok()?).ok()?;
    let mut request =
        b"GET / HTTP/1.1\r\nHost: 127.0.0.1:49364\r\nConnection: close\r\n\r\n".as_slice();
    while !request.is_empty() {
        stream
            .set_write_timeout(Some(remaining(deadline).ok()?))
            .ok()?;
        let written = stream.write(request).ok()?;
        if written == 0 {
            return None;
        }
        request = &request[written..];
    }
    let body = response(&mut Timed { stream, deadline }).ok()?;
    let version = supported(&body)?;
    remaining(deadline).ok().map(|_| version)
}

struct Timed {
    stream: TcpStream,
    deadline: Instant,
}

impl Read for Timed {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.stream
            .set_read_timeout(Some(remaining(self.deadline)?))?;
        self.stream.read(buf)
    }
}

fn remaining(deadline: Instant) -> io::Result<Duration> {
    deadline
        .checked_duration_since(Instant::now())
        .filter(|left| !left.is_zero())
        .ok_or_else(|| io::Error::from(io::ErrorKind::TimedOut))
}

fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

fn line(reader: &mut impl Read, budget: &mut usize) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    loop {
        if *budget == 0 {
            return Err(invalid());
        }
        let mut byte = [0];
        reader.read_exact(&mut byte)?;
        *budget -= 1;
        bytes.push(byte[0]);
        if bytes.ends_with(b"\r\n") {
            bytes.truncate(bytes.len() - 2);
            return Ok(bytes);
        }
        if byte[0] == b'\n' {
            return Err(invalid());
        }
    }
}

fn response(reader: &mut impl Read) -> io::Result<Vec<u8>> {
    let mut budget = 16384;
    let status = line(reader, &mut budget)?;
    let mut status = std::str::from_utf8(&status)
        .map_err(|_| invalid())?
        .splitn(3, ' ');
    if !matches!(status.next(), Some("HTTP/1.0" | "HTTP/1.1")) || status.next() != Some("200") {
        return Err(invalid());
    }
    let (mut length, mut chunked) = (None, false);
    loop {
        let header = line(reader, &mut budget)?;
        if header.is_empty() {
            break;
        }
        let header = std::str::from_utf8(&header).map_err(|_| invalid())?;
        let (name, value) = header.split_once(':').ok_or_else(invalid)?;
        if name.is_empty()
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"!#$%&'*+-.^_`|~".contains(&b))
        {
            return Err(invalid());
        }
        let value = value.trim_matches([' ', '\t']);
        if name.eq_ignore_ascii_case("content-length") {
            if length.is_some() || !value.bytes().all(|b| b.is_ascii_digit()) {
                return Err(invalid());
            }
            length = Some(value.parse::<usize>().map_err(|_| invalid())?);
        } else if name.eq_ignore_ascii_case("transfer-encoding") {
            if chunked || !value.eq_ignore_ascii_case("chunked") {
                return Err(invalid());
            }
            chunked = true;
        }
    }
    if chunked {
        if length.is_some() {
            return Err(invalid());
        }
        return chunks(reader);
    }
    let mut body = Vec::new();
    match length {
        Some(length) => {
            body.resize(length.min(BODY_LIMIT), 0);
            reader.read_exact(&mut body)?;
        }
        None => {
            reader.take(BODY_LIMIT as u64).read_to_end(&mut body)?;
        }
    }
    Ok(body)
}

fn chunks(reader: &mut impl Read) -> io::Result<Vec<u8>> {
    let mut body = Vec::new();
    let mut budget = 16384;
    loop {
        let size = line(reader, &mut budget)?;
        let size = size.split(|b| *b == b';').next().ok_or_else(invalid)?;
        if size.is_empty() || !size.iter().all(u8::is_ascii_hexdigit) {
            return Err(invalid());
        }
        let size = std::str::from_utf8(size).map_err(|_| invalid())?;
        let size = usize::from_str_radix(size, 16).map_err(|_| invalid())?;
        if size == 0 {
            while !line(reader, &mut budget)?.is_empty() {}
            return Ok(body);
        }
        let start = body.len();
        body.resize(start + size.min(BODY_LIMIT - start), 0);
        reader.read_exact(&mut body[start..])?;
        if body.len() == BODY_LIMIT {
            return Ok(body);
        }
        let mut ending = [0; 2];
        reader.read_exact(&mut ending)?;
        if ending != *b"\r\n" {
            return Err(invalid());
        }
    }
}

fn supported(body: &[u8]) -> Option<String> {
    if !body.windows(10).any(|w| w == b"<title>CCC") {
        return None;
    }
    const META: &[u8] = b"<meta name=\"ccc-dashboard\" content=\"";
    for (index, window) in body.windows(META.len()).enumerate() {
        if window != META {
            continue;
        }
        let tail = &body[index + META.len()..];
        let end = tail
            .iter()
            .take_while(|b| b.is_ascii_digit() || **b == b'.')
            .count();
        if !(1..=24).contains(&end) || !tail[end..].starts_with(b"\">") {
            continue;
        }
        let version = std::str::from_utf8(&tail[..end]).ok()?;
        return matches!(
            version,
            "0.0.9" | "0.0.10" | "0.0.11" | "0.0.12" | "0.0.13" | "0.0.14" | "0.0.15" | "0.0.16"
        )
        .then(|| version.to_owned());
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Split<R>(R);
    impl<R: Read> Read for Split<R> {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            let count = buf.len().min(1);
            self.0.read(&mut buf[..count])
        }
    }

    #[test]
    fn split_framings_and_bounds() {
        for (header, body) in [
            ("Content-Length: 5\r\n", "hello"),
            (
                "Transfer-Encoding: chunked\r\n",
                "2\r\nhe\r\n3;x=y\r\nllo\r\n0\r\n\r\n",
            ),
            ("", "hello"),
        ] {
            let wire = format!("HTTP/1.1 200 OK\r\n{header}\r\n{body}");
            assert_eq!(response(&mut Split(wire.as_bytes())).unwrap(), b"hello");
        }
        let mut wire = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1001\r\n".to_vec();
        wire.extend_from_slice(&[b'x'; BODY_LIMIT + 1]);
        let mut unread = wire.as_slice();
        assert_eq!(response(&mut unread).unwrap().len(), BODY_LIMIT);
        assert_eq!(unread, b"x");
        for headers in [
            "302 Found\r\n\r\n",
            "200 OK\r\nContent-Length: x\r\n\r\n",
            "200 OK\r\nContent-Length: 1\r\nTransfer-Encoding: chunked\r\n\r\n",
            "200 OK\r\nTransfer-Encoding: chunked\r\n\r\nz\r\n",
            "200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n",
        ] {
            let wire = format!("HTTP/1.1 {headers}");
            assert!(response(&mut Split(wire.as_bytes())).is_err());
        }
        let wire = format!("HTTP/1.1 200 OK\r\nX: {}\r\n\r\n", "x".repeat(16384));
        assert!(response(&mut wire.as_bytes()).is_err());
        assert!(remaining(Instant::now()).is_err());
    }

    #[test]
    fn exact_versions_and_first_matching_meta() {
        let page = |v: &str| format!("<title>CCC<meta name=\"ccc-dashboard\" content=\"{v}\">");
        for version in 9..=16 {
            let version = format!("0.0.{version}");
            assert_eq!(supported(page(&version).as_bytes()), Some(version));
        }
        for version in ["0.0.8", "0.0.17", "00.0.9", "0.0.09"] {
            assert_eq!(supported(page(version).as_bytes()), None);
        }
        let body = page("0.0.8") + &page("0.0.16");
        assert_eq!(supported(body.as_bytes()), None);
        assert_eq!(supported(&page("0.0.9").as_bytes()[10..]), None);
        let body = page(&"1".repeat(25)) + &page("0.0.9");
        assert_eq!(supported(body.as_bytes()).as_deref(), Some("0.0.9"));
    }
}
