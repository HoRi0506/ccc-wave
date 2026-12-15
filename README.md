![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Plan in Codex. Delegate to Codex and Claude. Review each change across providers.**

[한국어](README.ko.md) · [0.0.2 preview](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.2) · [Homebrew](#homebrew) · [License](LICENSE)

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

### Homebrew

Apple Silicon Macs on macOS 15+ use a prebuilt package. Register the tap once.

```sh
brew tap HoRi0506/ccc-wave https://github.com/HoRi0506/ccc-wave.git
brew install --formula HoRi0506/ccc-wave/ccc-wave
ccc-wave setup
```

### Updates

Finish active jobs first. Your settings and logging preference carry over.

```sh
brew upgrade ccc-wave
ccc-wave setup
```

Restart Codex and select **CCC Wave**. If you installed a standalone bottle without the tap, run the tap command above once. If a release is missing, run `brew update` and retry. Check with `ccc-wave --version` and `ccc-wave doctor`.

Homebrew selects the version published in the tap. Discovery accepts multiple Codex and Claude versions. Doctor alone cannot guarantee feature compatibility. Refresh the plan if a provider executable changes during a run.

### Cargo source install

For a source build use macOS 13 or later, current Command Line Tools with /usr/bin/python3 (3.9+), and Rust 1.90+ with Cargo and Clippy. This preview supports small, dependency-free Rust libraries with a lockfile. Start in a disposable checkout.

```sh
cargo install --git https://github.com/HoRi0506/ccc-wave --tag wave-cli-0.0.2 --locked ccc-wave
ccc-wave setup
ccc-wave doctor
```

### Provider setup

Sign in to both providers. Doctor checks CLI versions and installation types. Live model access requires separate verification. Supported layouts include standalone, Apple Silicon Homebrew and standard global Codex npm installs. Optional CCC_CODEX_BIN and CCC_CLAUDE_BIN overrides must be absolute supported paths. Otherwise the resolver checks PATH before known installation directories. Unsupported wrappers are rejected.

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

Run `ccc-wave uninstall` before `cargo uninstall ccc-wave` or `brew uninstall --formula ccc-wave`. Project history, viewer keys and logs remain. Stop active work before upgrading and run setup again after updating.

## Inside this release

[Launcher source](src) · [Locked dependencies](Cargo.lock) · [Third-party notices](THIRD_PARTY.txt)

Cargo builds the Rust launcher. It embeds the versioned arm64 runtime archive, which includes precompiled engine tools, Python helpers and skill definitions. The engine development tree is maintained separately. Earlier numbered releases use a different installation layout.
