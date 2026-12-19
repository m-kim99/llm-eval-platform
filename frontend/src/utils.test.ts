import { describe, expect, it, vi } from 'vitest';
import { fmtCost, fmtDate, fmtMs, fmtNum, fmtPct, fmtScore, lineDiff, preview, relTime, scoreColor, SERIES } from './utils';

describe('fmtScore', () => {
  it('formats with 2 digits by default', () => {
    expect(fmtScore(0.8765)).toBe('0.88');
    expect(fmtScore(1)).toBe('1.00');
    expect(fmtScore(0)).toBe('0.00');
  });
  it('respects custom digits', () => {
    expect(fmtScore(0.12345, 3)).toBe('0.123');
    expect(fmtScore(0.5, 0)).toBe('1');
  });
  it('returns an em dash for missing or NaN values', () => {
    expect(fmtScore(null)).toBe('—');
    expect(fmtScore(undefined)).toBe('—');
    expect(fmtScore(NaN)).toBe('—');
  });
});

describe('fmtPct', () => {
  it('converts ratios to percentages', () => {
    expect(fmtPct(0.5)).toBe('50%');
    expect(fmtPct(1)).toBe('100%');
    expect(fmtPct(0)).toBe('0%');
    expect(fmtPct(0.8333, 1)).toBe('83.3%');
  });
  it('returns an em dash for missing or NaN values', () => {
    expect(fmtPct(null)).toBe('—');
    expect(fmtPct(undefined)).toBe('—');
    expect(fmtPct(NaN)).toBe('—');
  });
});

describe('fmtMs', () => {
  it('shows milliseconds below one second (rounded)', () => {
    expect(fmtMs(0)).toBe('0ms');
    expect(fmtMs(12.4)).toBe('12ms');
    expect(fmtMs(999)).toBe('999ms');
  });
  it('switches to seconds at 1000ms', () => {
    expect(fmtMs(1000)).toBe('1.00s');
    expect(fmtMs(2345)).toBe('2.35s');
    expect(fmtMs(61000)).toBe('61.00s');
  });
  it('returns an em dash for missing values', () => {
    expect(fmtMs(null)).toBe('—');
    expect(fmtMs(undefined)).toBe('—');
  });
});

describe('fmtCost', () => {
  it('shows $0 for zero', () => {
    expect(fmtCost(0)).toBe('$0');
  });
  it('uses 5 decimals for sub-cent amounts', () => {
    expect(fmtCost(0.00012)).toBe('$0.00012');
    expect(fmtCost(0.009)).toBe('$0.00900');
  });
  it('uses 3 decimals from one cent up', () => {
    expect(fmtCost(0.01)).toBe('$0.010');
    expect(fmtCost(1.23456)).toBe('$1.235');
  });
  it('returns an em dash for missing values', () => {
    expect(fmtCost(null)).toBe('—');
    expect(fmtCost(undefined)).toBe('—');
  });
});

describe('fmtNum', () => {
  it('groups thousands with the ko-KR locale', () => {
    expect(fmtNum(0)).toBe('0');
    expect(fmtNum(999)).toBe('999');
    expect(fmtNum(1234567)).toBe('1,234,567');
  });
  it('returns an em dash for missing values', () => {
    expect(fmtNum(null)).toBe('—');
    expect(fmtNum(undefined)).toBe('—');
  });
});

describe('fmtDate', () => {
  // vitest.config.ts pins TZ=UTC.
  it('treats naive timestamps from the backend as UTC', () => {
    expect(fmtDate('2024-03-05T14:07:00')).toBe(fmtDate('2024-03-05T14:07:00Z'));
  });
  it('formats month/day and time in Korean', () => {
    const out = fmtDate('2024-03-05T14:07:00Z');
    expect(out).toContain('03');
    expect(out).toContain('05');
    expect(out).toContain('02:07');
    expect(out).toContain('오후');
  });
  it('honours an explicit positive offset', () => {
    expect(fmtDate('2024-03-05T23:07:00+09:00')).toBe(fmtDate('2024-03-05T14:07:00Z'));
  });
  it('returns an em dash for empty values', () => {
    expect(fmtDate(null)).toBe('—');
    expect(fmtDate(undefined)).toBe('—');
    expect(fmtDate('')).toBe('—');
  });
  it('returns unparseable input unchanged', () => {
    expect(fmtDate('not a date')).toBe('not a date');
  });
});

describe('relTime', () => {
  const NOW = new Date('2024-06-01T12:00:00Z');
  const ago = (sec: number) => new Date(NOW.getTime() - sec * 1000).toISOString();

  it.each([
    [10, '방금 전'],
    [59, '방금 전'],
    [60, '1분 전'],
    [59 * 60, '59분 전'],
    [3600, '1시간 전'],
    [5 * 3600 + 30, '5시간 전'],
    [86400, '1일 전'],
    [3 * 86400 + 100, '3일 전'],
  ])('%is ago -> %s', (sec, label) => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    expect(relTime(ago(sec))).toBe(label);
  });

  it('treats naive timestamps as UTC', () => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    expect(relTime('2024-06-01T11:00:00')).toBe('1시간 전');
  });

  it('handles empty and invalid values', () => {
    expect(relTime(null)).toBe('—');
    expect(relTime(undefined)).toBe('—');
    expect(relTime('garbage')).toBe('garbage');
  });
});

describe('scoreColor', () => {
  it('is green at or above 0.8', () => {
    expect(scoreColor(0.8)).toBe('var(--green)');
    expect(scoreColor(1)).toBe('var(--green)');
  });
  it('is amber from 0.5 up to 0.8', () => {
    expect(scoreColor(0.5)).toBe('var(--amber)');
    expect(scoreColor(0.7999)).toBe('var(--amber)');
  });
  it('is red below 0.5', () => {
    expect(scoreColor(0.4999)).toBe('var(--red)');
    expect(scoreColor(0)).toBe('var(--red)');
  });
  it('is muted for missing values', () => {
    expect(scoreColor(null)).toBe('var(--muted)');
    expect(scoreColor(undefined)).toBe('var(--muted)');
  });
});

describe('SERIES', () => {
  it('has distinct hex colours', () => {
    expect(SERIES.length).toBeGreaterThanOrEqual(4);
    expect(new Set(SERIES).size).toBe(SERIES.length);
    SERIES.forEach((c) => expect(c).toMatch(/^#[0-9a-f]{6}$/i));
  });
});

describe('preview', () => {
  it('passes short strings through', () => {
    expect(preview('hello')).toBe('hello');
  });
  it('truncates long strings with an ellipsis', () => {
    expect(preview('abcdefghij', 4)).toBe('abcd…');
  });
  it('JSON-encodes objects', () => {
    expect(preview({ q: '서울' })).toBe('{"q":"서울"}');
  });
  it('JSON-encodes null and returns empty for undefined', () => {
    expect(preview(null)).toBe('null');
    expect(preview(undefined)).toBe('');
    expect(preview('')).toBe('');
  });
});

describe('lineDiff', () => {
  it('marks every line as same for identical input', () => {
    const d = lineDiff('a\nb\nc', 'a\nb\nc');
    expect(d.map((l) => l.type)).toEqual(['same', 'same', 'same']);
    expect(d.map((l) => [l.a, l.b])).toEqual([[1, 1], [2, 2], [3, 3]]);
  });

  it('detects an added line with its new line number', () => {
    const d = lineDiff('a\nc', 'a\nb\nc');
    expect(d).toEqual([
      { type: 'same', text: 'a', a: 1, b: 1 },
      { type: 'add', text: 'b', b: 2 },
      { type: 'same', text: 'c', a: 2, b: 3 },
    ]);
  });

  it('detects a removed line with its old line number', () => {
    const d = lineDiff('a\nb\nc', 'a\nc');
    expect(d).toEqual([
      { type: 'same', text: 'a', a: 1, b: 1 },
      { type: 'del', text: 'b', a: 2 },
      { type: 'same', text: 'c', a: 3, b: 2 },
    ]);
  });

  it('represents a changed line as del followed by add', () => {
    const d = lineDiff('hello\nworld', 'hello\nthere');
    expect(d.map((l) => `${l.type}:${l.text}`)).toEqual(['same:hello', 'del:world', 'add:there']);
  });

  it('handles appended and trailing lines', () => {
    expect(lineDiff('a', 'a\nb\nc').map((l) => l.type)).toEqual(['same', 'add', 'add']);
    expect(lineDiff('a\nb\nc', 'a').map((l) => l.type)).toEqual(['same', 'del', 'del']);
  });

  it('keeps the longest common subsequence', () => {
    const d = lineDiff('x\na\nb\ny', 'a\nz\nb');
    expect(d.filter((l) => l.type === 'same').map((l) => l.text)).toEqual(['a', 'b']);
    expect(d.filter((l) => l.type === 'del').map((l) => l.text).sort()).toEqual(['x', 'y']);
    expect(d.filter((l) => l.type === 'add').map((l) => l.text)).toEqual(['z']);
  });

  it('can rebuild both sides from the diff', () => {
    const a = 'You are helpful.\nAnswer: {{q}}\nBe brief.';
    const b = 'You are a helpful assistant.\nAnswer: {{q}}\nCite sources.\nBe brief.';
    const d = lineDiff(a, b);
    expect(d.filter((l) => l.type !== 'add').map((l) => l.text).join('\n')).toBe(a);
    expect(d.filter((l) => l.type !== 'del').map((l) => l.text).join('\n')).toBe(b);
  });

  it('handles two empty inputs', () => {
    // ''.split('\n') is [''], so two empty texts are one identical empty line.
    expect(lineDiff('', '')).toEqual([{ type: 'same', text: '', a: 1, b: 1 }]);
  });

  it('handles one empty side', () => {
    const d = lineDiff('', 'a\nb');
    expect(d.filter((l) => l.type === 'add').map((l) => l.text)).toEqual(['a', 'b']);
    expect(d.filter((l) => l.type === 'same')).toEqual([]);
    const r = lineDiff('a\nb', '');
    expect(r.filter((l) => l.type === 'del').map((l) => l.text)).toEqual(['a', 'b']);
  });
});

describe('edge cases fixed later', () => {
  it('fmtMs rounds before switching to seconds and guards NaN', () => {
    expect(fmtMs(999.6)).toBe('1.00s');
    expect(fmtMs(NaN)).toBe('—');
  });
  it('fmtCost and fmtNum guard NaN and format negatives', () => {
    expect(fmtCost(NaN)).toBe('—');
    expect(fmtCost(-0.5)).toBe('-$0.500');
    expect(fmtNum(NaN)).toBe('—');
  });
  it('fmtDate understands negative offsets', () => {
    expect(fmtDate('2024-03-05T09:07:00-05:00')).toBe(fmtDate('2024-03-05T14:07:00Z'));
  });
});
