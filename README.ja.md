<p align="center">
  <img src="docs/assets/ccc-banner.png" alt="CCC" width="560">
</p>

<h1 align="center">CCC</h1>

<p align="center"><strong>Codex と Claude Code をつないで、作業を分担し相互にレビューします。</strong></p>

<p align="center">
  <a href="https://github.com/HoRi0506/ccc-wave/releases"><img src="docs/assets/badges/release.svg" alt="GitHub releases"></a>
  <a href="LICENSE"><img src="docs/assets/badges/license.svg" alt="MIT license"></a>
  <a href="docs/guide.ja.md"><img src="docs/assets/badges/docs.svg" alt="Guide"></a>
</p>

<div align="center">

[한국어](README.md) · [English](README.en.md) · **日本語**

</div>

> [!WARNING]
> Codex CLI と Claude Code の両方で契約とログインが必要です。並行作業や相互レビューにより、利用上限に早く達したり、プランによっては追加料金が発生したりする場合があります。

<p align="center">
  <a href="docs/assets/ccc-demo.mp4"><img src="docs/assets/ccc-demo.gif" alt="プロジェクトの選択から並列作業と相互レビューの完了まで" width="960"></a>
  <br>
  <sub>この動画はAIで制作したもので、実際の使用時の動作や表示とは異なる場合があります。</sub>
  <br>
  <sub>架空のプロジェクトを使用した英語デモ · 31秒 · 時間を短縮して表示 · <a href="docs/assets/ccc-demo.mp4">MP4</a></sub>
</p>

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

---

CCC は独立したプロジェクトです。OpenAI および Anthropic との提携関係はなく、両社の公式サポートも受けていません。
