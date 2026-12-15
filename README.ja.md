<div align="center">

![CCC](docs/assets/ccc-banner.png)

# CCC

**Codex に一度依頼すると、Codex と Claude が作業を分担し、互いの変更案をレビューします。**

![OpenAI Codex](https://img.shields.io/badge/OpenAI-Codex-48d8be?style=flat-square&labelColor=101820)
![Anthropic Claude Code](https://img.shields.io/badge/Anthropic-Claude_Code-ed997a?style=flat-square&labelColor=101820)
[![MIT License](https://img.shields.io/badge/license-MIT-9db9ff?style=flat-square&labelColor=101820)](LICENSE)

[한국어](README.md) · [English](README.en.md) · **日本語**

</div>

> [!WARNING]
> Codex CLI と Claude Code の両方で契約とログインが必要です。並行作業や相互レビューにより、利用上限に早く達したり、プランによっては追加料金が発生したりする場合があります。

<!-- Demo video -->

## スキル

| スキル | 用途 |
| --- | --- |
| `$csetup` | 開発ツールの確認とダッシュボードへの接続 |
| `$ccc` | 計画から実行、相互レビューまでを一括で依頼、または資料を調査 |
| `$cready` · `$crdy` | 実行せずに計画を立て、Claude にレビューを依頼 |
| `$cgo` | 同じ会話でレビュー済みの計画を実行 |
| `$cclose` | 作業を続けたままダッシュボードの接続だけを解除 |

## インストールと更新

Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

Codex アプリまたは CLI を再起動し、信頼できるプロジェクトのチャットで一行ずつ送信してください。

```text
$csetup
$ccc カートが空でも決済ボタンが有効になる問題の修正案を作って、レビューして。
```

[使い方](docs/guide.ja.md) · [Releases](https://github.com/HoRi0506/ccc-wave/releases) · [License](LICENSE)
