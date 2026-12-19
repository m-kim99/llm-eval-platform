import { Fragment, useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Legend, PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api, CompareData } from '../api';
import { Empty, ErrorBanner, Loading, PageHeader, ScorePill, StatusBadge, Tags, useAsync, useToast } from '../components/ui';
import { fmtCost, fmtMs, fmtPct, fmtScore, preview, scoreColor, SERIES, CHART } from '../utils';

export default function Compare() {
  const [sp, setSp] = useSearchParams();
  const ids = useMemo(() => (sp.get('run_ids') ?? '').split(',').map(Number).filter((n) => n > 0), [sp]);
  const runs = useAsync(api.listRuns, []);
  const toast = useToast();
  const [sel, setSel] = useState<number[]>(ids);
  useEffect(() => setSel(ids), [ids]);

  const [data, setData] = useState<CompareData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (ids.length < 2) { setData(null); return; }
    setLoading(true);
    api.compare(ids).then((d) => { setData(d); setErr(null); }).catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [ids.join(',')]); // eslint-disable-line

  const toggle = (id: number) =>
    setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= 4 ? (toast.info('최대 4개까지 선택할 수 있습니다.'), s) : [...s, id]));

  // 선택된 실행은 상태와 관계없이 보여 줘서 언제든 선택을 해제할 수 있게 한다
  const completed = (runs.data ?? []).filter((r) => sel.includes(r.id) || r.status === 'completed' || r.status === 'cancelled' || r.status === 'running');

  return (
    <div className="page">
      <PageHeader title="비교" desc="2~4개 실행을 나란히 비교하고, 기준(첫 번째) 실행 대비 회귀를 찾아보세요." />
      <div className="card">
        <div className="card-head">
          <h3>실행 선택 <span className="muted small">({sel.length}/4)</span></h3>
          <button className="btn btn-primary" disabled={sel.length < 2} onClick={() => setSp({ run_ids: sel.join(',') })}>비교하기</button>
        </div>
        {runs.loading && !runs.data ? <Loading /> : completed.length === 0 ? <Empty title="비교할 실행이 없습니다" /> : (
          <div className="pick-grid">
            {completed.slice(0, 40).map((r) => {
              const idx = sel.indexOf(r.id);
              return (
                <label key={r.id} className={`pick ${idx >= 0 ? 'on' : ''}`}>
                  <input type="checkbox" checked={idx >= 0} onChange={() => toggle(r.id)} />
                  <div className="pick-body">
                    <div className="row-between"><b className="clamp-1">{r.name || `#${r.id}`}</b>{idx >= 0 ? <span className="dot" style={{ background: SERIES[idx] }}>{idx === 0 ? '기준' : idx + 1}</span> : <StatusBadge status={r.status} />}</div>
                    <div className="muted small clamp-1">{r.model} · {r.prompt_name} v{r.prompt_version_number} · {r.dataset_name}</div>
                    <div className="small">점수 <b style={{ color: scoreColor(r.summary?.overall?.mean) }}>{fmtScore(r.summary?.overall?.mean)}</b> · 통과 {fmtPct(r.summary?.overall?.pass_rate)}</div>
                  </div>
                </label>
              );
            })}
          </div>
        )}
      </div>

      {ids.length < 2 ? null : loading && !data ? <Loading label="비교 데이터 계산 중…" /> : err ? <ErrorBanner msg={err} /> : data && <CompareView d={data} />}
    </div>
  );
}

function CompareView({ d }: { d: CompareData }) {
  const [onlyReg, setOnlyReg] = useState(false);
  const [sortDelta, setSortDelta] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const label = (id: number) => {
    const r = d.runs.find((x) => x.id === id);
    return r ? `#${r.id} ${r.model}` : `#${id}`;
  };
  const color = (id: number) => SERIES[d.runs.findIndex((r) => r.id === id) % SERIES.length];

  const scorerChart = d.scorer_names.map((n) => {
    const row: Record<string, string | number | null> = { scorer: n };
    d.runs.forEach((r) => { row[`r${r.id}`] = r.summary?.scorers?.[n]?.mean ?? null; });
    return row;
  });
  const radar = [...d.scorer_names.map((n) => ({ axis: n, ...Object.fromEntries(d.runs.map((r) => [`r${r.id}`, r.summary?.scorers?.[n]?.mean ?? 0])) })),
    { axis: '통과율', ...Object.fromEntries(d.runs.map((r) => [`r${r.id}`, r.summary?.overall?.pass_rate ?? 0])) }];

  const regressions = d.cases.filter((c) => c.regression).length;
  const cases = useMemo(() => {
    let c = onlyReg ? d.cases.filter((x) => x.regression) : d.cases;
    if (sortDelta) c = [...c].sort((a, b) => (a.delta ?? 0) - (b.delta ?? 0));
    return c;
  }, [d, onlyReg, sortDelta]);

  const best = (vals: (number | null | undefined)[], higher = true) => {
    const v = vals.filter((x): x is number => typeof x === 'number');
    if (!v.length) return null;
    return higher ? Math.max(...v) : Math.min(...v);
  };
  const kpis: { label: string; get: (r: CompareData['runs'][number]) => number | null | undefined; fmt: (v: number | null | undefined) => string; higher: boolean }[] = [
    { label: '종합 평균', get: (r) => r.summary?.overall?.mean, fmt: (v) => fmtScore(v), higher: true },
    { label: '통과율', get: (r) => r.summary?.overall?.pass_rate, fmt: (v) => fmtPct(v, 1), higher: true },
    { label: '지연 p50', get: (r) => r.summary?.latency?.p50, fmt: fmtMs, higher: false },
    { label: '지연 p95', get: (r) => r.summary?.latency?.p95, fmt: fmtMs, higher: false },
    { label: '비용', get: (r) => r.summary?.cost_usd, fmt: fmtCost, higher: false },
    ...d.scorer_names.map((n) => ({ label: n, get: (r: CompareData['runs'][number]) => r.summary?.scorers?.[n]?.mean, fmt: (v: number | null | undefined) => fmtScore(v), higher: true })),
  ];

  return (
    <>
      <div className="grid-2">
        <div className="card">
          <div className="card-head"><h3>채점기별 평균</h3></div>
          <div style={{ height: 300 }}>
            <ResponsiveContainer>
              <BarChart data={scorerChart} margin={{ left: -20, right: 10 }}>
                <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} vertical={false} />
                <XAxis dataKey="scorer" tick={{ fontSize: 12, fill: CHART.axis }} />
                <YAxis domain={[0, 1]} tick={{ fontSize: 12, fill: CHART.axis }} />
                <Tooltip formatter={(v: number) => (typeof v === 'number' ? v.toFixed(3) : '—')} contentStyle={{ borderRadius: 10, fontSize: 13 }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                {d.runs.map((r, i) => <Bar key={r.id} dataKey={`r${r.id}`} name={label(r.id)} fill={SERIES[i]} radius={[4, 4, 0, 0]} />)}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h3>레이더</h3></div>
          <div style={{ height: 300 }}>
            <ResponsiveContainer>
              <RadarChart data={radar} outerRadius="72%">
                <PolarGrid stroke={CHART.grid} />
                <PolarAngleAxis dataKey="axis" tick={{ fontSize: 12, fill: CHART.text }} />
                <PolarRadiusAxis domain={[0, 1]} tick={{ fontSize: 10 }} angle={90} />
                {d.runs.map((r, i) => <Radar key={r.id} dataKey={`r${r.id}`} name={label(r.id)} stroke={SERIES[i]} fill={SERIES[i]} fillOpacity={0.15} strokeWidth={2} />)}
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Tooltip formatter={(v: unknown) => (typeof v === 'number' ? v.toFixed(3) : '—')} />
              </RadarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="grid-2-1">
        <div className="card">
          <div className="card-head"><h3>지표 비교</h3><span className="muted small">굵게 = 최고값</span></div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>지표</th>{d.runs.map((r, i) => (
                  <th key={r.id} className="num">
                    <Link to={`/runs/${r.id}`} className="run-chip" style={{ borderColor: SERIES[i] }}>
                      <span className="dot-sm" style={{ background: SERIES[i] }} />{r.id === d.baseline_id ? '기준 ' : ''}#{r.id}
                    </Link>
                    <div className="muted small mono">{r.model}</div>
                    <div className="muted small">{r.prompt_name} v{r.prompt_version_number}</div>
                  </th>
                ))}</tr>
              </thead>
              <tbody>
                {kpis.map((k) => {
                  const b = best(d.runs.map(k.get), k.higher);
                  return (
                    <tr key={k.label}>
                      <td>{k.label}</td>
                      {d.runs.map((r) => {
                        const v = k.get(r);
                        return <td key={r.id} className={`num ${v === b && d.runs.length > 1 ? 'best' : ''}`}>{k.fmt(v)}</td>;
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <div className="card-head"><h3>기준 대비 승/무/패</h3></div>
          <div className="stack">
            {d.win_loss.filter((w) => w.run_id !== d.baseline_id).map((w) => {
              const tot = w.wins + w.ties + w.losses || 1;
              return (
                <div key={w.run_id}>
                  <div className="row-between small"><b style={{ color: color(w.run_id) }}>{label(w.run_id)}</b><span className="muted">vs {label(d.baseline_id)}</span></div>
                  <div className="wtl">
                    <div className="w" style={{ width: `${(w.wins / tot) * 100}%` }}>{w.wins > 0 && w.wins}</div>
                    <div className="t" style={{ width: `${(w.ties / tot) * 100}%` }}>{w.ties > 0 && w.ties}</div>
                    <div className="l" style={{ width: `${(w.losses / tot) * 100}%` }}>{w.losses > 0 && w.losses}</div>
                  </div>
                  <div className="muted small">승 {w.wins} · 무 {w.ties} · 패 {w.losses}</div>
                </div>
              );
            })}
            <div className={`banner ${regressions ? 'banner-warn' : 'banner-ok'}`}>
              {regressions ? `회귀 의심 케이스 ${regressions}개 — 기준보다 점수가 하락했습니다.` : '회귀 케이스가 없습니다.'}
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h3>케이스별 비교 <span className="muted small">({cases.length})</span></h3>
          <div className="row gap">
            <label className="check"><input type="checkbox" checked={onlyReg} onChange={(e) => setOnlyReg(e.target.checked)} /> 회귀만</label>
            <label className="check"><input type="checkbox" checked={sortDelta} onChange={(e) => setSortDelta(e.target.checked)} /> 변화량 순 정렬</label>
          </div>
        </div>
        {cases.length === 0 ? <Empty title="표시할 케이스가 없습니다" /> : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 28 }} /><th>입력</th><th>태그</th>
                  {d.runs.map((r, i) => <th key={r.id} className="num"><span className="dot-sm" style={{ background: SERIES[i] }} />#{r.id}</th>)}
                  <th className="num">Δ (최신−기준)</th>
                </tr>
              </thead>
              <tbody>
                {cases.map((c) => (
                  <Fragment key={c.key}>
                    <tr className={`clickable ${c.regression ? 'row-fail' : ''}`} onClick={() => setExpanded(expanded === c.key ? null : c.key)}>
                      <td className="muted">{expanded === c.key ? '▾' : '▸'}</td>
                      <td><code className="json-preview">{preview(c.inputs, 90)}</code></td>
                      <td><Tags tags={c.tags} /></td>
                      {d.runs.map((r) => {
                        const cell = c.cells.find((x) => x.run_id === r.id);
                        return <td key={r.id} className="num">{cell?.status === 'error' ? <span className="badge badge-failed">오류</span> : <ScorePill v={cell?.overall_score} />}</td>;
                      })}
                      <td className="num"><Delta v={c.delta} /></td>
                    </tr>
                    {expanded === c.key && (
                      <tr className="expand-row">
                        <td colSpan={d.runs.length + 4}>
                          {c.expected_output && <div className="expected"><span className="label">기대 출력</span> {c.expected_output}</div>}
                          <div className="side-by-side" style={{ gridTemplateColumns: `repeat(${d.runs.length}, minmax(0, 1fr))` }}>
                            {d.runs.map((r, i) => {
                              const cell = c.cells.find((x) => x.run_id === r.id);
                              return (
                                <div key={r.id} className="sbs-col" style={{ borderTopColor: SERIES[i] }}>
                                  <div className="row-between small"><b>#{r.id} {r.model}</b><span><ScorePill v={cell?.overall_score} /> {fmtMs(cell?.latency_ms)}</span></div>
                                  <div className="tags" style={{ margin: '6px 0' }}>
                                    {Object.entries(cell?.scores ?? {}).map(([n, v]) => <span key={n} className="tag" style={{ color: scoreColor(v) }}>{n}: {fmtScore(v)}</span>)}
                                  </div>
                                  <pre className="code">{cell?.output ?? '(결과 없음)'}</pre>
                                </div>
                              );
                            })}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

function Delta({ v }: { v: number | null }) {
  if (v === null || v === undefined) return <span className="muted">—</span>;
  const cls = v > 0.001 ? 'delta-up' : v < -0.001 ? 'delta-down' : 'delta-flat';
  return <span className={`delta ${cls}`}>{v > 0 ? '▲' : v < 0 ? '▼' : '•'} {Math.abs(v).toFixed(2)}</span>;
}
