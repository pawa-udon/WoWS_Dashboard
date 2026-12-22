# WoWs ダッシュボード v2 フロントエンド

Vite + Svelte 5 + TypeScript。最小版（XVM＋個人戦績「総合」）。

## ビルド

```sh
npm install
npm run build   # dist/ が生成される
```

`dist/` は成果物に含める想定（利用側は Node 不要。FastAPI が dist を配信する）。
アセット・API とも相対パスなので、配信パスに依存しない。

## 開発

```sh
npm run dev     # /api は 127.0.0.1:8000 へプロキシ
npm run check   # svelte-check による型チェック
```

## API契約

同一オリジン、相対パスで fetch する。

- `GET api/settings` / `PUT api/settings`（部分更新）
- `GET api/search?q=`
- `GET api/player?nickname=&mode=pvp&refresh=0`
- `GET api/xvm?refresh=0`
- `POST api/shutdown`

UI設定（表示レイアウト・パネル方向と比率・XVM列の表示、順序、グループ・自動更新・タブ・表示モード・色分け基準・XVM自動縮小）は
localStorage（キー `wows-dashboard-v2-ui`）に保存する。列はドラッグ＆ドロップまたは上下ボタンで並べ替えられる。
「設定」ポップオーバーは基本・戦闘力・色の基準・色コードのタブに分かれ、設定ボタンの再クリックまたは Esc で閉じる。
「ウィンドウを閉じたらサーバーも終了する」の既定値はOFF。Windowsではサーバーが通知領域に常駐し、メニューから画面再表示または終了ができる。「終了」ボタンも常にサーバーを終了する。以前に保存した設定値は保持される。
両方表示の初期配置はXVMを全幅で上に、個人戦績をその下に置き、画面全体をスクロールする。
「UI設定」から左右配置とXVM幅を変更でき、XVM文字サイズは settings に保存する。
左右配置の初期比率は `settings.xvm_height_ratio`（0〜1 または %）を使う。
XVMのみの表示では味方・敵の表を縦に並べ、既定の自動調整は各表の幅に合わせて文字と余白を縮小する。
勝率・PRの各評価帯には、6桁の16進数カラーコードを指定できる（PRは背景色、文字色は自動）。
