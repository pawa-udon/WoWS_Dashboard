import type {
  CorrelationData,
  HealthData,
  HistoryData,
  PlayerData,
  PlaystyleData,
  ReplayShareResult,
  ReplaysData,
  SearchResult,
  Settings,
  ShipsData,
  SnapshotSaveResult,
  ToolkitLaunchResult,
  XvmData,
  XvmHistoryData,
  XvmPlayModeFilter,
  XvmPlayModeUpdate,
  XvmPlayModeValue,
  XvmResultUpdate,
} from './types';

// 同一オリジン前提。相対パスで叩くので配信パスに依存しない。
// 状態変更系と設定取得等には、サーバー起動ごとに変わるCSRFトークンが
// 必要（外部サイトからのローカルAPI呼び出し対策）。トークンは
// 同一オリジンでだけ読める /api/csrf-token から取得してキャッシュする。
let csrfTokenPromise: Promise<string> | null = null;
let csrfToken: string | null = null;
let shutdownRequested = false;

function getCsrfToken(): Promise<string> {
  if (!csrfTokenPromise) {
    csrfTokenPromise = fetch('api/csrf-token')
      .then(async (res) => {
        if (!res.ok) throw new Error('CSRFトークンを取得できませんでした');
        const body = (await res.json()) as { csrf_token?: unknown };
        csrfToken = String(body.csrf_token ?? '');
        return csrfToken;
      })
      .catch((err) => {
        csrfTokenPromise = null; // 次回リクエストで再取得できるようにする
        throw err;
      });
  }
  return csrfTokenPromise;
}

async function fetchWithCsrf(path: string, init?: RequestInit): Promise<Response> {
  const token = await getCsrfToken();
  return fetch(path, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': token,
      ...(init?.headers ?? {}),
    },
  });
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetchWithCsrf(path, init);
  } catch {
    throw new Error('サーバーに接続できませんでした');
  }
  if (!res.ok) {
    let detail = '';
    try {
      const body = (await res.json()) as { detail?: unknown; message?: unknown };
      detail = String(body.detail ?? body.message ?? '');
    } catch {
      /* JSONでないエラー本文は無視 */
    }
    throw new Error(detail || `サーバーエラー (HTTP ${res.status})`);
  }
  return (await res.json()) as T;
}

function postJson<T>(path: string, body?: unknown): Promise<T> {
  return fetchJson<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function getHealth(): Promise<HealthData> {
  return fetchJson<HealthData>('api/health');
}

export function getSettings(): Promise<Settings> {
  return fetchJson<Settings>('api/settings');
}

export function putSettings(partial: Partial<Settings>): Promise<Settings> {
  return fetchJson<Settings>('api/settings', {
    method: 'PUT',
    body: JSON.stringify(partial),
  });
}

export async function searchPlayers(q: string): Promise<SearchResult[]> {
  const data = await fetchJson<{ results: SearchResult[] }>(
    `api/search?q=${encodeURIComponent(q)}`,
  );
  return data.results ?? [];
}

export function getPlayer(nickname: string, mode: string, refresh: boolean): Promise<PlayerData> {
  const params = new URLSearchParams({ nickname, mode, refresh: refresh ? '1' : '0' });
  return fetchJson<PlayerData>(`api/player?${params.toString()}`);
}

export function getPlaystyle(
  nickname: string,
  mode: string,
  refresh: boolean,
  divMinBattles: number,
): Promise<PlaystyleData> {
  const params = new URLSearchParams({
    nickname,
    mode,
    refresh: refresh ? '1' : '0',
    div_min_battles: String(divMinBattles),
  });
  return fetchJson<PlaystyleData>(`api/player/playstyle?${params.toString()}`);
}

export function getCorrelation(
  nickname: string,
  mode: string,
  minBattles: number,
): Promise<CorrelationData> {
  // 艦種/Tier/国家の絞り込みは points に対してフロント側で行う（集計も再計算）
  const params = new URLSearchParams({
    nickname,
    mode,
    min_battles: String(minBattles),
  });
  return fetchJson<CorrelationData>(`api/player/correlation?${params.toString()}`);
}

export function getShips(
  nickname: string,
  mode: string,
  minBattles: number,
  k: number,
): Promise<ShipsData> {
  const params = new URLSearchParams({
    nickname,
    mode,
    min_battles: String(minBattles),
    k: String(k),
  });
  return fetchJson<ShipsData>(`api/player/ships?${params.toString()}`);
}

/**
 * 艦艇別CSVをダウンロードする。CSV取得もCSRFトークン必須のため、
 * 素のリンクではなくfetchで取得してBlobとして保存する。
 */
export async function downloadShipsCsv(nickname: string, mode: string): Promise<void> {
  const params = new URLSearchParams({ nickname, mode });
  let res: Response;
  try {
    res = await fetchWithCsrf(`api/player/ships.csv?${params.toString()}`);
  } catch {
    throw new Error('サーバーに接続できませんでした');
  }
  if (!res.ok) {
    throw new Error(`CSVを取得できませんでした (HTTP ${res.status})`);
  }
  const blob = await res.blob();
  const disposition = res.headers.get('Content-Disposition') ?? '';
  const match = disposition.match(/filename\*=UTF-8''([^;]+)/);
  const filename = match ? decodeURIComponent(match[1]) : 'wows_stats.csv';
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function getHistory(
  nickname: string,
  mode: string,
  refresh: boolean,
): Promise<HistoryData> {
  const params = new URLSearchParams({ nickname, mode, refresh: refresh ? '1' : '0' });
  return fetchJson<HistoryData>(`api/player/history?${params.toString()}`);
}

export function saveSnapshot(nickname: string): Promise<SnapshotSaveResult> {
  return postJson<SnapshotSaveResult>('api/player/snapshot', { nickname });
}

export function getReplays(): Promise<ReplaysData> {
  return fetchJson<ReplaysData>('api/replays');
}

export function shareReplay(filePath: string): Promise<ReplayShareResult> {
  return postJson<ReplayShareResult>('api/replays/share', { file_path: filePath });
}

export function launchToolkit(): Promise<ToolkitLaunchResult> {
  return postJson<ToolkitLaunchResult>('api/replays/toolkit/launch');
}

export function getXvm(refresh: boolean): Promise<XvmData> {
  return fetchJson<XvmData>(`api/xvm?refresh=${refresh ? '1' : '0'}`);
}

export function getXvmHistory(
  limit = 500,
  playMode: XvmPlayModeFilter = 'all',
  excludeUnknown?: boolean,
): Promise<XvmHistoryData> {
  // excludeUnknown 省略時はサーバー側の保存済み設定に従う
  const exclude =
    excludeUnknown === undefined ? '' : `&exclude_unknown=${excludeUnknown ? '1' : '0'}`;
  return fetchJson<XvmHistoryData>(
    `api/xvm/history?limit=${limit}&play_mode=${playMode}${exclude}`,
  );
}

export function updateXvmResult(matchId: number, result: string): Promise<XvmResultUpdate> {
  return postJson<XvmResultUpdate>('api/xvm/history/result', {
    match_id: matchId,
    result,
  });
}

export function updateXvmPlayMode(
  matchId: number,
  playMode: XvmPlayModeValue,
): Promise<XvmPlayModeUpdate> {
  return postJson<XvmPlayModeUpdate>(`api/xvm/history/${matchId}/play_mode`, {
    play_mode: playMode,
  });
}

export function shutdownServer(): Promise<{ ok: boolean; message?: string }> {
  return postJson<{ ok: boolean; message?: string }>('api/shutdown').then((result) => {
    shutdownRequested = true;
    return result;
  });
}

export function shutdownServerOnPageExit(shutdownOnClose: boolean): void {
  if (!shutdownOnClose || shutdownRequested) return;

  const requestShutdown = (token: string) => {
    if (shutdownRequested) return;
    shutdownRequested = true;
    void fetch('api/shutdown', {
      method: 'POST',
      keepalive: true,
      headers: {
        'Content-Type': 'application/json',
        'X-CSRF-Token': token,
      },
    }).catch(() => {
      shutdownRequested = false;
    });
  };

  if (csrfToken) {
    requestShutdown(csrfToken);
  } else if (csrfTokenPromise) {
    void csrfTokenPromise.then(requestShutdown).catch(() => {});
  }
}
