<div align="center">

![CCC](docs/assets/ccc-banner.png)

# CCC

**Ask once in Codex. Codex and Claude split the work and review each other’s changes.**

![OpenAI Codex](https://img.shields.io/badge/OpenAI-Codex-48d8be?style=flat-square&labelColor=101820)
![Anthropic Claude Code](https://img.shields.io/badge/Anthropic-Claude_Code-ed997a?style=flat-square&labelColor=101820)
[![MIT License](https://img.shields.io/badge/license-MIT-9db9ff?style=flat-square&labelColor=101820)](LICENSE)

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

[User guide](docs/guide.en.md) · [Releases](https://github.com/HoRi0506/ccc-wave/releases) · [License](LICENSE)
