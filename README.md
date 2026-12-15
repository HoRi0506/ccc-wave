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

### Lightweight Homebrew install · Apple Silicon, macOS 15+

The 3.3 MB bottle contains the launcher and runtime. It avoids cloning the full Git history and building with Rust. Use this option if Homebrew tried to upgrade LLVM or reported outdated Command Line Tools. The update setting applies only to this install. The bundled tools still require /usr/bin/python3 (3.9+). Rust project checks require Cargo and Clippy.

```sh
(
  set -eu
  cd "$(mktemp -d)"
  file=ccc-wave-0.0.1.arm64_sequoia.bottle.tar.gz
  curl -fLsS "https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-0.0.1/$file" -o "$file"
  echo "19eb0f843b8e9de29d5aa66babc12c51ae4789c13c7267978c23b11985d27b98  $file" | shasum -a 256 -c -
  HOMEBREW_NO_AUTO_UPDATE=1 brew install "./$file"
)
```

After successful installation, run `ccc-wave setup` and `ccc-wave doctor`. Diagnostics are off by default. Use `ccc-wave setup --logging on` for opt-in testing. A local bottle installs this exact version. For future releases, check the release notes for a new checksum.

### Cargo source install

For a source build use macOS 13 or later, current Command Line Tools with /usr/bin/python3 (3.9+), and Rust 1.90+ with Cargo and Clippy. This preview supports small, dependency-free Rust libraries with a lockfile. Start in a disposable checkout.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --tag wave-cli-0.0.1 --locked ccc-wave
ccc-wave setup
ccc-wave doctor
```

### Homebrew

Use these commands after the bottle formula reaches main. Until then use the verified download above. Choose either Cargo or Homebrew. The command is `ccc-wave`. The crate `ccc` belongs to another project.

```sh
brew tap HoRi0506/ccc-wave https://github.com/HoRi0506/ccc-wave.git
brew install --formula --force-bottle HoRi0506/ccc-wave/ccc-wave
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
