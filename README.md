![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Plan in Codex. Delegate to Codex and Claude. Review each change across providers.**

[한국어](README.ko.md) · [0.0.9 preview](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.9) · [Install](#install-or-update-the-preview) · [License](LICENSE)

CCC Wave coordinates scoped code changes and evidence-based research from a Codex conversation. Follow the work in a local dashboard and inspect the reviewed proposal before applying it.

```mermaid
flowchart LR
  M[Main Orchestrator · GPT] --> P[Codex plan] --> O{Claude Odyssey}
  O -->|Revise| P
  O -->|Accepted| A[Codex worker]
  O -->|Accepted| B[Claude worker]
  A --> C[Claude review]
  B --> D[Codex review]
  C --> I[Integration checks]
  D --> I
  I --> R[Codex summary]
```

## What’s new in 0.0.9

- Select a block to see its assigned model, reviewer, elapsed time and correction history. **Plan target** describes planned scope. Only common names are shown. Other file names are summarized by language and count.
- **Plan check** compares assignments, call order and review records for code tasks. **Clear** means the orchestrator finished its review. Check separately whether changes were applied to the original files.
- **Cache hit** divides cached input by total input for delegated calls. It excludes the main conversation. Missing counters display **N/A**.
- If the dashboard misses completion, use `$csetup` in the same conversation. CCC reconciles stored receipts without calling a model again. Disconnecting another conversation with `$cclose` keeps current work running.

## Multiple conversations on one dashboard

The dark dashboard shows mixed Korean and English labels, local request times and a Latest marker. Older records use Updated when their start time is unknown. Refresh open tabs after updating. Run `ccc-wave doctor` to check the running viewer.

Run `$csetup` in each Codex conversation. Choose a session above the flow to see its requests. Waiting means setup is registered and no request is visible yet. To keep work separate, tell each conversation which subfolders to use. Use one selected folder per code plan.

After updating, restart Codex. Setup replaces a verified previous viewer at the same address once active work finishes. Refresh a 0.0.7 tab once. Starting with 0.0.8, tabs check for upgrades on reconnect. If setup reports a deferred update, restart the viewer after work finishes.

## Conversation controls

Use `$csetup` in each Codex conversation to load the existing dashboard and connect that conversation. Use `$cclose` to move it to **Sessions → Disconnected**. Work continues. History and folder selections remain local. Run `$csetup` there to reconnect. Connection and disconnection lists each retain 32 aliases, separate from the 32 request slots. Older unrecorded waiting tabs require setup again. Independent tasks share one plan with up to two lanes. Revised plans can continue under the same request.

## Install or update the preview

Use a native Apple Silicon terminal on macOS 15+ with system Python 3.9+. Finish active tasks and run the same command for installation and updates. The [installer](install.sh) downloads about 3.4 MB, verifies SHA-256 and the launcher version, then runs setup. Installation requires no compilation or administrator access.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

Restart Codex and select **CCC Wave**. The installer leaves older launchers in place and preserves diagnostic preferences. Avoid `ccc-wave uninstall` during migration.

Run `~/.local/ccc-wave/bin/ccc-wave doctor` to check the installed copy. To use the short command, add `export PATH="$HOME/.local/ccc-wave/bin:$PATH"` to your shell profile once. The script leaves your profile unchanged.

If system Python fails, check System Settings → General → Software Update for developer tools. Rust integration checks require Cargo and Clippy. Start in a disposable copy of a small project.

## Project tools

In a trusted project, ask `$csetup Check the required tools and ask before installing anything.` Review the commands and destinations, then choose a subset or skip. Chat confirmation is required by the skill. The plan digest checks the selection and commands for changes. npm and Python packages use private tool folders. Shared tools can pull additional dependencies. Missing package managers may require manual setup. This does not install all project dependencies.

Run `ccc-wave csetup` for a read-only inventory and `ccc-wave csetup verify-tools "$PWD"` to check development tools and language server symbol responses on temporary examples. Live Flow groups requests under the orchestrator and follows active work. Codex is teal, Claude coral, the orchestrator blue and local checks silver. The chart follows the newest active block. Manual scrolling pauses it until Resume live. Clear means the main review is complete. Anchor means completion remains unconfirmed.

## Language and research preview

- Scan Python, C, C++, Java, JavaScript, TypeScript, Rust and Go projects. For semantic queries, use a trusted checkout with pyright-langserver, clangd, jdtls, typescript-language-server, rust-analyzer or gopls in PATH. Missing servers or empty results fall back to labeled text search. Servers are optional and installed separately.
- For Java, match the JDK to your server. JDT LS 1.64.0 worked with JDK 25 in our definition lookup test and failed to start with JDK 21. Check JAVA_HOME and PATH in the Codex environment.
- JavaScript and TypeScript definition lookup worked with typescript-language-server 6.1.0 and TypeScript 6.0.3. The tested TypeScript 7.0.2 package lacked tsserver.js, so this combination fell back to text search.
- Portable development handles one or two independent proposals on existing files. Opposite-provider reviewers check each change. Run tests only on trusted projects and reviewed proposals. A scratch copy is not an OS sandbox. A successful test suite is followed by final review. Missing tools or zero tests leave verification incomplete. No automatic application or new files in this mode.
- For research the host selects and checks public excerpts. Workers analyze supplied evidence. Light uses parent review, selective sends disputed or flagged claims to the other provider, and full reviews all claims. Host web access is needed to retrieve new sources.
- Portable roles use fixed models without automatic fallback or project-specific overrides. Private run folders can contain source code and evidence. Inspect them before sharing.

```sh
~/.local/ccc-wave/bin/ccc-wave wave scan "$PWD"
~/.local/ccc-wave/bin/ccc-wave wave query "$PWD" src/example.py definition 3 5
```

Replace the example path and one-based line and UTF-16 column. See the [agent workflow](wave/portable.md).

### Provider setup

Sign in to both providers. Doctor checks CLI versions and installation types. Live model access requires separate verification. Supported layouts include standalone, standard Apple Silicon package manager and standard global Codex npm installs. Optional CCC_CODEX_BIN and CCC_CLAUDE_BIN overrides must be absolute supported paths. Otherwise the resolver checks PATH before known installation directories. Unsupported wrappers are rejected.

Only the previously managed internal helper link is removed. Unrelated skills are preserved. Live execution requires GPT-6.1 Sol and Claude Opus 5.5.

## Try one request

Restart Codex desktop or CLI, open the test project and send these prompts separately.

```text
$csetup Check the workspace and show the assigned models.
$ccc Propose a boundary test, cross-review it and leave the original files unchanged.
```

| In Codex | Purpose |
| --- | --- |
| `$cclose` | Disconnect this conversation from the viewer |
| `$csetup` | Configure this project and inspect routing |
| `$cready` or `$crdy` | Prepare a plan and request independent review |
| `$cgo` | Execute the accepted plan |
| `$ccc` | Coordinate planning and execution together |

Run `ccc-wave dashboard` for the private local viewer link. Keep its key private. Opening the viewer checks CLI subscription tiers and masked account names. Anyone with the link can reveal the names for 15 seconds. Labels are cached in memory for up to five minutes and excluded from task history. Use `ccc-wave status` in the project to check settings.

## Data and removal

Setup registers the bundled runtime and skills without calling a model. Live tasks can send project material to OpenAI and Anthropic and consume your account allowances. Use only authorized content.

Local diagnostics default to **off**. Opt in with `ccc-wave setup --logging on`. Use `ccc-wave logs path` to locate the file and inspect it before sharing. `ccc-wave logs off` stops new diagnostic entries. No automatic diagnostic upload.

To remove the preview, run `~/.local/ccc-wave/bin/ccc-wave uninstall` and then delete that executable. Project history, viewer keys and logs remain.

## Inside this release

[Launcher source](src) · [Locked dependencies](Cargo.lock) · [Third-party notices](docs/licenses/THIRD_PARTY.txt)

Cargo builds the Rust launcher. It embeds the versioned arm64 runtime archive, which includes precompiled engine tools, Python helpers and skill definitions. The engine development tree is maintained separately. Earlier numbered releases use a different installation layout.
