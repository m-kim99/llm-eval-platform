import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { api, ScorerConfig, ScorerMeta } from '../api';
import { ErrorBanner, Loading, PageHeader, useAsync, useToast } from '../components/ui';

type ScorerState = { enabled: boolean; weight: number; threshold: number; required: boolean; params: Record<string, unknown> };

function paramToInput(type: string, v: unknown): string {
  if (type === 'list') return Array.isArray(v) ? v.join(', ') : String(v ?? '');
  return v === null || v === undefined ? '' : String(v);
}

export default function NewRun() {
  const nav = useNavigate();
  const toast = useToast();
  const [sp] = useSearchParams();
  const { data, error, loading, reload } = useAsync(
    () => Promise.all([api.meta(), api.listPrompts(), api.listDatasets()]),
    [],
  );
  const [meta, prompts, datasets] = data ?? [null, [], []];

  const [promptId, setPromptId] = useState<number | null>(null);
  const [versions, setVersions] = useState<{ id: number; version: number; notes: string }[]>([]);
  const [versionId, setVersionId] = useState<number | null>(null);
  const [datasetId, setDatasetId] = useState<number | null>(null);
  const [models, setModels] = useState<string[]>([]); // "provider::model"
  const [scorers, setScorers] = useState<Record<string, ScorerState>>({});
  const [judge, setJudge] = useState('');
  const [maxTokens, setMaxTokens] = useState(512);
  const [temperature, setTemperature] = useState(0);
  const [passThreshold, setPassThreshold] = useState(0.7);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);

  // init defaults when meta arrives
  useEffect(() => {
    if (!meta) return;
    const s: Record<string, ScorerState> = {};
    meta.scorers.forEach((sc, i) => {
      s[sc.type] = {
        enabled: i < 3, weight: 1, threshold: sc.default_threshold, required: false,
        params: Object.fromEntries(sc.params.map((p) => [p.name, p.default])),
      };
    });
    setScorers(s);
    setJudge(`${meta.judge.provider}::${meta.judge.model}`);
    const mock = meta.providers.find((p) => p.name === 'mock');
    if (mock && mock.models[0]) setModels([`mock::${mock.models[0]}`]);
    if (datasets.length && datasetId === null) setDatasetId(datasets[0].id);
  }, [meta]); // eslint-disable-line

  // preselect from ?prompt_version_id, otherwise default to the first prompt's latest version
  useEffect(() => {
    const pv = sp.get('prompt_version_id');
    if (!prompts.length) return;
    if (!pv) {
      if (promptId === null) pickPrompt(prompts[0].id);
      return;
    }
    (async () => {
      for (const p of prompts) {
        try {
          const d = await api.getPrompt(p.id);
          if (d.versions.some((v) => v.id === Number(pv))) {
            setPromptId(p.id);
            setVersions([...d.versions].sort((a, b) => b.version - a.version));
            setVersionId(Number(pv));
            return;
          }
        } catch { /* ignore */ }
      }
    })();
  }, [prompts]); // eslint-disable-line

  const pickPrompt = async (id: number) => {
    setPromptId(id);
    setVersionId(null);
    try {
      const d = await api.getPrompt(id);
      const vs = [...d.versions].sort((a, b) => b.version - a.version);
      setVersions(vs);
      if (vs[0]) setVersionId(vs[0].id);
    } catch (e) { toast.error(e); }
  };

  const allModels = useMemo(
    () => (meta?.providers ?? []).flatMap((p) => p.models.map((m) => ({ key: `${p.name}::${m}`, provider: p, model: m }))),
    [meta],
  );
  const usable = (p: { name: string; configured: boolean }) => p.configured || p.name === 'mock';

  const enabledScorers = Object.entries(scorers).filter(([, s]) => s.enabled);
  const usesJudge = enabledScorers.some(([t]) => /judge|llm/i.test(t));
  const canSubmit = versionId && datasetId && models.length > 0 && enabledScorers.length > 0;

  const submit = async () => {
    if (!meta || !canSubmit) return;
    const sc: ScorerConfig[] = enabledScorers.map(([type, s]) => {
      const m = meta.scorers.find((x) => x.type === type)!;
      const params: Record<string, unknown> = {};
      m.params.forEach((p) => {
        const v = s.params[p.name];
        if (p.type === 'list') params[p.name] = typeof v === 'string' ? v.split(',').map((x) => x.trim()).filter(Boolean) : v;
        else if (p.type === 'number') params[p.name] = v === '' || v === null ? null : Number(v);
        else params[p.name] = v;
      });
      return { type, weight: s.weight, threshold: s.threshold, required: s.required, params };
    });
    const [jp, jm] = judge.split('::');
    setBusy(true);
    try {
      const runs = await api.createRuns({
        prompt_version_id: versionId!, dataset_id: datasetId!,
        models: models.map((k) => { const [provider, model] = k.split('::'); return { provider, model }; }),
        scorers: sc, judge: { provider: jp, model: jm },
        params: { max_tokens: maxTokens, temperature }, pass_threshold: passThreshold,
        name: name.trim() || undefined,
      });
      toast.success(`${runs.length}개 실행을 시작했습니다.`);
      if (runs.length === 1) nav(`/runs/${runs[0].id}`);
      else nav('/runs');
    } catch (e) { toast.error(e); } finally { setBusy(false); }
  };

  if (loading && !data) return <Loading />;
  if (error || !meta) return <ErrorBanner msg={error ?? '메타데이터 없음'} onRetry={reload} />;

  const updScorer = (t: string, patch: Partial<ScorerState>) => setScorers((s) => ({ ...s, [t]: { ...s[t], ...patch } }));

  return (
    <div className="page">
      <PageHeader title="새 실행" desc="프롬프트 버전과 데이터셋을 선택하고, 여러 모델을 동시에 평가하세요. 모델마다 실행이 하나씩 생성됩니다." />
      <div className="grid-2-1">
        <div className="stack">
          <section className="card">
            <div className="card-head"><h3><span className="step">1</span> 대상</h3></div>
            <div className="form">
              <div className="form-row">
                <label className="field"><span>프롬프트</span>
                  <select className="input" value={promptId ?? ''} onChange={(e) => pickPrompt(Number(e.target.value))}>
                    <option value="" disabled>선택하세요</option>
                    {prompts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </label>
                <label className="field"><span>버전</span>
                  <select className="input" value={versionId ?? ''} onChange={(e) => setVersionId(Number(e.target.value))} disabled={!versions.length}>
                    {versions.map((v) => <option key={v.id} value={v.id}>v{v.version}{v.notes ? ` — ${v.notes}` : ''}</option>)}
                  </select>
                </label>
              </div>
              <div className="form-row">
                <label className="field"><span>데이터셋</span>
                  <select className="input" value={datasetId ?? ''} onChange={(e) => setDatasetId(Number(e.target.value))}>
                    <option value="" disabled>선택하세요</option>
                    {datasets.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.case_count})</option>)}
                  </select>
                </label>
                <label className="field"><span>실행 이름 (선택)</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="자동 생성" /></label>
              </div>
            </div>
          </section>

          <section className="card">
            <div className="card-head"><h3><span className="step">2</span> 모델</h3><span className="muted small">{models.length}개 선택</span></div>
            <div className="model-grid">
              {meta.providers.map((p) => (
                <div key={p.name} className={`provider ${usable(p) ? '' : 'disabled'}`}>
                  <div className="provider-head">
                    <b>{p.label}</b>
                    {usable(p) ? <span className="badge badge-completed">사용 가능</span> : <span className="badge">API 키 없음</span>}
                  </div>
                  {p.models.map((m) => {
                    const key = `${p.name}::${m}`;
                    return (
                      <label key={key} className="check">
                        <input type="checkbox" disabled={!usable(p)} checked={models.includes(key)}
                          onChange={(e) => setModels((s) => (e.target.checked ? [...s, key] : s.filter((x) => x !== key)))} />
                        <span className="mono small">{m}</span>
                      </label>
                    );
                  })}
                </div>
              ))}
            </div>
          </section>

          <section className="card">
            <div className="card-head"><h3><span className="step">3</span> 채점기</h3><span className="muted small">{enabledScorers.length}개 사용</span></div>
            <div className="scorer-list">
              {meta.scorers.map((sc) => scorers[sc.type] && (
                <ScorerRow key={sc.type} meta={sc} s={scorers[sc.type]} onChange={(p) => updScorer(sc.type, p)} />
              ))}
            </div>
          </section>
        </div>

        <div className="stack sticky">
          <section className="card">
            <div className="card-head"><h3><span className="step">4</span> 설정</h3></div>
            <div className="form">
              <label className="field"><span>Judge 모델 {usesJudge ? '' : <span className="muted">(LLM 채점기 사용 시)</span>}</span>
                <select className="input" value={judge} onChange={(e) => setJudge(e.target.value)}>
                  {allModels.filter((m) => usable(m.provider)).map((m) => <option key={m.key} value={m.key}>{m.provider.label} · {m.model}</option>)}
                  {!allModels.some((m) => m.key === judge) && <option value={judge}>{judge.replace('::', ' · ')}</option>}
                </select>
              </label>
              <div className="form-row">
                <label className="field"><span>max_tokens</span><input className="input" type="number" value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} /></label>
                <label className="field"><span>temperature</span><input className="input" type="number" step={0.1} min={0} max={2} value={temperature} onChange={(e) => setTemperature(Number(e.target.value))} /></label>
              </div>
              <label className="field"><span>통과 기준 (종합 점수) <b>{passThreshold.toFixed(2)}</b></span>
                <input type="range" min={0} max={1} step={0.05} value={passThreshold} onChange={(e) => setPassThreshold(Number(e.target.value))} />
              </label>
            </div>
          </section>
          <section className="card summary-box">
            <div className="muted small">요약</div>
            <ul className="summary-list">
              <li>모델 <b>{models.length}</b>개 → 실행 <b>{models.length}</b>개 생성</li>
              <li>채점기 <b>{enabledScorers.length}</b>개 · 필수 {enabledScorers.filter(([, s]) => s.required).length}개</li>
              <li>케이스 <b>{datasets.find((d) => d.id === datasetId)?.case_count ?? 0}</b>개 × 모델 {models.length}</li>
            </ul>
            <button className="btn btn-primary btn-block btn-lg" disabled={!canSubmit || busy} onClick={submit}>
              {busy ? '시작 중…' : '▶ 평가 실행'}
            </button>
            {!canSubmit && <div className="muted small" style={{ marginTop: 8 }}>프롬프트 버전, 데이터셋, 모델, 채점기를 모두 선택하세요.</div>}
          </section>
        </div>
      </div>
    </div>
  );
}

function ScorerRow({ meta, s, onChange }: { meta: ScorerMeta; s: ScorerState; onChange: (p: Partial<ScorerState>) => void }) {
  return (
    <div className={`scorer ${s.enabled ? 'on' : ''}`}>
      <label className="scorer-head">
        <input type="checkbox" checked={s.enabled} onChange={(e) => onChange({ enabled: e.target.checked })} />
        <div>
          <div><b>{meta.label}</b> <span className="mono muted small">{meta.type}</span></div>
          <div className="muted small">{meta.description}</div>
        </div>
      </label>
      {s.enabled && (
        <div className="scorer-body">
          <div className="form-row-3">
            <label className="field"><span>가중치</span><input className="input" type="number" step={0.5} min={0} value={s.weight} onChange={(e) => onChange({ weight: Number(e.target.value) })} /></label>
            <label className="field"><span>임계값</span><input className="input" type="number" step={0.05} min={0} max={1} value={s.threshold} onChange={(e) => onChange({ threshold: Number(e.target.value) })} /></label>
            <label className="check field-check"><input type="checkbox" checked={s.required} onChange={(e) => onChange({ required: e.target.checked })} /> 필수 통과</label>
          </div>
          {meta.params.length > 0 && (
            <div className="form-row-3">
              {meta.params.map((p) => {
                const v = s.params[p.name];
                const set = (nv: unknown) => onChange({ params: { ...s.params, [p.name]: nv } });
                if (p.type === 'boolean')
                  return <label key={p.name} className="check field-check"><input type="checkbox" checked={!!v} onChange={(e) => set(e.target.checked)} /> {p.label}</label>;
                if (p.type === 'text')
                  return <label key={p.name} className="field span-3"><span>{p.label}</span><textarea className="input" rows={3} value={paramToInput(p.type, v)} onChange={(e) => set(e.target.value)} /></label>;
                return (
                  <label key={p.name} className="field"><span>{p.label}{p.type === 'list' ? ' (쉼표)' : ''}</span>
                    <input className="input" type={p.type === 'number' ? 'number' : 'text'} value={paramToInput(p.type, v)} onChange={(e) => set(e.target.value)} />
                  </label>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
