![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Plan in Codex. Delegate to Codex and Claude. Review each change across providers.**

[한국어](README.ko.md) · [0.0.2 preview](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.2) · [Cargo](#cargo-install-and-update) · [License](LICENSE)

CCC Wave coordinates small Rust changes from a Codex conversation. Follow the work in a local dashboard and inspect the reviewed proposal before applying it.

```mermaid
flowchart LR
  P[Codex plan] --> O{Claude Odyssey}
  O -->|Revise| P
  O -->|Accepted| A[Codex worker]
  O -->|Accepted| B[Claude worker]
  A --> C[Claude review]
  B --> D[Codex review]
  C --> I[Integration checks]
  D --> I
  I --> R[Codex summary]
```

## Cargo install and update

Use an Apple Silicon Mac with macOS 13+, Rust 1.90+, Cargo, working Command Line Tools and system Python 3.9+. Rust integration checks also use Clippy. If developer tools are outdated, check System Settings → General → Software Update.

Finish active tasks first. Use the same commands for initial installation and updates. Cargo builds the launcher from the default GitHub branch. The engine is precompiled.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --locked
ccc-wave setup
```

When migrating, check `command -v ccc-wave` before setup. If an older executable takes precedence, run `export PATH="$HOME/.cargo/bin:$PATH"` for the default Cargo location and persist it in your shell profile. Run setup again. Avoid `ccc-wave uninstall` during migration.

Check `ccc-wave --version` and `ccc-wave doctor`, then restart Codex and choose **CCC Wave**. Start with a disposable copy of a small Rust library with a lockfile and no external dependencies.

### Provider setup

Sign in to both providers. Doctor checks CLI versions and installation types. Live model access requires separate verification. Supported layouts include standalone, standard Apple Silicon package manager and standard global Codex npm installs. Optional CCC_CODEX_BIN and CCC_CLAUDE_BIN overrides must be absolute supported paths. Otherwise the resolver checks PATH before known installation directories. Unsupported wrappers are rejected.

After every upgrade run `ccc-wave setup`, restart Codex and choose **CCC Wave**. Only the previously managed internal helper link is removed. Unrelated skills are preserved. Live execution requires GPT-6.1 Sol and Claude Opus 5.5.

## Try one request

Restart Codex desktop or CLI, open the test project and send these prompts separately.

```text
$csetup Check the workspace and show the assigned models.
$ccc Propose a boundary test, cross-review it and leave the original files unchanged.
```

| In Codex | Purpose |
| --- | --- |
| `$csetup` | Configure this project and inspect routing |
| `$cready` or `$crdy` | Prepare a plan and request independent review |
| `$cgo` | Execute the accepted plan |
| `$ccc` | Coordinate planning and execution together |

Run `ccc-wave dashboard` for the private local viewer link. Keep its key private. Use `ccc-wave status` in the project to check settings.

## Data and removal

Setup registers the bundled runtime and skills without calling a model. Live tasks can send project material to OpenAI and Anthropic and consume your account allowances. Use only authorized content.

Local diagnostics default to **off**. Opt in with `ccc-wave setup --logging on`. Use `ccc-wave logs path` to locate the file and inspect it before sharing. `ccc-wave logs off` stops new diagnostic entries. No automatic diagnostic upload.

Run `ccc-wave uninstall` before `cargo uninstall ccc-wave`. Project history, viewer keys and logs remain. Stop active work before upgrading and run setup again after updating.

## Inside this release

[Launcher source](src) · [Locked dependencies](Cargo.lock) · [Third-party notices](THIRD_PARTY.txt)

Cargo builds the Rust launcher. It embeds the versioned arm64 runtime archive, which includes precompiled engine tools, Python helpers and skill definitions. The engine development tree is maintained separately. Earlier numbered releases use a different installation layout.
