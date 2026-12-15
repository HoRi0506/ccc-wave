<div align="center">

![Codex CLI Captain](docs/assets/ccc-banner.png)

# CCC Wave

**Codex に一度依頼すると、Codex と Claude が作業を分担し、互いの変更案をレビューします。**

[![Preview 0.0.9](https://img.shields.io/badge/preview-0.0.9-e5bf84?style=flat-square&labelColor=101820)](https://github.com/HoRi0506/ccc-wave/releases/tag/wave-cli-0.0.9)
![macOS 15+ Apple Silicon](https://img.shields.io/badge/macOS_15%2B-Apple_Silicon-48d8be?style=flat-square&labelColor=101820)
[![MIT License](https://img.shields.io/badge/license-MIT-9db9ff?style=flat-square&labelColor=101820)](LICENSE)

[한국어](README.md) · [English](README.en.md) · **日本語**

</div>

CCC Wave は、Codex アプリや CLI の会話から開発や調査を進めるためのツールです。Codex が計画を立て、Claude が内容を確認します。独立したタスクは並行して進み、完了したものから順に、もう一方のサービスのエージェントがレビューします。ローカルのダッシュボード **Live Flow** で担当者と進捗を確認できます。

> [!WARNING]
> **Codex と Claude の両方で、サブスクリプションと対象モデルの利用権限が必要です。** Codex CLI と Claude Code にそれぞれログインしてください。このバージョンでは GPT-6.1 Sol と Claude Opus 5.5 を使用します。
>
> 計画の確認、並行作業、修正、再レビューのたびにモデルを呼び出すため、利用上限に早く達することがあります。超過分が有料の場合は追加料金が発生することもあります。作業内容が OpenAI と Anthropic に送信される可能性があるため、両社に共有できる資料だけを使用してください。

<!-- Demo video -->

## どのスキルを使う？

以下の例は **Codex のチャット欄** に一つずつ入力します。まず `$csetup` でプロジェクトを接続します。まとめて任せるなら `$ccc` を使います。計画を先に確認したい場合は `$cready` を使い、同じ会話で `$cgo` を実行します。

| スキル | 用途 | 依頼の例 |
| --- | --- | --- |
| `$csetup` | 開発ツールの確認とダッシュボードへの接続 | `$csetup 必要な開発ツールを調べて、インストール前に確認して。` |
| `$ccc` | 計画から作業、レビューまでを依頼する、または調査を依頼する | `$ccc カートが空でも決済ボタンが有効になる問題の修正案を作って、レビューして。` |
| `$cready` · `$crdy` | 分担とレビューの順序を決め、Claude に計画の確認を依頼 | `$cready 決済の修正と回帰テストを分けて計画し、計画のレビューまで進めて。` |
| `$cgo` | レビューを通過した計画を実行 | `$cgo 確認済みの計画を実行して、テスト結果を教えて。` |
| `$cclose` | 作業を止めずに現在の会話を切断 | `$cclose この会話だけダッシュボードから切り離して。` |

## インストールと更新

**Apple Silicon 搭載の Mac、macOS 15 以降、システムの Python 3.9 以降** が必要です。進行中の作業を終えてから、ターミナルで次のコマンドを実行してください。初回も更新時も同じ手順です。

```sh
curl -fsSL https://raw.githubusercontent.com/HoRi0506/ccc-wave/main/install.sh | /bin/sh
~/.local/ccc-wave/bin/ccc-wave doctor
```

[インストーラー](install.sh) が配布ファイルの SHA-256 とバージョンを確認し、スキルを登録します。コンパイルや管理者権限は不要です。`doctor` は CLI のインストール状況とバージョンを確認します。ログイン状態とモデルの利用権限は実際の依頼時に確認されます。

Codex アプリまたは CLI を完全に終了してから開き直し、信頼できるプロジェクトで **CCC Wave** を選択します。

```text
$csetup このプロジェクトの開発ツールとモデルの割り当てを確認して、ダッシュボードのリンクを教えて。
```

## 最初の依頼で確認すること

**コード変更** · プレビュー版 0.0.9 では、対象が重ならない既存ファイルに対して最大 2 件の変更案を作成します。相互レビューの後、一時コピーでテストし、統合結果を再度レビューします。新規ファイルの作成や元のファイルへの自動反映には対応していません。一時コピーでもコードが実行されるため、信頼できるプロジェクトだけでテストしてください。

**調査** · Codex が集めた資料を各担当が分担して分析します。通常の調査は Codex が確認し、比較調査では見解が分かれた点や重要な主張をもう一方のサービスが検証します。すべての主張の検証も依頼できます。新しい資料を探すには、利用環境でウェブ検索が必要です。

```text
$ccc 物体検出モデルを二つ選び、公式資料で必要なメモリ容量を比較して。測定条件の違いも明記して。
```

**ダッシュボード** · `~/.local/ccc-wave/bin/ccc-wave dashboard` で専用リンクを再確認できます。ブロックを選択すると担当モデル、レビュー担当者、経過時間が表示されます。**Clear** は最終確認の完了、**Anchor** は確認の保留を表します。元のファイルに反映されたかどうかは別途確認してください。アカウント名を表示できるため、リンクは共有しないでください。

<details>
<summary>診断ログとアンインストール</summary>

診断ログは初期設定では無効で、自動送信されません。`~/.local/ccc-wave/bin/ccc-wave setup --logging on` で有効にし、`~/.local/ccc-wave/bin/ccc-wave logs path` で保存先を確認、`~/.local/ccc-wave/bin/ccc-wave logs off` で記録を停止できます。共有前にコードや個人情報が含まれていないか確認してください。

`~/.local/ccc-wave/bin/ccc-wave uninstall` を実行してから、その実行ファイルを削除します。プロジェクト履歴、ダッシュボードのキー、診断ログは残ります。

</details>

[詳細設定（韓国語）](README.ko.md) · [エージェントの作業手順](wave/portable.md) · [ランチャーのソース](src) · [第三者ソフトウェアの表記](THIRD_PARTY.txt)
