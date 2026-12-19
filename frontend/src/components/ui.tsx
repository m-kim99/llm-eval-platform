import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from 'react';
import type { RunStatus } from '../api';
import { fmtScore, scoreColor } from '../utils';

// ---------- Toasts ----------
type Toast = { id: number; kind: 'error' | 'success' | 'info'; msg: string };
const ToastCtx = createContext<{ push: (kind: Toast['kind'], msg: string) => void }>({ push: () => {} });

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const idRef = useRef(0);
  const push = useCallback((kind: Toast['kind'], msg: string) => {
    const id = ++idRef.current;
    setToasts((t) => [...t, { id, kind, msg }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'error' ? 6000 : 3500);
  }, []);
  return (
    <ToastCtx.Provider value={{ push }}>
      {children}
      <div className="toasts">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.kind}`} onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}>
            <span className="toast-icon">{t.kind === 'error' ? '!' : t.kind === 'success' ? '✓' : 'i'}</span>
            <span>{t.msg}</span>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
export function useToast() {
  const { push } = useContext(ToastCtx);
  return {
    error: (e: unknown) => push('error', e instanceof Error ? e.message : String(e)),
    success: (m: string) => push('success', m),
    info: (m: string) => push('info', m),
  };
}

// ---------- Data hook ----------
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const reload = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const d = await fnRef.current();
      setData(d);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return { data, error, loading, reload, setData };
}

export function usePolling(cb: () => void, active: boolean, ms = 2000) {
  const ref = useRef(cb);
  ref.current = cb;
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => ref.current(), ms);
    return () => clearInterval(t);
  }, [active, ms]);
}

// ---------- Small components ----------
const STATUS_LABEL: Record<RunStatus, string> = {
  queued: '대기', running: '실행 중', completed: '완료', failed: '실패', cancelled: '취소됨',
};
export function StatusBadge({ status }: { status: RunStatus }) {
  return (
    <span className={`badge badge-${status}`}>
      {status === 'running' && <span className="pulse" />}
      {STATUS_LABEL[status] ?? status}
    </span>
  );
}

export function Progress({ value, max, status }: { value: number; max: number; status?: RunStatus }) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <div className="progress-wrap">
      <div className="progress">
        <div className={`progress-bar ${status ? 'pb-' + status : ''}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="progress-text">{value}/{max}</span>
    </div>
  );
}

export function ScorePill({ v }: { v: number | null | undefined }) {
  return (
    <span className="score-pill" style={{ color: scoreColor(v), background: `color-mix(in srgb, ${scoreColor(v)} 12%, transparent)` }}>
      {fmtScore(v)}
    </span>
  );
}

export function PassBadge({ passed, status }: { passed: boolean | null; status?: string }) {
  if (status === 'error') return <span className="badge badge-failed">오류</span>;
  if (passed === null || passed === undefined) return <span className="badge">—</span>;
  return passed ? <span className="badge badge-completed">통과</span> : <span className="badge badge-fail">실패</span>;
}

export function Kpi({ label, value, sub, accent }: { label: string; value: ReactNode; sub?: ReactNode; accent?: string }) {
  return (
    <div className="kpi card">
      <div className="kpi-label">{label}</div>
      <div className="kpi-value" style={accent ? { color: accent } : undefined}>{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  );
}

export function Empty({ title, desc, action }: { title: string; desc?: string; action?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon">◎</div>
      <div className="empty-title">{title}</div>
      {desc && <div className="empty-desc">{desc}</div>}
      {action && <div style={{ marginTop: 14 }}>{action}</div>}
    </div>
  );
}

export function Loading({ label = '불러오는 중…' }: { label?: string }) {
  return (
    <div className="loading">
      <div className="spinner" /> {label}
    </div>
  );
}

export function ErrorBanner({ msg, onRetry }: { msg: string; onRetry?: () => void }) {
  return (
    <div className="banner banner-error">
      <span>{msg}</span>
      {onRetry && <button className="btn btn-sm" onClick={() => onRetry()}>다시 시도</button>}
    </div>
  );
}

export function PageHeader({ title, desc, actions }: { title: ReactNode; desc?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-header">
      <div>
        <h1>{title}</h1>
        {desc && <p className="page-desc">{desc}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={onClose}>
      <div className={`modal ${wide ? 'modal-wide' : ''}`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose}>✕</button>
        </div>
        <div className="modal-body">{children}</div>
      </div>
    </div>
  );
}

export function Drawer({ title, onClose, children }: { title: ReactNode; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);
  return (
    <div className="overlay overlay-drawer" onMouseDown={onClose}>
      <aside className="drawer" onMouseDown={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose}>✕</button>
        </div>
        <div className="drawer-body">{children}</div>
      </aside>
    </div>
  );
}

export function Highlighted({ text }: { text: string }) {
  const parts = text.split(/(\{\{\s*[\w.]+\s*\}\})/g);
  return (
    <pre className="code">
      {parts.map((p, i) => (/^\{\{/.test(p) ? <mark key={i} className="var">{p}</mark> : <span key={i}>{p}</span>))}
    </pre>
  );
}

export function Tags({ tags }: { tags: string[] | undefined }) {
  if (!tags || tags.length === 0) return <span className="muted">—</span>;
  return (
    <span className="tags">
      {tags.map((t) => <span key={t} className="tag">{t}</span>)}
    </span>
  );
}
