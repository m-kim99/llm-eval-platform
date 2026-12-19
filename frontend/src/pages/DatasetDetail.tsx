import { useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api';
import { Empty, ErrorBanner, Loading, Modal, PageHeader, Tags, useAsync, useToast } from '../components/ui';
import { preview } from '../utils';

export default function DatasetDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const { data, error, loading, reload } = useAsync(() => api.getDataset(id!), [id]);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const fileRef = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState(false);

  if (loading && !data) return <Loading />;
  if (error || !data) return <ErrorBanner msg={error ?? '없음'} onRetry={reload} />;

  const onImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImporting(true);
    try {
      const r = await api.importCases(data.id, file);
      toast.success(`${r.imported}개 케이스를 가져왔습니다.`);
      reload(true);
    } catch (err) { toast.error(err); } finally { setImporting(false); e.target.value = ''; }
  };

  const delCase = async (cid: number) => {
    if (!confirm('이 케이스를 삭제할까요?')) return;
    try { await api.deleteCase(cid); reload(true); } catch (e) { toast.error(e); }
  };
  const delDs = async () => {
    if (!confirm(`'${data.name}' 데이터셋을 삭제할까요?`)) return;
    try { await api.deleteDataset(data.id); toast.success('삭제했습니다.'); nav('/datasets'); } catch (e) { toast.error(e); }
  };

  const cases = data.cases.filter((c) => !q || JSON.stringify(c).toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="page">
      <div className="crumbs"><Link to="/datasets">데이터셋</Link> / {data.name}</div>
      <PageHeader
        title={<>{data.name} <span className="badge badge-primary">{data.cases.length} 케이스</span></>}
        desc={data.description || '설명 없음'}
        actions={<>
          <input ref={fileRef} type="file" accept=".jsonl,.csv,.json" hidden onChange={onImport} />
          <button className="btn" onClick={() => fileRef.current?.click()} disabled={importing}>{importing ? '가져오는 중…' : '⇪ 파일 가져오기'}</button>
          <a className="btn" href={api.exportDatasetUrl(data.id)} download>⇩ 내보내기</a>
          <button className="btn btn-primary" onClick={() => setOpen(true)}>＋ 케이스 추가</button>
          <button className="btn btn-danger-ghost" onClick={delDs}>삭제</button>
        </>}
      />
      <div className="toolbar">
        <input className="input search" placeholder="케이스 검색…" value={q} onChange={(e) => setQ(e.target.value)} />
        <span className="muted small hint">JSONL 예: <code className="hint-code">{'{"inputs":{"question":"..."},"expected_output":"...","criteria":{"must_include":["..."]},"tags":["easy"]}'}</code></span>
      </div>
      <div className="card">
        {cases.length === 0 ? (
          <Empty title="케이스가 없습니다" desc="직접 추가하거나 파일을 가져오세요." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th style={{ width: 50 }}>ID</th><th>입력</th><th>기대 출력</th><th>필수 포함</th><th>태그</th><th /></tr></thead>
              <tbody>
                {cases.map((c) => {
                  const must = (c.criteria?.must_include as string[] | undefined) ?? [];
                  return (
                    <tr key={c.id}>
                      <td className="muted">{c.id}</td>
                      <td><code className="json-preview">{preview(c.inputs, 140)}</code></td>
                      <td className="clamp-cell">{c.expected_output ?? <span className="muted">—</span>}</td>
                      <td>{Array.isArray(must) && must.length ? <span className="tags">{must.map((m) => <span key={m} className="tag tag-var">{m}</span>)}</span> : <span className="muted">—</span>}</td>
                      <td><Tags tags={c.tags} /></td>
                      <td><button className="icon-btn" title="삭제" onClick={() => delCase(c.id)}>🗑</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {open && <AddCaseModal dsId={data.id} onClose={() => setOpen(false)} onAdded={() => { reload(true); }} />}
    </div>
  );
}

function AddCaseModal({ dsId, onClose, onAdded }: { dsId: number; onClose: () => void; onAdded: () => void }) {
  const toast = useToast();
  const [inputs, setInputs] = useState('{\n  "question": ""\n}');
  const [expected, setExpected] = useState('');
  const [must, setMust] = useState('');
  const [criteria, setCriteria] = useState('{}');
  const [tags, setTags] = useState('');
  const [busy, setBusy] = useState(false);
  const [keep, setKeep] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    let inp: Record<string, unknown>, crit: Record<string, unknown>;
    try { inp = JSON.parse(inputs); } catch { return toast.error('입력 JSON 형식이 올바르지 않습니다.'); }
    try { crit = JSON.parse(criteria || '{}'); } catch { return toast.error('기준 JSON 형식이 올바르지 않습니다.'); }
    const mi = must.split(',').map((s) => s.trim()).filter(Boolean);
    if (mi.length) crit = { ...crit, must_include: mi };
    setBusy(true);
    try {
      await api.addCase(dsId, { inputs: inp, expected_output: expected || null, criteria: crit, tags: tags.split(',').map((t) => t.trim()).filter(Boolean) });
      toast.success('케이스를 추가했습니다.');
      onAdded();
      if (keep) { setExpected(''); setMust(''); } else onClose();
    } catch (err) { toast.error(err); } finally { setBusy(false); }
  };

  return (
    <Modal title="케이스 추가" onClose={onClose} wide>
      <form className="form" onSubmit={submit}>
        <label className="field"><span>입력 (JSON) *</span><textarea className="input mono" rows={6} value={inputs} onChange={(e) => setInputs(e.target.value)} /></label>
        <label className="field"><span>기대 출력</span><textarea className="input" rows={3} value={expected} onChange={(e) => setExpected(e.target.value)} /></label>
        <div className="form-row">
          <label className="field"><span>필수 포함 키워드 (쉼표)</span><input className="input" value={must} onChange={(e) => setMust(e.target.value)} placeholder="서울, 수도" /></label>
          <label className="field"><span>태그 (쉼표)</span><input className="input" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="easy, geo" /></label>
        </div>
        <label className="field"><span>추가 기준 (JSON)</span><textarea className="input mono" rows={2} value={criteria} onChange={(e) => setCriteria(e.target.value)} /></label>
        <div className="form-actions">
          <label className="check"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /> 계속 추가</label>
          <button type="button" className="btn" onClick={onClose}>닫기</button>
          <button className="btn btn-primary" disabled={busy}>추가</button>
        </div>
      </form>
    </Modal>
  );
}
