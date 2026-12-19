import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api, DashboardData, isActive } from '../api';
import { Empty, ErrorBanner, Kpi, Loading, PageHeader, Progress, ScorePill, StatusBadge, useAsync, usePolling } from '../components/ui';
import { fmtCost, fmtMs, fmtPct, relTime, CHART } from '../utils';

type LbKey = keyof DashboardData['leaderboard'][number];

export default function Dashboard() {
  const { data, error, loading, reload } = useAsync(api.dashboard, []);
  const nav = useNavigate();
  const [sort, setSort] = useState<{ key: LbKey; dir: 1 | -1 }>({ key: 'overall_mean', dir: -1 });

  usePolling(() => reload(true), !!data && data.counts.active_runs > 0, 3000);

  const completed = useMemo(() => (data?.recent_runs ?? []).filter((r) => r.status === 'completed'), [data]);
  const avgScore = useMemo(() => {
    const v = completed.map((r) => r.summary?.overall?.mean).filter((x): x is number => typeof x === 'number');
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
  }, [completed]);
  const avgPass = useMemo(() => {
    const v = completed.map((r) => r.summary?.overall?.pass_rate).filter((x): x is number => typeof x === 'number');
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
  }, [completed]);

  const trend = useMemo(
    () => (data?.trend ?? []).map((t) => ({ ...t, label: `#${t.run_id}`, score: t.overall_mean, pass: t.pass_rate })),
    [data],
  );

  const board = useMemo(() => {
    const rows = [...(data?.leaderboard ?? [])];
    rows.sort((a, b) => {
      const x = a[sort.key], y = b[sort.key];
      if (x === null || x === undefined) return 1;
      if (y === null || y === undefined) return -1;
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
    return rows;
  }, [data, sort]);

  if (loading && !data) return <Loading />;
  if (error && !data) return <ErrorBanner msg={error} onRetry={() => reload()} />;
  if (!data) return null;

  const th = (key: LbKey, label: string, num = false) => (
    <th className={`sortable ${num ? 'num' : ''}`} onClick={() => setSort((s) => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : -1 }))}>
      {label} {sort.key === key ? (sort.dir === 1 ? '▲' : '▼') : <span className="muted">↕</span>}
    </th>
  );

  return (
    <div className="page">
      <PageHeader
        title="대시보드"
        desc="프롬프트 · 모델별 품질 추이와 최근 실행 현황을 한눈에 확인하세요."
        actions={<Link to="/runs/new" className="btn btn-primary">＋ 새 실행</Link>}
      />

      <div className="kpi-grid">
        <Kpi label="프롬프트" value={data.counts.prompts} sub={`데이터셋 ${data.counts.datasets}개`} />
        <Kpi label="테스트 케이스" value={data.counts.cases.toLocaleString()} />
        <Kpi label="전체 실행" value={data.counts.runs} sub={data.counts.active_runs > 0 ? <span className="live">● 진행 중 {data.counts.active_runs}</span> : '진행 중 없음'} />
        <Kpi label="평균 점수 (최근 완료)" value={avgScore === null ? '—' : avgScore.toFixed(2)} accent="var(--primary)" />
        <Kpi label="평균 통과율 (최근 완료)" value={fmtPct(avgPass)} accent="var(--green)" />
      </div>

      <div className="grid-2-1">
        <div className="card">
          <div className="card-head"><h3>품질 추이</h3><span className="muted small">실행 순서별 평균 점수 · 통과율</span></div>
          {trend.length === 0 ? (
            <Empty title="아직 완료된 실행이 없습니다" desc="실행을 완료하면 추이 그래프가 표시됩니다." />
          ) : (
            <div style={{ height: 280 }}>
              <ResponsiveContainer>
                <LineChart data={trend} margin={{ top: 10, right: 16, left: -10, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke={CHART.grid} vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 12, fill: CHART.axis }} />
                  <YAxis domain={[0, 1]} tick={{ fontSize: 12, fill: CHART.axis }} />
                  <Tooltip
                    contentStyle={{ borderRadius: 10, border: '1px solid var(--border)', fontSize: 13 }}
                    formatter={(v: number, n: string) => [typeof v === 'number' ? (n === '통과율' ? fmtPct(v) : v.toFixed(3)) : '—', n]}
                    labelFormatter={(_l, p) => {
                      const r = p?.[0]?.payload;
                      return r ? `${r.name || r.label} · ${r.model} · ${r.prompt_name} v${r.prompt_version}` : '';
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: 13 }} />
                  <Line type="monotone" dataKey="score" name="평균 점수" stroke="#6366f1" strokeWidth={2.5} dot={{ r: 3 }} connectNulls />
                  <Line type="monotone" dataKey="pass" name="통과율" stroke="#14b8a6" strokeWidth={2.5} dot={{ r: 3 }} connectNulls />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-head"><h3>최근 실행</h3><Link to="/runs" className="link small">전체 보기 →</Link></div>
          {data.recent_runs.length === 0 ? (
            <Empty title="실행 기록 없음" action={<Link to="/runs/new" className="btn btn-sm btn-primary">첫 실행 만들기</Link>} />
          ) : (
            <ul className="run-list">
              {data.recent_runs.slice(0, 8).map((r) => (
                <li key={r.id} onClick={() => nav(`/runs/${r.id}`)}>
                  <div className="run-list-main">
                    <div className="run-list-title">{r.name || `실행 #${r.id}`}</div>
                    <div className="muted small">{r.model} · {r.prompt_name} v{r.prompt_version_number} · {relTime(r.created_at)}</div>
                    {isActive(r.status) && <Progress value={r.completed_cases} max={r.total_cases} status={r.status} />}
                  </div>
                  <div className="run-list-side">
                    <StatusBadge status={r.status} />
                    {r.status === 'completed' && <ScorePill v={r.summary?.overall?.mean} />}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-head"><h3>리더보드</h3><span className="muted small">열 제목을 눌러 정렬</span></div>
        {board.length === 0 ? (
          <Empty title="리더보드가 비어 있습니다" desc="완료된 실행이 순위에 표시됩니다." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  {th('prompt_name', '프롬프트')}
                  {th('model', '모델')}
                  {th('dataset_name', '데이터셋')}
                  {th('overall_mean', '평균 점수', true)}
                  {th('pass_rate', '통과율', true)}
                  {th('latency_p50', '지연 p50', true)}
                  {th('cost_usd', '비용', true)}
                </tr>
              </thead>
              <tbody>
                {board.map((r, i) => (
                  <tr key={r.run_id} className="clickable" onClick={() => nav(`/runs/${r.run_id}`)}>
                    <td><span className={`rank rank-${i + 1}`}>{i + 1}</span></td>
                    <td><b>{r.prompt_name}</b> <span className="muted">v{r.prompt_version}</span></td>
                    <td><span className="mono">{r.model}</span></td>
                    <td>{r.dataset_name}</td>
                    <td className="num"><ScorePill v={r.overall_mean} /></td>
                    <td className="num">
                      <div className="mini-bar"><div style={{ width: fmtPct(r.pass_rate) === '—' ? 0 : `${(r.pass_rate ?? 0) * 100}%` }} /></div>
                      {fmtPct(r.pass_rate)}
                    </td>
                    <td className="num">{fmtMs(r.latency_p50)}</td>
                    <td className="num">{fmtCost(r.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
