<script lang="ts">
  import {
    COLUMN_GROUPS,
    XVM_COLUMNS,
    type ColumnGroups,
    type ColumnGroupKey,
    type ColumnVisibility,
    type XvmColumn,
    type XvmColumnKey,
  } from '../lib/columns';
  import {
    fmt1,
    fmt2,
    fmtComposition,
    fmtInt,
    fmtPct1,
    getColorThresholdContext,
    prColorStyle,
    wrColorStyle,
  } from '../lib/format';
  import type { CombatPowerSettings, Num, XvmRow } from '../lib/types';
  import { combatPower, combatPowerStyle, teamAvgCombatPower } from '../lib/combatPower';
  import ShipTypeIcon from './ShipTypeIcon.svelte';

  interface Props {
    team: 'ally' | 'enemy';
    rows: XvmRow[];
    avgWr: Num;
    otherAvgWr: Num;
    composition: unknown;
    visibility: ColumnVisibility;
    columnOrder: XvmColumnKey[];
    columnGroups: ColumnGroups;
    fontSize: number;
    autoFit: boolean;
    combatPower: CombatPowerSettings;
    otherAvgPower: Num;
    onPlayerClick: (nickname: string) => void;
  }
  let { team, rows, avgWr, otherAvgWr, composition, visibility, columnOrder, columnGroups, fontSize, autoFit, combatPower: powerCfg, otherAvgPower, onPlayerClick }: Props =
    $props();
  const colorSettings = getColorThresholdContext();

  let visibleCols = $derived(
    columnOrder
      .map((key) => XVM_COLUMNS.find((column) => column.key === key))
      .filter(
        (column): column is (typeof XVM_COLUMNS)[number] =>
          column != null && visibility[column.key],
      ),
  );
  let compText = $derived(fmtComposition(composition));
  let avgPr = $derived.by(() => {
    const values = rows
      .map((row) => row.overall_pr)
      .filter((value): value is number => value != null && Number.isFinite(value));
    return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
  });
  let groupRuns = $derived.by(() => {
    const runs: { key: string; group: ColumnGroupKey; label: string; count: number }[] = [];
    for (const column of visibleCols) {
      const group = columnGroups[column.key];
      const previous = runs[runs.length - 1];
      if (previous?.group === group) {
        previous.count += 1;
      } else {
        runs.push({
          key: `${group}-${runs.length}`,
          group,
          label: COLUMN_GROUPS.find((item) => item.key === group)?.label ?? group,
          count: 1,
        });
      }
    }
    return runs;
  });
  let diff = $derived(avgWr != null && otherAvgWr != null ? avgWr - otherAvgWr : null);
  let avgPower = $derived(teamAvgCombatPower(rows, powerCfg));
  let powerDiff = $derived(
    avgPower != null && otherAvgPower != null ? avgPower - otherAvgPower : null,
  );
  let diffColor = $derived(
    diff == null ? '#aebfcf' : diff > 0 ? '#7fc8a9' : diff < 0 ? '#e08a7a' : '#aebfcf',
  );
  // 文字を大きくしても横にはみ出しにくいよう横paddingを詰める（現行版と同じ考え方）
  let padX = $derived(Math.max(2, 4 - Math.max(0, fontSize - 13) * 0.5));
  let nameMaxW = $derived(Math.round((110 * fontSize) / 11.5));

  function isGroupStart(index: number): boolean {
    return index === 0 || columnGroups[visibleCols[index - 1].key] !== columnGroups[visibleCols[index].key];
  }

  function cellText(col: XvmColumn, row: XvmRow): string {
    switch (col.kind) {
      case 'tier':
        return row.tier == null ? '-' : String(row.tier);
      case 'ship_type':
        return row.ship_type || '-';
      case 'ship_name':
        return row.ship_name || '-';
      case 'player_name':
        return row.player_name || '-';
      case 'power':
        return fmtInt(combatPower(row, powerCfg));
    }
    const val = row[col.key] as Num;
    switch (col.kind) {
      case 'wr':
      case 'pct1':
        return fmtPct1(val);
      case 'dec1':
        return fmt1(val);
      case 'dec2':
        return fmt2(val);
      default:
        return fmtInt(val);
    }
  }

  function cellStyle(col: XvmColumn, row: XvmRow): string {
    if (col.kind === 'power') return combatPowerStyle(combatPower(row, powerCfg), powerCfg);
    const val = row[col.key] as Num;
    if (col.kind === 'wr') return wrColorStyle(val, colorSettings.current);
    if (col.kind === 'pr') return prColorStyle(val, colorSettings.current);
    return '';
  }

  /** 現行版 get_row_highlight_badge: 全体3000戦以上で突出した上手い/下手な行に枠 */
  function rowStyle(row: XvmRow): string {
    if (row.hidden_profile)
      return 'background-color:rgba(120,130,140,0.22);color:#9aa7b4;';
    if (row.overall_battles != null && row.overall_battles >= 3000) {
      const isPro =
        (row.overall_wr != null && row.overall_wr >= 58.0) ||
        (row.overall_pr != null && row.overall_pr >= 2100);
      const isLow =
        (row.overall_wr != null && row.overall_wr <= 45.0) ||
        (row.overall_pr != null && row.overall_pr < 750);
      if (isPro)
        return 'outline:2px solid #9a7bb8;outline-offset:-2px;background-color:rgba(125,95,150,0.14);';
      if (isLow)
        return 'outline:2px solid #b05048;outline-offset:-2px;background-color:rgba(143,59,52,0.14);';
    }
    return '';
  }

</script>

<div
  class="team"
  class:auto-fit={autoFit}
  style={`--user-pad-x:${padX}px; --user-name-max:${nameMaxW}px; --user-font-size:${fontSize}px;`}
>
  <div class="team-head {team}">
    <span class="team-name">{team === 'ally' ? '味方チーム' : '敵チーム'}</span>
    <span class="team-avg">
      {#if powerCfg.show_team_avg_wr}
        {#if avgWr == null}
          チーム平均勝率 -
        {:else}
          チーム平均勝率 {avgWr.toFixed(1)}%
          {#if diff != null}
            <span style="color:{diffColor};">({diff >= 0 ? '+' : ''}{diff.toFixed(1)}%)</span>
          {/if}
        {/if}
      {/if}
      {#if powerCfg.show_team_avg_power}
        <span class="team-avg-power">
          平均戦闘力 {avgPower == null ? '-' : fmtInt(avgPower)}
          {#if powerDiff != null}
            <span style="color:{powerDiff > 0 ? '#7fc8a9' : powerDiff < 0 ? '#e08a7a' : '#aebfcf'};">
              ({powerDiff >= 0 ? '+' : ''}{fmtInt(powerDiff)})
            </span>
          {/if}
        </span>
      {/if}
      <span class="team-avg-pr">
        チーム平均PR
        <span class="avg-pr-value" style={prColorStyle(avgPr, colorSettings.current)}>
          {fmtInt(avgPr)}
        </span>
      </span>
    </span>
  </div>
  {#if compText}
    <div class="composition">{compText}</div>
  {/if}

  {#if rows.length === 0}
    <div class="notice">プレイヤーデータがありません。</div>
  {:else}
    <div class="table-scroll">
      <table>
        <thead>
          <tr class="group-row">
            {#each groupRuns as group (group.key)}
              <th class={`group-${group.group}`} colspan={group.count} title={group.label}>
                {group.label}
              </th>
            {/each}
          </tr>
          <tr>
            {#each visibleCols as col, index (col.key)}
              <th
                class:left={col.kind === 'tier' || col.kind === 'ship_type' || col.kind === 'ship_name' || col.kind === 'player_name'}
                class:group-start={isGroupStart(index)}
                title={col.label}
              >
                {col.shortLabel}
              </th>
            {/each}
          </tr>
        </thead>
        <tbody>
          {#each rows as row, i (row.player_name + '-' + i)}
            <tr style={rowStyle(row)}>
              {#each visibleCols as col, index (col.key)}
                <td
                  class:left={col.kind === 'tier' || col.kind === 'ship_type' || col.kind === 'ship_name' || col.kind === 'player_name'}
                  class:group-start={isGroupStart(index)}
                  class:tier={col.kind === 'tier'}
                  class:icon-cell={col.kind === 'ship_type'}
                  class:ship-name={col.kind === 'ship_name'}
                  class:player-cell={col.kind === 'player_name'}
                  style={cellStyle(col, row)}
                  title={col.kind === 'ship_name' ? row.ship_name : undefined}
                >
                  {#if col.kind === 'ship_type'}
                    <ShipTypeIcon shipType={row.ship_type} {team} {fontSize} />
                  {:else if col.kind === 'player_name'}
                    {#if row.is_self}<span class="self-star" title="自分">★</span>{/if}
                    <button
                      class="player-link"
                      title="{row.player_name} の個人戦績を表示"
                      onclick={() => onPlayerClick(row.player_name)}
                    >
                      {row.player_name}
                    </button>
                    {#if row.hidden_profile}<span class="hidden-badge" title="戦績非公開プロフィール">非公開</span>{/if}
                  {:else}
                    {cellText(col, row)}
                  {/if}
                </td>
              {/each}
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</div>

<style>
  .team {
    min-width: 0;
    --pad-x: var(--user-pad-x);
    --name-max: var(--user-name-max);
    container-type: inline-size;
  }

  .team.auto-fit table {
    font-size: clamp(8px, 1.5cqw, var(--user-font-size));
  }

  .team.auto-fit th,
  .team.auto-fit td {
    padding-left: clamp(1px, 0.35cqw, var(--user-pad-x));
    padding-right: clamp(1px, 0.35cqw, var(--user-pad-x));
  }

  .team.auto-fit .ship-name {
    max-width: min(calc(var(--user-name-max) * 1.15), 14cqw);
  }

  .team.auto-fit .player-cell {
    max-width: min(var(--user-name-max), 14cqw);
  }

  .team-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    padding: 4px 2px;
    border-bottom: 2px solid var(--steel-line);
  }

  .team-head.ally {
    border-bottom-color: var(--signal);
  }

  .team-head.enemy {
    border-bottom-color: var(--rust);
  }

  .team-avg-power {
    margin-left: 12px;
  }

  .team-avg-pr {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin-left: 12px;
  }

  .avg-pr-value {
    display: inline-block;
    min-width: 42px;
    padding: 1px 5px;
    border-radius: 3px;
    text-align: center;
  }

  .team-name {
    font-weight: 700;
    font-size: 1.08em;
    letter-spacing: 0.05em;
  }

  .ally .team-name {
    color: #7fc8a9;
  }

  .enemy .team-name {
    color: #e08a7a;
  }

  .team-avg {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: flex-end;
    gap: 5px;
    font-size: 1.1em;
    color: #d7e2ec;
    font-variant-numeric: tabular-nums;
  }

  .group-row th {
    text-align: center;
    padding-top: 3px;
    padding-bottom: 3px;
    border-bottom: 1px solid var(--steel-line);
    font-size: 0.78em;
    letter-spacing: 0.04em;
    white-space: nowrap;
  }

  .group-row .group-identity {
    color: var(--ink-dim);
  }

  .group-row .group-power {
    color: var(--brass);
  }

  .group-row .group-ship {
    color: var(--signal);
  }

  .group-row .group-overall {
    color: #83b3d1;
  }

  .group-start {
    border-left: 2px solid rgba(194, 161, 92, 0.65);
  }

  .composition {
    color: var(--ink-dim);
    padding: 3px 2px 0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .table-scroll {
    overflow-x: auto;
  }

  table {
    width: 100%;
  }

  th,
  td {
    padding-left: var(--pad-x);
    padding-right: var(--pad-x);
  }

  .left {
    text-align: left;
  }

  .tier {
    color: var(--ink-dim);
  }

  .icon-cell {
    padding-top: 1px;
    padding-bottom: 1px;
  }

  .ship-name {
    max-width: calc(var(--name-max) * 1.15);
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .player-cell {
    max-width: var(--name-max);
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .self-star {
    color: var(--brass);
    margin-right: 2px;
  }

  .player-link {
    padding: 0;
    color: var(--ink);
    text-align: left;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    vertical-align: bottom;
  }

  .hidden-badge {
    margin-left: 5px;
    padding: 0 5px;
    border: 1px solid rgba(154, 167, 180, 0.55);
    border-radius: 3px;
    color: #9aa7b4;
    font-size: 0.78em;
    white-space: nowrap;
    vertical-align: middle;
  }

  .player-link:hover {
    color: var(--brass);
    text-decoration: underline;
  }
</style>
