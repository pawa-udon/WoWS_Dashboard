# WoWsダッシュボード（正式版 1.0.0）

World of Warships の XVM（マッチングモニター）と個人戦績トラッキングを
1つの画面にまとめたツールです。
戦闘中は一目で読めるシンプルな XVM、戦闘の合間は自分の戦績分析、という
使い分けを想定しています。

- **XVM「現在のマッチ」**: 味方・敵チームの勝率 / PR / 艦艇別成績などを
  色分け表示。表示項目はチェックボックスで切替可能。
  プレイヤー名をクリックするとその人の個人戦績に切り替わります。
  よく見る人は個人戦績の見出し横の☆でお気に入り登録でき、
  検索窓をクリックすると一覧からすぐ開けます
- **XVM「記録・統計」**: ランダム戦のマッチを自動記録し、味方−敵の
  平均勝率差と実勝率の関係、マップ別勝率、連勝・連敗、曜日×時間帯ヒートマップなどを
  集計。総合 / ソロ / 二人プラ / 三人プラで絞り込み可能
- **個人戦績**: 総合（KPI・艦種別・Tier別・ソロ/分艦隊内訳）、
  プレイスタイル診断、勝率×PR相関図、艦艇別詳細（得意/苦手/練習候補）、
  履歴（直近の調子・スナップショット）、リプレイ一覧

これは非公式の個人制作ツールで、WargamingおよびWorld of Warships公式とは
関係ありません。動作や表示内容の正確さ、継続的なサポートは保証しません。
利用は自己責任でお願いします。Application IDは各自で取得し、
他の人と共有しないでください。

## 使い方（exe版）

1. Zipを解凍して `WoWsDashboardV2.exe` をダブルクリック
   （PythonもNodeも不要です。exe単体では動かないので、`_internal`
   フォルダごと同じ場所に置いてください）
2. サーバーがバックグラウンドで起動し、専用ウィンドウが開きます。
   起動用コンソールは出ません
3. ツールバー右端の**「終了」ボタン**は、サーバーを終了します。
   専用ウィンドウの×ボタンで閉じたときも終了するかは、設定で選べます

初期設定ではウィンドウを閉じてもサーバーは動作を続け、Windowsの通知領域に
常駐アイコンを表示します。右下のアイコンから画面を再表示するか、サーバーを終了できます。
設定の「ウィンドウを閉じたらサーバーも終了する」をONにすると、
専用ウィンドウを閉じた際にサーバーも終了します。ツールバーの「終了」ボタンは
設定にかかわらず常にサーバーを停止します。
以前に保存した設定がある場合は、その値が優先されます。

更新版を受け取ったら、解凍して exe を起動するだけです。
常駐中の旧サーバーは自動で新しい版に切り替わり、設定と記録は
そのまま引き継がれます。画面右上のバージョン表示で更新を確認できます。
主な変更点は `CHANGELOG.md` にまとめています。

## 初期設定

初回は右上の「設定」から次の2つを入力して保存してください。

### Application ID

Wargaming API を使うために各自の Application ID が必要です（無料）。

1. [Wargaming Developers](https://developers.wargaming.net/) に
   WoWs のアカウントでログイン
2. 「My Applications」→「Add new application」でアプリを作成
   （名前は適当でOK。タイプは「Mobile」など、IDが発行されれば何でも可）
3. 発行された Application ID を設定画面に貼り付け

リージョンは自分のアカウントのサーバー（ASIA / EU / NA）に合わせてください。

### replaysフォルダ

XVM は WoWs が戦闘開始時に作る `tempArenaInfo.json` を読んで
マッチを検出します。WoWs のインストール先にある `replays` フォルダの
パスを設定してください（例: `C:\Games\World_of_Warships\replays`）。
リプレイ保存が有効になっている必要があります。

設定が済むまでは、設定画面でデモモードをONにするとサンプルデータで
全画面を確認できます。

## 記録について

- ランダム戦のマッチ（チーム平均勝率など）と勝敗を自動記録します。
  勝敗は戦闘終了を検知して API と突き合わせて取得します
  （Co-op やランク戦などは記録しません）
- ソロ / 二人プラ / 三人プラの区分も自動判定します。
  判定できなかった記録は「不明」として総合にのみ含まれ、
  手動で分類もできます
- マッチングした全プレイヤーの勝率×PR相関係数 r も裏で記録します
  （記録・統計タブ下部の「プレイヤーr収集」で分布が見られます）
- 設定・記録・ログは `%LOCALAPPDATA%\WoWsDashboard` に保存されます。
  exe を入れ替えても消えません。逆に、共有・配布するときに
  このフォルダ（`config.json` や記録DB）を含める必要はありません
  （Application ID が入っているので渡さないでください）

## セキュリティについて

サーバーはこのPCの中（127.0.0.1）だけで待ち受け、外部からは接続できません。
さらに、開いている外部Webサイトからブラウザ経由で設定変更や終了を
させられないよう、設定変更・終了・toolkit起動などの操作と、Application IDを
含む設定取得には、起動ごとに変わるCSRFトークンとローカルオリジン確認を
付けています。通常の使い方で意識する必要はありません。

## exeの署名とSmartScreenについて

このexeはコード署名証明書で署名されていません。そのため、配布先の
Windowsで初回起動時にSmartScreenの警告（「WindowsによってPCが保護
されました」等）が出る場合があります。入手元が正しいことを確認できた
場合のみ、「詳細情報」→「実行」で起動してください。
署名なしではこの警告を確実には消せません。
将来署名する場合は、コード署名証明書（OV/EV）を取得し、ビルド後に
`signtool sign /fd SHA256 /tr <タイムスタンプサーバー> /td SHA256 dist\WoWsDashboardV2\WoWsDashboardV2.exe`
のように署名してからZip化する手順を `build_exe.bat` のZip作成前に
追加してください（証明書の秘密鍵は配布物に含めないこと）。
現時点では署名をビルドの必須条件にはしていません。

## トラブル時

- **XVMにマッチが出ない**: replaysフォルダの設定と、戦闘のロードが
  始まっているかを確認してください。Application ID 未設定の場合は
  その旨が表示されます
- **起動に失敗する**: エラーダイアログと
  `%LOCALAPPDATA%\WoWsDashboard\dashboard_v2.log` の末尾を確認してください
- **個人戦績が古い**: サーバー側でキャッシュしています。
  個人戦績側の更新ボタンで再取得できます

---

## 開発者向け

FastAPI（Python）＋Svelte画面を専用ウィンドウ（Edge / Chrome / Brave の
アプリモード、無ければ既定ブラウザ）で開く構成です。
API契約は `API_CONTRACT.md` を参照。

### ソースから起動

`run_v2.bat` をダブルクリック（初回だけ `.venv-v2` 作成＋依存
fastapi / uvicorn / requests / pystray / Pillow のインストール。Python 3.10 以上が必要）。
サーバーは `127.0.0.1` の 8611〜8620 番の空きポートで動きます
（環境変数 `WOWS_V2_PORT` があれば優先）。
新しいソースZipは既存フォルダへ上書き解凍して `run_v2.bat` を実行すれば、
古いサーバーが起動中でも版が新しければ自動で再起動します。

### exeビルドと配布

- `build_exe.bat`: 通常ビルド。`dist\WoWsDashboardV2\WoWsDashboardV2.exe`
  と配布用 `WoWsDashboardV2-windows.zip` を作成（配布Zipにbatは含まれません）
- `build_exe_fast.bat`: 確認用。pipインストールとZip作成を省略し、
  `dist` のexeを直接起動して確認する用。依存が変わったときだけ通常版
- 配布するのは `WoWsDashboardV2-windows.zip` まるごとです
- 新しいソースZipは既存フォルダへ上書き解凍すれば `.venv-build` と
  `dist` が保持されます（常駐サーバーが起動中だと上書き解凍で
  「使用中」になることがあるので、その場合は先に画面の終了ボタンで
  止めてください）

### ファイル構成

| ファイル | 役割 |
|---|---|
| `run_v2.bat` | ソース版の起動用 |
| `build_exe.bat` / `build_exe_fast.bat` | exeビルド（通常／高速・確認用） |
| `CHANGELOG.md` | バージョンごとの主な変更点 |
| `WoWsDashboardV2.spec` / `version_info_v2.txt` | PyInstaller設定／exeバージョン情報 |
| `app_icon.ico` / `app_icon.png` | アプリアイコン（exe・窓のファビコン） |
| `launcher_v2.py` | サーバー子プロセス起動＋専用ウィンドウ表示 |
| `server.py` | FastAPIアプリ（API＋`frontend/dist` 配信＋記録/監視スレッド） |
| `API_CONTRACT.md` | フロントエンドとのAPI契約 |
| `core.py` | 計算ロジック（pandasなし） |
| `security.py` | ローカルAPIのCSRF/Origin/Host確認（純関数） |
| `tests/` / `run_tests.bat` | 自動テスト（開発用、配布物には含めない） |
| `frontend/` | Svelte画面（ビルド済み `dist` を server.py が配信） |
| `wows_api.py` / `db.py` / `replay_utils.py` / `paths.py` | API・DB・リプレイ・パス処理 |
| `requirements-v2.txt` / `requirements-build.txt` / `requirements-dev.txt` | 実行時依存（上限付き）／ビルド用PyInstaller／テスト用pytest等 |

設定・DBの保存先は環境変数 `WOWS_DASHBOARD_DATA_DIR` で上書きできます
（検証用）。

### 自動テスト

計算ロジック・DB記録/マイグレーション・設定保存・APIセキュリティ・
デモ応答をpytestで検証します（実API・実データには触れません）。

- Windows: `run_tests.bat`（Pythonテスト＋フロント型チェックを一括実行）
- 手動: `pip install -r requirements-dev.txt` のあと `python -m pytest`
- フロントのみ: `cd frontend && npm ci && npm run check && npm run build`

依存バージョンは、メジャー更新で壊れないよう `requirements-v2.txt` /
`requirements-build.txt` に上限を付けています。更新するときは上限を
上げてテストを通してからにしてください。フロントは `package-lock.json`
で固定し、`npm ci` で再現します。
