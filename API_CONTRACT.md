# WoWsダッシュボード v2 API契約

バックエンド（FastAPI、`server.py` / `core.py`）とフロントエンド（Svelte）の契約。
数値・文言は現行Streamlit版（`wows_dashboard_update/wows_dashboard/app.py`）に合わせている。
「期待値」は「サーバー平均」表記、プレイスタイル診断のタイプ行は返さない、
4象限は「上振れ」等の現行ラベル、ランキング見出しに TOP5 表記は使わない。

## 共通

- ベースURLは同一オリジン。フロントは相対パス（`api/...`）で呼ぶ。
- レスポンスは原則JSON。エラーは `{"detail": "日本語メッセージ"}` で、
  ステータスは 400（入力不正・未設定）/ 403（非公開）/ 404（不在）/ 502（API失敗）。
- 数値の丸めは現行版表示に合わせてサーバー側で済ませてある。`null` は「値なし」
  （表示は `-` 等）。勝率は % 単位（例: 56.0 = 56.0%）。
- 個人戦績系は共通で `nickname` / `account_id` / `region` / `mode` /
  `mode_label` / `demo` / `kpi` を含む（`/api/player` は `mode_label` なし）。
  `mode` は `pvp`（総合）/ `pvp_solo` / `pvp_div` / `pvp_div2` / `pvp_div3`。
  プレイヤーデータはサーバー側キャッシュされ、`refresh=1` のときだけ再取得する
  （モード切替では再取得しない）。
- デモモード（設定 `demo_mode: true`）では全新APIがサンプルデータで応答する。
  書き込み系（スナップショット保存・勝敗手動記録・リプレイ共有・toolkit起動）は
  保存・実行せず `ok: false` と理由メッセージを返す。
- 静的ファイル（`index.html`・ハッシュ付きアセットとも）には
  `Cache-Control: no-cache, no-store, must-revalidate` が付く。
- セキュリティ（1.0.0〜）: サーバーは127.0.0.1のみで待ち受けるが、
  外部Webサイトからブラウザ経由で叩かれる対策として、全APIで
  Hostがローカル（127.0.0.1/localhost）であること、Originが付く場合は
  ローカルオリジンであることを確認する。状態変更系（POST/PUT）と、
  設定取得など秘密・個人データを含むGETには、サーバー起動ごとに
  生成されるCSRFトークンを `X-CSRF-Token` ヘッダで付ける必要がある。
  トークンは `GET /api/csrf-token` で取得する（同一オリジンの画面だけが
  CORSの制約で応答を読める）。無認証なのは `GET /api/health`
  （バージョンのみ）と `GET /api/csrf-token` だけ。CSVダウンロードも
  トークン必須のため、フロントはfetchで取得してBlob保存する。
  違反時は403 `{"detail": "..."}`。

### kpi オブジェクト（個人戦績系共通）

```json
{
  "battles": 4250, "win_rate": 56.0, "pr": 1861, "pr_rank": "Great",
  "avg_tier": 9.48,
  "wr_divergence": 9.16, "wr_solo": 52.98, "wr_div": 62.14,
  "pr_divergence": 398, "pr_solo": 1730, "pr_div": 2128,
  "avg_dmg": 75000, "kd": 1.98, "surv_rate": 42.0, "avg_xp": 1440
}
```

`battles`/`win_rate`/`pr`/`avg_tier`/`avg_dmg`/`kd`/`surv_rate`/`avg_xp` は
選択モードの値。乖離（プラ−ソロ）はモードによらずソロ vs 分艦隊合計。

---

## GET /api/health

```json
{
  "ok": true,
  "version": "1.0.0",
  "build": {
    "version": "1.0.0",
    "built_at": "2026-12-16T15:57:49+09:00",
    "server_started_at": "2026-12-16T15:59:27+09:00"
  },
  "built_at": "2026-12-16T15:57:49+09:00"
}
```

`built_at` は主要ファイル（server.py / core.py / security.py / frontend/dist/index.html）の
最新更新日時。画面隅の小さなバージョン表示には `version` と `built_at` を使う。
旧版は `version: "v2"` / `"0.10.0"` だった（launcher の再利用・再起動判定は旧版も認識する）。

## GET /api/settings ／ PUT /api/settings

GET レスポンス／PUT レスポンス（保存後の全設定）:

```json
{
  "application_id": "",
  "region": "ASIA",
  "replays_dir": "C:\\Games\\World_of_Warships_ASIA\\replays",
  "demo_mode": false,
  "xvm_font_size": 13.0,
  "xvm_height_ratio": 60,
  "last_nickname": "",
  "auto_save_snapshot_on_fetch": false,
  "shutdown_server_on_close": false,
  "wows_toolkit_path": "",
  "xvm_exclude_unknown": false
}
```

PUT は部分更新（送ったキーだけ変更、未知キーは無視）。
`region` は `ASIA`/`NA`/`EU`、`demo_mode`・`auto_save_snapshot_on_fetch`・
`shutdown_server_on_close`・`xvm_exclude_unknown` は
真偽値、`xvm_font_size` は 11〜16（0.5刻みに丸め）、`xvm_height_ratio` は
25〜90 に丸める。`wows_toolkit_path` は前後の空白と引用符を取り除いて保存する。
設定ファイルは現行版と共有で、未知キーは保持される。
`shutdown_server_on_close` の既定値は `false`。ウィンドウを閉じた際にサーバーも
終了するかを選び、明示的な終了APIの動作には影響しない。Windowsではサーバー稼働中に
通知領域アイコンが表示され、画面再表示とサーバー終了を行える。既存の保存済み設定は保持される。

## GET /api/search?q=名前

```json
{ "results": [ { "nickname": "pawa_udon", "account_id": 2018520280 } ] }
```

デモモードではダミー結果。実モードで3文字未満・Application ID未設定は400。

## GET /api/player?nickname=名前&mode=pvp&refresh=0

個人戦績「総合」。既存最小版と互換（`kpi` に `avg_dmg`/`kd`/`surv_rate`/`avg_xp` を追加）。

```json
{
  "nickname": "Admiral_Demo", "account_id": 999999999, "region": "ASIA",
  "mode": "pvp", "demo": true,
  "kpi": { "...": "上記kpi" },
  "ship_types": [
    { "label": "駆逐艦 (DD)", "battles": 1070, "win_rate": 55.51, "pr": 1700,
      "avg_dmg": 52000, "kd": 1.20, "surv_rate": 45.0 }
  ],
  "tiers": [
    { "tier_label": "T10", "battles": 2740, "share": 64.5,
      "win_rate": 56.20, "pr": 1850 }
  ],
  "solo_div": [
    { "label": "ソロ", "battles": 2850, "win_rate": 52.98, "pr": 1730,
      "avg_dmg": 72000, "kd": 1.90, "surv_rate": 40.0 },
    { "label": "分艦隊 (合計)", "...": "..." },
    { "label": "2人分艦隊", "...": "..." },
    { "label": "3人分艦隊", "...": "..." }
  ]
}
```

`ship_types` は DD/CA/BB/CV/SS の順で常に5行（戦闘0の艦種は数値 `null`）。
`tiers` は戦闘のあるTierだけ昇順。

## GET /api/player/playstyle?nickname=名前&mode=pvp&refresh=0&div_min_battles=10

プレイスタイル。`div_min_battles` はソロ/分艦隊差分の最低戦闘数（既定10、1〜100）。

```json
{
  "...共通ヘッダ...": "...",
  "profile": {
    "scores": [
      { "key": "firepower", "label": "火力 (与ダメ比)", "score": 90.0 },
      { "key": "lethal", "label": "決定力 (撃沈比)", "score": 91.2 },
      { "key": "winrate", "label": "勝負強さ (勝率)", "score": 83.6 },
      { "key": "survival", "label": "生存力", "score": 76.7 },
      { "key": "accuracy", "label": "命中精度", "score": 59.1 },
      { "key": "synergy", "label": "艦隊連携 (分艦隊)", "score": 91.2 }
    ],
    "summary": "診断説明文（タイプ行なし）",
    "raw": {
      "avg_dmg_ratio": 140.0, "avg_frag_ratio": 148.5,
      "overall_wr": 58.41, "overall_surv": 48.7,
      "avg_acc": 34.6, "div_boost": 9.16
    },
    "metrics": [
      { "key": "avg_dmg_ratio", "label": "与ダメ サーバー平均比", "value": 140.0, "unit": "%" },
      { "key": "avg_frag_ratio", "label": "撃沈 サーバー平均比", "value": 148.5, "unit": "%" },
      { "key": "avg_acc", "label": "主砲平均命中率", "value": 34.6, "unit": "%" },
      { "key": "div_boost", "label": "分艦隊ブースト", "value": 9.16, "unit": "%" }
    ]
  },
  "div_delta": {
    "min_battles_each": 10,
    "rows": [ { "...艦艇行（下記）...": "..." } ],
    "top_div": [ "rowsの先頭5件（分艦隊で化ける艦）" ],
    "top_solo": [ "rowsの末尾5件を反転（ソロで強い艦）" ],
    "overlap_note": "対象10隻未満のときの注意文（それ以外は空文字）",
    "filter_options": { "tiers": [8, 9, 10] }
  }
}
```

スコアは0〜100（50=平均基準）、上記順序でレーダー描画する。
`div_delta.rows` の艦艇行:

```json
{
  "ship_id": "11", "ship_name": "Alaska", "tier": 9,
  "ship_type": "巡洋艦 (CA/CL)", "ship_type_code": "Cruiser",
  "ship_type_short": "CA", "nation": "アメリカ", "nation_code": "usa",
  "solo_battles": 141, "div_battles": 69,
  "solo_win_rate": 55.3, "div_win_rate": 67.4, "win_rate_diff": 12.1,
  "solo_pr": 1900, "div_pr": 2150, "pr_diff": 250
}
```

`rows` は勝率差（分艦隊−ソロ）降順。同点の並びは元データ順（現行版も同点順は不定）。
Tier絞り込みはフロント側で `rows` を絞り、`top_div`/`top_solo` を取り直すこと
（サーバーの `top_*` は絞り込み前の値）。

## GET /api/player/correlation?nickname=名前&mode=pvp&min_battles=10&types=DD,CA&tiers=9,10&nations=japan,usa

勝率×PR相関図。`min_battles` 既定10。`types` は艦種ラベル/コード/略称の
いずれでも可、`nations` は国家ラベル/コードのいずれでも可（カンマ区切り、
未指定=すべて）。集計はフィルタ後の `points` に対して行う。

```json
{
  "...共通ヘッダ...": "...",
  "thresholds": { "pr": 1350.0, "win_rate": 50.0 },
  "filters": { "min_battles": 10, "ship_types": [], "tiers": [], "nations": [] },
  "filter_options": {
    "ship_types": [ { "code": "Destroyer", "short": "DD", "label": "駆逐艦 (DD)" } ],
    "tiers": [8, 9, 10],
    "nations": [ { "code": "japan", "label": "日本" } ]
  },
  "points": [
    {
      "ship_id": "1", "ship_name": "大和", "tier": 10,
      "ship_type": "戦艦 (BB)", "ship_type_code": "Battleship",
      "ship_type_short": "BB", "nation": "日本", "nation_code": "japan",
      "battles": 420, "win_rate": 58.33, "pr": 1958, "pr_rank": "Great",
      "avg_dmg": 122000, "kd": 1.45,
      "quadrant_key": "ace", "quadrant_label": "エース艦",
      "quadrant_full_label": "エース艦 (高PR・高勝率)"
    }
  ],
  "summary": {
    "ship_count": 17,
    "correlation_r": 0.725,
    "trend": { "slope": 0.01, "intercept": 40.0, "x_min": 1500, "x_max": 2300,
               "y_at_x_min": 55.0, "y_at_x_max": 63.0 },
    "quadrants": [
      { "key": "ace", "label": "エース艦",
        "full_label": "エース艦 (高PR・高勝率)",
        "count": 17, "battles": 4210, "win_rate": 58.41, "pr": 1861,
        "ships": [ "この象限のpoints（戦闘数降順）" ] },
      { "key": "unlucky", "label": "不運 / ダメ稼ぎ偏重", "...": "..." },
      { "key": "upswing", "label": "上振れ", "...": "..." },
      { "key": "weak", "label": "鬼門 / 要練習", "...": "..." }
    ]
  }
}
```

4象限の基準は PR 1350 / 勝率 50%（以上で高側）。`correlation_r` と `trend` は
点が2隻未満・分散0のとき `null`。象限集計の `win_rate`/`pr` は戦闘数加重平均
（対象0隻は `null`）。フロント側で追加フィルタする場合は `points` の属性で
絞り、集計を再計算すること（またはクエリを変えて再取得）。

## GET /api/player/ships?nickname=名前&mode=pvp&min_battles=30&k=30

艦艇別詳細。全艦艇行＋得意/苦手/伸びしろ/もっと乗る価値あり（各5隻）。
`min_battles`（既定30）と `k`（既定30）は得意/苦手の判定条件。

```json
{
  "...共通ヘッダ...": "...",
  "overall_pr": 1861,
  "rows": [
    {
      "ship_id": "1", "ship_name": "大和", "tier": 10,
      "ship_type": "戦艦 (BB)", "ship_type_code": "Battleship",
      "ship_type_short": "BB", "nation": "日本", "nation_code": "japan",
      "battles": 420, "wins": 245, "win_rate": 58.33,
      "pr": 1958, "pr_rank": "Great",
      "avg_dmg": 122000, "total_dmg": 51240000, "avg_frags": 1.14,
      "kd": 1.45, "surv_rate": 46.43, "max_dmg": 285000,
      "main_battery_accuracy": 32.4, "torpedo_accuracy": 0.0,
      "exp_dmg": 82000.0, "exp_frags": 0.78, "exp_wr": 50.0,
      "dmg_ratio_pct": 148.8, "frag_ratio_pct": 146.2, "wr_ratio_pct": 116.7,
      "wr_diff_vs_server": 8.3,
      "adjusted_pr": 1952, "growth_score": -40740,
      "quadrant_key": "ace", "quadrant_label": "エース艦",
      "modes": {
        "pvp":       { "label": "総合", "battles": 420, "wins": 245,
                       "win_rate": 58.33, "pr": 1958, "avg_dmg": 122000,
                       "avg_frags": 1.14, "surv_rate": 46.4 },
        "pvp_solo":  { "label": "ソロ", "...": "..." },
        "pvp_div":   { "label": "分艦隊(合計)", "...": "..." },
        "pvp_div2":  { "label": "2人分艦隊", "...": "..." },
        "pvp_div3":  { "label": "3人分艦隊", "...": "..." }
      }
    }
  ],
  "rankings": {
    "criteria": {
      "min_battles": 30, "shrink_k": 30.0, "overall_pr": 1861,
      "growth_rule": "50戦以上かつPRが総合PR未満、戦闘数×(総合PR-PR)の大きい順",
      "promising_rule": "20〜100戦かつPRが総合PR超、調整PR(k=30)の高い順"
    },
    "best":      [ { "ship_id": "9", "ship_name": "北風", "tier": 9,
                     "ship_type": "駆逐艦 (DD)", "ship_type_code": "Destroyer",
                     "ship_type_short": "DD", "nation": "日本",
                     "nation_code": "japan", "battles": 290,
                     "win_rate": 60.0, "pr": 2240, "adjusted_pr": 2203,
                     "avg_dmg": 60000, "growth_score": -109910 } ],
    "worst":     [ "同形式" ],
    "growth":    [ "同形式" ],
    "promising": [ "同形式" ],
    "overlap_note": "対象10隻未満のときの注意文（それ以外は空文字）"
  },
  "filter_options": { "ship_types": [], "tiers": [], "nations": [] }
}
```

- `rows` は戦闘数降順（同点は勝率降順）。艦種/Tier/国家/最低戦闘数の
  絞り込みはフロント側で行う。
- `exp_*` はサーバー平均（旧・期待値）。表示は現行版通り
  `exp_dmg` 整数、`exp_frags` 小数2桁、`exp_wr` 小数1桁に丸める。
  `*_ratio_pct` は達成率（100=サーバー平均）、`wr_diff_vs_server` は
  勝率−サーバー平均勝率（%ポイント、小数1桁）。
- `modes` はドリルダウンのソロ/分艦隊別成績。戦闘0のモードは `null`。
  ドリルダウンの見出し指標は選択モードの `rows` 行の値を使う。
- 調整PR =（戦闘数×PR＋k×総合PR）÷（戦闘数＋k）を四捨五入。
  行の `adjusted_pr` はクエリ `k` で計算済み。k を変える場合は再取得するか
  `battles`/`pr`/`overall_pr` から再計算する。
- ランキング判定（現行基準）:
  - 得意/苦手: `battles >= min_battles` の艦を調整PR順
    （得意: 調整PR・PR・勝率・戦闘数すべて降順／
     苦手: 調整PR・PR・勝率昇順、戦闘数降順）。
  - 伸びしろ: 50戦以上かつ PR < 総合PR、`growth_score`
    （= 戦闘数×(総合PR−PR)、四捨五入）降順、同点は戦闘数降順。
  - もっと乗る価値あり: 20〜100戦かつ PR > 総合PR、調整PR（k=30固定）・
    PR・戦闘数降順。こちらの `adjusted_pr` は常に k=30。
  - サーバーの `rankings` は艦種/Tier/国家フィルタ前の全艦艇に対する結果。
    チップ絞り込みを4リストにも効かせる場合は、上記基準で `rows` から
    フロント側再計算すること（必要な値は全て行に含まれる）。

## GET /api/player/ships.csv?nickname=名前&mode=pvp

艦艇別戦績CSV（UTF-8 BOM付き、現行版と同じ日本語列、ship_id除く）。
`Content-Disposition` に `wows_stats_{nickname}_{mode}_{region}.csv`。

## GET /api/player/history?nickname=名前&mode=pvp&refresh=0

履歴。スナップショットは対象プレイヤー/リージョンで絞る（総合ランダム戦基準、
`mode` は見出しKPI用）。デモではサンプル履歴を返す。

```json
{
  "...共通ヘッダ...": "...",
  "snapshot_count": 8,
  "latest_interval": {
    "from_at": "2026-12-13 21:00:00", "to_at": "2026-12-15 21:00:00",
    "battles": 51, "wins": 29, "win_rate": 56.86, "pr": 1609, "avg_dmg": 75000
  },
  "intervals": [ "連続スナップショット差分（古い順、同形式）" ],
  "intervals_recent20": [ "最新20区間（新しい順、表用）" ],
  "snapshots": [
    { "id": 1, "captured_at": "2026-11-11 21:00:00", "battles": 3655,
      "wins": 2031, "win_rate": 55.57, "avg_dmg": 74000, "surv_rate": 41.5,
      "frags": 4200, "survived_battles": 1517, "damage_dealt": 270000000,
      "xp": 5200000, "planes_killed": 8000 }
  ],
  "snapshot_intervals": [
    { "from_at": "...", "to_at": "...", "battles": 100, "wins": 55,
      "win_rate": 55.0, "avg_dmg": 74000 }
  ],
  "interval_ships": {
    "baseline_captured_at": "2026-12-15 21:00:00",
    "baseline_battles": 4250,
    "current_battles": 4302,
    "summary": { "battles": 52, "wins": 30, "win_rate": 57.69,
                 "avg_dmg": 83356, "pr": 1792 },
    "rows": [
      { "ship_id": "1", "ship_name": "大和", "tier": 10,
        "ship_type": "戦艦 (BB)", "ship_type_code": "Battleship",
        "ship_type_short": "BB", "battles": 10, "wins": 6, "win_rate": 60.0,
        "avg_dmg": 120000, "total_dmg": 1200000, "avg_frags": 1.10,
        "pr": 1900, "cumulative_pr": 1958, "pr_diff": -58 }
    ]
  },
  "notes": [ "空状態の案内文（現行版文言）。無ければ空配列" ]
}
```

- 区間PRは艦艇別差分から艦ごとに計算した戦闘数加重平均。
  艦艇別データが両端に揃わない区間は `pr: null`。
- `interval_ships` の基準は「現在戦闘数より前の直近の艦艇別スナップショット」
  （無ければ最新）。基準が無い場合は `baseline_*`/`summary` が `null`、`rows` 空。
- スナップショット0件でも200で上記形（空配列＋`notes`）を返す。

## POST /api/player/snapshot

リクエスト: `{ "nickname": "pawa_udon" }`（「履歴保存」ボタン相当、常に保存）

```json
{ "ok": true, "demo": false, "saved": true, "snapshot_id": 12,
  "message": "保存しました！（艦艇別データも保存済み）" }
```

デモ時は `ok: false, saved: false`。なお設定
`auto_save_snapshot_on_fetch` がONのときは、個人戦績取得時に
プレイヤーごと1日1回まで自動保存される（戦闘数が前回保存と同じなら保存しない。
終了時にも保存を試みる）。

## GET /api/xvm?refresh=0

XVM現在のマッチ。既存最小版と互換で、`auto_result` を追加し、
戦闘終了後は直前マッチを `status: "last_match"` で保持表示する。

```json
{
  "status": "live",
  "message": "戦闘中のマッチを表示中です。",
  "demo": false,
  "meta": { "map": "Hotspot", "match_group": "pvp",
            "date_time": "16.12.2026 15:00:00" },
  "ally": [ { "...XVM行（既存形式）...": "..." } ],
  "enemy": [ { "...XVM行...": "..." } ],
  "ally_avg_wr": 52.0, "enemy_avg_wr": 51.2,
  "ally_composition": "DD3 / CA3 / BB4 / CV1 / SS1 ｜ 平均PR 1,520",
  "enemy_composition": "...",
  "auto_result": {
    "state": "idle", "result": null, "message": "",
    "map": "Hotspot", "match_date_time": "16.12.2026 15:00:00"
  }
}
```

- `status`: `live`（戦闘中）/ `last_match`（戦闘終了後、直前マッチ保持）/
  `demo` / `no_match`（マッチなし・保持もなし）/ `no_app_id` / `error`。
  エラー時も200で返す（ポーリング前提）。
- XVM行は既存形式のまま: `ship_name`/`tier`/`ship_type`（略称）/
  `player_name`/`is_self`/`ship_wr`/`ship_pr`/`ship_dmg`/`ship_surv`/
  `ship_battles`/`ship_kd`/`ship_frags`/`overall_wr`/`overall_pr`/
  `avg_tier`/`overall_battles`/`overall_dmg`/`overall_kd`（値なしは `null`）。
- `auto_result.state`:
  - `idle`: 戦闘中など、自動記録の対象でない
  - `checking`: 戦闘終了、勝敗をAPIで確認中（サーバー側で20秒間隔・最大15分）
  - `recorded`: 自動記録済み（`result` は `win`/`loss`/`draw`）
  - `unresolvable`: 自動判定不可（手動記録を促す）
  - `timeout`: 15分確認できず（次戦開始時に自動判定）
  - `not_applicable`: ランダム戦以外・デモ等
  - `unavailable`: 自プレイヤーを特定できず確認できない
  `message` はそのまま画面表示できる文言（`last_match` 時の `message` と同じ）。
- 記録仕様（サーバー側で完結、フロントのポーリング不要）:
  - 両チーム平均勝率が取れた実マッチだけ記録。**ランダム戦のみ**
    （`match_group` 正規化後 `pvp`。Coop/作戦/ランク/クラン等は記録しない）。
  - 監視スレッドが `tempArenaInfo.json` の出現/消失を5秒間隔で見ており、
    フロントが開いていなくても記録と戦闘終了検知が進む。
  - 戦闘終了後はAPIの戦闘数・勝利数差分で勝敗を判定する
    （+1戦で勝敗確定、+2戦以上は判定不可として印付け、未反映は継続確認）。
    次戦開始時・個人戦績取得時にも同じ判定で保留分を解決する。
  - 重複防止は現行版と共通のDB一意キー
    （`region|match_datetime|map|match_group`）によるため、
    現行版と同時起動しても同一マッチは二重に記録されない。

## GET /api/xvm/history?limit=500&play_mode=all

XVM記録・統計。集計はランダム戦のみ（過去に混ざった他モードは除外し、
除外件数を返す）。`limit` は直近何件まで見るか（既定500、1〜5000）。
`play_mode` は `all`（総合＝全件、不明含む）/ `solo`（ソロのみ）/
`div2`（二人プラのみ）/ `div3`（三人プラのみ）。`div`（プラ合計）も互換で受ける。推移・有利不利・マップ別・
連勝連敗・時間帯のすべてに適用される（`edit_candidates` だけは
手動修正のためフィルタによらず全件の直近15件＋それより古い不明記録すべて）。
`exclude_unknown=1`（省略時は設定 `xvm_exclude_unknown`）のとき総合
（`play_mode=all`）から不明記録を除外する。ソロ/二人/三人表示には影響しない。
`summary.play_mode_counts` は除外前の実件数のままで、除外状態は
`summary.exclude_unknown` / `summary.unknown_excluded` で示す。
ソロ/プラ分類（DBの `play_mode`: `solo`/`div2`/`div3`/`''`=不明）は、
記録時点と勝敗解決時点の個人戦績内訳（pvp_solo/pvp_div2/pvp_div3
戦闘数）の増分がちょうど1区分 +1 のときに判定する。内訳未取得・
増分が一意でない場合・分類開始前の過去記録は不明のまま。

```json
{
  "region": "ASIA", "demo": false,
  "summary": {
    "recorded": 42,
    "ally_higher": 24, "ally_higher_pct": 57.1,
    "enemy_higher": 18, "enemy_higher_pct": 42.9,
    "equal": 0, "avg_diff": 0.74,
    "decided": 40, "wins": 23, "losses": 15, "draws": 2,
    "decided_win_rate": 60.5,
    "advantage":    { "battles": 23, "wins": 20, "losses": 3, "draws": 0,
                      "win_rate": 87.0, "label": "87.0% (20勝3敗)" },
    "disadvantage": { "battles": 17, "wins": 3, "losses": 12, "draws": 2,
                      "win_rate": 20.0, "label": "20.0% (3勝12敗)" },
    "unresolvable_count": 1,
    "excluded_count": 2,
    "excluded_by_group": { "ranked": 2 },
    "excluded_note": "ランダム戦以外の記録は集計から除外しています: ranked 2件",
    "rolling_window": 10,
    "play_mode": "all",
    "play_mode_counts": { "all": 42, "solo": 26, "div": 13, "div2": 7, "div3": 6, "unknown": 3 },
    "exclude_unknown": false, "unknown_excluded": 0
  },
  "matches": [
    { "index": 1, "id": 1, "captured_at": "2026-12-02 21:00:00",
      "match_datetime": "02.12.2026 21:00:00", "map_name": "Hotspot",
      "match_group": "pvp", "ally_avg_wr": 53.2, "enemy_avg_wr": 51.8,
      "diff_wr": 1.4, "rolling_avg_diff": 1.4,
      "result": "win", "result_label": "勝利", "result_source": "api_diff",
      "player_account_id": 2018520280,
      "play_mode": "solo", "play_mode_label": "ソロ" }
  ],
  "recent": [ "matchesの最新20件（新しい順）" ],
  "edit_candidates": [ "全件の最新15件＋それより古い不明記録すべて（新しい順、手動修正UI用、フィルタ非適用）" ],
  "map_stats": [
    { "map_name": "Hotspot", "battles": 8, "wins": 5, "losses": 3,
      "draws": 0, "win_rate": 62.5 }
  ],
  "streaks": {
    "decided": 40, "current_type": "win", "current_len": 1,
    "current_label": "1 連勝中", "longest_win": 2, "longest_loss": 2
  },
  "hourly": [
    { "label": "0〜1時", "hour_from": 0, "hour_to": 1, "battles": 3,
      "wins": 2, "losses": 1, "draws": 0, "win_rate": 66.7 }
  ],
  "weekday": [
    { "label": "月曜", "weekday": 0, "battles": 5,
      "wins": 3, "losses": 2, "draws": 0, "win_rate": 60.0 }
  ],
  "player_r": {
    "total_records": 1008, "unique_accounts": 940, "computed_accounts": 900,
    "mean_r": 0.62, "median_r": 0.64, "mean_r_weighted": 0.65,
    "histogram": [ { "label": "-1.0", "lo": -1.0, "hi": -0.9, "count": 0 } ],
    "self_r": 0.72, "self_r_weighted": 0.75, "self_percentile": 68.5,
    "diff_decided": 40,
    "diff_bands": [ { "label": "0〜+0.05", "battles": 9, "wins": 5,
                      "losses": 4, "win_rate": 55.6 } ],
    "diff_sign": [ { "label": "味方rが高い（差>0）", "battles": 21,
                     "wins": 12, "losses": 9, "win_rate": 57.1 } ],
    "r_bands": [ { "label": "0.50〜0.70", "count": 400,
                   "avg_overall_wr": 50.8, "avg_overall_pr": 1180 } ]
  }
}
```

- `matches` は古い順（推移グラフ用）。`rolling_avg_diff` は移動平均
  （記録5件以上のとき直近最大10戦、それ以外 `null`。`rolling_window` が窓幅）。
- `result` は `win`/`loss`/`draw`/`""`（未確定）。`result_label` は
  勝利/敗北/引分/未確定/要手動記録。
- `map_stats` は戦闘数降順（同点はマップ名順）。勝率は引分を除く。
  グラフの最低戦闘数フィルタはフロント側で行う。
- `hourly` は2時間×12区分を常に全て返す。時刻は記録時のPCローカル時刻
  （`captured_at`）そのまま。戦闘0の区分は `win_rate: null`。
- `weekday` は月曜〜日曜の7区分を常に全て返す（`weekday` 0=月曜）。
  曜日も記録時のPCローカル時刻基準。
- `weekday_hour` は曜日7行×2時間帯12区分のマトリクス（各行 `cells`）。
- `player_r` には回帰直線（勝率 = 傾き×PR + y切片）の集計も含む:
  `regression_count` / `mean_slope` / `median_slope` / `mean_intercept` /
  `median_intercept` / `mean_x_intercept` / `median_x_intercept` と
  自分の `self_slope` / `self_intercept` / `self_x_intercept`。
  傾き・切片は `xvm_player_r.corr_slope` 等に記録され、記録開始前の行はNULL。
- `streaks.current_type` は `win`/`loss`/`""`（引分直後・記録なし）。
  未確定記録は除外し、引分で連勝/連敗は途切れる。
- 記録0件でも200で上記形（空配列・`null` 集計）を返す。
- `player_r` はマッチングした全ユーザーの勝率×PR相関係数rの収集集計。
  rはランダム戦10戦以上の艦艇を対象にしたPearson相関（通常/戦闘数加重）で、
  XVM記録時に `xvm_player_r` テーブルへ全員分（非公開・計算不能は `corr_r` NULL）
  と `xvm_matches.ally_avg_r` / `enemy_avg_r`（加重版も）へ保存される。
  分布・平均・中央値・`r_bands`・`self_percentile` はユニークaccountごとの
  最新記録が母集団（`self_r` は最新の自艦記録、`self_percentile` は下から何%か）。
  `histogram` は -1.0〜1.0 の0.1刻み20帯。`diff_bands` / `diff_sign` は
  味方平均r−敵平均rの差と実勝率で、`play_mode` フィルタ適用後の
  勝敗確定マッチから集計する（引分除く）。データ0件でも空集計で返す。

## POST /api/xvm/history/result

勝敗の手動記録/修正。リクエスト: `{ "match_id": 12, "result": "win" }`
（`result` は `win`/`loss`/`draw`/`""`。`""` は未確定に戻す）

```json
{ "ok": true, "demo": false, "match_id": 12, "result": "win",
  "result_label": "勝利", "message": "勝敗を「勝利」に記録しました。" }
```

対象がランダム戦記録に無い場合は404。デモ時は保存せず `ok: false`。

## POST /api/xvm/history/{match_id}/play_mode

ソロ/プラ区分の手動分類/修正。リクエスト: `{ "play_mode": "div2" }`
（`play_mode` は `solo`/`div2`/`div3`/`""`。`""` は不明に戻す）

```json
{ "ok": true, "demo": false, "match_id": 12, "play_mode": "div2",
  "play_mode_label": "プラ（2人）", "message": "区分を「プラ（2人）」に記録しました。" }
```

対象がランダム戦記録に無い場合は404。デモ時は保存せず `ok: false`。
手動分類した区分は、後の勝敗自動判定でも上書きされない。

## GET /api/replays

リプレイ一覧（最新500件スキャン、表示用に最新100件）＋ wows-toolkit 情報。

```json
{
  "demo": false,
  "replays_dir": "C:\\Games\\World_of_Warships_ASIA\\replays",
  "dir_exists": true,
  "total_scanned": 320,
  "shown_count": 100,
  "rows": [
    { "file_path": "C:\\Games\\...\\replays\\20261216_153000_x.wowsreplay",
      "file_name": "20261216_153000_x.wowsreplay",
      "date_time": "16.12.2026 15:30:00", "map_name": "Hotspot",
      "match_group": "pvp", "player_name": "pawa_udon",
      "ship_name": "大和", "tier": 10, "ship_type": "BB",
      "player_vehicle": "Yamato", "duration": 800 }
  ],
  "toolkit": {
    "path": "C:\\tools\\wows-toolkit\\wows_toolkit.exe",
    "configured_path": "",
    "exists": true
  },
  "message": ""
}
```

- `rows` は新しい順。艦名/Tier/艦種は艦艇辞書（取得済み個人戦績のもの、
  無ければローカルキャッシュ）で解決し、解決できない場合は
  `ship_name` が内部名、`tier: 0`、`ship_type: "-"`。
- `toolkit.path` は設定値が実在すればそれ、無ければ自動検出結果
  （旧 `minimap_renderer_path` の同フォルダ → replays近傍 →
  LOCALAPPDATA/Program Files等 → Downloads/Desktop）。
  見つからなければ設定値（空文字含む）で `exists: false`。
  パスの保存は `PUT /api/settings` の `wows_toolkit_path` で行う。
- フォルダが無い/空でも200で返し、`message` に案内文が入る。

## POST /api/replays/share

行共有。リクエスト: `{ "file_path": "GET /api/replays の rows[].file_path" }`

```json
{ "ok": true, "demo": false, "kind": "copied",
  "message": "クリップボードにコピーしました。Discord等に貼り付けできます。",
  "file_path": "C:\\Games\\...\\replays\\20261216_153000_x.wowsreplay" }
```

- `kind`: `copied`（クリップボードへファイルコピー成功）/
  `explorer`（コピー失敗、エクスプローラーで選択表示にフォールバック）/
  `path`（どちらも不可、メッセージにパス含む）。`ok` は `kind != "path"`。
- 実装は現行版と同じ PowerShell `-STA` + `SetFileDropList`
  （パスは環境変数経由で渡し、コマンド文字列に埋め込まない）。
- 検証: 一覧スキャン結果に載ったパスで、replaysフォルダ直下の
  `.wowsreplay` のみ許可。それ以外は400（任意パス操作の防止）。

## POST /api/replays/toolkit/launch

wows-toolkit 起動。リクエストボディ不要（パスは受け取らない。
設定/自動検出の `wows_toolkit.exe` のみ起動する）。

```json
{ "ok": true, "demo": false,
  "path": "C:\\tools\\wows-toolkit\\wows_toolkit.exe",
  "message": "wows-toolkitを起動しました。" }
```

見つからない・ファイル名が `wows_toolkit.exe` でない・起動失敗時は
200で `ok: false` と理由メッセージ。

## POST /api/shutdown

サーバー終了。リクエストボディ不要。

```json
{ "ok": true, "message": "サーバーを終了します。", "shutdown_in_seconds": 1.0 }
```

- **応答を返してから約1秒後**に終了処理が走る。フロントは応答受信後に
  「終了しました」表示へ切り替えてよい（応答前にプロセスが死ぬことはない）。
  万一応答が取れなくても終了扱いにしてよい（既存フロントの挙動通り）。
- 終了処理: 自動スナップショット保存（設定ON時）→ 専用ウィンドウを閉じる →
  サーバープロセス終了（`os._exit(0)`）。
- 専用ウィンドウを閉じる仕組み: プロセス名が
  `msedge.exe`/`chrome.exe`/`brave.exe` で、コマンドラインに専用プロファイル
  識別子 `browser-profile-v2-` を含むプロセスだけを終了する。
  通常ブラウザと現行版の窓（`browser-profile-{kind}`）は対象にしない。
  以前は `--window-name=WoWsDashboardV2` も条件にしていたが、Chromiumの
  実プロセスのコマンドラインに残らない場合があり窓が閉じない原因になり得た
  ため、プロファイル識別子のみの条件に変更した。
- 二重に呼ばれても終了処理は1回だけスケジュールされる。

## その他

- `GET /` 以下は `frontend/dist` の静的配信（SPAフォールバック）。
  distが無い場合はAPI一覧JSONを返す。`/api/` 配下の未知パスは404。
- DB・設定は現行版と共有（`%LOCALAPPDATA%\WoWsDashboard`）。
  v2が書くのは XVM記録・直前マッチ状態・スナップショットで、
  スキーマは現行版と同一（`db.py` 共通）。
