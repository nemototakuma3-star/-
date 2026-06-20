# advantest-chart-capture

moomoo 証券アプリのアドバンテスト(6857)「注文・約定分析」円グラフを
**1クリックでキャプチャ → トリミング → Google Drive へアップロード →
Google スライドの1枚に最大5枚（5営業日分）自動配置**する macOS 向けツールです。

5枚埋まると次回実行時に新しいスライドを自動で追加し、また1枚目から配置します。

> **動作環境**: macOS 専用（`screencapture` コマンドを使用）。Python 3.9+ を想定。

---

## 構成

```
advantest-chart-capture/
├── capture_and_insert.py   # メイン処理
├── config.py               # 座標・スライドID・DriveフォルダIDなどの設定
├── test_layout.py          # レイアウト/状態遷移ロジックのテスト（Mac非依存）
├── requirements.txt        # 依存パッケージ
├── state.json.example      # state.json の雛形（実体は自動生成）
├── credentials.json        # ★ユーザーが用意（OAuthクライアント / Git管理外）
├── token.json              # 認証トークン（自動生成 / Git管理外）
└── captures/               # キャプチャ画像の一時保存（自動生成 / Git管理外）
```

`credentials.json` / `token.json` / `state.json` / `captures/` は
`.gitignore` 済みです（株価情報・認証情報をコミットしないため）。

---

## セットアップ手順

### 1. 依存パッケージのインストール

```bash
cd ~/Projects/advantest-chart-capture
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Google Cloud Console の準備

1. [Google Cloud Console](https://console.cloud.google.com/) でプロジェクトを作成
2. 「APIとサービス」→「ライブラリ」で次の2つを **有効化**
   - **Google Slides API**
   - **Google Drive API**
3. 「APIとサービス」→「OAuth 同意画面」を設定（テストユーザーに自分の Google アカウントを追加）
4. 「認証情報」→「認証情報を作成」→「OAuth クライアント ID」
   - アプリケーションの種類: **デスクトップ アプリ**
5. 作成したクライアントの JSON を **ダウンロードし、`credentials.json` という名前で**
   プロジェクト直下に置く

### 3. 初回認証

```bash
python3 capture_and_insert.py --auth
```

ブラウザが開くので自分の Google アカウントで許可します。
成功すると `token.json` が生成され、以降は自動更新で使えます。

### 4. キャプチャ範囲のキャリブレーション

moomoo アプリで円グラフを表示した状態にしてから:

```bash
python3 capture_and_insert.py --calibrate
```

ドラッグで円グラフ部分を選択 → 選択範囲のサイズが取得されます。
左上座標は `screencapture -i` が座標を返さない仕様のため、続けて
表示されるプロンプトに **左上の X / Y 座標（ポイント）** を入力してください。
入力した値は `config.py` の `CAPTURE_REGION` に自動保存されます。

> 座標が分からない場合は、`config.py` の `CAPTURE_REGION` を直接編集してもOKです。
> moomoo ウィンドウは毎回同じ位置・サイズに固定してください（ずれるとキャプチャ範囲もずれます）。

### 5. 通常実行（1回分のキャプチャ→貼付）

```bash
python3 capture_and_insert.py
```

実行のたびに、空いているスロット（1〜5枚目）へ画像と日付ラベルが追加されます。

---

## 設定（config.py）の主な項目

| 項目 | 説明 |
|------|------|
| `CAPTURE_REGION` | キャプチャ範囲 (x, y, width, height)。`--calibrate` で自動更新 |
| `PRESENTATION_ID` | 貼付先スライドID。**空なら初回実行時に新規作成**し state.json に保存（既存ID指定も可） |
| `PRESENTATION_TITLE` | 自動作成時のプレゼンタイトル |
| `DRIVE_FOLDER_ID` | アップロード先フォルダID（空ならマイドライブ直下） |
| `AUTO_DELETE_DAYS` | この日数より前にアップした画像を実行時に自動削除。`0` で無効（任意機能） |
| `SLIDES_PER_PAGE` | 1スライドあたりの枚数（既定5） |
| レイアウト系 EMU 値 | 余白・ギャップ・ラベル高さ。見た目はここで微調整 |

### スライドの新規/既存（両対応）
- `PRESENTATION_ID = ""` … 初回実行時に新規プレゼンを自動作成し、ID を `state.json` に保存して以降使い回します。
- `PRESENTATION_ID = "既存ID"` … 既存プレゼンの先頭スライドから配置を開始します。

### 自動削除（任意機能）
- `AUTO_DELETE_DAYS = 30` のように設定すると、30日より前に**本ツールがアップロードした**画像を毎回の実行時に Drive から削除します。
- `0`（既定）で無効。共有設定は常に「リンクを知っている人のみ閲覧可」です。

---

## レイアウト仕様（1スライド5枚 / 16:9）

- ページ: 10 × 5.625 inch（9144000 × 5143500 EMU）
- 配置: **上段3枚 + 下段2枚（中央寄せ）**
- 各画像はセル内にアスペクト比を保って収め、下に日付ラベル（中央寄せ）
- 実ページサイズが 16:9 以外でも、取得したページサイズに合わせて自動スケールします

具体的な座標は `compute_cell()` が EMU で算出します。余白等は `config.py` で微調整できます。

---

## 1クリック化（Automator / ショートカット）

### A. Automator アプリ化（Dock に置けるアプリを作る）

1. **Automator** を起動 →「新規」→「アプリケーション」
2. アクション「**シェルスクリプトを実行**」を追加
3. シェルに以下を入力（パスは環境に合わせて変更）:
   ```bash
   cd "$HOME/Projects/advantest-chart-capture"
   ./.venv/bin/python3 capture_and_insert.py
   ```
   ※ venv を使わない場合は `/usr/bin/python3 capture_and_insert.py` 等に。
4. 「**ファイル**」→「保存」で `AdvantestCapture.app` として保存
5. できた `.app` を **Dock にドラッグ**すれば1クリック実行できます

### B. ショートカット.app（キーボードショートカット割り当て向き）

1. **ショートカット** アプリ →「新規ショートカット」
2. アクション「**シェルスクリプトを実行**」を追加し、A と同じコマンドを設定
3. 右側の設定で「**キーボードショートカットを追加**」（例: ⌃⌥⌘C）
   - もしくは macOS「システム設定 → キーボード → キーボードショートカット → サービス」から割り当て
4. moomoo を前面にした状態でショートカットキーを押すと実行されます

> **権限**: 初回実行時に「画面収録」「アクセシビリティ」の許可を求められたら、
> システム設定 → プライバシーとセキュリティ で Automator/ショートカット/ターミナルに許可を与えてください。
> 許可が無いと `screencapture` が真っ黒な画像を撮ることがあります。

---

## テスト・確認

### ロジックの自動テスト（Mac 不要・どの環境でも実行可）

```bash
python3 test_layout.py
```

- 5スロットがページ内に収まるか
- 上段3枚が重ならない / 下段2枚が中央寄せ / 上下段が縦に重ならない
- 画像のアスペクト比保持
- 「11回実行で3スライド・最終ページ1枚」の状態遷移

### 実機（Mac）での確認手順（依頼書 §9 対応）

1. **5回連続実行** → 1枚のスライドに5枚が正しい位置（上段3+下段2）で並ぶか
2. **6回目の実行** → 新しいスライドが自動生成され、1枚目から配置し直されるか
3. **moomoo ウィンドウを動かす** → `--calibrate` で再設定し、正しい範囲が撮れるか

途中でやり直したい場合は `state.json` を削除（または `state.json.example` で初期化）してください。

### キャプチャだけ試す（アップロード/貼付なし）

```bash
python3 capture_and_insert.py --dry-run
```

`captures/` に画像が保存されるので、トリミング結果を目視確認できます。

---

## 注意点

- Slides API の `createImage` は Google 側からアクセス可能な URL が必要なため、
  Drive へアップロード＋「リンクを知っている全員が閲覧可」共有を経由しています。
- 株価注文情報を含む画像のため、共有は限定（リンク所有者のみ）に固定しています。
  長期保存を避けたい場合は `AUTO_DELETE_DAYS` を設定してください。
- 本リポジトリには `credentials.json` / `token.json` / `state.json` を含めません（`.gitignore` 済み）。
