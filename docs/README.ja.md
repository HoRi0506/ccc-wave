<p align="center">
  <img src="assets/ccc-banner.png" alt="CCC" width="560">
</p>

<h1 align="center">CCC</h1>

<p align="center"><strong>Codex と Claude Code をつないで、作業を分担し相互にレビューします。</strong></p>

<p align="center">
  <a href="https://github.com/HoRi0506/ccc-wave/releases"><img src="assets/badges/release.svg" alt="GitHub releases"></a>
  <a href="../LICENSE"><img src="assets/badges/license.svg" alt="MIT license"></a>
  <a href="guide.ja.md"><img src="assets/badges/docs.svg" alt="Guide"></a>
</p>

<div align="center">

[한국어](../README.md) · [English](README.en.md) · **日本語**

</div>

> [!WARNING]
> Codex CLI と Claude Code の両方で契約とログインが必要です。並行作業や相互レビューにより、利用上限に早く達したり、プランによっては追加料金が発生したりする場合があります。

<p align="center">
  <a href="assets/ccc-demo.mp4"><img src="assets/ccc-demo.gif" alt="プロジェクトの選択から並列作業と相互レビューの完了まで" width="960"></a>
  <br>
  <sub>この動画はAIで制作したもので、実際の使用時の動作や表示とは異なる場合があります。</sub>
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

**macOS** · Apple Silicon · macOS 15+ · Python 3.9+

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

**Linux** · 0.0.13 公開後に利用可能 · Ubuntu 24.04 ARM64 / x86-64 · システム Python 3.10+。通常の開発と調査に対応。macOS 専用の隔離環境は利用できません。

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

Codex アプリまたは CLI を再起動し、信頼できるプロジェクトのチャットで一行ずつ送信してください。

```text
$csetup
$ccc カートが空でも決済ボタンが有効になる問題の修正案を作って、レビューして。
```

## ワーカーモデルの設定

`~/Library/Application Support/CCC/worker-policy.json` を編集します。ファイルがない場合は、Codex に `$ccc 現在のワーカーの既定値で worker-policy.json を作成し、設定を確認して` と依頼してください。

- **割り当て** · 小規模な作業も Codex に任せるには `"small": "claude"` を `"small": "codex"` に変更します。大規模な作業には `large` を使います。
- **推論の強度** · `codex.effort` と `claude.effort` は順に `high / medium`（既定）または `xhigh / high` に設定します。現在、`model` ID は固定です。

> [!WARNING]
> 既定の設定を変更するとエラーが発生する場合があります。保存後に `$ccc ワーカー設定を確認して` と依頼し、新しい計画を開始してください。

---

CCC は独立したプロジェクトです。OpenAI および Anthropic との提携関係はなく、両社の公式サポートも受けていません。
