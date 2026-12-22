import { getContext } from 'svelte';
import type { Num } from './types';

export interface ColorThresholds {
  wr: number[];
  pr: number[];
  wrColors: string[];
  prColors: string[];
}

export interface ColorThresholdContext {
  current: ColorThresholds;
}

export const COLOR_THRESHOLD_CONTEXT = 'wows-dashboard-color-thresholds';

export const DEFAULT_COLOR_THRESHOLDS: ColorThresholds = {
  wr: [47, 49, 52, 54, 56, 60, 65],
  pr: [750, 1100, 1350, 1550, 1750, 2100, 2450],
  wrColors: ['#cf6b5e', '#cf8a52', '#d3b06a', '#7fb98e', '#4fae8f', '#6fa8c9', '#9b7ec8', '#c39bd3'],
  prColors: ['#8f3b34', '#9c5a2e', '#8a6d2a', '#3d7050', '#2f6e5c', '#33617f', '#5f4780', '#7d5f96'],
};

export const WR_THRESHOLD_LABELS = [
  '低い → やや低い',
  'やや低い → 平均',
  '平均 → 良好',
  '良好 → とても良好',
  'とても良好 → 優秀',
  '優秀 → ユニカム',
  'ユニカム → スーパーユニカム',
];

export const PR_THRESHOLD_LABELS = [
  '悪い → やや低い',
  'やや低い → 平均',
  '平均 → 良好',
  '良好 → とても良好',
  'とても良好 → 優秀',
  '優秀 → ユニカム',
  'ユニカム → スーパーユニカム',
];

export const WR_BAND_LABELS = [
  '低い',
  'やや低い',
  '平均',
  '良好',
  'とても良好',
  '優秀',
  'ユニカム',
  'スーパーユニカム',
];

export const PR_BAND_LABELS = [
  '悪い',
  'やや低い',
  '平均',
  '良好',
  'とても良好',
  '優秀',
  'ユニカム',
  'スーパーユニカム',
];

function normalizeHexColor(value: unknown, fallback: string): string {
  return typeof value === 'string' && /^#[\da-f]{6}$/i.test(value)
    ? value.toLowerCase()
    : fallback;
}

export function normalizeColorThresholds(value: unknown): ColorThresholds {
  const saved =
    typeof value === 'object' && value !== null && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  const normalize = (field: 'wr' | 'pr', min: number, max: number): number[] => {
    const values = Array.isArray(saved[field]) ? saved[field] : [];
    return DEFAULT_COLOR_THRESHOLDS[field]
      .map((fallback, index) => {
        const candidate = values[index];
        if (typeof candidate !== 'number' || !Number.isFinite(candidate)) return fallback;
        return Math.min(max, Math.max(min, candidate));
      })
      .sort((a, b) => a - b);
  };
  const normalizeColors = (field: 'wrColors' | 'prColors'): string[] => {
    const values = Array.isArray(saved[field]) ? saved[field] : [];
    return DEFAULT_COLOR_THRESHOLDS[field].map((fallback, index) =>
      normalizeHexColor(values[index], fallback),
    );
  };
  return {
    wr: normalize('wr', 0, 100),
    pr: normalize('pr', 0, 10000),
    wrColors: normalizeColors('wrColors'),
    prColors: normalizeColors('prColors'),
  };
}

export function getColorThresholdContext(): ColorThresholdContext {
  return (
    getContext<ColorThresholdContext>(COLOR_THRESHOLD_CONTEXT) ?? {
      current: DEFAULT_COLOR_THRESHOLDS,
    }
  );
}

// 評価帯の境界値と色はユーザーが設定できる。
export function wrBandColor(val: Num, thresholds = DEFAULT_COLOR_THRESHOLDS): string {
  if (val == null || Number.isNaN(val)) return '#7d8fa1';
  return thresholds.wrColors[thresholds.wr.filter((boundary) => val >= boundary).length];
}

export function wrColorStyle(val: Num, thresholds = DEFAULT_COLOR_THRESHOLDS): string {
  if (val == null || Number.isNaN(val)) return 'color:#7d8fa1;';
  const weight = val >= thresholds.wr[4] || val < thresholds.wr[0] ? 700 : val >= thresholds.wr[2] ? 600 : 400;
  return `color:${wrBandColor(val, thresholds)};font-weight:${weight};`;
}

export function prColorStyle(val: Num, thresholds = DEFAULT_COLOR_THRESHOLDS): string {
  if (val == null || Number.isNaN(val)) return 'color:#7d8fa1;';
  const band = thresholds.pr.filter((boundary) => val >= boundary).length;
  const background = thresholds.prColors[band];
  const red = parseInt(background.slice(1, 3), 16);
  const green = parseInt(background.slice(3, 5), 16);
  const blue = parseInt(background.slice(5, 7), 16);
  const text = red * 299 + green * 587 + blue * 114 > 150000 ? '#111111' : '#ffffff';
  return `background-color:${background};color:${text};font-weight:${band >= 5 ? 700 : 600};`;
}

/** 符号付き差分の文字色（現行版 pr_diff_color_style 相当） */
export function diffColorStyle(val: Num): string {
  if (val == null || Number.isNaN(val) || val === 0) return '';
  return val > 0 ? 'color:#5da88f;font-weight:600;' : 'color:#c05f3c;font-weight:600;';
}

export function fmtInt(val: Num): string {
  if (val == null || Number.isNaN(val)) return '-';
  return Math.round(val).toLocaleString('ja-JP');
}

export function fmtPct1(val: Num): string {
  if (val == null || Number.isNaN(val)) return '-';
  return `${val.toFixed(1)}%`;
}

export function fmt1(val: Num): string {
  if (val == null || Number.isNaN(val)) return '-';
  return val.toFixed(1);
}

export function fmt2(val: Num): string {
  if (val == null || Number.isNaN(val)) return '-';
  return val.toFixed(2);
}

export function fmtSigned1(val: Num, suffix = ''): string {
  if (val == null || Number.isNaN(val)) return '-';
  return `${val >= 0 ? '+' : ''}${val.toFixed(1)}${suffix}`;
}

export function fmtSignedInt(val: Num): string {
  if (val == null || Number.isNaN(val)) return '-';
  const rounded = Math.round(val);
  return `${rounded >= 0 ? '+' : ''}${rounded.toLocaleString('ja-JP')}`;
}

/** Tier別 share は %表記(12.3)でも比率(0.123)でも受けられるようにする */
export function fmtShare(val: Num): string {
  if (val == null || Number.isNaN(val)) return '-';
  const pct = val <= 1 ? val * 100 : val;
  return `${pct.toFixed(1)}%`;
}

/** 艦種内訳: 文字列ならそのまま、オブジェクト/配列なら読みやすく整形 */
export function fmtComposition(comp: unknown): string {
  if (comp == null) return '';
  if (typeof comp === 'string') return comp;
  if (Array.isArray(comp)) return comp.map((c) => String(c)).join(' / ');
  if (typeof comp === 'object') {
    return Object.entries(comp as Record<string, unknown>)
      .map(([k, v]) => `${k}${v}`)
      .join(' / ');
  }
  return String(comp);
}
