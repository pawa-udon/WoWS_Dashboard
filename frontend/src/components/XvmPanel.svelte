<script lang="ts">
  import {
    XVM_COLUMNS,
    type ColumnGroups,
    type ColumnVisibility,
    type XvmColumnKey,
  } from '../lib/columns';
  import type { CombatPowerSettings, LayoutMode, XvmData } from '../lib/types';
  import TeamTable from './TeamTable.svelte';
  import XvmRecords from './XvmRecords.svelte';
  import { teamAvgCombatPower } from '../lib/combatPower';

  interface Props {
    data: XvmData | null;
    loading: boolean;
    error: string;
    autoRefresh: boolean;
    autoFitXvm: boolean;
    layout: LayoutMode;
    tab: 'match' | 'records';
    visibility: ColumnVisibility;
    columnOrder: XvmColumnKey[];
    columnGroups: ColumnGroups;
    fontSize: number;
    combatPower: CombatPowerSettings;
    onAutoRefreshChange: (on: boolean) => void;
    onAutoFitChange: (on: boolean) => void;
    onTabChange: (tab: 'match' | 'records') => void;
    onReload: () => void;
    onVisibilityChange: (vis: ColumnVisibility) => void;
    onFontSizeChange: (size: number) => void;
    onPlayerClick: (nickname: string) => void;
  }
  let {
    data,
    loading,
    error,
    autoRefresh,
    autoFitXvm,
    layout,
    tab,
    visibility,
    columnOrder,
    columnGroups,
    fontSize,
    combatPower,
    onAutoRefreshChange,
    onAutoFitChange,
    onTabChange,
    onReload,
    onVisibilityChange,
    onFontSizeChange,
    onPlayerClick,
  }: Props = $props();

  let customizeOpen = $state(false);
  let visibleColumnCount = $derived(
    XVM_COLUMNS.filter((column) => visibility[column.key]).length,
  );
  let allyAvgPower = $derived(teamAvgCombatPower(data?.ally ?? [], combatPower));
  let enemyAvgPower = $derived(teamAvgCombatPower(data?.enemy ?? [], combatPower));

  function toggleColumn(key: XvmColumnKey, checked: boolean) {
    if (!checked && visibleColumnCount <= 1) return;
    onVisibilityChange({ ...visibility, [key]: checked });
  }

  const statusGuidance: Record<string, string> = {
    no_match:
      'マッチが検出されていません。戦闘が始まると自動で表示されます（replaysフォルダの設定が正しいかも確認してください）。',
    no_app_id:
      'Application ID が未設定です。右上の「設定」から Wargaming の Application ID を入力して保存してください。',
    error: 'XVMデータの取得でエラーが発生しました。',
  };

  // 自動記録状態（auto_result）の表示。idle / not_applicable は通常表示しない
  let autoResult = $derived(data?.auto_result ?? null);
  let autoResultVisible = $derived(
    autoResult != null &&
      autoResult.state !== 'idle' &&
      autoResult.state !== 'not_applicable' &&
      autoResult.message !== '',
  );
  let autoResultClass = $derived(
    autoResult?.state === 'recorded'
      ? 'auto-result auto-result-ok'
      : autoResult?.state === 'checking'
        ? 'auto-result auto-result-checking'
        : 'auto-result auto-result-warn',
  );
</script>

<section class="panel">
  <div class="panel-head">
    <h2>XVM マッチングモニター (WGC版)</h2>
    <label class="toggle">
      <input
        type="checkbox"
        checked={autoRefresh}
        onchange={(e) => onAutoRefreshChange(e.currentTarget.checked)}
      />
      自動更新 (3秒ごと)
    </label>
    <button class="btn reload-btn" onclick={onReload} disabled={loading}>
      {loading ? '読込中…' : '今すぐ再読込'}
    </button>
    <div class="seg" role="tablist" aria-label="XVM表示">
      <button class:active={tab === 'match'} onclick={() => onTabChange('match')}>現在のマッチ</button>
      <button class:active={tab === 'records'} onclick={() => onTabChange('records')}>記録・統計</button>
    </div>
    {#if data?.demo}
      <span class="demo-badge">デモ表示</span>
    {/if}
  </div>

  <div class="customize">
    <button class="customize-toggle" onclick={() => (customizeOpen = !customizeOpen)}>
      {customizeOpen ? '▾' : '▸'} 表示項目のカスタマイズ（チェックボックスで切替）
    </button>
    {#if customizeOpen}
      <div class="customize-body">
        <div class="check-grid">
          {#each XVM_COLUMNS as col (col.key)}
            <label class="check">
              <input
                type="checkbox"
                checked={visibility[col.key]}
                disabled={visibility[col.key] && visibleColumnCount <= 1}
                onchange={(e) => toggleColumn(col.key, e.currentTarget.checked)}
              />
              {col.label}
            </label>
          {/each}
        </div>
        <label class="font-slider">
          文字サイズ上限
          <input
            type="range"
            min="11"
            max="16"
            step="0.5"
            value={fontSize}
            oninput={(e) => onFontSizeChange(Number(e.currentTarget.value))}
          />
          <span class="font-value">{fontSize.toFixed(1)}px</span>
        </label>
        <label class="check">
          <input
            type="checkbox"
            checked={autoFitXvm}
            onchange={(event) => onAutoFitChange(event.currentTarget.checked)}
          />
          画面幅に合わせて自動調整
        </label>
        <p class="muted hint">
          自動調整中は画面幅に応じて文字と余白を縮小します。文字サイズはその上限です。設定は保存されます。
        </p>
      </div>
    {/if}
  </div>

  <div class="panel-body">
    {#if tab === 'records'}
      <XvmRecords autoResultState={data?.auto_result?.state ?? ''} />
    {:else if error}
      <div class="notice notice-error">{error}</div>
    {:else if !data}
      <div class="notice">{loading ? 'XVMデータを読み込んでいます…' : 'XVMデータがまだありません。'}</div>
    {:else if data.status === 'no_match' || data.status === 'no_app_id' || data.status === 'error'}
      <div class="notice" class:notice-error={data.status === 'error'}>
        {data.message || statusGuidance[data.status]}
        {#if data.message && statusGuidance[data.status] && data.message !== statusGuidance[data.status]}
          <div class="muted">{statusGuidance[data.status]}</div>
        {/if}
      </div>
      {#if autoResultVisible && autoResult}
        <div class={autoResultClass}>{autoResult.message}</div>
      {/if}
    {:else}
      {#if data.status === 'last_match'}
        <p class="last-match-note">
          戦闘が終了しました。直前のマッチを表示しています。次の戦闘が始まると自動で切り替わります。
        </p>
      {/if}
      {#if autoResultVisible && autoResult}
        <div class={autoResultClass}>{autoResult.message}</div>
      {/if}
      {#if data.demo}
        <p class="demo-note">
          デモマッチを表示しています（サンプルデータ）。実マッチを表示するには設定でデモモードをOFFにしてください。
        </p>
      {/if}
      {#if data.meta}
        <p class="meta">
          {data.meta.map}
          {#if data.meta.match_group}<span class="muted">｜ {data.meta.match_group}</span>{/if}
          {#if data.meta.date_time}<span class="muted">｜ {data.meta.date_time}</span>{/if}
        </p>
      {/if}
      <div class="teams" class:stacked={layout === 'xvm'}>
        <TeamTable
          team="ally"
          rows={data.ally ?? []}
          avgWr={data.ally_avg_wr}
          otherAvgWr={data.enemy_avg_wr}
          composition={data.ally_composition}
          {visibility}
          {columnOrder}
          {columnGroups}
          {fontSize}
          autoFit={autoFitXvm}
          {combatPower}
          otherAvgPower={enemyAvgPower}
          {onPlayerClick}
        />
        <TeamTable
          team="enemy"
          rows={data.enemy ?? []}
          avgWr={data.enemy_avg_wr}
          otherAvgWr={data.ally_avg_wr}
          composition={data.enemy_composition}
          {visibility}
          {columnOrder}
          {columnGroups}
          {fontSize}
          autoFit={autoFitXvm}
          {combatPower}
          otherAvgPower={allyAvgPower}
          {onPlayerClick}
        />
      </div>
    {/if}
  </div>
</section>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  /* 「読込中…」に切り替わっても幅が変わらず、隣のタブがずれないように */
  .reload-btn {
    min-width: 7.5em;
    justify-content: center;
  }

  .toggle {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
    white-space: nowrap;
  }

  .demo-badge {
    border: 1px solid var(--brass);
    color: var(--brass);
    border-radius: 3px;
    padding: 1px 8px;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.1em;
  }

  .customize {
    margin: 2px 14px 0;
    border: 1px solid var(--steel-line);
    border-radius: 4px;
    background: var(--plate);
  }

  .customize-toggle {
    width: 100%;
    text-align: left;
    padding: 6px 10px;
    color: var(--ink-dim);
  }

  .customize-toggle:hover {
    color: var(--ink);
  }

  .customize-body {
    padding: 4px 12px 10px;
    border-top: 1px solid var(--steel-line);
  }

  .check-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 18px;
    padding: 6px 0;
  }

  .check {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    cursor: pointer;
    white-space: nowrap;
  }

  .font-slider {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-top: 6px;
  }

  .font-slider input[type='range'] {
    width: 220px;
    accent-color: var(--brass);
    padding: 0;
    border: none;
    background: none;
  }

  .font-value {
    font-variant-numeric: tabular-nums;
    min-width: 48px;
  }

  .hint {
    margin: 4px 0 0;
    font-size: 12px;
  }

  .panel-body {
    flex: none;
    overflow: visible;
    padding: 8px 14px 14px;
  }

  .demo-note {
    margin: 0 0 6px;
    color: var(--brass);
    font-size: 12.5px;
  }

  .meta {
    margin: 0 0 8px;
    font-weight: 600;
  }

  .last-match-note {
    margin: 0 0 8px;
    color: var(--ink-dim);
  }

  .auto-result {
    border: 1px solid var(--steel-line);
    border-left: 3px solid var(--brass);
    background: var(--plate);
    border-radius: 4px;
    padding: 8px 14px;
    line-height: 1.65;
    margin: 8px 0;
  }

  .auto-result-ok {
    border-left-color: var(--signal);
  }

  .auto-result-checking {
    border-left-color: #7fb6c9;
  }

  .auto-result-warn {
    border-left-color: #c2a15c;
  }

  .teams {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
  }

  .teams.stacked {
    grid-template-columns: minmax(0, 1fr);
    align-items: start;
  }

  @media (max-width: 1080px) {
    .teams {
      grid-template-columns: 1fr;
    }
  }

  @container dashboard-pane (max-width: 1080px) {
    .teams {
      grid-template-columns: 1fr;
    }
  }
</style>
