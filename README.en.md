<p align="center">
  <img src="docs/assets/ccc-banner.png" alt="CCC" width="560">
</p>

<h1 align="center">CCC</h1>

<p align="center"><strong>Codex and Claude. Parallel work, mutual review.</strong></p>

<p align="center">
  <img src="docs/assets/badges/codex.svg" alt="OpenAI Codex">
  <img src="docs/assets/badges/claude.svg" alt="Anthropic Claude Code"><br>
  <a href="https://github.com/HoRi0506/ccc-wave/releases"><img src="docs/assets/badges/release.svg" alt="GitHub releases"></a>
  <a href="LICENSE"><img src="docs/assets/badges/license.svg" alt="MIT license"></a>
  <a href="docs/guide.en.md"><img src="docs/assets/badges/docs.svg" alt="Guide"></a>
</p>

<div align="center">

[한국어](README.md) · **English** · [日本語](README.ja.md)

</div>

> [!WARNING]
> Both Codex CLI and Claude Code require a subscription and sign-in. Parallel work and cross-review may use up your allowance faster or incur extra charges depending on your plan.

<!-- Demo video -->

## Skills

| Skill | Use |
| --- | --- |
| `$csetup` | Check project tools and connect the dashboard |
| `$ccc` | Plan, run and cross-review a task, or research a question |
| `$cready` · `$crdy` | Prepare a plan for Claude to review without running it |
| `$cgo` | Run the accepted plan in the same conversation |
| `$cclose` | Disconnect the dashboard while work continues |

## Install or update

Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

Restart the Codex app or CLI and send these prompts separately in a trusted project.

```text
$csetup
$ccc Propose and review a fix for checkout staying enabled when the cart is empty.
```
