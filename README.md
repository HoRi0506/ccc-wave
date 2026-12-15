![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Plan in Codex. Delegate to Codex and Claude. Review each change across providers.**

[한국어](README.ko.md) · [0.0.1 preview](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.1) · [Homebrew](#homebrew) · [License](LICENSE)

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

## Install on Apple Silicon

Use macOS 13 or later, current Command Line Tools with /usr/bin/python3 (3.9+), and Rust 1.90+ with Cargo and Clippy. This preview supports small, dependency-free Rust libraries with a lockfile. Start in a disposable checkout.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --tag wave-cli-0.0.1 --locked ccc-wave
ccc-wave setup
ccc-wave doctor
```

### Homebrew

Use this repository directly with an up-to-date toolchain. Choose either Cargo or Homebrew. The command is `ccc-wave`. The crate `ccc` belongs to another project.

```sh
brew tap HoRi0506/ccc-wave https://github.com/HoRi0506/ccc-wave.git
brew install --formula HoRi0506/ccc-wave/ccc-wave
ccc-wave setup
ccc-wave doctor
```

If you installed from the old tap, finish active work, run `brew uninstall --formula HoRi0506/tap/ccc-wave` and then `brew untap HoRi0506/tap` before following the steps above. Keep the managed runtime and project settings during migration. To update later, run `brew update`, `brew upgrade HoRi0506/ccc-wave/ccc-wave` and `ccc-wave setup`.

### Provider setup

Sign in to both CLIs separately. Put `~/.local/bin` first on PATH. The adapters expect `codex` and `claude` there, resolving to official installations under `~/.codex/packages/standalone/releases` and `~/.local/share/claude/versions`. Doctor checks paths. Account access to GPT-6.1 Sol and Claude Opus 5.5 is required for live execution.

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

Run `ccc-wave uninstall` before `cargo uninstall ccc-wave` or `brew uninstall --formula ccc-wave`. Project history, viewer keys and logs remain. Stop active work before upgrading and run setup again after updating.

## Inside this release

[Launcher source](src) · [Locked dependencies](Cargo.lock) · [Third-party notices](THIRD_PARTY.txt)

Cargo builds the Rust launcher. It embeds the versioned arm64 runtime archive, which includes precompiled engine tools, Python helpers and skill definitions. The engine development tree is maintained separately. Earlier numbered releases use a different installation layout.
