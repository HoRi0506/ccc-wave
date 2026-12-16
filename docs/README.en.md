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

## Skills

| Skill | Use |
| --- | --- |
| `$csetup` | Check project tools and connect the dashboard |
| `$ccc` | Plan, run and cross-review a task, or research a question |
| `$cready` · `$crdy` | Prepare a plan for Claude to review without running it |
| `$cgo` | Run the accepted plan in the same conversation |
| `$cclose` | Disconnect the dashboard while work continues |

## Install or update

**macOS** · Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

**Linux** · Available after the 0.0.13 release · Ubuntu 22.04 ARM64 / x86-64 · system Python 3.10+. Portable development and research only. The macOS workbench is unavailable.

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

Restart the Codex app or CLI and send these prompts separately in a trusted project.

```text
$csetup
$ccc Propose and review a fix for checkout staying enabled when the cart is empty.
```

## Worker model settings

Edit `~/Library/Application Support/CCC/worker-policy.json`. If the file is missing, ask Codex to `$ccc Create worker-policy.json from the current worker defaults and validate it.`

- **Assignment** · Change `"small": "claude"` to `"small": "codex"` to use Codex for small tasks. Use `large` for large tasks.
- **Reasoning** · Set `codex.effort` and `claude.effort` to `high / medium` (default) or `xhigh / high`, respectively. The `model` IDs are currently fixed.

> [!WARNING]
> Changing the defaults may cause errors. After saving, ask Codex to `$ccc Validate my worker settings` before starting a new plan.

---

CCC is an independent project. It is neither affiliated with nor officially supported by OpenAI or Anthropic.
