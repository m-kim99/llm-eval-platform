// Typed API client for the LLM eval backend.

export type ParamType = 'string' | 'number' | 'boolean' | 'list' | 'text';

export interface ScorerParam {
  name: string;
  type: ParamType;
  label: string;
  default: unknown;
}
export interface ScorerMeta {
  type: string;
  label: string;
  description: string;
  default_threshold: number;
  params: ScorerParam[];
}
export interface ProviderMeta {
  name: string;
  label: string;
  configured: boolean;
  description?: string;
  models: string[];
}
export interface Meta {
  providers: ProviderMeta[];
  scorers: ScorerMeta[];
  judge: { provider: string; model: string };
  pricing?: Record<string, { input: number; output: number }>;
  version?: string;
}

export type RunStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface Summary {
  overall?: { mean: number | null; median: number | null; p25?: number | null; p75?: number | null; pass_rate: number | null; passed: number; failed: number; errors: number; n: number };
  scorers?: Record<string, { type: string; mean: number | null; pass_rate: number | null; n: number; skipped: number }>;
  latency?: { mean: number | null; p50: number | null; p95: number | null; max: number | null };
  tokens?: { input: number; output: number };
  cost_usd?: number;
  histogram?: { bin: string; count: number }[];
  by_tag?: Record<string, { mean: number | null; pass_rate: number | null; n: number }>;
}

export interface RunSummary {
  id: number;
  name: string;
  status: RunStatus;
  prompt_name: string;
  prompt_version_number: number;
  prompt_version_id: number;
  prompt_id?: number;
  dataset_name: string;
  dataset_id: number;
  provider: string;
  model: string;
  total_cases: number;
  completed_cases: number;
  error_cases: number;
  pass_threshold: number;
  summary: Summary;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  tags?: string[];
  notes?: string | null;
}

export interface ScorerConfig {
  type: string;
  name?: string;
  weight: number;
  threshold?: number;
  required: boolean;
  params: Record<string, unknown>;
}

export interface RunDetail extends RunSummary {
  scorers: ScorerConfig[];
  params: { max_tokens?: number; temperature?: number };
  judge: { provider: string; model: string };
}

export interface ScoreEntry {
  type: string;
  score: number | null;
  passed: boolean | null;
  reason: string | null;
  skipped: boolean;
  weight?: number;
  required?: boolean;
  threshold?: number;
  details?: Record<string, unknown>;
}

export interface CaseSnapshot {
  inputs: Record<string, unknown>;
  expected_output: string | null;
  criteria: Record<string, unknown>;
  tags: string[];
}

export interface RunResult {
  id: number;
  position: number;
  test_case_id: number;
  case_snapshot: CaseSnapshot;
  system_prompt: string | null;
  rendered_prompt: string;
  output: string | null;
  status: 'ok' | 'error';
  error: string | null;
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  scores: Record<string, ScoreEntry>;
  overall_score: number | null;
  passed: boolean | null;
}

export interface DashboardData {
  counts: { prompts: number; prompt_versions?: number; datasets: number; cases: number; runs: number; active_runs: number };
  recent_runs: RunSummary[];
  leaderboard: {
    run_id: number; prompt_name: string; prompt_version: number; model: string; dataset_name: string;
    overall_mean: number | null; pass_rate: number | null; latency_p50: number | null; cost_usd: number | null; created_at?: string;
  }[];
  trend: {
    run_id: number; name: string; created_at: string; overall_mean: number | null; pass_rate: number | null;
    model: string; prompt_name: string; prompt_version: number;
  }[];
  avg_score?: number | null;
  avg_pass_rate?: number | null;
}

export interface PromptListItem {
  id: number; name: string; description: string; tags: string[];
  latest_version: number; version_count: number; updated_at: string;
}
export interface PromptVersion {
  id: number; version: number; system_prompt: string; template: string; notes: string;
  variables: string[]; created_at: string;
}
export interface PromptDetail {
  id: number; name: string; description: string; tags: string[]; versions: PromptVersion[];
  created_at?: string; updated_at?: string;
}

export interface DatasetListItem { id: number; name: string; description: string; case_count: number; updated_at: string }
export interface TestCase {
  id: number; position?: number; inputs: Record<string, unknown>; expected_output: string | null;
  criteria: Record<string, unknown>; tags: string[];
}
export interface DatasetDetail { id: number; name: string; description: string; cases: TestCase[]; created_at?: string; updated_at?: string }

export interface CompareCell {
  run_id: number; result_id: number | null; overall_score: number | null; passed: boolean | null;
  output: string | null; scores: Record<string, number | null>; latency_ms: number | null; status: string | null;
}
export interface CompareCase {
  key: string; test_case_id: number | null; inputs: Record<string, unknown>; expected_output: string | null;
  tags: string[]; delta: number | null; regression: boolean; cells: CompareCell[];
}
export interface CompareData {
  runs: RunSummary[];
  scorer_names: string[];
  baseline_id: number;
  win_loss: { run_id: number; wins: number; ties: number; losses: number }[];
  cases: CompareCase[];
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, headers: {} };
  if (body instanceof FormData) {
    init.body = body;
  } else if (body !== undefined) {
    (init.headers as Record<string, string>)['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError('서버에 연결할 수 없습니다. 백엔드가 실행 중인지 확인하세요.', 0);
  }
  if (!res.ok) {
    let msg = `요청 실패 (${res.status})`;
    try {
      const data = await res.json();
      if (typeof data?.detail === 'string') msg = data.detail;
      else if (Array.isArray(data?.detail)) msg = data.detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join(', ');
    } catch {
      /* ignore */
    }
    throw new ApiError(msg, res.status);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  meta: () => request<Meta>('GET', '/meta'),
  dashboard: () => request<DashboardData>('GET', '/dashboard'),

  listPrompts: () => request<PromptListItem[]>('GET', '/prompts'),
  createPrompt: (b: { name: string; description: string; tags: string[]; system_prompt: string; template: string; notes: string }) =>
    request<PromptDetail>('POST', '/prompts', b),
  getPrompt: (id: number | string) => request<PromptDetail>('GET', `/prompts/${id}`),
  deletePrompt: (id: number) => request<void>('DELETE', `/prompts/${id}`),
  addVersion: (id: number, b: { system_prompt: string; template: string; notes: string }) =>
    request<PromptVersion>('POST', `/prompts/${id}/versions`, b),

  listDatasets: () => request<DatasetListItem[]>('GET', '/datasets'),
  createDataset: (b: { name: string; description: string }) => request<DatasetDetail>('POST', '/datasets', b),
  getDataset: (id: number | string) => request<DatasetDetail>('GET', `/datasets/${id}`),
  deleteDataset: (id: number) => request<void>('DELETE', `/datasets/${id}`),
  addCase: (id: number, b: { inputs: Record<string, unknown>; expected_output: string | null; criteria: Record<string, unknown>; tags: string[] }) =>
    request<TestCase>('POST', `/datasets/${id}/cases`, b),
  deleteCase: (id: number) => request<void>('DELETE', `/cases/${id}`),
  importCases: (id: number, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ imported: number }>('POST', `/datasets/${id}/import`, fd);
  },
  exportDatasetUrl: (id: number) => `/api/datasets/${id}/export`,

  listRuns: () => request<RunSummary[]>('GET', '/runs'),
  createRuns: (b: {
    prompt_version_id: number; dataset_id: number; models: { provider: string; model: string }[];
    scorers: ScorerConfig[]; judge: { provider: string; model: string };
    params: { max_tokens: number; temperature: number }; pass_threshold: number; name?: string;
  }) => request<RunSummary[]>('POST', '/runs', b),
  getRun: (id: number | string) => request<RunDetail>('GET', `/runs/${id}`),
  getResults: (id: number | string) => request<RunResult[]>('GET', `/runs/${id}/results`),
  cancelRun: (id: number) => request<RunSummary>('POST', `/runs/${id}/cancel`),
  rerun: (id: number) => request<RunSummary>('POST', `/runs/${id}/rerun`),
  deleteRun: (id: number) => request<void>('DELETE', `/runs/${id}`),
  exportRunUrl: (id: number) => `/api/runs/${id}/export.csv`,

  compare: (ids: number[]) => request<CompareData>('GET', `/compare?run_ids=${ids.join(',')}`),
};

export const isActive = (s: RunStatus) => s === 'queued' || s === 'running';
