export type Num = number | null | undefined;

export interface CombatPowerSettings {
  /** 全体戦績の重み（%）。残りが個艦戦績 */
  overall_weight: number;
  /** 勝率の重み（%）。残りがPR */
  wr_weight: number;
  /** 全体戦闘数がこの数で信頼度約0.63になる */
  overall_reliability_battles: number;
  ship_reliability_battles: number;
  gradient: boolean;
  /** 色の基準点7つ（赤〜明るい紫） */
  anchors: number[];
  show_team_avg_wr: boolean;
  show_team_avg_power: boolean;
}

export interface Settings {
  application_id: string;
  region: string;
  replays_dir: string;
  demo_mode: boolean;
  xvm_font_size: number;
  xvm_height_ratio: number;
  last_nickname: string;
  auto_save_snapshot_on_fetch: boolean;
  shutdown_server_on_close: boolean;
  wows_toolkit_path: string;
  xvm_exclude_unknown: boolean;
  favorite_players: string[];
  combat_power: CombatPowerSettings;
}

export interface HealthData {
  ok: boolean;
  version: string;
  built_at?: string;
  build?: {
    version: string;
    built_at: string;
    server_started_at: string;
  };
}

export interface SearchResult {
  nickname: string;
  account_id: number;
}

export interface PlayerKpi {
  battles: Num;
  win_rate: Num;
  pr: Num;
  pr_rank: string | null;
  avg_tier: Num;
  wr_divergence: Num;
  wr_solo: Num;
  wr_div: Num;
  pr_divergence: Num;
  pr_solo: Num;
  pr_div: Num;
  avg_dmg?: Num;
  kd?: Num;
  surv_rate?: Num;
  avg_xp?: Num;
}

export interface PerfRow {
  label: string;
  battles: Num;
  win_rate: Num;
  pr: Num;
  avg_dmg?: Num;
  kd?: Num;
  surv_rate?: Num;
}

export interface TierRow {
  tier_label: string;
  battles: Num;
  share: Num;
  win_rate: Num;
  pr: Num;
}

export interface PlayerData {
  nickname: string;
  account_id: number | null;
  region: string;
  mode: string;
  demo: boolean;
  kpi: PlayerKpi;
  ship_types: PerfRow[];
  tiers: TierRow[];
  solo_div: PerfRow[];
}

export interface XvmRow {
  ship_name: string;
  tier: number | string | null;
  ship_type: string;
  player_name: string;
  is_self: boolean;
  hidden_profile?: boolean;
  combat_power?: number;
  ship_wr: Num;
  ship_pr: Num;
  ship_dmg: Num;
  ship_surv: Num;
  ship_battles: Num;
  ship_kd: Num;
  ship_frags: Num;
  overall_wr: Num;
  overall_pr: Num;
  avg_tier: Num;
  overall_battles: Num;
  overall_dmg: Num;
  overall_kd: Num;
}

export type XvmStatus = 'demo' | 'live' | 'last_match' | 'no_match' | 'no_app_id' | 'error';

export type AutoResultState =
  | 'idle'
  | 'checking'
  | 'recorded'
  | 'unresolvable'
  | 'timeout'
  | 'not_applicable'
  | 'unavailable';

export interface AutoResult {
  state: AutoResultState;
  result: 'win' | 'loss' | 'draw' | null;
  message: string;
  map?: string;
  match_date_time?: string;
}

export interface XvmData {
  status: XvmStatus;
  message: string;
  demo: boolean;
  meta: { map: string; match_group: string; date_time: string } | null;
  ally: XvmRow[];
  enemy: XvmRow[];
  ally_avg_wr: Num;
  enemy_avg_wr: Num;
  // 文字列想定だが、オブジェクト形式で返ってきても表示できるよう unknown で受ける
  ally_composition: unknown;
  enemy_composition: unknown;
  auto_result?: AutoResult;
}

export type LayoutMode = 'split' | 'xvm' | 'player';
export type PanelOrientation = 'vertical' | 'horizontal';

export type PlayerPage = 'overview' | 'style' | 'correlation' | 'ships' | 'history' | 'replay';

export interface PerfTableRow {
  label: string;
  battles: Num;
  share?: Num;
  win_rate: Num;
  pr: Num;
  avg_dmg?: Num;
  kd?: Num;
  surv_rate?: Num;
}

// ---- 個人戦績 各ページ（API_CONTRACT.md 準拠） ----

/** 個人戦績系API共通ヘッダ */
export interface PlayerHeader {
  nickname: string;
  account_id: number | null;
  region: string;
  mode: string;
  mode_label?: string;
  demo: boolean;
  kpi: PlayerKpi;
}

export interface FilterOption {
  code: string;
  short?: string;
  label: string;
}

export interface FilterOptions {
  ship_types: FilterOption[];
  tiers: number[];
  nations: FilterOption[];
}

/** 艦艇行の共通属性 */
export interface ShipRef {
  ship_id: string;
  ship_name: string;
  tier: number;
  ship_type: string;
  ship_type_code: string;
  ship_type_short: string;
  nation: string;
  nation_code: string;
}

// プレイスタイル
export interface PlaystyleScore {
  key: string;
  label: string;
  score: number;
}

export interface PlaystyleMetric {
  key: string;
  label: string;
  value: Num;
  unit: string;
}

export interface DivDeltaRow extends ShipRef {
  solo_battles: number;
  div_battles: number;
  solo_win_rate: Num;
  div_win_rate: Num;
  win_rate_diff: Num;
  solo_pr: Num;
  div_pr: Num;
  pr_diff: Num;
}

export interface PlaystyleData extends PlayerHeader {
  profile: {
    scores: PlaystyleScore[];
    summary: string;
    raw: {
      avg_dmg_ratio: Num;
      avg_frag_ratio: Num;
      overall_wr: Num;
      overall_surv: Num;
      avg_acc: Num;
      div_boost: Num;
    };
    metrics: PlaystyleMetric[];
  };
  div_delta: {
    min_battles_each: number;
    rows: DivDeltaRow[];
    top_div: DivDeltaRow[];
    top_solo: DivDeltaRow[];
    overlap_note: string;
    filter_options: { tiers: number[] };
  };
}

// 相関図
export type QuadrantKey = 'ace' | 'unlucky' | 'upswing' | 'weak';

export interface CorrelationPoint extends ShipRef {
  battles: number;
  win_rate: Num;
  pr: Num;
  pr_rank: string | null;
  avg_dmg: Num;
  kd: Num;
  quadrant_key: QuadrantKey;
  quadrant_label: string;
  quadrant_full_label: string;
}

export interface QuadrantSummary {
  key: QuadrantKey;
  label: string;
  full_label: string;
  count: number;
  battles: number;
  win_rate: Num;
  pr: Num;
  ships: CorrelationPoint[];
}

export interface CorrelationData extends PlayerHeader {
  thresholds: { pr: number; win_rate: number };
  filters: {
    min_battles: number;
    ship_types: string[];
    tiers: number[];
    nations: string[];
  };
  filter_options: FilterOptions;
  points: CorrelationPoint[];
  summary: {
    ship_count: number;
    correlation_r: Num;
    trend: {
      slope: number;
      intercept: number;
      x_min: number;
      x_max: number;
      y_at_x_min: number;
      y_at_x_max: number;
    } | null;
    quadrants: QuadrantSummary[];
  };
}

// 艦艇別
export interface ShipModeStats {
  label: string;
  battles: number;
  wins: number;
  win_rate: Num;
  pr: Num;
  avg_dmg: Num;
  avg_frags: Num;
  surv_rate: Num;
}

export interface ShipRow extends ShipRef {
  battles: number;
  wins: number;
  win_rate: Num;
  pr: Num;
  pr_rank: string | null;
  avg_dmg: Num;
  total_dmg: Num;
  avg_frags: Num;
  kd: Num;
  surv_rate: Num;
  max_dmg: Num;
  main_battery_accuracy: Num;
  torpedo_accuracy: Num;
  exp_dmg: Num;
  exp_frags: Num;
  exp_wr: Num;
  dmg_ratio_pct: Num;
  frag_ratio_pct: Num;
  wr_ratio_pct: Num;
  wr_diff_vs_server: Num;
  adjusted_pr: Num;
  growth_score: Num;
  quadrant_key: QuadrantKey;
  quadrant_label: string;
  modes: Record<string, ShipModeStats | null>;
}

export interface RankingRow extends ShipRef {
  battles: number;
  win_rate: Num;
  pr: Num;
  adjusted_pr: Num;
  avg_dmg: Num;
  growth_score: Num;
}

export interface ShipsData extends PlayerHeader {
  overall_pr: Num;
  rows: ShipRow[];
  rankings: {
    criteria: {
      min_battles: number;
      shrink_k: number;
      overall_pr: Num;
      growth_rule: string;
      promising_rule: string;
    };
    best: RankingRow[];
    worst: RankingRow[];
    growth: RankingRow[];
    promising: RankingRow[];
    overlap_note: string;
  };
  filter_options: FilterOptions;
}

// 履歴
export interface HistoryInterval {
  from_at: string;
  to_at: string;
  battles: number;
  wins: number;
  win_rate: Num;
  pr: Num;
  avg_dmg: Num;
}

export interface SnapshotRow {
  id: number;
  captured_at: string;
  battles: number;
  wins: number;
  win_rate: Num;
  avg_dmg: Num;
  surv_rate: Num;
  frags: number;
  survived_battles: number;
  damage_dealt: number;
  xp: number;
  planes_killed: number;
}

export interface SnapshotInterval {
  from_at: string;
  to_at: string;
  battles: number;
  wins: number;
  win_rate: Num;
  avg_dmg: Num;
}

export interface IntervalShipRow {
  ship_id: string;
  ship_name: string;
  tier: number;
  ship_type: string;
  ship_type_code: string;
  ship_type_short: string;
  battles: number;
  wins: number;
  win_rate: Num;
  avg_dmg: Num;
  total_dmg: Num;
  avg_frags: Num;
  pr: Num;
  cumulative_pr: Num;
  pr_diff: Num;
}

export interface HistoryData extends PlayerHeader {
  snapshot_count: number;
  latest_interval: HistoryInterval | null;
  intervals: HistoryInterval[];
  intervals_recent20: HistoryInterval[];
  snapshots: SnapshotRow[];
  snapshot_intervals: SnapshotInterval[];
  interval_ships: {
    baseline_captured_at: string | null;
    baseline_battles: Num;
    current_battles: Num;
    summary: {
      battles: number;
      wins: number;
      win_rate: Num;
      avg_dmg: Num;
      pr: Num;
    } | null;
    rows: IntervalShipRow[];
  };
  notes: string[];
}

export interface SnapshotSaveResult {
  ok: boolean;
  demo: boolean;
  saved: boolean;
  snapshot_id?: number;
  message: string;
}

// リプレイ
export interface ReplayRow {
  file_path: string;
  file_name: string;
  date_time: string;
  map_name: string;
  match_group: string;
  player_name: string;
  ship_name: string;
  tier: number;
  ship_type: string;
  player_vehicle: string;
  duration: Num;
}

export interface ReplaysData {
  demo: boolean;
  replays_dir: string;
  dir_exists: boolean;
  total_scanned: number;
  shown_count: number;
  rows: ReplayRow[];
  toolkit: {
    path: string;
    configured_path: string;
    exists: boolean;
  };
  message: string;
}

export interface ReplayShareResult {
  ok: boolean;
  demo: boolean;
  kind: 'copied' | 'explorer' | 'path';
  message: string;
  file_path: string;
}

export interface ToolkitLaunchResult {
  ok: boolean;
  demo: boolean;
  path: string;
  message: string;
}

// XVM 記録・統計
export interface XvmMatchRecord {
  index: number;
  id: number;
  captured_at: string;
  match_datetime: string;
  map_name: string;
  match_group: string;
  ally_avg_wr: Num;
  enemy_avg_wr: Num;
  diff_wr: Num;
  ally_avg_power: Num;
  enemy_avg_power: Num;
  diff_power: Num;
  rolling_avg_diff: Num;
  result: 'win' | 'loss' | 'draw' | '';
  result_label: string;
  result_source: string;
  player_account_id: number | null;
  play_mode: 'solo' | 'div2' | 'div3' | '';
  play_mode_label: string;
}

export type XvmPlayModeFilter = 'all' | 'solo' | 'div2' | 'div3';

export type XvmPlayModeValue = 'solo' | 'div2' | 'div3' | '';

export interface AdvantageStats {
  battles: number;
  wins: number;
  losses: number;
  draws: number;
  win_rate: Num;
  label: string;
}

export interface XvmHistoryData {
  region: string;
  demo: boolean;
  summary: {
    recorded: number;
    ally_higher: number;
    ally_higher_pct: Num;
    enemy_higher: number;
    enemy_higher_pct: Num;
    equal: number;
    avg_diff: Num;
    decided: number;
    wins: number;
    losses: number;
    draws: number;
    decided_win_rate: Num;
    advantage: AdvantageStats;
    disadvantage: AdvantageStats;
    unresolvable_count: number;
    excluded_count: number;
    excluded_by_group: Record<string, number>;
    excluded_note: string;
    rolling_window: number;
    play_mode: XvmPlayModeFilter;
    play_mode_counts: {
      all: number;
      solo: number;
      div: number;
      div2: number;
      div3: number;
      unknown: number;
    };
    exclude_unknown: boolean;
    unknown_excluded: number;
  };
  matches: XvmMatchRecord[];
  recent: XvmMatchRecord[];
  edit_candidates: XvmMatchRecord[];
  map_stats: {
    map_name: string;
    battles: number;
    wins: number;
    losses: number;
    draws: number;
    win_rate: Num;
  }[];
  streaks: {
    decided: number;
    current_type: 'win' | 'loss' | '';
    current_len: number;
    current_label: string;
    longest_win: number;
    longest_loss: number;
  };
  hourly: {
    label: string;
    hour_from: number;
    hour_to: number;
    battles: number;
    wins: number;
    losses: number;
    draws: number;
    win_rate: Num;
  }[];
  weekday: {
    label: string;
    weekday: number;
    battles: number;
    wins: number;
    losses: number;
    draws: number;
    win_rate: Num;
  }[];
  weekday_hour: {
    label: string;
    weekday: number;
    cells: {
      label: string;
      hour_from: number;
      battles: number;
      wins: number;
      losses: number;
      draws: number;
      win_rate: Num;
    }[];
  }[];
  power_stats: {
    recorded: number;
    avg_diff: Num;
    ally_higher: number;
    enemy_higher: number;
    bands: {
      label: string;
      battles: number;
      wins: number;
      losses: number;
      draws: number;
      win_rate: Num;
    }[];
    advantage: {
      label: string;
      battles: number;
      wins: number;
      losses: number;
      draws: number;
      win_rate: Num;
    };
    disadvantage: {
      label: string;
      battles: number;
      wins: number;
      losses: number;
      draws: number;
      win_rate: Num;
    };
  };
  player_r: {
    total_records: number;
    unique_accounts: number;
    computed_accounts: number;
    mean_r: Num;
    median_r: Num;
    mean_r_weighted: Num;
    histogram: { label: string; lo: number; hi: number; count: number }[];
    self_r: Num;
    self_r_weighted: Num;
    self_percentile: Num;
    regression_count: number;
    mean_slope: Num;
    median_slope: Num;
    mean_intercept: Num;
    median_intercept: Num;
    mean_x_intercept: Num;
    median_x_intercept: Num;
    self_slope: Num;
    self_intercept: Num;
    self_x_intercept: Num;
    mean_wr_at_1225: Num;
    median_wr_at_1225: Num;
    mean_pr_at_50: Num;
    median_pr_at_50: Num;
    self_wr_at_1225: Num;
    self_pr_at_50: Num;
    diff_decided: number;
    diff_bands: {
      label: string;
      battles: number;
      wins: number;
      losses: number;
      win_rate: Num;
    }[];
    diff_sign: {
      label: string;
      battles: number;
      wins: number;
      losses: number;
      win_rate: Num;
    }[];
    r_bands: {
      label: string;
      count: number;
      avg_overall_wr: Num;
      avg_overall_pr: Num;
    }[];
  };
}

export interface XvmResultUpdate {
  ok: boolean;
  demo: boolean;
  match_id: number;
  result: string;
  result_label: string;
  message: string;
}

export interface XvmPlayModeUpdate {
  ok: boolean;
  demo: boolean;
  match_id: number;
  play_mode: XvmPlayModeValue;
  play_mode_label: string;
  message: string;
}
