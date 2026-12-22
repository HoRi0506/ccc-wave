# CCC · User guide

**Parallel work on the development branch**

For ordinary code tasks, CCC allows up to three independent workers automatically when it detects at least three CPUs. Available memory, shared slots held by other sessions and dependencies can lower concurrency. Use the same settings for planning and execution. Set `CCC_PARALLEL_LIMIT=2` to cap workers at two or `CCC_SUBSCRIPTION_SLOTS=2` to reserve subscription capacity. Both settings accept 2 or 3. CCC does not query remaining subscription usage.

[← CCC](README.en.md)

Cross-review can send the same code or proposal to both OpenAI and Anthropic. Training use depends on your account and settings with each provider.

## Install or update the preview

**macOS** · Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
~/.local/ccc-wave/bin/ccc-wave doctor
```

**Linux** · Ubuntu 22.04 / 24.04 · Python 3.10+

On Ubuntu 22.04 / 24.04 ARM64 and x86-64 we tested installation and parallel execution with simulated providers. Live subscriptions remain unverified on Linux.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

The [installer](../install.sh) checks the download’s SHA-256 and version, then registers the skills. No compilation or administrator privileges are required. `doctor` checks CLI installations and versions. A live request checks sign-in and model access.

Quit and reopen the Codex app or CLI, open a trusted project and select **CCC Wave**.

```text
$csetup Check the project tools and model assignments. Show me the dashboard link.
```

## What to expect

**Code changes** · Preview 0.0.16 supports up to eight assigned code tasks, with up to two running in parallel on separate files. After cross-review, tests run on a temporary copy, followed by a final review of the combined result. This workflow cannot create files or apply changes automatically. Only test trusted projects. The temporary copy does not isolate running code.

**Research** · Workers can analyze supplied evidence or select an approved query for a public GitHub document pinned to a commit, a Wikipedia introduction or a Crossref bibliographic record. Codex reviews routine findings. For comparisons, the other provider checks disputed or important claims. You can also request review of every claim. Finding new sources requires web access in the host.

```text
$ccc Compare the memory requirements of two object detectors using official docs. Flag differences in test conditions.
```

**Dashboard** · Run `~/.local/ccc-wave/bin/ccc-wave dashboard` to retrieve your private link. Select a block to see the model, reviewer and elapsed time. **Clear** means final checks finished. **Anchor** means confirmation is pending. Check separately whether the original files changed. Keep the link private because it can reveal account names.

**Clear** · Hover over a completed node or press Tab to highlight its immediate neighbors and connecting paths.

## Dashboard controls, project tools and CLI troubleshooting

## What’s new in 0.0.12

Odyssey reviews each new assigned code plan once per revision. The orchestrator receives the decision and dispatches approved tasks or revises the plan. Live Flow shows the handoff and highlights neighboring tasks on hover. Queued work and recovery after interruptions have also been improved.

## Earlier features

- Preview small task groups before assignment. Interrupted runs wait for remaining workers before replanning. Use **Update server** next to **Live**. Storage previews never delete records automatically.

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
- For model errors check `/model` in Codex and replan after `$csetup`. The local list cannot prove account access. Private run folders can contain source code and evidence. Inspect them before sharing.

```sh
~/.local/ccc-wave/bin/ccc-wave wave scan "$PWD"
~/.local/ccc-wave/bin/ccc-wave wave query "$PWD" src/example.py definition 3 5
```

Replace the example path and one-based line and UTF-16 column. See the [agent workflow](../wave/skills/ccc/portable.md).

### Provider setup

Sign in to both providers. Doctor checks CLI versions and installation types. The development build runs this check after installation. Each `$csetup` runs `ccc-wave doctor --repair` to check subscription sign-in and the current conversation, restore missing runtime components and reconnect a disconnected dashboard once. If sign-in is needed, sign in through the relevant CLI and repeat setup. Live model access requires separate verification. Supported layouts include standalone, standard Apple Silicon package manager and standard global Codex npm installs. Optional CCC_CODEX_BIN and CCC_CLAUDE_BIN overrides must be absolute supported paths. Otherwise the resolver checks PATH before known installation directories. Unsupported wrappers are rejected.

Only the previously managed internal helper link is removed. Unrelated skills are preserved. Live execution requires access to both providers.

## Inside this release

[Launcher source](../src) · [Locked dependencies](../Cargo.lock) · [Third-party notices](licenses/THIRD_PARTY.txt)

Cargo builds the Rust launcher. It embeds the versioned arm64 runtime archive, which includes precompiled engine tools, Python helpers and skill definitions. The engine development tree is maintained separately. Earlier numbered releases use a different installation layout.



## Diagnostics and removal

Local diagnostics are off by default and never uploaded automatically. Run `~/.local/ccc-wave/bin/ccc-wave setup --logging on` to enable them. Use `~/.local/ccc-wave/bin/ccc-wave logs path` to locate the file or `~/.local/ccc-wave/bin/ccc-wave logs off` to stop recording. Check for code and personal data before sharing.

Run `~/.local/ccc-wave/bin/ccc-wave uninstall` and then delete that executable. Project history, dashboard keys and logs remain.

<a id="linux-python-tests"></a>
## Isolated Python tests on Ubuntu 22.04 / 24.04

On Ubuntu 24.04, AppArmor may block Bubblewrap. Isolated tests require a successful preflight. CCC stops before running tests if isolation is unavailable.

This optional feature requires system Python 3.10 / 3.12, Bubblewrap, libseccomp2 and user namespaces. An administrator can install missing packages with the following command.

```sh
sudo apt install bubblewrap libseccomp2
```

Use only trusted projects. The workbench runs designated Python unittest modules with read-only project inputs and no network access. If isolation fails, execution stops. Keep system protections enabled. Standard development and research do not require Bubblewrap.
