//! Parse the public ccc-wave command line without side effects.
#[derive(Debug, PartialEq, Eq)]
pub enum Action {
    Help,
    Version,
    Setup(Vec<String>),
    Doctor,
    Repair,
    Logs(Vec<String>),
    Remove,
    Rollback,
    Run(Vec<String>),
}

pub fn parse(args: &[String]) -> Result<Action, &'static str> {
    let Some((command, tail)) = args.split_first() else {
        return Ok(Action::Help);
    };
    match (command.as_str(), tail) {
        ("--help" | "-h" | "help", []) => Ok(Action::Help),
        ("--version" | "-V" | "version", []) => Ok(Action::Version),
        ("setup", []) => Ok(Action::Setup(Vec::new())),
        ("setup", [flag, value])
            if flag == "--logging" && matches!(value.as_str(), "on" | "off") =>
        {
            Ok(Action::Setup(tail.to_vec()))
        }
        ("doctor", [flag]) if flag == "--repair" => Ok(Action::Repair),
        ("doctor", []) => Ok(Action::Doctor),
        ("uninstall", []) => Ok(Action::Remove),
        ("rollback", []) => Ok(Action::Rollback),
        ("logs", []) => Ok(Action::Logs(Vec::new())),
        ("logs", [mode]) if matches!(mode.as_str(), "on" | "off" | "path") => {
            Ok(Action::Logs(tail.to_vec()))
        }
        ("cclose", []) => Ok(Action::Run(args.to_vec())),
        ("dashboard", []) => Ok(Action::Run(vec![
            String::from("csetup"),
            String::from("dashboard"),
        ])),
        ("status", []) => Ok(Action::Run(vec![
            String::from("csetup"),
            String::from("check"),
        ])),
        ("ccc" | "csetup" | "cready" | "crdy" | "cgo" | "wave" | "finish-main", _) => {
            Ok(Action::Run(args.to_vec()))
        }
        _ => Err("invalid arguments"),
    }
}

#[cfg(test)]
mod tests {
    use super::{Action, parse};

    fn strings(values: &[&str]) -> Vec<String> {
        values.iter().map(|value| String::from(*value)).collect()
    }

    #[test]
    fn defaults_and_information_aliases() {
        assert_eq!(parse(&[]), Ok(Action::Help));
        for command in ["--help", "-h", "help"] {
            assert_eq!(parse(&strings(&[command])), Ok(Action::Help));
        }
        for command in ["--version", "-V", "version"] {
            assert_eq!(parse(&strings(&[command])), Ok(Action::Version));
        }
    }

    #[test]
    fn standalone_commands_and_aliases() {
        assert_eq!(parse(&strings(&["doctor", "--repair"])), Ok(Action::Repair));
        assert_eq!(parse(&strings(&["doctor"])), Ok(Action::Doctor));
        assert_eq!(parse(&strings(&["uninstall"])), Ok(Action::Remove));
        assert_eq!(parse(&strings(&["rollback"])), Ok(Action::Rollback));
        for (command, target) in [("dashboard", "dashboard"), ("status", "check")] {
            assert_eq!(
                parse(&strings(&[command])),
                Ok(Action::Run(strings(&["csetup", target])))
            );
        }
    }

    #[test]
    fn rollback_and_uninstall_take_no_options() {
        for command in ["rollback", "uninstall"] {
            for extra in ["--help", "--force", "extra", "", " "] {
                assert_eq!(parse(&strings(&[command, extra])), Err("invalid arguments"));
            }
            assert_eq!(
                parse(&strings(&[command, "extra", "more"])),
                Err("invalid arguments")
            );
        }
        for input in ["rollback ", " rollback", "Rollback", "--rollback"] {
            assert_eq!(parse(&strings(&[input])), Err("invalid arguments"));
        }
    }

    #[test]
    fn setup_accepts_only_supported_logging_forms() {
        assert_eq!(parse(&strings(&["setup"])), Ok(Action::Setup(Vec::new())));
        for value in ["on", "off"] {
            let tail = strings(&["--logging", value]);
            assert_eq!(
                parse(&strings(&["setup", "--logging", value])),
                Ok(Action::Setup(tail))
            );
        }
    }

    #[test]
    fn logs_accepts_only_supported_modes() {
        assert_eq!(parse(&strings(&["logs"])), Ok(Action::Logs(Vec::new())));
        for mode in ["on", "off", "path"] {
            assert_eq!(
                parse(&strings(&["logs", mode])),
                Ok(Action::Logs(strings(&[mode])))
            );
        }
    }

    #[test]
    fn forwards_every_child_argument_without_normalizing() {
        for command in [
            "ccc",
            "csetup",
            "cready",
            "crdy",
            "cgo",
            "wave",
            "finish-main",
        ] {
            let bare = strings(&[command]);
            assert_eq!(parse(&bare), Ok(Action::Run(bare.clone())));
            let args = strings(&[
                command,
                "--help",
                "--unknown",
                "/tmp/path with spaces/file",
                "",
                " leading and trailing ",
                "한글 경로",
            ]);
            assert_eq!(parse(&args), Ok(Action::Run(args.clone())));
        }
    }

    #[test]
    fn rejects_invalid_public_options_and_whitespace_with_fixed_error() {
        let invalid: &[&[&str]] = &[
            &[""],
            &["unknown"],
            &["--unknown"],
            &[" setup"],
            &["setup "],
            &["setup", "--logging"],
            &["setup", "--logging", "ON"],
            &["setup", "--logging=on"],
            &["setup", "--unknown", "on"],
            &["setup", "--logging", "on", "extra"],
            &["setup", "--logging", " on "],
            &["setup", "/private/account with spaces/secret"],
            &["logs", "--help"],
            &["logs", "ON"],
            &["logs", "path", "extra"],
            &["logs", "/private/account with spaces/secret"],
            &["/private/account with spaces/secret"],
        ];
        for input in invalid {
            assert_eq!(parse(&strings(input)), Err("invalid arguments"));
        }
        for command in [
            "--help",
            "-h",
            "help",
            "--version",
            "-V",
            "version",
            "doctor",
            "uninstall",
            "rollback",
            "dashboard",
            "status",
        ] {
            for extra in ["--help", "extra", ""] {
                assert_eq!(parse(&strings(&[command, extra])), Err("invalid arguments"));
            }
        }
    }
}
