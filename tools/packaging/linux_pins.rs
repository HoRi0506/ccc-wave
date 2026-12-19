use std::{env, fs};

const CASE: &str = "case \"$(uname -m)\" in";
const BASE: &str = "base=https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-$version";
const FILE: &str = "file=ccc-wave-$version-linux-$arch.tar.gz";
const DEFAULT: &str = "*) fail 'Linux ARM64 or x86-64 required.' ;;";

struct Pins {
    version: String,
    hashes: [String; 2],
}
fn check(ok: bool, message: &str) -> Result<(), String> {
    ok.then_some(()).ok_or_else(|| message.into())
}
fn valid_version(s: &str) -> bool {
    s.split('.').count() == 3
        && s.split('.')
            .all(|part| !part.is_empty() && part.bytes().all(|b| b.is_ascii_digit()))
}
fn valid_hash(s: &str) -> bool {
    s.len() == 64
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn sha(s: &str) -> Result<String, String> {
    s.strip_prefix("sha=")
        .and_then(|value| value.strip_suffix(" ;;"))
        .filter(|value| valid_hash(value))
        .map(str::to_owned)
        .ok_or_else(|| "invalid pinned digest".into())
}
fn parse_installer(text: &str) -> Result<Pins, String> {
    check(!text.contains('\r'), "carriage return in installer")?;
    let lines: Vec<_> = text
        .split('\n')
        .map(|s| s.trim_matches([' ', '\t']))
        .collect();
    let (mut version, mut hashes) = (None, None);
    let (mut base, mut file) = (false, false);
    let mut i = 0;
    while i < lines.len() {
        let line = lines[i];
        if line == CASE {
            check(hashes.is_none(), "duplicate architecture case")?;
            let block = lines.get(i..i + 9).ok_or("incomplete architecture case")?;
            let expected = [
                CASE,
                "aarch64|arm64)",
                "arch=arm64",
                block[3],
                "x86_64)",
                "arch=x86_64",
                block[6],
                DEFAULT,
                "esac",
            ];
            check(block == expected.as_slice(), "invalid architecture case")?;
            hashes = Some([sha(block[3])?, sha(block[6])?]);
            i += 9;
            continue;
        }
        if let Some(value) = line.strip_prefix("version=") {
            check(version.is_none() && valid_version(value), "invalid version")?;
            version = Some(value);
        } else if line.starts_with("base=") {
            check(!base && line == BASE, "invalid base")?;
            base = true;
        } else if line.starts_with("file=") {
            check(!file && line == FILE, "invalid file")?;
            file = true;
        } else if line.starts_with("arch=")
            || line.starts_with("sha=")
            || matches!(line, "aarch64|arm64)" | "x86_64)")
            || line == DEFAULT
            || line
                .split_ascii_whitespace()
                .eq(CASE.split_ascii_whitespace())
        {
            return Err("misplaced architecture syntax".into());
        }
        i += 1;
    }
    check(base && file, "missing base or file")?;
    Ok(Pins {
        version: version.ok_or("missing version")?.into(),
        hashes: hashes.ok_or("missing architecture case")?,
    })
}

fn validate_sums(pins: &Pins, text: &str) -> Result<(), String> {
    check(!text.contains('\r'), "carriage return in SHA256SUMS")?;
    let names = [
        format!("ccc-wave-{}-linux-arm64.tar.gz", pins.version),
        format!("ccc-wave-{}-linux-x86_64.tar.gz", pins.version),
        format!("ccc-wave-{}-macos-arm64.tar.gz", pins.version),
    ];
    let mut seen = [false; 3];
    for line in text.split('\n').filter(|line| !line.is_empty()) {
        let (hash, name) = line.split_once("  ").ok_or("malformed manifest line")?;
        check(valid_hash(hash), "malformed manifest digest")?;
        let index = names
            .iter()
            .position(|candidate| candidate == name)
            .ok_or("unexpected manifest filename")?;
        check(!seen[index], "duplicate manifest filename")?;
        check(index == 2 || hash == pins.hashes[index], "digest mismatch")?;
        seen[index] = true;
    }
    check(seen[0] && seen[1], "missing Linux manifest entry")?;
    Ok(())
}
fn run() -> Result<(), String> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    check(
        matches!(args.len(), 1..=2),
        "usage: checker INSTALLER [SHA256SUMS]",
    )?;
    let text = fs::read_to_string(&args[0]).map_err(|e| format!("installer: {e}"))?;
    let pins = parse_installer(&text)?;
    if let Some(path) = args.get(1) {
        let sums = fs::read_to_string(path).map_err(|e| format!("SHA256SUMS: {e}"))?;
        validate_sums(&pins, &sums)?;
    }
    println!("{}", pins.version);
    Ok(())
}
fn main() {
    if let Err(error) = run() {
        eprintln!("checker: {error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn installer() -> String {
        format!(
            "set -eu\nversion=0.0.16\nbase=https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-$version\nfile=ccc-wave-$version-linux-$arch.tar.gz\ncase \"$(uname -m)\" in\n  aarch64|arm64)\n    arch=arm64\n    sha={} ;;\n  x86_64)\n    arch=x86_64\n    sha={} ;;\n  *) fail 'Linux ARM64 or x86-64 required.' ;;\nesac\ncase \"$1\" in\n  *) : ;;\nesac\n# unrelated\n",
            "a".repeat(64),
            "b".repeat(64)
        )
    }
    fn manifest() -> String {
        format!(
            "{}  ccc-wave-0.0.16-linux-arm64.tar.gz\n{}  ccc-wave-0.0.16-linux-x86_64.tar.gz\n{}  ccc-wave-0.0.16-macos-arm64.tar.gz\n",
            "a".repeat(64),
            "b".repeat(64),
            "c".repeat(64)
        )
    }
    #[test]
    fn accepts_pins_and_manifest() {
        let pins = parse_installer(&installer()).unwrap();
        assert_eq!(pins.version, "0.0.16");
        validate_sums(&pins, &manifest()).unwrap();
        validate_sums(&pins, &format!("\n{}\n", manifest())).unwrap();
        let pair = manifest().lines().take(2).collect::<Vec<_>>().join("\n");
        validate_sums(&pins, &pair).unwrap();
        parse_installer(&installer().replace("  ", "\t")).unwrap();
    }
    #[test]
    fn rejects_installer_changes() {
        let source = installer();
        let duplicate_base = format!("{BASE}\n{BASE}");
        let duplicate_file = format!("{FILE}\n{FILE}");
        for (from, to) in [
            ("version=0.0.16", ""),
            ("version=0.0.16", "version=0.0.16\nversion=0.0.16"),
            ("version=0.0.16", "version=1.2.3.4"),
            ("version=0.0.16", "version=v1.2.3"),
            ("version=0.0.16", "version=1..3"),
            ("version=0.0.16", "version='0.0.16'"),
            (BASE, ""),
            (BASE, duplicate_base.as_str()),
            (BASE, "base=bad"),
            (FILE, ""),
            (FILE, duplicate_file.as_str()),
            (FILE, "file=bad"),
            ("case ", "base=bad\ncase "),
            ("case ", "file=bad\ncase "),
            (CASE, ""),
            (CASE, "case\t\"$(uname -m)\" in"),
            ("esac", ""),
            ("aarch64|arm64)", "x86_64)"),
            ("arch=arm64", "arch=x86_64"),
            ("arch=arm64", DEFAULT),
            ("arch=arm64", BASE),
            ("arch=arm64", FILE),
            ("sha=", "sha=0"),
            ("sha=a", "sha=A"),
            ("sha=", ""),
            (" ;;", "\u{a0};;"),
            (" ;;", "\u{a0} ;;"),
            ("x86_64)", "x86_64)\n:"),
            ("x86_64)", "case\tinner in\nx86_64)"),
            (DEFAULT, "*) ;;"),
            ("esac", "esac\nsha=bad"),
            ("esac", "esac\narch=arm64"),
            ("esac", "esac\nx86_64)"),
            ("esac", "esac\ncase \"$(uname -m)\" in"),
            ("\n", "\r\n"),
        ] {
            assert!(
                parse_installer(&source.replacen(from, to, 1)).is_err(),
                "{from:?}"
            );
        }
        let end = source.find("\nesac").unwrap();
        assert!(parse_installer(&source[..end]).is_err());
    }
    #[test]
    fn rejects_manifest_changes() {
        let mut pins = parse_installer(&installer()).unwrap();
        let source = manifest();
        let arm = format!("{}\n", source.lines().next().unwrap());
        let x86 = format!("{}\n", source.lines().nth(1).unwrap());
        let mac = format!("{}\n", source.lines().next_back().unwrap());
        for (from, to) in [
            (arm.as_str(), ""),
            (x86.as_str(), ""),
            ("", arm.as_str()),
            ("", x86.as_str()),
            ("", mac.as_str()),
            ("0.0.16-linux", "2.3.4-linux"),
            ("0.0.16-macos", "2.3.4-macos"),
            ("-linux-arm64", "-linux-armv7"),
            ("-macos-arm64", "-macos-x86_64"),
            ("-macos-arm64", "-windows-arm64"),
            ("  ccc", " ccc"),
            ("  ccc", "   ccc"),
            ("  ccc", "  *ccc"),
            (".tar.gz\n", ".tar.gz \n"),
            ("a", "A"),
            ("\n", "\n \n"),
            ("\n", "\r\n"),
        ] {
            assert!(
                validate_sums(&pins, &source.replacen(from, to, 1)).is_err(),
                "{from:?}"
            );
        }
        assert!(validate_sums(&pins, "").is_err());
        pins.hashes.swap(0, 1);
        assert!(validate_sums(&pins, &source).is_err());
    }
}
