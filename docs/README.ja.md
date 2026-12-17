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

## インストールと更新

**macOS 15 以上 · Apple Silicon · Python 3.9 以上**

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
```

**Ubuntu 22.04 / 24.04 · ARM64 / x86-64 · システムの Python 3.10 以上**

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install-linux.sh | /bin/sh
```

macOS と Ubuntu 22.04 / 24.04 で Python の隔離テストに対応しています。[Linux の準備](guide.ja.md#linux-python-tests)

## はじめに

Codex アプリまたは CLI を再起動し、**作業するプロジェクトのフォルダ**を開いて順番に依頼してください。

```text
$csetup セットアップして。
```
<sub>プロジェクトのディレクトリで実行してください。ホームや上位フォルダから実行すると、無関係なファイルも調査対象になり、使用量や費用が大幅に増えることがあります。</sub>

```text
$ccc 既存の温度変換関数が氷点下の値を正しく変換できるように修正し、テストして。
```
<sub>依頼の一例です。セットアップでダッシュボードに接続したら、実際の作業に置き換えてください。</sub>

## スキル

| スキル | 用途 |
| --- | --- |
| `$csetup` | 開発ツールの確認とダッシュボードへの接続 |
| `$ccc` | 計画から実行、相互レビューまでを一括で依頼、または資料を調査 |
| `$cready` · `$crdy` | 実行せずに計画を立て、Claude にレビューを依頼 |
| `$cgo` | 同じ会話でレビュー済みの計画を実行 |
| `$cclose` | 作業を続けたままダッシュボードの接続だけを解除 |

## 作業エージェントの設定

設定ファイルがなくても既定値で使えます。現在の設定は Codex に次のように依頼して確認できます。

```text
$ccc 設定ファイルの場所と各作業エージェントの現在のモデル、推論レベルを教えて。設定は変更しないで。
```

<details>
<summary>ターミナルでの確認と設定の変更例</summary>

```sh
"$HOME/.local/ccc-wave/bin/ccc-wave" wave policy
```

`path` は設定ファイルの場所、`effective` は適用中の設定です。ファイルがない場合は `defaults` が使われます。

Codex は通常 `gpt-6.1-sol` を使います。最近のローカル一覧に適合する 6.1 がない場合、新しい計画で `gpt-6.2-sol` を選択できます。`codex.model` を指定すると自動変更しません。推論レベルは Codex / Claude の順で `high / medium`（既定）または `xhigh / high` を指定できます。

**変更例**

```text
$ccc 小さなタスクでは Codex を優先し、適用結果を確認して。他の設定は変えないで。
```

> [!CAUTION]
> 既定値を変更するとエラーが発生する場合があります。新しい計画を立てる前に適用結果を確認してください。

</details>

---

CCC は独立したプロジェクトです。OpenAI および Anthropic との提携関係はなく、両社の公式サポートも受けていません。
