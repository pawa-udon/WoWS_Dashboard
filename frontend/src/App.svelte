<script lang="ts">
  import { onMount, setContext } from 'svelte';
  import CustomizePage from './components/CustomizePage.svelte';
  import PlayerPanel from './components/PlayerPanel.svelte';
  import Toolbar from './components/Toolbar.svelte';
  import XvmPanel from './components/XvmPanel.svelte';
  import {
    getHealth,
    getPlayer,
    getSettings,
    getXvm,
    putSettings,
    shutdownServer,
    shutdownServerOnPageExit,
  } from './lib/api';
  import {
    defaultColumnGroups,
    defaultColumnVisibility,
    normalizeColumnOrder,
    normalizeColumnGroups,
    normalizeColumnVisibility,
    type ColumnGroups,
    type ColumnVisibility,
    type XvmColumnKey,
  } from './lib/columns';
  import { DEFAULT_COMBAT_POWER, normalizeCombatPower } from './lib/combatPower';
  import {
    COLOR_THRESHOLD_CONTEXT,
    DEFAULT_COLOR_THRESHOLDS,
    normalizeColorThresholds,
    type ColorThresholds,
  } from './lib/format';
  import type {
    LayoutMode,
    PanelOrientation,
    PlayerData,
    PlayerPage,
    Settings,
    XvmData,
  } from './lib/types';

  const STORAGE_KEY = 'wows-dashboard-v2-ui';

  interface PersistedUi {
    layoutVersion?: number;
    layout?: LayoutMode;
    orientation?: PanelOrientation;
    ratio?: number;
    autoRefresh?: boolean;
    autoFitXvm?: boolean;
    xvmTab?: 'match' | 'records';
    playerPage?: PlayerPage;
    playerMode?: string;
    columnOrder?: XvmColumnKey[];
    columnGroups?: ColumnGroups;
    visibility?: ColumnVisibility;
    colorThresholds?: ColorThresholds;
  }

  function loadPersisted(): PersistedUi {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return {};
      const parsed: unknown = JSON.parse(raw);
      return typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)
        ? (parsed as PersistedUi)
        : {};
    } catch {
      return {};
    }
  }

  const persisted = loadPersisted();
  const initialLayout: LayoutMode =
    persisted.layoutVersion === 3 &&
    (persisted.layout === 'xvm' || persisted.layout === 'player')
      ? persisted.layout
      : persisted.layout === 'xvm'
        ? 'xvm'
        : 'split';
  const initialOrientation: PanelOrientation =
    persisted.layoutVersion === 3 && persisted.orientation === 'horizontal'
      ? 'horizontal'
      : 'vertical';
  const colorSettings = $state({
    current: normalizeColorThresholds(persisted.colorThresholds),
  });
  setContext(COLOR_THRESHOLD_CONTEXT, colorSettings);

  const defaultSettings: Settings = {
    application_id: '',
    region: 'ASIA',
    replays_dir: '',
    demo_mode: false,
    xvm_font_size: 13,
    xvm_height_ratio: 0.55,
    last_nickname: '',
    auto_save_snapshot_on_fetch: false,
    shutdown_server_on_close: false,
    wows_toolkit_path: '',
    xvm_exclude_unknown: false,
    favorite_players: [],
    combat_power: { ...DEFAULT_COMBAT_POWER },
  };

  let settings = $state<Settings>({ ...defaultSettings });
  let layout = $state<LayoutMode>(initialLayout);
  let orientation = $state<PanelOrientation>(initialOrientation);
  let ratio = $state(normalizeRatio(persisted.ratio));
  let ratioFromLocal = typeof persisted.ratio === 'number' && Number.isFinite(persisted.ratio);
  let autoRefresh = $state(persisted.autoRefresh ?? true);
  let autoFitXvm = $state(persisted.autoFitXvm ?? true);
  let xvmTab = $state<'match' | 'records'>(persisted.xvmTab ?? 'match');
  let playerPage = $state<PlayerPage>(persisted.playerPage ?? 'overview');
  let playerMode = $state(persisted.playerMode ?? 'pvp');
  let visibility = $state<ColumnVisibility>(normalizeColumnVisibility(persisted.visibility));
  let columnOrder = $state<XvmColumnKey[]>(normalizeColumnOrder(persisted.columnOrder));
  let columnGroups = $state<ColumnGroups>(normalizeColumnGroups(persisted.columnGroups));
  let fontSize = $state(13);
  let customizing = $state(false);

  let xvmData = $state<XvmData | null>(null);
  let xvmLoading = $state(false);
  let xvmError = $state('');

  let playerData = $state<PlayerData | null>(null);
  let playerLoading = $state(false);
  let playerError = $state('');
  let currentNickname = $state('');

  let shutdownDone = $state(false);
  // 画面隅のバージョン表示（/api/health）
  let versionLabel = $state('');
  // 「再取得」押下の通知。各ページはこれを見て refresh=1 で取り直す
  let playerRefreshNonce = $state(0);

  // UI状態をlocalStorageへ保存（再起動後も維持）
  $effect(() => {
    const ui: PersistedUi = {
      layoutVersion: 3,
      layout,
      orientation,
      ratio,
      autoRefresh,
      autoFitXvm,
      xvmTab,
      playerPage,
      playerMode,
      columnOrder,
      columnGroups,
      visibility,
      colorThresholds: colorSettings.current,
    };
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(ui));
    } catch {
      /* 保存できなくても動作は継続 */
    }
  });

  // 自動更新: ONの間 3秒ポーリング（個人戦績のみ／カスタマイズ表示中は止める）
  $effect(() => {
    if (!autoRefresh || layout === 'player' || shutdownDone || customizing) return;
    const timer = setInterval(() => {
      void fetchXvm(false, true);
    }, 3000);
    return () => clearInterval(timer);
  });

  let xvmFetching = false;
  async function fetchXvm(refresh: boolean, silent = false) {
    if (xvmFetching) return;
    xvmFetching = true;
    // 自動更新（silent）では読込中表示を出さない。ボタンがちらつくのを防ぐ
    const showLoading = !silent || !xvmData;
    if (showLoading) xvmLoading = true;
    try {
      xvmData = await getXvm(refresh);
      xvmError = '';
    } catch (err) {
      // ポーリング中の一時的な失敗で表示中のマッチを消さない
      if (!xvmData) {
        xvmError = err instanceof Error ? err.message : 'XVMデータの取得に失敗しました';
      }
    } finally {
      xvmFetching = false;
      if (showLoading) xvmLoading = false;
    }
  }

  /** デモモードで名前未指定のときはデモ用プレイヤー名を使う（空だとAPIが400を返す） */
  function effectiveNickname(): string {
    return currentNickname || (settings.demo_mode ? 'Admiral_Demo' : '');
  }

  let playerRequestSeq = 0;
  async function fetchPlayer(nickname: string, refresh: boolean) {
    const seq = ++playerRequestSeq;
    playerLoading = true;
    playerError = '';
    try {
      const data = await getPlayer(nickname, playerMode, refresh);
      if (seq !== playerRequestSeq) return;
      playerData = data;
      if (data.nickname) currentNickname = data.nickname;
    } catch (err) {
      if (seq !== playerRequestSeq) return;
      playerError = err instanceof Error ? err.message : '個人戦績の取得に失敗しました';
    } finally {
      if (seq === playerRequestSeq) playerLoading = false;
    }
  }

  function selectPlayer(nickname: string) {
    currentNickname = nickname;
    playerPage = 'overview';
    if (layout === 'xvm') layout = 'split';
    void fetchPlayer(nickname, false);
  }

  function changePlayerMode(mode: string) {
    playerMode = mode;
    if (currentNickname || settings.demo_mode) {
      void fetchPlayer(effectiveNickname(), false);
    }
  }

  /** お気に入りの保存。再取得は走らせず、設定だけ更新する */
  async function saveFavorites(favorites: string[]) {
    settings = { ...settings, favorite_players: favorites };
    try {
      const updated = await putSettings({ favorite_players: favorites });
      settings = { ...defaultSettings, ...updated, combat_power: normalizeCombatPower(updated.combat_power) };
    } catch {
      /* 保存できなくても画面上の表示は維持する */
    }
  }

  async function saveSettings(partial: Partial<Settings>) {
    const prev = settings;
    const updated = await putSettings(partial);
    settings = { ...defaultSettings, ...updated, combat_power: normalizeCombatPower(updated.combat_power) };
    // デモ切替・リージョン変更時は表示を追随させる
    void fetchXvm(true);
    if (
      prev.demo_mode !== settings.demo_mode ||
      prev.region !== settings.region ||
      prev.application_id !== settings.application_id
    ) {
      if (settings.demo_mode || currentNickname) {
        void fetchPlayer(effectiveNickname(), true);
      } else {
        playerData = null;
      }
    }
  }

  let fontSaveTimer: ReturnType<typeof setTimeout> | undefined;
  function changeFontSize(size: number) {
    fontSize = size;
    clearTimeout(fontSaveTimer);
    fontSaveTimer = setTimeout(() => {
      putSettings({ xvm_font_size: size })
        .then((updated) => {
          settings = { ...settings, xvm_font_size: updated.xvm_font_size ?? size };
        })
        .catch(() => {
          /* 保存失敗時も表示は維持 */
        });
    }, 400);
  }

  async function shutdown() {
    try {
      // 応答が返ってから約1秒後にサーバー側で専用ウィンドウを閉じて終了する（契約通り）
      await shutdownServer();
    } catch {
      /* 応答が取れなくても終了扱いにする */
    }
    shutdownDone = true;
    // 専用ウィンドウが自動で閉じなかった場合の保険（閉じられなければ案内表示が残る）
    setTimeout(() => {
      try {
        window.close();
      } catch {
        /* 閉じられなくても案内表示で対応 */
      }
    }, 1500);
  }

  function reloadPlayer() {
    playerRefreshNonce += 1;
    if (effectiveNickname()) {
      void fetchPlayer(effectiveNickname(), true);
    }
  }

  function formatVersionLabel(version: string, builtAt?: string): string {
    if (!builtAt) return version;
    const m = builtAt.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
    if (!m) return `${version} ・ ${builtAt}`;
    return `${version} ・ ビルド ${m[1]}/${m[2]}/${m[3]} ${m[4]}:${m[5]}`;
  }

  function resetCustomization() {
    layout = 'split';
    orientation = 'vertical';
    changeRatio(55);
    autoFitXvm = true;
    visibility = defaultColumnVisibility();
    columnOrder = normalizeColumnOrder(null);
    columnGroups = defaultColumnGroups();
    changeColorThresholds(DEFAULT_COLOR_THRESHOLDS);
  }

  function clampRatio(value: number): number {
    return Math.min(85, Math.max(15, value));
  }

  function normalizeRatio(value: unknown): number {
    if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return 55;
    return clampRatio(value <= 1 ? value * 100 : value);
  }

  function changeRatio(value: number) {
    ratio = clampRatio(value);
    ratioFromLocal = true;
  }

  function changeColorThresholds(value: ColorThresholds) {
    colorSettings.current = normalizeColorThresholds(value);
  }

  onMount(async () => {
    // バージョン表示（失敗しても本体には影響させない）
    getHealth()
      .then((health) => {
        versionLabel = formatVersionLabel(
          health.build?.version ?? health.version,
          health.built_at ?? health.build?.built_at,
        );
      })
      .catch(() => {
        /* 表示なし */
      });
    try {
      const loaded = await getSettings();
      settings = { ...defaultSettings, ...loaded, combat_power: normalizeCombatPower(loaded.combat_power) };
      if (settings.xvm_font_size) {
        fontSize = Math.min(16, Math.max(11, settings.xvm_font_size));
      }
      if (!ratioFromLocal) {
        ratio = normalizeRatio(settings.xvm_height_ratio);
      }
      currentNickname = settings.last_nickname ?? '';
    } catch {
      xvmError = '設定を取得できませんでした。サーバーが起動しているか確認してください。';
    }
    void fetchXvm(false);
    if (settings.demo_mode || currentNickname) {
      void fetchPlayer(effectiveNickname(), false);
    }
  });
</script>

<svelte:window
  onpagehide={() => shutdownServerOnPageExit(settings.shutdown_server_on_close)}
/>

<div class="app">
  <Toolbar
    {layout}
    {orientation}
    {ratio}
    {customizing}
    colorThresholds={colorSettings.current}
    {settings}
    {versionLabel}
    onLayoutChange={(l) => (layout = l)}
    onRatioChange={changeRatio}
    onColorThresholdsChange={changeColorThresholds}
    onCustomizeToggle={() => (customizing = !customizing)}
    onSaveSettings={saveSettings}
    onShutdown={shutdown}
  />

  {#if shutdownDone}
    <div class="shutdown-overlay">
      <div class="notice shutdown-notice">
        <p class="shutdown-title">サーバーを終了しました。</p>
        <p>
          専用ウィンドウは自動で閉じます。閉じなかった場合は、この窓を閉じてください。再開するにはアプリをもう一度起動してください。
        </p>
      </div>
    </div>
  {:else if customizing}
    <main class="customize-main">
      <CustomizePage
        {layout}
        {orientation}
        {ratio}
        {visibility}
        {columnOrder}
        {columnGroups}
        onLayoutChange={(value) => (layout = value)}
        onOrientationChange={(value) => (orientation = value)}
        onRatioChange={changeRatio}
        onVisibilityChange={(value) => (visibility = value)}
        onColumnOrderChange={(value) => (columnOrder = normalizeColumnOrder(value))}
        onColumnGroupChange={(key, group) =>
          (columnGroups = { ...columnGroups, [key]: group })}
        onReset={resetCustomization}
      />
    </main>
  {:else}
    <main
      class="split-container"
      class:horizontal-layout={layout === 'split' && orientation === 'horizontal'}
      style={`--xvm-share:${ratio}%`}
    >
      {#if layout !== 'player'}
        <div class="pane xvm-pane">
          <XvmPanel
            data={xvmData}
            loading={xvmLoading}
            error={xvmError}
            {autoRefresh}
            autoFitXvm={autoFitXvm}
            {layout}
            tab={xvmTab}
            {visibility}
            {columnOrder}
            {columnGroups}
            {fontSize}
            combatPower={settings.combat_power}
            onAutoRefreshChange={(on) => (autoRefresh = on)}
            onAutoFitChange={(on) => (autoFitXvm = on)}
            onTabChange={(t) => (xvmTab = t)}
            onReload={() => void fetchXvm(true)}
            onVisibilityChange={(vis) => (visibility = vis)}
            onFontSizeChange={changeFontSize}
            onPlayerClick={selectPlayer}
          />
        </div>
      {/if}

      {#if layout !== 'xvm'}
        <div class="pane player-pane">
          {#if playerLoading}
            <div class="player-loading-overlay" role="status" aria-label="個人戦績を取得中">
              <div class="loading-spinner"></div>
              <div>個人戦績を取得中…</div>
            </div>
          {/if}
          <PlayerPanel
            data={playerData}
            loading={playerLoading}
            error={playerError}
            nickname={currentNickname}
            fetchNickname={effectiveNickname()}
            region={settings.region}
            mode={playerMode}
            page={playerPage}
            demoMode={settings.demo_mode}
            refreshNonce={playerRefreshNonce}
            onModeChange={changePlayerMode}
            onPageChange={(p) => (playerPage = p)}
            onReload={reloadPlayer}
            onPlayerSelect={selectPlayer}
            favorites={settings.favorite_players}
            onFavoritesChange={saveFavorites}
          />
        </div>
      {/if}
    </main>
  {/if}
</div>

<style>
  .app {
    display: flex;
    flex-direction: column;
    min-height: 100vh;
  }

  .split-container {
    flex: 1 0 auto;
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 10px 12px 24px;
  }

  .split-container.horizontal-layout {
    display: grid;
    grid-template-columns:
      minmax(0, var(--xvm-share, 55%))
      minmax(0, calc(100% - var(--xvm-share, 55%) - 12px));
    align-items: start;
  }

  .pane {
    min-width: 0;
    overflow: visible;
    container-type: inline-size;
    container-name: dashboard-pane;
  }

  .player-pane {
    position: relative;
  }

  .customize-main {
    flex: 1 0 auto;
    min-width: 0;
  }

  /* プレイヤー切替時の取得中表示。下画面だけ暗くして操作を受け付けない */
  .player-loading-overlay {
    position: absolute;
    inset: 0;
    z-index: 60;
    background: rgba(5, 9, 13, 0.78);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 16px;
    color: var(--ink);
    font-size: 15px;
    letter-spacing: 0.06em;
  }

  .loading-spinner {
    width: 42px;
    height: 42px;
    border-radius: 50%;
    border: 4px solid var(--steel-line);
    border-top-color: var(--brass);
    animation: loading-spin 0.8s linear infinite;
  }

  @keyframes loading-spin {
    to {
      transform: rotate(360deg);
    }
  }

  @media (max-width: 1000px) {
    .split-container.horizontal-layout {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  .shutdown-overlay {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
  }

  .shutdown-notice {
    max-width: 520px;
    text-align: center;
  }

  .shutdown-notice p {
    margin: 4px 0;
  }

  .shutdown-title {
    font-size: 17px;
    font-weight: 700;
  }
</style>
