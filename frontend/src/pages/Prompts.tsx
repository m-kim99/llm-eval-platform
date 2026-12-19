import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { Empty, ErrorBanner, Loading, Modal, PageHeader, Tags, useAsync, useToast } from '../components/ui';
import { relTime } from '../utils';

export default function Prompts() {
  const { data, error, loading, reload } = useAsync(api.listPrompts, []);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const nav = useNavigate();
  const items = (data ?? []).filter((p) => !q || (p.name + p.description + p.tags.join(' ')).toLowerCase().includes(q.toLowerCase()));

  return (
    <div className="page">
      <PageHeader
        title="프롬프트"
        desc="프롬프트 템플릿을 버전별로 관리합니다. {{변수}} 문법으로 데이터셋 입력을 주입할 수 있습니다."
        actions={<button className="btn btn-primary" onClick={() => setOpen(true)}>＋ 새 프롬프트</button>}
      />
      <div className="toolbar">
        <input className="input search" placeholder="이름, 설명, 태그 검색…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {loading && !data ? <Loading /> : error ? <ErrorBanner msg={error} onRetry={reload} /> : items.length === 0 ? (
        <div className="card"><Empty title="프롬프트가 없습니다" desc="첫 프롬프트를 만들어 평가를 시작하세요." action={<button className="btn btn-primary" onClick={() => setOpen(true)}>＋ 새 프롬프트</button>} /></div>
      ) : (
        <div className="card-grid">
          {items.map((p) => (
            <div key={p.id} className="card card-hover" onClick={() => nav(`/prompts/${p.id}`)}>
              <div className="row-between">
                <h3 className="card-title">{p.name}</h3>
                <span className="badge badge-primary">v{p.latest_version}</span>
              </div>
              <p className="muted clamp-2">{p.description || '설명 없음'}</p>
              <Tags tags={p.tags} />
              <div className="card-foot muted small">
                <span>버전 {p.version_count}개</span>
                <span>{relTime(p.updated_at)} 수정</span>
              </div>
            </div>
          ))}
        </div>
      )}
      {open && <CreatePromptModal onClose={() => setOpen(false)} onCreated={(id) => nav(`/prompts/${id}`)} />}
    </div>
  );
}

function CreatePromptModal({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const toast = useToast();
  const [f, setF] = useState({
    name: '', description: '', tags: '',
    system_prompt: '당신은 친절하고 정확한 한국어 어시스턴트입니다.',
    template: '다음 질문에 답하세요.\n\n질문: {{question}}', notes: '초기 버전',
  });
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.name.trim() || !f.template.trim()) return toast.error('이름과 템플릿은 필수입니다.');
    setBusy(true);
    try {
      const p = await api.createPrompt({ ...f, tags: f.tags.split(',').map((t) => t.trim()).filter(Boolean) });
      toast.success('프롬프트를 만들었습니다.');
      onCreated(p.id);
    } catch (err) {
      toast.error(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title="새 프롬프트" onClose={onClose} wide>
      <form onSubmit={submit} className="form">
        <div className="form-row">
          <label className="field"><span>이름 *</span><input className="input" value={f.name} onChange={set('name')} autoFocus placeholder="예: 고객지원 응답" /></label>
          <label className="field"><span>태그 (쉼표 구분)</span><input className="input" value={f.tags} onChange={set('tags')} placeholder="support, ko" /></label>
        </div>
        <label className="field"><span>설명</span><input className="input" value={f.description} onChange={set('description')} /></label>
        <label className="field"><span>시스템 프롬프트</span><textarea className="input mono" rows={3} value={f.system_prompt} onChange={set('system_prompt')} /></label>
        <label className="field"><span>템플릿 * <span className="muted">— {'{{변수}}'} 사용</span></span><textarea className="input mono" rows={7} value={f.template} onChange={set('template')} /></label>
        <label className="field"><span>버전 메모</span><input className="input" value={f.notes} onChange={set('notes')} /></label>
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose}>취소</button>
          <button className="btn btn-primary" disabled={busy}>{busy ? '저장 중…' : '만들기'}</button>
        </div>
      </form>
    </Modal>
  );
}
