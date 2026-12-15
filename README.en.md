<div align="center">

![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Ask once in Codex. Codex and Claude split the work and review each other’s changes.**

[![Preview 0.0.9](https://img.shields.io/badge/preview-0.0.9-e5bf84?style=flat-square&labelColor=101820)](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.9)
![macOS 15+ Apple Silicon](https://img.shields.io/badge/macOS_15%2B-Apple_Silicon-48d8be?style=flat-square&labelColor=101820)
[![MIT License](https://img.shields.io/badge/license-MIT-9db9ff?style=flat-square&labelColor=101820)](LICENSE)

[한국어](README.md) · **English** · [日本語](README.ja.md)

</div>

CCC Wave coordinates coding and research from the Codex app or CLI. Codex plans the work and Claude reviews the plan. Independent tasks run in parallel. As each worker finishes, a reviewer from the other provider checks its proposal. Follow the handoffs in **Live Flow**, your local dashboard.

> [!WARNING]
> **You need subscriptions and model access for both Codex and Claude.** Sign in to Codex CLI and Claude Code separately. This preview uses GPT-6.1 Sol and Claude Opus 5.5.
>
> Plan reviews, parallel tasks, corrections and repeat reviews all consume model usage. You may reach your limits sooner or incur extra charges if you have paid overages enabled. Use only material you can share with both OpenAI and Anthropic.

<!-- Demo video -->

## Which skill should I use?

Send one prompt at a time in a **Codex conversation**. Connect the project with `$csetup` first. Use `$ccc` for the whole job, or inspect the plan with `$cready` and run it with `$cgo` in the same conversation.

| Skill | Purpose | Example prompt |
| --- | --- | --- |
| `$csetup` | Check project tools and connect the dashboard | `$csetup Check the tools this project needs. Ask before installing anything.` |
| `$ccc` | Plan, execute and review a change, or research a question | `$ccc Propose and review a fix for checkout staying enabled when the cart is empty.` |
| `$cready` · `$crdy` | Plan assignments and review order, then get Claude’s feedback | `$cready Plan the checkout fix and regression tests as separate tasks. Stop after plan review.` |
| `$cgo` | Run the accepted plan | `$cgo Run the reviewed plan and report the test results.` |
| `$cclose` | Disconnect the conversation without stopping work | `$cclose Disconnect only this conversation from the dashboard.` |

## Install or update the preview

You’ll need **an Apple Silicon Mac, macOS 15 or later and system Python 3.9 or later**. Finish any active tasks first. Run the same commands in Terminal for installation and updates.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
~/.local/ccc-wave/bin/ccc-wave doctor
```

The [installer](install.sh) checks the download’s SHA-256 and version, then registers the skills. No compilation or administrator privileges are required. `doctor` checks CLI installations and versions. A live request checks sign-in and model access.

Quit and reopen the Codex app or CLI, open a trusted project and select **CCC Wave**.

```text
$csetup Check the project tools and model assignments. Show me the dashboard link.
```

## What to expect

**Code changes** · Preview 0.0.9 supports up to two independent proposals on existing files with no overlap. After cross-review, tests run on a temporary copy, followed by a final review of the combined result. This workflow cannot create files or apply changes automatically. Only test trusted projects. The temporary copy does not isolate running code.

**Research** · Workers analyze evidence gathered by Codex. Codex reviews routine findings. For comparisons, the other provider checks disputed or important claims. You can also request review of every claim. Finding new sources requires web access in the host.

```text
$ccc Compare the memory requirements of two object detectors using official docs. Flag differences in test conditions.
```

**Dashboard** · Run `~/.local/ccc-wave/bin/ccc-wave dashboard` to retrieve your private link. Select a block to see the model, reviewer and elapsed time. **Clear** means final checks finished. **Anchor** means confirmation is pending. Check separately whether the original files changed. Keep the link private because it can reveal account names.

<details>
<summary>Dashboard controls, project tools and CLI troubleshooting</summary>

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

## Project tools

In a trusted project, ask `$csetup Check the required tools and ask before installing anything.` Review the commands and destinations, then choose a subset or skip. Chat confirmation is required by the skill. The plan digest checks the selection and commands for changes. npm and Python packages use private tool folders. Shared tools can pull additional dependencies. Missing package managers may require manual setup. This does not install all project dependencies.

Run `ccc-wave csetup` for a read-only inventory and `ccc-wave csetup verify-tools "$PWD"` to check development tools and language server symbol responses on temporary examples. Live Flow groups requests under the orchestrator and follows active work. Codex is teal, Claude coral, the orchestrator blue and local checks silver. The chart follows the newest active block. Manual scrolling pauses it until Resume live. Clear means the main review is complete. Anchor means completion remains unconfirmed.

## Language and research preview

- Scan Python, C, C++, Java, JavaScript, TypeScript, Rust and Go projects. For semantic queries, use a trusted checkout with pyright-langserver, clangd, jdtls, typescript-language-server, rust-analyzer or gopls in PATH. Missing servers or empty results fall back to labeled text search. Servers are optional and installed separately.
- For Java, match the JDK to your server. JDT LS 1.64.0 worked with JDK 25 in our definition lookup test and failed to start with JDK 21. Check JAVA_HOME and PATH in the Codex environment.
- JavaScript and TypeScript definition lookup worked with typescript-language-server 6.1.0 and TypeScript 6.0.3. The tested TypeScript 7.0.2 package lacked tsserver.js, so this combination fell back to text search.
- Portable roles use fixed models without automatic fallback or project-specific overrides. Private run folders can contain source code and evidence. Inspect them before sharing.

```sh
~/.local/ccc-wave/bin/ccc-wave wave scan "$PWD"
~/.local/ccc-wave/bin/ccc-wave wave query "$PWD" src/example.py definition 3 5
```

Replace the example path and one-based line and UTF-16 column. See the [agent workflow](wave/portable.md).

### Provider setup

Sign in to both providers. Doctor checks CLI versions and installation types. Live model access requires separate verification. Supported layouts include standalone, standard Apple Silicon package manager and standard global Codex npm installs. Optional CCC_CODEX_BIN and CCC_CLAUDE_BIN overrides must be absolute supported paths. Otherwise the resolver checks PATH before known installation directories. Unsupported wrappers are rejected.

Only the previously managed internal helper link is removed. Unrelated skills are preserved. Live execution requires GPT-6.1 Sol and Claude Opus 5.5.

## Inside this release

[Launcher source](src) · [Locked dependencies](Cargo.lock) · [Third-party notices](THIRD_PARTY.txt)

Cargo builds the Rust launcher. It embeds the versioned arm64 runtime archive, which includes precompiled engine tools, Python helpers and skill definitions. The engine development tree is maintained separately. Earlier numbered releases use a different installation layout.

</details>

<details>
<summary>Diagnostics and removal</summary>

Local diagnostics are off by default and never uploaded automatically. Run `~/.local/ccc-wave/bin/ccc-wave setup --logging on` to enable them. Use `~/.local/ccc-wave/bin/ccc-wave logs path` to locate the file or `~/.local/ccc-wave/bin/ccc-wave logs off` to stop recording. Check for code and personal data before sharing.

Run `~/.local/ccc-wave/bin/ccc-wave uninstall` and then delete that executable. Project history, dashboard keys and logs remain.

</details>

[Detailed setup in Korean](README.ko.md) · [Agent workflow](wave/portable.md) · [Launcher source](src) · [Third-party notices](THIRD_PARTY.txt)
