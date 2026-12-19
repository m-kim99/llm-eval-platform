import { NavLink, Route, Routes } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import Prompts from './pages/Prompts';
import PromptDetailPage from './pages/PromptDetail';
import Datasets from './pages/Datasets';
import DatasetDetailPage from './pages/DatasetDetail';
import Runs from './pages/Runs';
import NewRun from './pages/NewRun';
import RunDetailPage from './pages/RunDetail';
import Compare from './pages/Compare';

const NAV = [
  { to: '/', label: '대시보드', icon: '▦', end: true },
  { to: '/prompts', label: '프롬프트', icon: '✎' },
  { to: '/datasets', label: '데이터셋', icon: '☰' },
  { to: '/runs', label: '실행', icon: '▶' },
  { to: '/compare', label: '비교', icon: '⇄' },
];

export default function App() {
  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-logo">✓</div>
          <div>
            <div className="brand-name">EvalLab</div>
            <div className="brand-sub">LLM 품질 평가 플랫폼</div>
          </div>
        </div>
        <nav className="nav">
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}>
              <span className="nav-icon">{n.icon}</span>
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          <NavLink to="/runs/new" className="btn btn-primary btn-block">＋ 새 실행</NavLink>
        </div>
      </aside>
      <main className="main">
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/prompts" element={<Prompts />} />
          <Route path="/prompts/:id" element={<PromptDetailPage />} />
          <Route path="/datasets" element={<Datasets />} />
          <Route path="/datasets/:id" element={<DatasetDetailPage />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/new" element={<NewRun />} />
          <Route path="/runs/:id" element={<RunDetailPage />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="*" element={<div className="card pad"><h2>페이지를 찾을 수 없습니다</h2></div>} />
        </Routes>
      </main>
    </div>
  );
}
