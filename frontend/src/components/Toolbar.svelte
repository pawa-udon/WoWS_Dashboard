<script lang="ts">
  import type {
    CombatPowerSettings,
    LayoutMode,
    PanelOrientation,
    Settings,
  } from '../lib/types';
  import { DEFAULT_COMBAT_POWER, normalizeCombatPower } from '../lib/combatPower';
  import {
    DEFAULT_COLOR_THRESHOLDS,
    PR_BAND_LABELS,
    PR_THRESHOLD_LABELS,
    WR_BAND_LABELS,
    WR_THRESHOLD_LABELS,
    normalizeColorThresholds,
    type ColorThresholds,
  } from '../lib/format';

  interface Props {
    layout: LayoutMode;
    orientation: PanelOrientation;
    ratio: number;
    customizing: boolean;
    settings: Settings;
    colorThresholds: ColorThresholds;
    /** 画面隅の小さなバージョン表示（/api/health 由来） */
    versionLabel: string;
    onLayoutChange: (layout: LayoutMode) => void;
    onRatioChange: (ratio: number) => void;
    onColorThresholdsChange: (thresholds: ColorThresholds) => void;
    onCustomizeToggle: () => void;
    onSaveSettings: (partial: Partial<Settings>) => Promise<void>;
    onShutdown: () => Promise<void>;
  }
  type SettingsTab = 'general' | 'power' | 'thresholds' | 'colors';
  let {
    layout,
    orientation,
    ratio,
    customizing,
    settings,
    colorThresholds,
    versionLabel,
    onLayoutChange,
    onRatioChange,
    onColorThresholdsChange,
    onCustomizeToggle,
    onSaveSettings,
    onShutdown,
  }: Props = $props();

  let openPopover = $state<'settings' | null>(null);
  let settingsTab = $state<SettingsTab>('general');
  // 設定フォーム（開いた時点の設定をコピーして編集）
  let formAppId = $state('');
  let formRegion = $state('ASIA');
  let formReplaysDir = $state('');
  let formToolkitPath = $state('');
  let formDemo = $state(false);
  let formAutoSave = $state(false);
  let formShutdownServerOnClose = $state(false);
  let formPower = $state<CombatPowerSettings>({ ...DEFAULT_COMBAT_POWER });
  let formColorThresholds = $state<ColorThresholds>(normalizeColorThresholds(DEFAULT_COLOR_THRESHOLDS));
  let saving = $state(false);
  let saveError = $state('');
  let savedNote = $state('');
  let colorSavedNote = $state('');
  let confirmShutdown = $state(false);
  let shuttingDown = $state(false);

  const layouts: { key: LayoutMode; label: string }[] = [
    { key: 'split', label: 'XVM＋個人戦績' },
    { key: 'xvm', label: 'XVMのみ' },
    { key: 'player', label: '個人戦績のみ' },
  ];

  const ratioPresets: { label: string; ratio: number }[] = [
    { label: 'XVM 70%', ratio: 70 },
    { label: '均等 50%', ratio: 50 },
    { label: '個人戦績 70%', ratio: 30 },
  ];

  function togglePopover(name: 'settings') {
    if (openPopover === name) {
      openPopover = null;
      return;
    }
    openPopover = name;
    settingsTab = 'general';
    confirmShutdown = false;
    savedNote = '';
    colorSavedNote = '';
    saveError = '';
    if (name === 'settings') {
      formAppId = settings.application_id ?? '';
      formRegion = settings.region || 'ASIA';
      formReplaysDir = settings.replays_dir ?? '';
      formToolkitPath = settings.wows_toolkit_path ?? '';
      formDemo = settings.demo_mode ?? false;
      formAutoSave = settings.auto_save_snapshot_on_fetch ?? false;
      formShutdownServerOnClose = settings.shutdown_server_on_close ?? false;
      formPower = normalizeCombatPower(settings.combat_power);
      formColorThresholds = normalizeColorThresholds(colorThresholds);
    }
  }

  function onWindowKeydown(e: KeyboardEvent) {
    if (e.key !== 'Escape') return;
    // 終了確認中はまず確認だけを取り消す（ポップオーバーごと消えて分からなくならないように）
    if (confirmShutdown && !shuttingDown) {
      confirmShutdown = false;
    } else if (!shuttingDown) {
      openPopover = null;
    }
  }

  async function saveSettings() {
    if (saving) return;
    saving = true;
    saveError = '';
    savedNote = '';
    try {
      await onSaveSettings({
        application_id: formAppId.trim(),
        region: formRegion,
        replays_dir: formReplaysDir.trim(),
        wows_toolkit_path: formToolkitPath.trim(),
        demo_mode: formDemo,
        auto_save_snapshot_on_fetch: formAutoSave,
        shutdown_server_on_close: formShutdownServerOnClose,
        combat_power: normalizeCombatPower(formPower),
      });
      savedNote = '保存しました';
    } catch (err) {
      saveError = err instanceof Error ? err.message : '保存に失敗しました';
    } finally {
      saving = false;
    }
  }

  function saveColorThresholds() {
    formColorThresholds = normalizeColorThresholds(formColorThresholds);
    onColorThresholdsChange(formColorThresholds);
    colorSavedNote = '色分け基準を保存しました';
  }

  async function doShutdown() {
    if (shuttingDown) return;
    shuttingDown = true;
    try {
      await onShutdown();
    } finally {
      shuttingDown = false;
      confirmShutdown = false;
      openPopover = null;
    }
  }
</script>

<svelte:window onkeydown={onWindowKeydown} />

<header class="toolbar">
  <span class="app-title">WoWs ダッシュボード</span>

  <button
    type="button"
    class="btn"
    class:btn-primary={customizing}
    aria-pressed={customizing}
    onclick={onCustomizeToggle}
  >
    {customizing ? 'ダッシュボード' : 'UI設定'}
  </button>

  {#if !customizing}
    <div class="seg" role="group" aria-label="レイアウト切替">
      {#each layouts as l (l.key)}
        <button class:active={layout === l.key} onclick={() => onLayoutChange(l.key)}>{l.label}</button>
      {/each}
    </div>
  {/if}

  {#if !customizing && layout === 'split' && orientation === 'horizontal'}
    <div class="seg presets" role="group" aria-label="XVMと個人戦績の幅比率">
      {#each ratioPresets as preset (preset.ratio)}
        <button
          class:active={Math.round(ratio) === preset.ratio}
          onclick={() => onRatioChange(preset.ratio)}
        >{preset.label}</button>
      {/each}
    </div>
  {/if}

  <div class="popover-root">
    <button
      class="btn"
      class:btn-primary={openPopover === 'settings'}
      onclick={() => togglePopover('settings')}
    >
      設定
    </button>
    {#if openPopover === 'settings'}
      <div class="popover settings-popover">
        <div class="popover-title">設定</div>
        <div class="settings-tabs" role="tablist" aria-label="設定カテゴリ">
          <button
            type="button"
            role="tab"
            id="settings-tab-general"
            aria-selected={settingsTab === 'general'}
            aria-controls="settings-panel"
            onclick={() => (settingsTab = 'general')}
          >基本</button>
          <button
            type="button"
            role="tab"
            id="settings-tab-power"
            aria-selected={settingsTab === 'power'}
            aria-controls="settings-panel"
            onclick={() => (settingsTab = 'power')}
          >戦闘力</button>
          <button
            type="button"
            role="tab"
            id="settings-tab-thresholds"
            aria-selected={settingsTab === 'thresholds'}
            aria-controls="settings-panel"
            onclick={() => (settingsTab = 'thresholds')}
          >色の基準</button>
          <button
            type="button"
            role="tab"
            id="settings-tab-colors"
            aria-selected={settingsTab === 'colors'}
            aria-controls="settings-panel"
            onclick={() => (settingsTab = 'colors')}
          >色コード</button>
        </div>

        <div
          class="settings-tabpanel"
          id="settings-panel"
          role="tabpanel"
          aria-labelledby={`settings-tab-${settingsTab}`}
        >
          {#if settingsTab === 'general'}
            <label class="field">
              Application ID
              <input bind:value={formAppId} placeholder="Wargaming Application ID" autocomplete="off" />
            </label>
            <label class="field">
              リージョン
              <select bind:value={formRegion}>
                <option value="ASIA">ASIA</option>
                <option value="NA">NA</option>
                <option value="EU">EU</option>
              </select>
            </label>
            <label class="field">
              replaysフォルダ
              <input bind:value={formReplaysDir} placeholder="例: C:\Games\World_of_Warships\replays" autocomplete="off" />
            </label>
            <label class="field">
              wows_toolkit.exe のパス（空欄なら自動検出）
              <input
                bind:value={formToolkitPath}
                placeholder="例: C:\tools\wows-toolkit\wows_toolkit.exe"
                autocomplete="off"
              />
            </label>
            <label class="check-field">
              <input type="checkbox" bind:checked={formDemo} />
              デモモード（サンプルデータ表示）
            </label>
            <label class="check-field">
              <input type="checkbox" bind:checked={formAutoSave} />
              個人戦績の取得時にスナップショットを自動保存
            </label>
            <p class="field-note">
              個人戦績の取得時にプレイヤーごとに1日1回まで保存し、アプリ終了時にも保存を試みます。
            </p>
            <label class="check-field">
              <input type="checkbox" bind:checked={formShutdownServerOnClose} />
              ウィンドウを閉じたらサーバーも終了する
            </label>
            <p class="field-note">
              OFFなら、ウィンドウを閉じてもサーバーは右下の通知領域に常駐し、通常モードでApplication IDを設定済みならゲーム監視や勝敗確認を続けます。ONなら、ウィンドウを閉じたときにサーバーも終了します。「終了」ボタンまたは通知領域のメニューからも停止できます。
            </p>
          {:else if settingsTab === 'power'}
            <div class="power-reset-row">
              <button
                type="button"
                class="btn"
                onclick={() => (formPower = normalizeCombatPower({ ...DEFAULT_COMBAT_POWER }))}
              >
                戦闘力設定を初期値に戻す
              </button>
            </div>
            <label class="field">
              全体戦績の重み（残りは個艦）: {formPower.overall_weight}%
              <input type="range" min="0" max="100" step="5" bind:value={formPower.overall_weight} />
            </label>
            <label class="field">
              勝率の重み（残りはPR）: {formPower.wr_weight}%
              <input type="range" min="0" max="100" step="5" bind:value={formPower.wr_weight} />
            </label>
            <label class="field">
              全体の信頼度（何戦で一人前か）
              <input type="number" min="1" max="100000" step="50" bind:value={formPower.overall_reliability_battles} />
            </label>
            <label class="field">
              個艦の信頼度（何戦で一人前か）
              <input type="number" min="1" max="100000" step="5" bind:value={formPower.ship_reliability_battles} />
            </label>
            <label class="check-field">
              <input type="checkbox" bind:checked={formPower.gradient} />
              色をグラデーションにする（OFFで帯方式）
            </label>
            <div class="field">
              色の基準点（赤→橙→黄土→緑→青→紫→明るい紫）
              <div class="anchor-grid">
                {#each formPower.anchors as _anchor, i (i)}
                  <input type="number" min="0" max="10000" step="100" bind:value={formPower.anchors[i]} />
                {/each}
              </div>
            </div>
            <label class="check-field">
              <input type="checkbox" bind:checked={formPower.show_team_avg_wr} />
              チーム平均勝率を表示する
            </label>
            <label class="check-field">
              <input type="checkbox" bind:checked={formPower.show_team_avg_power} />
              チーム平均戦闘力を表示する
            </label>
            <p class="field-note">
              記録・統計の戦闘力は、ここでの設定にかかわらず初期値の重みで保存します。
            </p>
          {:else if settingsTab === 'thresholds'}
            <p class="field-note">
              勝率とPRの色が切り替わる境界値です。数値は保存時に昇順へ整えます。
            </p>
            <div class="threshold-heading">勝率 (%)</div>
            <div class="threshold-grid">
              {#each WR_THRESHOLD_LABELS as label, i (label)}
                <label class="threshold-field">
                  <span>{label}</span>
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="0.1"
                    bind:value={formColorThresholds.wr[i]}
                  />
                </label>
              {/each}
            </div>
            <div class="threshold-heading">PR</div>
            <div class="threshold-grid">
              {#each PR_THRESHOLD_LABELS as label, i (label)}
                <label class="threshold-field">
                  <span>{label}</span>
                  <input
                    type="number"
                    min="0"
                    max="10000"
                    step="50"
                    bind:value={formColorThresholds.pr[i]}
                  />
                </label>
              {/each}
            </div>
          {:else}
            <p class="field-note">勝率は文字色、PRは背景色です。PRの文字色は読みやすさに応じて自動で切り替わります。</p>
            <div class="threshold-heading">勝率</div>
            <div class="color-grid">
              {#each WR_BAND_LABELS as label, i (label)}
                <label class="color-field">
                  <span>{label}</span>
                  <input
                    type="color"
                    aria-label={`勝率 ${label} の表示色`}
                    bind:value={formColorThresholds.wrColors[i]}
                  />
                  <input
                    type="text"
                    aria-label={`勝率 ${label} の色コード`}
                    pattern="#[0-9A-Fa-f]{6}"
                    maxlength="7"
                    bind:value={formColorThresholds.wrColors[i]}
                  />
                </label>
              {/each}
            </div>
            <div class="threshold-heading">PR背景色</div>
            <div class="color-grid">
              {#each PR_BAND_LABELS as label, i (label)}
                <label class="color-field">
                  <span>{label}</span>
                  <input
                    type="color"
                    aria-label={`PR ${label} の背景色`}
                    bind:value={formColorThresholds.prColors[i]}
                  />
                  <input
                    type="text"
                    aria-label={`PR ${label} の色コード`}
                    pattern="#[0-9A-Fa-f]{6}"
                    maxlength="7"
                    bind:value={formColorThresholds.prColors[i]}
                  />
                </label>
              {/each}
            </div>
          {/if}
        </div>

        <div class="settings-footer">
          {#if settingsTab === 'thresholds' || settingsTab === 'colors'}
            {#if colorSavedNote}<p class="saved-text">{colorSavedNote}</p>{/if}
            <button type="button" class="btn btn-primary" onclick={saveColorThresholds}>
              色設定を保存
            </button>
          {:else}
            {#if saveError}<p class="error-text">{saveError}</p>{/if}
            {#if savedNote}<p class="saved-text">{savedNote}</p>{/if}
            <button type="button" class="btn btn-primary" onclick={saveSettings} disabled={saving}>
              {saving ? '保存中…' : '設定を保存'}
            </button>
          {/if}
        </div>
      </div>
    {/if}
  </div>

  <span class="spacer"></span>
  {#if versionLabel}
    <span class="version-label" title="サーバーのバージョンとビルド日時">{versionLabel}</span>
  {/if}
  <span class="status-badge">
    {settings.region || 'ASIA'}{#if settings.demo_mode}<span class="demo-dot">｜デモモード</span>{/if}
  </span>
  <button type="button" class="btn btn-danger toolbar-shutdown" onclick={() => { openPopover = null; confirmShutdown = true; }}>
    終了
  </button>
</header>

{#if confirmShutdown}
  <div class="modal-overlay" role="presentation" onclick={(e) => { if (e.target === e.currentTarget && !shuttingDown) confirmShutdown = false; }}>
    <div class="modal" role="alertdialog" aria-modal="true" aria-label="サーバー終了の確認">
      <p class="confirm-text">サーバーを終了しますか？このウィンドウも閉じます。</p>
      <div class="confirm-buttons">
        <button type="button" class="btn btn-danger confirm-btn" onclick={doShutdown} disabled={shuttingDown}>
          {shuttingDown ? '終了中…' : '終了'}
        </button>
        <button type="button" class="btn confirm-btn" onclick={() => (confirmShutdown = false)} disabled={shuttingDown}>
          キャンセル
        </button>
      </div>
    </div>
  </div>
{/if}

<style>
  .toolbar {
    position: sticky;
    top: 0;
    display: flex;
    align-items: center;
    gap: 12px;
    min-height: 46px;
    padding: 0 14px;
    background: var(--plate);
    border-bottom: 1px solid var(--steel-line);
    flex-wrap: wrap;
    /* ポップオーバーがはみ出せるよう overflow は付けない */
    z-index: 30;
  }

  .app-title {
    font-weight: 700;
    letter-spacing: 0.06em;
    color: var(--brass);
    white-space: nowrap;
  }

  .spacer {
    flex: 1;
    min-width: 8px;
  }

  .status-badge {
    color: var(--ink-dim);
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    border: 1px solid var(--steel-line);
    border-radius: 3px;
    padding: 2px 9px;
    background: var(--plate-2);
  }

  .demo-dot {
    color: var(--brass);
    font-weight: 700;
  }

  .popover-root {
    position: relative;
    flex: none;
  }

  .popover {
    position: absolute;
    top: calc(100% + 8px);
    left: 0;
    width: 340px;
    max-width: calc(100vw - 24px);
    background: var(--plate-2);
    border: 1px solid var(--steel-line);
    border-top: 2px solid var(--brass);
    border-radius: 6px;
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.55);
    padding: 12px 14px;
    z-index: 40;
    max-height: calc(100vh - 70px);
    overflow-y: auto;
  }

  .settings-popover {
    width: 400px;
  }

  .settings-tabs {
    position: sticky;
    top: -12px;
    z-index: 1;
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 4px;
    margin: 0 -2px 12px;
    padding: 4px 2px 8px;
    border-bottom: 1px solid var(--steel-line);
    background: var(--plate-2);
  }

  .settings-tabs button {
    min-width: 0;
    padding: 7px 4px;
    border: 1px solid var(--steel-line);
    border-radius: 4px;
    color: var(--ink-dim);
    font-size: 12px;
    white-space: nowrap;
  }

  .settings-tabs button[aria-selected='true'] {
    border-color: var(--brass);
    color: var(--brass);
    background: var(--plate);
    font-weight: 700;
  }

  .settings-tabpanel {
    min-height: 260px;
  }

  .settings-footer {
    position: sticky;
    bottom: -12px;
    z-index: 1;
    margin: 12px -2px -12px;
    padding: 10px 2px 12px;
    border-top: 1px solid var(--steel-line);
    background: var(--plate-2);
  }

  .settings-footer > button {
    width: 100%;
    justify-content: center;
  }

  .presets button {
    padding: 5px 9px;
    font-size: 12.5px;
  }

  .power-reset-row {
    margin-bottom: 12px;
  }

  .anchor-grid {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 6px;
  }

  .popover-title {
    font-weight: 700;
    letter-spacing: 0.05em;
    margin-bottom: 10px;
  }

  .field {
    display: block;
    margin-bottom: 10px;
    color: var(--ink-dim);
    font-size: 12.5px;
  }

  .field input,
  .field select {
    display: block;
    width: 100%;
    margin-top: 4px;
    font-size: 14px;
  }

  .check-field {
    display: flex;
    align-items: center;
    gap: 7px;
    cursor: pointer;
    margin: 4px 0 12px;
  }

  .field-note {
    margin: -6px 0 12px;
    color: var(--ink-dim);
    font-size: 12px;
    line-height: 1.6;
  }

  .threshold-heading {
    margin: 10px 0 4px;
    color: var(--ink);
    font-size: 12.5px;
    font-weight: 700;
  }

  .threshold-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px 10px;
    margin-bottom: 8px;
  }

  .threshold-field {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 78px;
    align-items: center;
    gap: 6px;
    color: var(--ink-dim);
    font-size: 11.5px;
  }

  .threshold-field input {
    width: 78px;
    margin: 0;
  }

  .color-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px 10px;
    margin-bottom: 10px;
  }

  .color-field {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 34px 78px;
    align-items: center;
    gap: 6px;
    color: var(--ink-dim);
    font-size: 11.5px;
  }

  .color-field input[type='color'] {
    width: 34px;
    height: 28px;
    padding: 2px;
  }

  .color-field input[type='text'] {
    width: 78px;
    padding: 4px;
    font-family: ui-monospace, monospace;
    font-size: 11px;
    text-transform: uppercase;
  }

  .confirm-text {
    color: #e08a7a;
    margin: 0 0 10px;
    line-height: 1.6;
  }

  .confirm-buttons {
    display: flex;
    gap: 10px;
  }

  .confirm-btn {
    flex: 1;
    justify-content: center;
    padding: 7px 12px;
  }

  .version-label {
    color: var(--ink-dim);
    font-size: 11.5px;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  .error-text {
    color: #e08a7a;
    margin: 8px 0 0;
    line-height: 1.6;
  }

  .saved-text {
    color: var(--signal);
    margin: 8px 0 0;
  }

  .toolbar-shutdown { flex: none; padding: 5px 14px; font-weight: 600; }
  .modal-overlay { position: fixed; inset: 0; z-index: 200; background: rgba(4,8,12,.68); display: flex; align-items: center; justify-content: center; padding: 20px; }
  .modal { width: 380px; max-width: calc(100vw - 32px); background: var(--plate-2); border: 1px solid var(--steel-line); border-top: 2px solid #b05048; border-radius: 6px; box-shadow: 0 16px 40px rgba(0,0,0,.6); padding: 18px; }

  @media (max-width: 1000px) {
    .toolbar {
      gap: 8px;
      padding: 6px 10px;
    }

    .spacer,
    .version-label {
      display: none;
    }
  }
</style>
