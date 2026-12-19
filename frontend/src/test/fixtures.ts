import type { CompareData, DashboardData, RunDetail, RunResult, RunSummary } from '../api';

export function makeRun(over: Partial<RunSummary> = {}): RunSummary {
  return {
    id: 1,
    name: '고객지원 요약 v2 · gpt-4o-mini',
    status: 'completed',
    prompt_name: '고객지원 요약',
    prompt_version_number: 2,
    prompt_version_id: 2,
    prompt_id: 1,
    dataset_name: 'CS 티켓 30선',
    dataset_id: 1,
    provider: 'openai',
    model: 'gpt-4o-mini',
    total_cases: 3,
    completed_cases: 3,
    error_cases: 0,
    pass_threshold: 0.7,
    summary: {
      overall: { mean: 0.82, median: 0.85, pass_rate: 0.6667, passed: 2, failed: 1, errors: 0, n: 3 },
      scorers: {
        exact_match: { type: 'exact_match', mean: 0.6667, pass_rate: 0.6667, n: 3, skipped: 0 },
        llm_judge: { type: 'llm_judge', mean: 0.9, pass_rate: 1, n: 3, skipped: 0 },
      },
      latency: { mean: 820, p50: 640, p95: 1450, max: 1500 },
      tokens: { input: 1200, output: 340 },
      cost_usd: 0.00123,
      histogram: [{ bin: '0.0-0.2', count: 0 }, { bin: '0.4-0.6', count: 1 }, { bin: '0.8-1.0', count: 2 }],
      by_tag: { 환불: { mean: 0.95, pass_rate: 1, n: 2 }, 배송: { mean: 0.55, pass_rate: 0, n: 1 } },
    },
    created_at: '2024-06-01T10:00:00',
    started_at: '2024-06-01T10:00:01',
    finished_at: '2024-06-01T10:00:20',
    error: null,
    tags: [],
    notes: null,
    ...over,
  };
}

export const dashboardFixture: DashboardData = {
  counts: { prompts: 4, prompt_versions: 9, datasets: 3, cases: 1234, runs: 12, active_runs: 0 },
  recent_runs: [
    makeRun(),
    makeRun({ id: 2, name: '', model: 'claude-haiku', status: 'failed', summary: {}, error: 'API 키 없음' }),
  ],
  leaderboard: [
    { run_id: 1, prompt_name: '고객지원 요약', prompt_version: 2, model: 'gpt-4o-mini', dataset_name: 'CS 티켓 30선', overall_mean: 0.82, pass_rate: 0.6667, latency_p50: 640, cost_usd: 0.00123 },
    { run_id: 3, prompt_name: '번역기', prompt_version: 1, model: 'mock-fast', dataset_name: '번역 세트', overall_mean: 0.95, pass_rate: 1, latency_p50: 12, cost_usd: 0 },
  ],
  trend: [
    { run_id: 1, name: 'r1', created_at: '2024-06-01T10:00:00', overall_mean: 0.82, pass_rate: 0.6667, model: 'gpt-4o-mini', prompt_name: '고객지원 요약', prompt_version: 2 },
    { run_id: 3, name: 'r3', created_at: '2024-06-02T10:00:00', overall_mean: 0.95, pass_rate: 1, model: 'mock-fast', prompt_name: '번역기', prompt_version: 1 },
  ],
};

export const runDetailFixture: RunDetail = {
  ...makeRun(),
  scorers: [
    { type: 'exact_match', name: 'exact_match', weight: 1, required: false, params: {} },
    { type: 'llm_judge', name: 'llm_judge', weight: 1, required: false, params: { rubric: '정확성' } },
  ],
  params: { max_tokens: 256, temperature: 0 },
  judge: { provider: 'mock', model: 'mock-judge' },
};

const result = (over: Partial<RunResult>): RunResult => ({
  id: 1, position: 0, test_case_id: 1,
  case_snapshot: { inputs: { ticket: '환불 요청합니다' }, expected_output: '환불 안내', criteria: {}, tags: ['환불'] },
  system_prompt: '당신은 고객지원 상담원입니다.',
  rendered_prompt: '티켓: 환불 요청합니다',
  output: '환불 안내',
  status: 'ok', error: null, latency_ms: 640, input_tokens: 400, output_tokens: 110, cost_usd: 0.0004,
  scores: {
    exact_match: { type: 'exact_match', score: 1, passed: true, reason: '정확히 일치', skipped: false },
    llm_judge: { type: 'llm_judge', score: 0.9, passed: true, reason: '핵심을 잘 요약함', skipped: false },
  },
  overall_score: 0.95, passed: true,
  ...over,
});

export const runResultsFixture: RunResult[] = [
  result({}),
  result({
    id: 2, position: 1, test_case_id: 2, output: '배송은 3일 걸립니다', overall_score: 0.45, passed: false,
    case_snapshot: { inputs: { ticket: '배송이 늦어요' }, expected_output: '배송 지연 사과', criteria: {}, tags: ['배송'] },
    scores: {
      exact_match: { type: 'exact_match', score: 0, passed: false, reason: '불일치', skipped: false },
      llm_judge: { type: 'llm_judge', score: 0.9, passed: true, reason: null, skipped: false },
    },
  }),
  result({
    id: 3, position: 2, test_case_id: 3, status: 'error', output: null, error: 'RateLimitError: 429', overall_score: null, passed: null,
    scores: {},
  }),
];

export const compareFixture: CompareData = {
  runs: [makeRun({ id: 1 }), makeRun({ id: 5, model: 'claude-haiku', provider: 'anthropic', summary: { ...makeRun().summary, overall: { mean: 0.7, median: 0.7, pass_rate: 0.3333, passed: 1, failed: 2, errors: 0, n: 3 } } })],
  scorer_names: ['exact_match', 'llm_judge'],
  baseline_id: 1,
  win_loss: [
    { run_id: 1, wins: 0, ties: 3, losses: 0 },
    { run_id: 5, wins: 1, ties: 1, losses: 1 },
  ],
  cases: [
    {
      key: 'c1', test_case_id: 1, inputs: { ticket: '환불 요청합니다' }, expected_output: '환불 안내', tags: ['환불'],
      delta: -0.4, regression: true,
      cells: [
        { run_id: 1, result_id: 1, overall_score: 0.95, passed: true, output: '환불 안내', scores: { exact_match: 1, llm_judge: 0.9 }, latency_ms: 640, status: 'ok' },
        { run_id: 5, result_id: 11, overall_score: 0.55, passed: false, output: '환불은 어렵습니다', scores: { exact_match: 0, llm_judge: 0.6 }, latency_ms: 900, status: 'ok' },
      ],
    },
    {
      key: 'c2', test_case_id: 2, inputs: { ticket: '배송이 늦어요' }, expected_output: null, tags: ['배송'],
      delta: 0.2, regression: false,
      cells: [
        { run_id: 1, result_id: 2, overall_score: 0.45, passed: false, output: '배송은 3일 걸립니다', scores: { exact_match: 0, llm_judge: 0.9 }, latency_ms: 700, status: 'ok' },
        { run_id: 5, result_id: 12, overall_score: 0.65, passed: false, output: null, scores: {}, latency_ms: null, status: 'error' },
      ],
    },
  ],
};
