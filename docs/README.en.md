<p align="center">
  <img src="assets/ccc-banner.png" alt="CCC" width="560">
</p>

<h1 align="center">CCC</h1>

<p align="center"><strong>Connect Codex and Claude Code for parallel work and cross-review.</strong></p>

<p align="center">
  <a href="https://github.com/HoRi0506/ccc-wave/releases"><img src="assets/badges/release.svg" alt="GitHub releases"></a>
  <a href="../LICENSE"><img src="assets/badges/license.svg" alt="MIT license"></a>
  <a href="guide.en.md"><img src="assets/badges/docs.svg" alt="Guide"></a>
</p>

<div align="center">

[한국어](../README.md) · **English** · [日本語](README.ja.md)

</div>

> [!WARNING]
> Both Codex CLI and Claude Code require a subscription and sign-in. Parallel work and cross-review may use up your allowance faster or incur extra charges depending on your plan.

<p align="center">
  <a href="assets/ccc-demo.mp4"><img src="assets/ccc-demo.gif" alt="Choose a project and follow two tasks through cross-review to Clear" width="960"></a>
  <br>
  <sub>This AI-generated video may differ from the actual user experience.</sub>
</p>

## Install or update

**macOS 15+ · Apple Silicon · Python 3.9+**

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

**Ubuntu 22.04 / 24.04 · ARM64 / x86-64 · system Python 3.10+**

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

Isolated Python tests run on macOS and Ubuntu 22.04 / 24.04. [Linux prerequisites](guide.en.md#linux-python-tests)

## First run

Restart the Codex app or CLI. Open **your project folder** and send these requests one at a time.

```text
$csetup Set up this project.
```
<sub>Run setup from the project directory. Starting in your home or a parent folder can include unrelated files and significantly increase usage and costs.</sub>

```text
$ccc Fix the existing temperature converter so it handles below-zero values correctly and run its tests.
```
<sub>Example only. Once setup connects the dashboard, replace this with your own task.</sub>

## Skills

| Skill | Use |
| --- | --- |
| `$csetup` | Check project tools and connect the dashboard |
| `$ccc` | Plan, run and cross-review a task, or research a question |
| `$cready` · `$crdy` | Prepare a plan for Claude to review without running it |
| `$cgo` | Run the accepted plan in the same conversation |
| `$cclose` | Disconnect the dashboard while work continues |

## Worker settings

The defaults work without a settings file. To inspect your setup, ask Codex.

```text
$ccc Show the worker settings file location and each worker’s current model and reasoning effort. Make no changes.
```

<details>
<summary>Terminal command and example change</summary>

```sh
"$HOME/.local/ccc-wave/bin/ccc-wave" wave policy
```

`path` shows the settings file location. `effective` shows the active settings. If the file is missing, CCC uses `defaults`.

Codex defaults to `gpt-6.1-sol`. A new plan can select `gpt-6.2-sol` if a recent local catalog lacks a compatible 6.1 profile. Setting `codex.model` pins your choice. Supported reasoning levels (Codex / Claude) are `high / medium` (default) and `xhigh / high`.

**Example change**

```text
$ccc Prefer Codex for small tasks and verify the active settings. Keep all other settings unchanged.
```

> [!CAUTION]
> Changing the defaults may cause errors. Check the active settings before starting a new plan.

</details>

---

CCC is an independent project. It is neither affiliated with nor officially supported by OpenAI or Anthropic.
