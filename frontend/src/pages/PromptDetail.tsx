import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api';
import { ErrorBanner, Highlighted, Loading, PageHeader, Tags, useAsync, useToast } from '../components/ui';
import { fmtDate, lineDiff } from '../utils';

export default function PromptDetailPage() {
  const { id } = useParams();
  const nav = useNavigate();
  const toast = useToast();
  const { data, error, loading, reload } = useAsync(() => api.getPrompt(id!), [id]);
  const versions = useMemo(() => [...(data?.versions ?? [])].sort((a, b) => b.version - a.version), [data]);
  const [sel, setSel] = useState<number | null>(null);
  const [tab, setTab] = useState<'view' | 'new' | 'diff'>('view');
  const [diffA, setDiffA] = useState<number | null>(null);
  const [diffB, setDiffB] = useState<number | null>(null);

  useEffect(() => {
    if (versions.length && (sel === null || !versions.find((v) => v.id === sel))) setSel(versions[0].id);
    if (versions.length >= 2 && diffA === null) { setDiffA(versions[1].id); setDiffB(versions[0].id); }
  }, [versions]); // eslint-disable-line

  const cur = versions.find((v) => v.id === sel);
  const [draft, setDraft] = useState({ system_prompt: '', template: '', notes: '' });
  useEffect(() => {
    if (tab === 'new' && cur) setDraft({ system_prompt: cur.system_prompt, template: cur.template, notes: '' });
  }, [tab]); // eslint-disable-line
  const [busy, setBusy] = useState(false);

  if (loading && !data) return <Loading />;
  if (error || !data) return <ErrorBanner msg={error ?? '없음'} onRetry={reload} />;

  const saveVersion = async () => {
    if (!draft.template.trim()) return toast.error('템플릿을 입력하세요.');
    setBusy(true);
    try {
      const v = await api.addVersion(data.id, draft);
      toast.success(`v${v.version}을(를) 저장했습니다.`);
      await reload(true);
      setSel(v.id);
      setTab('view');
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  };

  const del = async () => {
    if (!confirm(`'${data.name}' 프롬프트와 모든 버전을 삭제할까요?`)) return;
    try { await api.deletePrompt(data.id); toast.success('삭제했습니다.'); nav('/prompts'); } catch (e) { toast.error(e); }
  };

  const va = versions.find((v) => v.id === diffA);
  const vb = versions.find((v) => v.id === diffB);

  return (
    <div className="page">
      <div className="crumbs"><Link to="/prompts">프롬프트</Link> / {data.name}</div>
      <PageHeader
        title={data.name}
        desc={<>{data.description || '설명 없음'} <Tags tags={data.tags} /></>}
        actions={<>
          {cur && <Link className="btn" to={`/runs/new?prompt_version_id=${cur.id}`}>▶ 이 버전으로 실행</Link>}
          <button className="btn btn-danger-ghost" onClick={del}>삭제</button>
        </>}
      />
      <div className="split">
        <div className="card version-list">
          <div className="card-head"><h3>버전</h3><span className="muted small">{versions.length}개</span></div>
          {versions.map((v) => (
            <button key={v.id} className={`version-item ${v.id === sel ? 'active' : ''}`} onClick={() => { setSel(v.id); setTab('view'); }}>
              <div className="row-between"><b>v{v.version}</b><span className="muted small">{fmtDate(v.created_at)}</span></div>
              <div className="muted small clamp-1">{v.notes || '메모 없음'}</div>
            </button>
          ))}
        </div>
        <div className="card">
          <div className="tabs">
            <button className={tab === 'view' ? 'active' : ''} onClick={() => setTab('view')}>보기</button>
            <button className={tab === 'new' ? 'active' : ''} onClick={() => setTab('new')}>＋ 새 버전</button>
            <button className={tab === 'diff' ? 'active' : ''} onClick={() => setTab('diff')} disabled={versions.length < 2}>버전 비교</button>
          </div>
          {tab === 'view' && cur && (
            <div className="stack">
              <div className="row-between">
                <h3>v{cur.version} {cur.notes && <span className="muted small">— {cur.notes}</span>}</h3>
                <div className="tags">{cur.variables.map((x) => <span key={x} className="tag tag-var">{`{{${x}}}`}</span>)}</div>
              </div>
              <div><div className="label">시스템 프롬프트</div><Highlighted text={cur.system_prompt || '(없음)'} /></div>
              <div><div className="label">템플릿</div><Highlighted text={cur.template} /></div>
            </div>
          )}
          {tab === 'new' && (
            <div className="form">
              <p className="muted small">현재 선택된 버전(v{cur?.version})을 기반으로 편집합니다.</p>
              <label className="field"><span>시스템 프롬프트</span><textarea className="input mono" rows={4} value={draft.system_prompt} onChange={(e) => setDraft({ ...draft, system_prompt: e.target.value })} /></label>
              <label className="field"><span>템플릿</span><textarea className="input mono" rows={10} value={draft.template} onChange={(e) => setDraft({ ...draft, template: e.target.value })} /></label>
              <label className="field"><span>변경 메모</span><input className="input" value={draft.notes} onChange={(e) => setDraft({ ...draft, notes: e.target.value })} placeholder="무엇을 바꿨나요?" /></label>
              <div className="form-actions">
                <button className="btn" onClick={() => setTab('view')}>취소</button>
                <button className="btn btn-primary" onClick={saveVersion} disabled={busy}>{busy ? '저장 중…' : '새 버전 저장'}</button>
              </div>
            </div>
          )}
          {tab === 'diff' && (
            <div className="stack">
              <div className="row gap">
                <select className="input" value={diffA ?? ''} onChange={(e) => setDiffA(Number(e.target.value))}>
                  {versions.map((v) => <option key={v.id} value={v.id}>v{v.version}</option>)}
                </select>
                <span className="muted">→</span>
                <select className="input" value={diffB ?? ''} onChange={(e) => setDiffB(Number(e.target.value))}>
                  {versions.map((v) => <option key={v.id} value={v.id}>v{v.version}</option>)}
                </select>
              </div>
              {va && vb && (<>
                <div><div className="label">시스템 프롬프트</div><DiffView a={va.system_prompt} b={vb.system_prompt} /></div>
                <div><div className="label">템플릿</div><DiffView a={va.template} b={vb.template} /></div>
              </>)}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function DiffView({ a, b }: { a: string; b: string }) {
  const lines = useMemo(() => lineDiff(a || '', b || ''), [a, b]);
  const adds = lines.filter((l) => l.type === 'add').length;
  const dels = lines.filter((l) => l.type === 'del').length;
  return (
    <div className="diff">
      <div className="diff-stat"><span className="green">+{adds}</span> <span className="red">−{dels}</span></div>
      {lines.map((l, i) => (
        <div key={i} className={`diff-line diff-${l.type}`}>
          <span className="diff-ln">{l.a ?? ''}</span>
          <span className="diff-ln">{l.b ?? ''}</span>
          <span className="diff-sign">{l.type === 'add' ? '+' : l.type === 'del' ? '−' : ' '}</span>
          <span className="diff-text">{l.text || ' '}</span>
        </div>
      ))}
    </div>
  );
}
