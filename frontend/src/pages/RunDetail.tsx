import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api, isActive, RunResult } from '../api';
import { Drawer, Empty, ErrorBanner, Kpi, Loading, PageHeader, PassBadge, Progress, ScorePill, StatusBadge, Tags, useAsync, usePolling, useToast } from '../components/ui';
import { fmtCost, fmtDate, fmtMs, fmtNum, fmtPct, fmtScore, preview, scoreColor, CHART } from '../utils';

export default function RunDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const run = useAsync(() => api.getRun(id!), [id]);
  const results = useAsync(() => api.getResults(id!), [id]);
  const r = run.data;
  const active = !!r && isActive(r.status);
  usePolling(() => { run.reload(true); results.reload(true); }, active, 2000);

  const [filter, setFilter] = useState<'all' | 'fail' | 'error'>('all');
  const [q, setQ] = useState('');
  const [open, setOpen] = useState<RunResult | null>(null);

  const rows = useMemo(() => (results.data ?? []).filter((x) => {
    if (filter === 'fail' && !(x.status === 'ok' && x.passed === false)) return false;
    if (filter === 'error' && x.status !== 'error') return false;
    if (q && !`${JSON.stringify(x.case_snapshot.inputs)} ${x.output ?? ''} ${x.case_snapshot.expected_output ?? ''}`.toLowerCase().includes(q.toLowerCase())) return false;
    return true;
  }), [results.data, filter, q]);

  if (run.loading && !r) return <Loading />;
  if (!r) return <ErrorBanner msg={run.error ?? '실행을 찾을 수 없습니다'} onRetry={() => { run.reload(); results.reload(); }} />;

  const s = r.summary ?? {};
  const scorerData = Object.entries(s.scorers ?? {}).map(([name, v]) => ({ name, mean: v.mean ?? 0, pass_rate: v.pass_rate, n: v.n, skipped: v.skipped }));
  const scorerNames = Object.keys(s.scorers ?? {}).length ? Object.keys(s.scorers ?? {}) : (r.scorers ?? []).map((x) => x.name || x.type);
  const failCount = (results.data ?? []).filter((x) => x.status === 'ok' && x.passed === false).length;
  const errCount = (results.data ?? []).filter((x) => x.status === 'error').length;

  const act = async (fn: () => Promise<unknown>, msg: string, after?: (v: unknown) => void) => {
    try { const v = await fn(); toast.success(msg); after ? after(v) : (run.reload(true), results.reload(true)); } catch (e) { toast.error(e); }
  };

  return (
    <div className="page">
      <div className="crumbs"><Link to="/runs">실행</Link> / #{r.id}</div>
      <PageHeader
        title={<>{r.name || `실행 #${r.id}`} <StatusBadge status={r.status} /></>}
        desc={<span className="meta-line">
          <span className="mono">{r.provider}/{r.model}</span>
          <span>·</span><Link to={r.prompt_id ? `/prompts/${r.prompt_id}` : '/prompts'} className="link">{r.prompt_name} v{r.prompt_version_number}</Link>
          <span>·</span><Link to={`/datasets/${r.dataset_id}`} className="link">{r.dataset_name}</Link>
          <span>·</span><span>통과 기준 {r.pass_threshold}</span>
          <span>·</span><span>{fmtDate(r.created_at)}</span>
        </span>}
        actions={<>
          {active && <button className="btn btn-danger-ghost" onClick={() => act(() => api.cancelRun(r.id), '취소를 요청했습니다.')}>■ 취소</button>}
          {!active && <button className="btn" onClick={() => act(() => api.rerun(r.id), '재실행을 시작했습니다.', (v) => nav(`/runs/${(v as { id: number }).id}`))}>↻ 재실행</button>}
          <a className="btn" href={api.exportRunUrl(r.id)} download>⇩ CSV</a>
          <Link className="btn" to={`/compare?run_ids=${r.id}`}>⇄ 비교</Link>
        </>}
      />

      {(active || r.status === 'queued') && (
        <div className="card progress-card">
          <div className="row-between"><b>{r.status === 'queued' ? '대기 중…' : '평가 진행 중…'}</b><span className="muted small">2초마다 갱신</span></div>
          <Progress value={r.completed_cases} max={r.total_cases} status={r.status} />
        </div>
      )}
      {r.error && <div className="banner banner-error">{r.error}</div>}

      <div className="kpi-grid kpi-6">
        <Kpi label="종합 평균" value={fmtScore(s.overall?.mean)} sub={`중앙값 ${fmtScore(s.overall?.median)}`} accent={scoreColor(s.overall?.mean)} />
        <Kpi label="통과율" value={fmtPct(s.overall?.pass_rate, 1)} sub={`${s.overall?.passed ?? 0} 통과 · ${s.overall?.failed ?? 0} 실패 · ${s.overall?.errors ?? 0} 오류`} accent="var(--green)" />
        <Kpi label="지연 p50" value={fmtMs(s.latency?.p50)} sub={`평균 ${fmtMs(s.latency?.mean)}`} />
        <Kpi label="지연 p95" value={fmtMs(s.latency?.p95)} sub={`최대 ${fmtMs(s.latency?.max)}`} />
        <Kpi label="토큰" value={fmtNum((s.tokens?.input ?? 0) + (s.tokens?.output ?? 0))} sub={`입력 ${fmtNum(s.tokens?.input)} · 출력 ${fmtNum(s.tokens?.output)}`} />
        <Kpi label="비용" value={fmtCost(s.cost_usd)} sub={`${r.completed_cases}/${r.total_cases} 케이스`} />
      </div>

      <div className="grid-3">
        <div className="card">
          <div className="card-head"><h3>채점기별 평균</h3></div>
          {scorerData.length === 0 ? <Empty title="데이터 없음" /> : (
            <div style={{ height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={scorerData} layout="vertical" margin={{ left: 10, right: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} horizontal={false} />
                  <XAxis type="number" domain={[0, 1]} tick={{ fontSize: 12, fill: CHART.axis }} />
                  <YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 12, fill: CHART.text }} />
                  <Tooltip formatter={(v: unknown) => (typeof v === 'number' ? v.toFixed(3) : '—')} contentStyle={{ borderRadius: 10, fontSize: 13 }} />
                  <Bar dataKey="mean" name="평균" radius={[0, 6, 6, 0]} barSize={18}>
                    {scorerData.map((d) => <Cell key={d.name} fill={d.mean >= 0.8 ? '#10b981' : d.mean >= 0.5 ? '#f59e0b' : '#ef4444'} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
        <div className="card">
          <div className="card-head"><h3>점수 분포</h3></div>
          {!(s.histogram ?? []).length ? <Empty title="데이터 없음" /> : (
            <div style={{ height: 240 }}>
              <ResponsiveContainer>
                <BarChart data={s.histogram} margin={{ left: -20, right: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} vertical={false} />
                  <XAxis dataKey="bin" tick={{ fontSize: 11, fill: CHART.axis }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: CHART.axis }} />
                  <Tooltip contentStyle={{ borderRadius: 10, fontSize: 13 }} />
                  <Bar dataKey="count" name="케이스 수" fill="#6366f1" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
        <div className="card">
          <div className="card-head"><h3>태그별 성능</h3></div>
          {!Object.keys(s.by_tag ?? {}).length ? <Empty title="태그 없음" /> : (
            <table className="table table-compact">
              <thead><tr><th>태그</th><th className="num">n</th><th className="num">평균</th><th className="num">통과율</th></tr></thead>
              <tbody>
                {Object.entries(s.by_tag ?? {}).sort((a, b) => (a[1].mean ?? 0) - (b[1].mean ?? 0)).map(([t, v]) => (
                  <tr key={t}><td><span className="tag">{t}</span></td><td className="num">{v.n}</td><td className="num"><ScorePill v={v.mean} /></td><td className="num">{fmtPct(v.pass_rate)}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h3>케이스별 결과</h3>
          <div className="row gap">
            <div className="seg">
              <button className={filter === 'all' ? 'active' : ''} onClick={() => setFilter('all')}>전체 {results.data?.length ?? 0}</button>
              <button className={filter === 'fail' ? 'active' : ''} onClick={() => setFilter('fail')}>실패만 {failCount}</button>
              <button className={filter === 'error' ? 'active' : ''} onClick={() => setFilter('error')}>오류만 {errCount}</button>
            </div>
            <input className="input search" placeholder="입력·출력 검색…" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        {results.loading && !results.data ? <Loading /> : rows.length === 0 ? <Empty title="표시할 결과가 없습니다" /> : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th><th>입력</th><th>출력</th><th>판정</th><th className="num">종합</th>
                  {scorerNames.map((n) => <th key={n} className="num">{n}</th>)}
                  <th className="num">지연</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((x) => (
                  <tr key={x.id} className={`clickable ${x.status === 'error' ? 'row-error' : x.passed === false ? 'row-fail' : ''}`} onClick={() => setOpen(x)}>
                    <td className="muted">{x.position + 1}</td>
                    <td><code className="json-preview">{preview(x.case_snapshot.inputs, 80)}</code></td>
                    <td className="clamp-cell">{x.status === 'error' ? <span className="red">{preview(x.error, 80)}</span> : preview(x.output, 100)}</td>
                    <td><PassBadge passed={x.passed} status={x.status} /></td>
                    <td className="num"><ScorePill v={x.overall_score} /></td>
                    {scorerNames.map((n) => {
                      const sc = x.scores?.[n];
                      return <td key={n} className="num">{sc?.skipped ? <span className="muted small">skip</span> : <span style={{ color: scoreColor(sc?.score) }}>{fmtScore(sc?.score)}</span>}</td>;
                    })}
                    <td className="num muted">{fmtMs(x.latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {open && <ResultDrawer res={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function ResultDrawer({ res, onClose }: { res: RunResult; onClose: () => void }) {
  return (
    <Drawer title={<>케이스 #{res.position + 1} <PassBadge passed={res.passed} status={res.status} /> <ScorePill v={res.overall_score} /></>} onClose={onClose}>
      <div className="stack">
        <div className="fields-4">
          <div><div className="label">지연</div>{fmtMs(res.latency_ms)}</div>
          <div><div className="label">토큰 (입/출)</div>{fmtNum(res.input_tokens)} / {fmtNum(res.output_tokens)}</div>
          <div><div className="label">비용</div>{fmtCost(res.cost_usd)}</div>
          <div><div className="label">태그</div><Tags tags={res.case_snapshot.tags} /></div>
        </div>
        <div>
          <div className="label">채점 결과</div>
          <div className="score-cards">
            {Object.entries(res.scores ?? {}).map(([n, sc]) => (
              <div key={n} className={`score-card ${sc.skipped ? 'skipped' : sc.passed ? 'ok' : 'bad'}`}>
                <div className="row-between">
                  <b>{n} <span className="muted small mono">{sc.type}</span></b>
                  <span>{sc.skipped ? <span className="badge">건너뜀</span> : <><ScorePill v={sc.score} /> <PassBadge passed={sc.passed} /></>}</span>
                </div>
                {sc.reason && <div className="small reason">{sc.reason}</div>}
              </div>
            ))}
          </div>
        </div>
        {res.error && <div className="banner banner-error">{res.error}</div>}
        <div><div className="label">모델 출력</div><pre className="code">{res.output ?? '(없음)'}</pre></div>
        <div><div className="label">기대 출력</div><pre className="code code-soft">{res.case_snapshot.expected_output ?? '(없음)'}</pre></div>
        {res.system_prompt && <div><div className="label">시스템 프롬프트</div><pre className="code code-soft">{res.system_prompt}</pre></div>}
        <div><div className="label">렌더링된 프롬프트</div><pre className="code code-soft">{res.rendered_prompt}</pre></div>
        <div><div className="label">입력 / 기준</div><pre className="code code-soft">{JSON.stringify({ inputs: res.case_snapshot.inputs, criteria: res.case_snapshot.criteria }, null, 2)}</pre></div>
      </div>
    </Drawer>
  );
}
