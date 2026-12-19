export const fmtScore = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : v.toFixed(digits);

export const fmtPct = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v) ? '—' : `${(v * 100).toFixed(digits)}%`;

const missing = (v: number | null | undefined): v is null | undefined =>
  v === null || v === undefined || Number.isNaN(v);

export const fmtMs = (v: number | null | undefined) => {
  if (missing(v)) return '—';
  const ms = Math.round(v);
  if (ms >= 1000) return `${(v / 1000).toFixed(2)}s`;
  return `${ms}ms`;
};

export const fmtCost = (v: number | null | undefined) => {
  if (missing(v)) return '—';
  if (v === 0) return '$0';
  const sign = v < 0 ? '-' : '';
  const a = Math.abs(v);
  return a < 0.01 ? `${sign}$${a.toFixed(5)}` : `${sign}$${a.toFixed(3)}`;
};

export const fmtNum = (v: number | null | undefined) =>
  missing(v) ? '—' : v.toLocaleString('ko-KR');

// 'Z' 나 ±HH:MM 오프셋이 없으면 UTC 로 간주한다 (백엔드가 naive UTC 를 보낼 수 있음)
const HAS_TZ = /([zZ]|[+-]\d{2}:?\d{2})$/;
const parseTs = (s: string) => new Date(HAS_TZ.test(s) ? s : s + 'Z');

export const fmtDate = (s: string | null | undefined) => {
  if (!s) return '—';
  const d = parseTs(s);
  if (Number.isNaN(d.getTime())) return s;
  return d.toLocaleString('ko-KR', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
};

export const relTime = (s: string | null | undefined) => {
  if (!s) return '—';
  const d = parseTs(s);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (Number.isNaN(diff)) return s;
  if (diff < 60) return '방금 전';
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  return `${Math.floor(diff / 86400)}일 전`;
};

export const scoreColor = (v: number | null | undefined) => {
  if (v === null || v === undefined) return 'var(--muted)';
  if (v >= 0.8) return 'var(--green)';
  if (v >= 0.5) return 'var(--amber)';
  return 'var(--red)';
};

// Literal colors for SVG presentation attributes (CSS var() is not resolved there in every browser)
export const CHART = { grid: '#e6e8ef', axis: '#6b7185', text: '#1a1d2b' };

export const SERIES = ['#6366f1', '#14b8a6', '#f59e0b', '#ec4899', '#3b82f6', '#8b5cf6'];

export const preview = (obj: unknown, max = 120) => {
  const s = typeof obj === 'string' ? obj : JSON.stringify(obj);
  if (!s) return '';
  return s.length > max ? s.slice(0, max) + '…' : s;
};

// Tiny LCS-based line diff
export type DiffLine = { type: 'same' | 'add' | 'del'; text: string; a?: number; b?: number };
export function lineDiff(aText: string, bText: string): DiffLine[] {
  const a = aText.split('\n');
  const b = bText.split('\n');
  const n = a.length, m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ type: 'same', text: a[i], a: i + 1, b: j + 1 }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push({ type: 'del', text: a[i], a: i + 1 }); i++; }
    else { out.push({ type: 'add', text: b[j], b: j + 1 }); j++; }
  }
  while (i < n) { out.push({ type: 'del', text: a[i], a: i + 1 }); i++; }
  while (j < m) { out.push({ type: 'add', text: b[j], b: j + 1 }); j++; }
  return out;
}
