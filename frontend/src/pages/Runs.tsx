import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, isActive } from '../api';
import { Empty, ErrorBanner, Loading, PageHeader, Progress, ScorePill, StatusBadge, useAsync, usePolling, useToast } from '../components/ui';
import { fmtCost, fmtMs, fmtPct, relTime } from '../utils';

export default function Runs() {
  const { data, error, loading, reload } = useAsync(api.listRuns, []);
  const nav = useNavigate();
  const toast = useToast();
  const [sel, setSel] = useState<number[]>([]);
  const [status, setStatus] = useState('all');
  const [q, setQ] = useState('');
  const anyActive = (data ?? []).some((r) => isActive(r.status));
  usePolling(() => reload(true), anyActive, 2000);

  const rows = useMemo(
    () => (data ?? []).filter((r) => (status === 'all' || r.status === status) &&
      (!q || `${r.name} ${r.model} ${r.prompt_name} ${r.dataset_name}`.toLowerCase().includes(q.toLowerCase()))),
    [data, status, q],
  );

  const toggle = (id: number) =>
    setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= 4 ? (toast.info('최대 4개까지 비교할 수 있습니다.'), s) : [...s, id]));

  const del = async (id: number) => {
    if (!confirm(`실행 #${id}을(를) 삭제할까요?`)) return;
    try { await api.deleteRun(id); setSel((s) => s.filter((x) => x !== id)); reload(true); } catch (e) { toast.error(e); }
  };

  return (
    <div className="page">
      <PageHeader
        title="실행"
        desc="프롬프트 버전 × 데이터셋 × 모델 조합의 평가 실행 목록입니다."
        actions={<>
          <button className="btn" disabled={sel.length < 2} onClick={() => nav(`/compare?run_ids=${sel.join(',')}`)}>⇄ 비교 ({sel.length})</button>
          <Link to="/runs/new" className="btn btn-primary">＋ 새 실행</Link>
        </>}
      />
      <div className="toolbar">
        <input className="input search" placeholder="이름, 모델, 프롬프트 검색…" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="seg">
          {[['all', '전체'], ['running', '실행 중'], ['completed', '완료'], ['failed', '실패'], ['cancelled', '취소됨']].map(([k, l]) => (
            <button key={k} className={status === k ? 'active' : ''} onClick={() => setStatus(k)}>{l}</button>
          ))}
        </div>
        {anyActive && <span className="live small">● 실시간 갱신 중</span>}
      </div>
      {loading && !data ? <Loading /> : error && !data ? <ErrorBanner msg={error} onRetry={reload} /> : rows.length === 0 ? (
        <div className="card"><Empty title="실행이 없습니다" action={<Link to="/runs/new" className="btn btn-primary">＋ 새 실행</Link>} /></div>
      ) : (
        <div className="card">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 36 }} />
                  <th>실행</th><th>상태</th><th>모델</th><th>프롬프트</th><th>데이터셋</th>
                  <th style={{ width: 160 }}>진행</th>
                  <th className="num">점수</th><th className="num">통과율</th><th className="num">p50</th><th className="num">비용</th><th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={`clickable ${sel.includes(r.id) ? 'selected' : ''}`} onClick={() => nav(`/runs/${r.id}`)}>
                    <td onClick={(e) => e.stopPropagation()}>
                      <input type="checkbox" checked={sel.includes(r.id)} onChange={() => toggle(r.id)} />
                    </td>
                    <td>
                      <div><b>{r.name || `실행 #${r.id}`}</b></div>
                      <div className="muted small">#{r.id} · {relTime(r.created_at)}</div>
                    </td>
                    <td><StatusBadge status={r.status} /></td>
                    <td><span className="mono small">{r.provider}/{r.model}</span></td>
                    <td>{r.prompt_name} <span className="muted">v{r.prompt_version_number}</span></td>
                    <td>{r.dataset_name}</td>
                    <td><Progress value={r.completed_cases} max={r.total_cases} status={r.status} /></td>
                    <td className="num"><ScorePill v={r.summary?.overall?.mean} /></td>
                    <td className="num">{fmtPct(r.summary?.overall?.pass_rate)}</td>
                    <td className="num">{fmtMs(r.summary?.latency?.p50)}</td>
                    <td className="num">{fmtCost(r.summary?.cost_usd)}</td>
                    <td onClick={(e) => e.stopPropagation()}><button className="icon-btn" title="삭제" onClick={() => del(r.id)}>🗑</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
