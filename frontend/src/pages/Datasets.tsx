import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { Empty, ErrorBanner, Loading, Modal, PageHeader, useAsync, useToast } from '../components/ui';
import { relTime } from '../utils';

export default function Datasets() {
  const { data, error, loading, reload } = useAsync(api.listDatasets, []);
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const toast = useToast();
  const [f, setF] = useState({ name: '', description: '' });
  const [busy, setBusy] = useState(false);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.name.trim()) return toast.error('이름을 입력하세요.');
    setBusy(true);
    try {
      const d = await api.createDataset(f);
      toast.success('데이터셋을 만들었습니다.');
      nav(`/datasets/${d.id}`);
    } catch (err) { toast.error(err); } finally { setBusy(false); }
  };

  return (
    <div className="page">
      <PageHeader
        title="데이터셋"
        desc="평가용 테스트 케이스 모음입니다. JSONL · CSV · JSON 파일로 가져올 수 있습니다."
        actions={<button className="btn btn-primary" onClick={() => setOpen(true)}>＋ 새 데이터셋</button>}
      />
      {loading && !data ? <Loading /> : error ? <ErrorBanner msg={error} onRetry={reload} /> : (data ?? []).length === 0 ? (
        <div className="card"><Empty title="데이터셋이 없습니다" desc="테스트 케이스를 담을 데이터셋을 만드세요." action={<button className="btn btn-primary" onClick={() => setOpen(true)}>＋ 새 데이터셋</button>} /></div>
      ) : (
        <div className="card">
          <div className="table-wrap">
          <table className="table">
            <thead><tr><th>이름</th><th>설명</th><th className="num">케이스</th><th className="num">수정</th></tr></thead>
            <tbody>
              {data!.map((d) => (
                <tr key={d.id} className="clickable" onClick={() => nav(`/datasets/${d.id}`)}>
                  <td><b>{d.name}</b></td>
                  <td className="muted">{d.description || '—'}</td>
                  <td className="num"><span className="badge badge-primary">{d.case_count}</span></td>
                  <td className="num muted">{relTime(d.updated_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        </div>
      )}
      {open && (
        <Modal title="새 데이터셋" onClose={() => setOpen(false)}>
          <form className="form" onSubmit={create}>
            <label className="field"><span>이름 *</span><input className="input" autoFocus value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
            <label className="field"><span>설명</span><textarea className="input" rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label>
            <div className="form-actions">
              <button type="button" className="btn" onClick={() => setOpen(false)}>취소</button>
              <button className="btn btn-primary" disabled={busy}>만들기</button>
            </div>
          </form>
        </Modal>
      )}
    </div>
  );
}
