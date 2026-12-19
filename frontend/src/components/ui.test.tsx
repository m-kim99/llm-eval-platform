import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { RunStatus } from '../api';
import {
  Drawer, Empty, ErrorBanner, Highlighted, Kpi, Loading, Modal, PageHeader, PassBadge, Progress, ScorePill,
  StatusBadge, Tags, ToastProvider, useAsync, usePolling, useToast,
} from './ui';

describe('StatusBadge', () => {
  it.each<[RunStatus, string]>([
    ['queued', '대기'],
    ['running', '실행 중'],
    ['completed', '완료'],
    ['failed', '실패'],
    ['cancelled', '취소됨'],
  ])('%s -> %s', (status, label) => {
    const { container } = render(<StatusBadge status={status} />);
    const badge = container.querySelector('.badge')!;
    expect(badge).toHaveTextContent(label);
    expect(badge).toHaveClass(`badge-${status}`);
  });

  it('shows a pulse dot only while running', () => {
    const { container, rerender } = render(<StatusBadge status="running" />);
    expect(container.querySelector('.pulse')).not.toBeNull();
    rerender(<StatusBadge status="completed" />);
    expect(container.querySelector('.pulse')).toBeNull();
  });

  it('falls back to the raw status for unknown values', () => {
    render(<StatusBadge status={'paused' as RunStatus} />);
    expect(screen.getByText('paused')).toBeInTheDocument();
  });
});

describe('Progress', () => {
  const bar = (c: HTMLElement) => c.querySelector('.progress-bar') as HTMLElement;

  it('computes the percentage width and shows value/max', () => {
    const { container } = render(<Progress value={3} max={12} status="running" />);
    expect(bar(container).style.width).toBe('25%');
    expect(bar(container)).toHaveClass('pb-running');
    expect(screen.getByText('3/12')).toBeInTheDocument();
  });

  it('clamps at 100%', () => {
    const { container } = render(<Progress value={15} max={10} />);
    expect(bar(container).style.width).toBe('100%');
  });

  it('is 0% when max is 0', () => {
    const { container } = render(<Progress value={0} max={0} />);
    expect(bar(container).style.width).toBe('0%');
    expect(screen.getByText('0/0')).toBeInTheDocument();
  });
});

describe('ScorePill', () => {
  it('formats the score and colours it by threshold', () => {
    const { container, rerender } = render(<ScorePill v={0.912} />);
    const pill = () => container.querySelector('.score-pill') as HTMLElement;
    expect(pill()).toHaveTextContent('0.91');
    expect(pill().style.color).toBe('var(--green)');
    rerender(<ScorePill v={0.6} />);
    expect(pill().style.color).toBe('var(--amber)');
    rerender(<ScorePill v={0.1} />);
    expect(pill().style.color).toBe('var(--red)');
  });

  it('shows an em dash for missing scores', () => {
    render(<ScorePill v={null} />);
    expect(screen.getByText('—')).toBeInTheDocument();
  });
});

describe('PassBadge', () => {
  it('renders pass/fail/error/unknown', () => {
    const { rerender } = render(<PassBadge passed={true} />);
    expect(screen.getByText('통과')).toBeInTheDocument();
    rerender(<PassBadge passed={false} />);
    expect(screen.getByText('실패')).toBeInTheDocument();
    rerender(<PassBadge passed={null} status="error" />);
    expect(screen.getByText('오류')).toBeInTheDocument();
    rerender(<PassBadge passed={null} />);
    expect(screen.getByText('—')).toBeInTheDocument();
  });

  it('prefers the error status over a pass flag', () => {
    render(<PassBadge passed={true} status="error" />);
    expect(screen.getByText('오류')).toBeInTheDocument();
    expect(screen.queryByText('통과')).toBeNull();
  });
});

describe('Empty', () => {
  it('renders title, description and action', () => {
    render(<Empty title="데이터 없음" desc="실행을 먼저 만드세요." action={<button>새 실행</button>} />);
    expect(screen.getByText('데이터 없음')).toBeInTheDocument();
    expect(screen.getByText('실행을 먼저 만드세요.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '새 실행' })).toBeInTheDocument();
  });

  it('omits optional parts', () => {
    const { container } = render(<Empty title="비어 있음" />);
    expect(container.querySelector('.empty-desc')).toBeNull();
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('Highlighted', () => {
  it('wraps {{variables}} in <mark> and keeps the rest as text', () => {
    const { container } = render(<Highlighted text={'질문: {{question}}\n문맥: {{ context.doc }} 끝'} />);
    const marks = Array.from(container.querySelectorAll('mark.var')).map((m) => m.textContent);
    expect(marks).toEqual(['{{question}}', '{{ context.doc }}']);
    expect(container.querySelector('pre')!.textContent).toBe('질문: {{question}}\n문맥: {{ context.doc }} 끝');
  });

  it('does not highlight malformed placeholders', () => {
    const { container } = render(<Highlighted text="{single} {{ bad-name }} {{}}" />);
    expect(container.querySelectorAll('mark')).toHaveLength(0);
  });

  it('renders plain text without marks', () => {
    const { container } = render(<Highlighted text="no vars here" />);
    expect(container.querySelectorAll('mark')).toHaveLength(0);
    expect(container).toHaveTextContent('no vars here');
  });
});

describe('Tags', () => {
  it('renders each tag', () => {
    render(<Tags tags={['수학', 'easy']} />);
    expect(screen.getByText('수학')).toHaveClass('tag');
    expect(screen.getByText('easy')).toHaveClass('tag');
  });
  it('shows an em dash when empty or missing', () => {
    const { rerender } = render(<Tags tags={[]} />);
    expect(screen.getByText('—')).toBeInTheDocument();
    rerender(<Tags tags={undefined} />);
    expect(screen.getByText('—')).toBeInTheDocument();
  });
});

describe('small presentational components', () => {
  it('Kpi shows label, value, sub and accent colour', () => {
    render(<Kpi label="통과율" value="85%" sub="17 통과" accent="var(--green)" />);
    expect(screen.getByText('통과율')).toBeInTheDocument();
    expect(screen.getByText('85%')).toHaveStyle({ color: 'var(--green)' });
    expect(screen.getByText('17 통과')).toBeInTheDocument();
  });

  it('Loading has a default Korean label', () => {
    render(<Loading />);
    expect(screen.getByText(/불러오는 중/)).toBeInTheDocument();
  });

  it('PageHeader renders title, desc and actions', () => {
    render(<PageHeader title="대시보드" desc="설명" actions={<button>액션</button>} />);
    expect(screen.getByRole('heading', { level: 1, name: '대시보드' })).toBeInTheDocument();
    expect(screen.getByText('설명')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '액션' })).toBeInTheDocument();
  });

  it('ErrorBanner calls onRetry', async () => {
    const onRetry = vi.fn();
    render(<ErrorBanner msg="실패했습니다" onRetry={onRetry} />);
    expect(screen.getByText('실패했습니다')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '다시 시도' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it('ErrorBanner hides the retry button without a handler', () => {
    render(<ErrorBanner msg="x" />);
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('Modal and Drawer', () => {
  it('Modal closes on Escape, ✕ and overlay click, but not on content click', async () => {
    const onClose = vi.fn();
    const { container } = render(<Modal title="새 프롬프트" onClose={onClose}><p>본문</p></Modal>);
    expect(screen.getByRole('heading', { name: '새 프롬프트' })).toBeInTheDocument();
    await userEvent.click(screen.getByText('본문'));
    expect(onClose).not.toHaveBeenCalled();
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: '✕' }));
    expect(onClose).toHaveBeenCalledTimes(2);
    await userEvent.click(container.querySelector('.overlay')!);
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it('Drawer closes on Escape', async () => {
    const onClose = vi.fn();
    render(<Drawer title="케이스 #1" onClose={onClose}>내용</Drawer>);
    expect(screen.getByText('내용')).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe('toasts', () => {
  function Buttons() {
    const t = useToast();
    return (
      <>
        <button onClick={() => t.success('저장했습니다')}>ok</button>
        <button onClick={() => t.error(new Error('문제가 생겼습니다'))}>err</button>
        <button onClick={() => t.error('문자열 오류')}>errstr</button>
      </>
    );
  }

  it('shows success and error toasts, then auto-dismisses', async () => {
    vi.useFakeTimers();
    render(<ToastProvider><Buttons /></ToastProvider>);
    act(() => screen.getByText('ok').click());
    act(() => screen.getByText('err').click());
    act(() => screen.getByText('errstr').click());
    expect(screen.getByText('저장했습니다').closest('.toast')).toHaveClass('toast-success');
    expect(screen.getByText('문제가 생겼습니다').closest('.toast')).toHaveClass('toast-error');
    expect(screen.getByText('문자열 오류')).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(4000); });
    expect(screen.queryByText('저장했습니다')).toBeNull();
    expect(screen.getByText('문제가 생겼습니다')).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(3000); });
    expect(screen.queryByText('문제가 생겼습니다')).toBeNull();
  });

  it('dismisses a toast on click', () => {
    render(<ToastProvider><Buttons /></ToastProvider>);
    act(() => screen.getByText('ok').click());
    act(() => screen.getByText('저장했습니다').click());
    expect(screen.queryByText('저장했습니다')).toBeNull();
  });
});

describe('useAsync', () => {
  it('loads data and exposes errors as messages', async () => {
    let fail = false;
    const fn = vi.fn(async () => {
      if (fail) throw new Error('불러오기 실패');
      return 42;
    });
    const { result } = renderHook(() => useAsync(fn, []));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toBe(42);
    expect(result.current.error).toBeNull();

    fail = true;
    await act(() => result.current.reload());
    expect(result.current.error).toBe('불러오기 실패');
    expect(result.current.data).toBe(42); // keeps last good data
  });

  it('re-runs when deps change', async () => {
    const fn = vi.fn(async (n: number) => n * 2);
    const { result, rerender } = renderHook(({ n }) => useAsync(() => fn(n), [n]), { initialProps: { n: 1 } });
    await waitFor(() => expect(result.current.data).toBe(2));
    rerender({ n: 5 });
    await waitFor(() => expect(result.current.data).toBe(10));
  });
});

describe('usePolling', () => {
  it('calls the callback on an interval only while active', () => {
    vi.useFakeTimers();
    const cb = vi.fn();
    const { rerender } = renderHook(({ on }) => usePolling(cb, on, 1000), { initialProps: { on: true } });
    vi.advanceTimersByTime(3000);
    expect(cb).toHaveBeenCalledTimes(3);
    rerender({ on: false });
    vi.advanceTimersByTime(5000);
    expect(cb).toHaveBeenCalledTimes(3);
  });
});
