import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { ToastProvider } from '../components/ui';
import { compareFixture, dashboardFixture, makeRun, runDetailFixture, runResultsFixture } from '../test/fixtures';
import { jsonResponse, mockFetchRoutes } from '../test/fetchMock';
import Compare from './Compare';
import Dashboard from './Dashboard';
import RunDetailPage from './RunDetail';

function renderAt(path: string, routePath: string, el: JSX.Element) {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <ToastProvider>
        <Routes>
          <Route path={routePath} element={el} />
          <Route path="*" element={<div>다른 페이지</div>} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  );
}

describe('Dashboard page', () => {
  it('renders KPIs, recent runs and the leaderboard', async () => {
    const f = mockFetchRoutes({ '/dashboard': dashboardFixture });
    renderAt('/', '/', <Dashboard />);

    expect(await screen.findByRole('heading', { level: 1, name: '대시보드' })).toBeInTheDocument();
    expect(f).toHaveBeenCalledWith('/api/dashboard', expect.objectContaining({ method: 'GET' }));
    expect(screen.getByText('품질 추이')).toBeInTheDocument();
    expect(screen.getByText('최근 실행')).toBeInTheDocument();
    expect(screen.getByText('리더보드')).toBeInTheDocument();
    expect(screen.getByText('1,234')).toBeInTheDocument();
    expect(screen.getByText('진행 중 없음')).toBeInTheDocument();
    // unnamed run falls back to "실행 #id"
    expect(screen.getByText('실행 #2')).toBeInTheDocument();

    const table = screen.getByRole('table');
    const rows = within(table).getAllByRole('row').slice(1);
    // default sort: overall mean desc -> 번역기 (0.95) first
    expect(rows[0]).toHaveTextContent('번역기');
    expect(rows[1]).toHaveTextContent('고객지원 요약');
    expect(rows[1]).toHaveTextContent('640ms');
    expect(rows[1]).toHaveTextContent('$0.00123');
  });

  it('re-sorts the leaderboard when a header is clicked', async () => {
    mockFetchRoutes({ '/dashboard': dashboardFixture });
    renderAt('/', '/', <Dashboard />);
    await screen.findByText('리더보드');
    await userEvent.click(screen.getByText(/^지연 p50/));
    const rows = within(screen.getByRole('table')).getAllByRole('row').slice(1);
    // desc by latency -> 640ms first
    expect(rows[0]).toHaveTextContent('고객지원 요약');
  });

  it('shows empty states for a fresh install', async () => {
    mockFetchRoutes({
      '/dashboard': { counts: { prompts: 0, datasets: 0, cases: 0, runs: 0, active_runs: 0 }, recent_runs: [], leaderboard: [], trend: [] },
    });
    renderAt('/', '/', <Dashboard />);
    expect(await screen.findByText('아직 완료된 실행이 없습니다')).toBeInTheDocument();
    expect(screen.getByText('실행 기록 없음')).toBeInTheDocument();
    expect(screen.getByText('리더보드가 비어 있습니다')).toBeInTheDocument();
  });

  it('shows the backend error with a retry button', async () => {
    mockFetchRoutes({ '/dashboard': jsonResponse({ detail: '데이터베이스 오류' }, 500) });
    renderAt('/', '/', <Dashboard />);
    expect(await screen.findByText('데이터베이스 오류')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '다시 시도' })).toBeInTheDocument();
  });
});

describe('RunDetail page', () => {
  const routes = { '/runs/1': runDetailFixture, '/runs/1/results': runResultsFixture };

  it('renders header, KPIs and per-case results', async () => {
    const f = mockFetchRoutes(routes);
    renderAt('/runs/1', '/runs/:id', <RunDetailPage />);

    expect(await screen.findByRole('heading', { level: 1, name: /고객지원 요약 v2 · gpt-4o-mini/ })).toBeInTheDocument();
    const urls = f.mock.calls.map((c) => c[0]);
    expect(urls).toContain('/api/runs/1');
    expect(urls).toContain('/api/runs/1/results');

    expect(screen.getByText('종합 평균')).toBeInTheDocument();
    expect(screen.getByText('채점기별 평균')).toBeInTheDocument();
    expect(screen.getByText('태그별 성능')).toBeInTheDocument();
    expect(screen.getByText('케이스별 결과')).toBeInTheDocument();
    expect(screen.getByText('2 통과 · 1 실패 · 0 오류')).toBeInTheDocument();
    expect(screen.getByText('통과 기준 0.7')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /CSV/ })).toHaveAttribute('href', '/api/runs/1/export.csv');

    expect(await screen.findByRole('button', { name: '전체 3' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '실패만 1' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '오류만 1' })).toBeInTheDocument();
    expect(screen.getByText('RateLimitError: 429')).toBeInTheDocument();
  });

  it('filters failures and opens the case drawer', async () => {
    mockFetchRoutes(routes);
    renderAt('/runs/1', '/runs/:id', <RunDetailPage />);
    await userEvent.click(await screen.findByRole('button', { name: '실패만 1' }));
    expect(screen.getByText('배송은 3일 걸립니다')).toBeInTheDocument();
    expect(screen.queryByText('RateLimitError: 429')).toBeNull();

    await userEvent.click(screen.getByText('배송은 3일 걸립니다'));
    expect(await screen.findByText('모델 출력')).toBeInTheDocument();
    expect(screen.getByText('불일치')).toBeInTheDocument();
    expect(screen.getByText('배송 지연 사과')).toBeInTheDocument();
  });

  it('shows the progress card while running', async () => {
    mockFetchRoutes({
      '/runs/1': { ...runDetailFixture, status: 'running', completed_cases: 1, total_cases: 3 },
      '/runs/1/results': runResultsFixture.slice(0, 1),
    });
    renderAt('/runs/1', '/runs/:id', <RunDetailPage />);
    expect(await screen.findByText('평가 진행 중…')).toBeInTheDocument();
    expect(screen.getAllByText('1/3').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: /취소/ })).toBeInTheDocument();
  });

  it('shows an error banner when the run does not exist', async () => {
    mockFetchRoutes({
      '/runs/1': jsonResponse({ detail: '실행을 찾을 수 없습니다.' }, 404),
      '/runs/1/results': jsonResponse({ detail: '실행을 찾을 수 없습니다.' }, 404),
    });
    renderAt('/runs/1', '/runs/:id', <RunDetailPage />);
    expect(await screen.findByText('실행을 찾을 수 없습니다.')).toBeInTheDocument();
  });
});

describe('Compare page', () => {
  it('asks to pick runs when fewer than two are selected', async () => {
    const f = mockFetchRoutes({ '/runs': [makeRun({ id: 1 }), makeRun({ id: 5, model: 'claude-haiku' })] });
    renderAt('/compare', '/compare', <Compare />);
    expect(await screen.findByRole('heading', { level: 1, name: '비교' })).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByRole('checkbox')).toHaveLength(2));
    expect(screen.getByRole('button', { name: '비교하기' })).toBeDisabled();
    expect(f.mock.calls.some((c) => String(c[0]).startsWith('/api/compare'))).toBe(false);

    const boxes = screen.getAllByRole('checkbox');
    await userEvent.click(boxes[0]);
    await userEvent.click(boxes[1]);
    expect(screen.getByRole('button', { name: '비교하기' })).toBeEnabled();
    expect(screen.getByText('기준')).toBeInTheDocument();
  });

  it('renders the comparison for run_ids in the URL', async () => {
    const f = mockFetchRoutes({ '/runs': [makeRun({ id: 1 }), makeRun({ id: 5 })], '/compare': compareFixture });
    renderAt('/compare?run_ids=1,5', '/compare', <Compare />);

    expect(await screen.findByText('지표 비교')).toBeInTheDocument();
    expect(f.mock.calls.map((c) => c[0])).toContain('/api/compare?run_ids=1,5');
    expect(screen.getByText('기준 대비 승/무/패')).toBeInTheDocument();
    expect(screen.getByText('승 1 · 무 1 · 패 1')).toBeInTheDocument();
    expect(screen.getByText(/회귀 의심 케이스 1개/)).toBeInTheDocument();
    expect(screen.getByText('케이스별 비교')).toBeInTheDocument();
    expect(screen.getByText('▼ 0.40')).toBeInTheDocument();
    expect(screen.getByText('▲ 0.20')).toBeInTheDocument();

    // "회귀만" filter keeps only the regressed case
    await userEvent.click(screen.getByLabelText(/회귀만/));
    expect(screen.queryByText('▲ 0.20')).toBeNull();
    expect(screen.getByText('▼ 0.40')).toBeInTheDocument();

    // expand the row to see side-by-side outputs
    await userEvent.click(screen.getByText('▼ 0.40'));
    expect(screen.getByText('환불은 어렵습니다')).toBeInTheDocument();
  });

  it('surfaces compare API errors', async () => {
    mockFetchRoutes({ '/runs': [], '/compare': jsonResponse({ detail: '같은 데이터셋의 실행만 비교할 수 있습니다.' }, 400) });
    renderAt('/compare?run_ids=1,2', '/compare', <Compare />);
    expect(await screen.findByText('같은 데이터셋의 실행만 비교할 수 있습니다.')).toBeInTheDocument();
    expect(screen.getByText('비교할 실행이 없습니다')).toBeInTheDocument();
  });
});
