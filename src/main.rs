//! Local installer and command gateway. No build script or network bootstrap.
#[path = "cli/args.rs"]
mod args;
#[path = "diagnostics/doctor.rs"]
mod doctor;
#[path = "logging/mod.rs"]
mod logging;
#[path = "install/runtime.rs"]
mod runtime;
#[path = "setup/setup_health.rs"]
mod setup_health;

use args::Action;
use std::io;
use std::path::PathBuf;
use std::process::ExitCode;

const VERSION: &str = env!("CARGO_PKG_VERSION");
const HELP: &str = "ccc-wave — Codex CLI Captain for macOS and Linux
  setup [--logging on|off]     Install the runtime and user skills (new logs off by default)
  doctor --repair               Check subscriptions, restore runtime and reconnect current session
  doctor                        Check local tools and provider CLI versions
  logs [on|off|path]            Inspect or change diagnostics
  csetup select ROOT DIR...     Select relative folders for this Codex conversation
  cclose                        Disconnect this conversation from Live Flow
  csetup sessions               Show dashboard counts and current connection
  csetup scope                  Show this conversation's selection
  csetup clear-scope ROOT       Clear only this conversation's selection
  csetup tools PROJECT [IDs]    Check project tools and preview selected installs
  csetup verify-tools PROJECT   Test installed tools on isolated examples
  dashboard                     Print the private local dashboard URL
  status                        Check current project configuration
  rollback                      Restore the previous runtime, keeping data
  uninstall                     Remove owned skills and runtime, keeping data
  csetup | cready | crdy | cgo | ccc  Pass arguments to the local skill runtime
  wave                          Explore languages, research and test proposals Do not share the dashboard URL.";

fn supported() -> bool {
    cfg!(any(
        all(target_os = "macos", target_arch = "aarch64"),
        all(
            target_os = "linux",
            any(target_arch = "aarch64", target_arch = "x86_64")
        )
    ))
}

fn home() -> io::Result<PathBuf> {
    let path = std::env::var_os("HOME")
        .map(PathBuf::from)
        .unwrap_or_default();
    if !path.is_absolute()
        || path.parent().is_none()
        || path.canonicalize()?.as_os_str() != path.as_os_str()
    {
        return Err(io::Error::other("Use the real absolute home directory"));
    }
    Ok(path)
}

fn run(cmd: Action) -> io::Result<bool> {
    if cmd == Action::Version {
        println!("ccc-wave {VERSION}");
        return Ok(true);
    }
    if cmd == Action::Help {
        println!("{HELP}");
        return Ok(true);
    }
    let home = home()?;
    let base = home.join("Library/Application Support/CCC");
    let root = base.join("wave/current");
    if cmd == Action::Doctor {
        return Ok(doctor::check(&root));
    }
    if !supported() {
        return Err(io::Error::other(
            "Requires Apple Silicon macOS or ARM64/x86-64 Linux",
        ));
    }
    match cmd {
        Action::Repair => setup_health::ensure(&root),
        Action::Run(args) if args == ["csetup"] => {
            if !setup_health::ensure(&root)? {
                return Ok(false);
            }
            runtime::forward(&root, &[], &args)
        }
        Action::Setup(args) => {
            if !runtime::install(&args)? {
                return Ok(false);
            }
            if !doctor::check(&root) {
                eprintln!(
                    "CCC installed with warnings. Check the missing tools, then run $csetup in Codex."
                );
            }
            Ok(true)
        }
        Action::Logs(args) if args.first().is_some_and(|a| a == "path") => {
            println!("{}", base.join("diagnostics.jsonl").display());
            Ok(true)
        }
        Action::Logs(args) => match logging::parse(&args) {
            Some(mode) => logging::command(&base, &root, mode),
            None => runtime::forward(&root, &["csetup".into(), "logging".into()], &args),
        },
        Action::Remove => runtime::maintain(&home, false),
        Action::Rollback => runtime::maintain(&home, true),
        Action::Run(args) => match logging::csetup_mode(&args) {
            Some(mode) => logging::command(&base, &root, mode),
            None => runtime::forward(&root, &[], &args),
        },
        _ => unreachable!(),
    }
}

fn main() -> ExitCode {
    let raw = std::env::args().skip(1).collect::<Vec<_>>();
    let Ok(cmd) = args::parse(&raw) else {
        eprintln!("Invalid arguments. See ccc-wave --help");
        return ExitCode::from(2);
    };
    match run(cmd) {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::FAILURE,
        Err(error) => {
            eprintln!("ccc-wave: {error}");
            ExitCode::FAILURE
        }
    }
}
