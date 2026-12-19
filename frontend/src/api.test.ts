import { describe, expect, it, vi } from 'vitest';
import { api, ApiError, isActive } from './api';
import { jsonResponse } from './test/fetchMock';

function stubFetch(res: Response | ((...args: unknown[]) => Promise<Response>)) {
  const fn = vi.fn(typeof res === 'function' ? res : async () => res);
  vi.stubGlobal('fetch', fn);
  return fn;
}
const call = (fn: ReturnType<typeof vi.fn>, i = 0) => fn.mock.calls[i] as [string, RequestInit];

describe('api request helper', () => {
  it('GETs under /api and parses JSON', async () => {
    const f = stubFetch(jsonResponse([{ id: 1, name: '요약 프롬프트' }]));
    const out = await api.listPrompts();
    expect(out).toEqual([{ id: 1, name: '요약 프롬프트' }]);
    const [url, init] = call(f);
    expect(url).toBe('/api/prompts');
    expect(init.method).toBe('GET');
    expect(init.body).toBeUndefined();
    expect((init.headers as Record<string, string>)['Content-Type']).toBeUndefined();
  });

  it('builds path params', async () => {
    const f = stubFetch(async () => jsonResponse({ id: 7 }));
    await api.getRun(7);
    await api.getResults('7');
    await api.getDataset(3);
    expect(f.mock.calls.map((c) => (c as unknown[])[0])).toEqual(['/api/runs/7', '/api/runs/7/results', '/api/datasets/3']);
  });

  it('builds the compare query string', async () => {
    const f = stubFetch(jsonResponse({ runs: [], cases: [] }));
    await api.compare([3, 1, 9]);
    expect(call(f)[0]).toBe('/api/compare?run_ids=3,1,9');
  });

  it('sends POST bodies as JSON', async () => {
    const f = stubFetch(jsonResponse({ id: 5, version: 2 }, 201));
    const body = { system_prompt: 'sys', template: '질문: {{q}}', notes: 'v2' };
    const out = await api.addVersion(5, body);
    expect(out).toEqual({ id: 5, version: 2 });
    const [url, init] = call(f);
    expect(url).toBe('/api/prompts/5/versions');
    expect(init.method).toBe('POST');
    expect((init.headers as Record<string, string>)['Content-Type']).toBe('application/json');
    expect(JSON.parse(init.body as string)).toEqual(body);
  });

  it('serialises createRuns payloads', async () => {
    const f = stubFetch(jsonResponse([{ id: 11 }, { id: 12 }]));
    const payload = {
      prompt_version_id: 2, dataset_id: 1,
      models: [{ provider: 'mock', model: 'mock-fast' }, { provider: 'openai', model: 'gpt-4o-mini' }],
      scorers: [{ type: 'exact_match', weight: 1, required: false, params: {} }],
      judge: { provider: 'mock', model: 'mock-judge' },
      params: { max_tokens: 256, temperature: 0 }, pass_threshold: 0.7,
    };
    const runs = await api.createRuns(payload);
    expect(runs.map((r) => r.id)).toEqual([11, 12]);
    expect(JSON.parse(call(f)[1].body as string)).toEqual(payload);
  });

  it('POSTs without a body for actions', async () => {
    const f = stubFetch(jsonResponse({ id: 4, status: 'cancelled' }));
    await api.cancelRun(4);
    const [url, init] = call(f);
    expect(url).toBe('/api/runs/4/cancel');
    expect(init.method).toBe('POST');
    expect(init.body).toBeUndefined();
  });

  it('uploads FormData without forcing a JSON content type', async () => {
    const f = stubFetch(jsonResponse({ imported: 3 }));
    const file = new File(['{"inputs":{"q":"a"}}\n'], 'cases.jsonl');
    const out = await api.importCases(2, file);
    expect(out).toEqual({ imported: 3 });
    const [url, init] = call(f);
    expect(url).toBe('/api/datasets/2/import');
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get('file')).toBeInstanceOf(File);
    expect((init.headers as Record<string, string>)['Content-Type']).toBeUndefined();
  });

  it('returns undefined for 204 No Content', async () => {
    const f = stubFetch(new Response(null, { status: 204 }));
    await expect(api.deleteRun(9)).resolves.toBeUndefined();
    expect(call(f)[1].method).toBe('DELETE');
  });

  it('returns undefined for an empty 200 body', async () => {
    stubFetch(new Response('', { status: 200 }));
    await expect(api.deleteCase(1)).resolves.toBeUndefined();
  });

  it('surfaces a string {detail} as the error message', async () => {
    stubFetch(jsonResponse({ detail: '프롬프트를 찾을 수 없습니다.' }, 404));
    const err = await api.getPrompt(99).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toBeInstanceOf(Error);
    expect(err.message).toBe('프롬프트를 찾을 수 없습니다.');
    expect(err.status).toBe(404);
  });

  it('joins FastAPI validation errors', async () => {
    stubFetch(jsonResponse({ detail: [{ msg: 'field required' }, { msg: 'value is not a valid integer' }] }, 422));
    await expect(api.createDataset({ name: '', description: '' })).rejects.toThrow('field required, value is not a valid integer');
  });

  it('falls back to a status message for non-JSON errors', async () => {
    stubFetch(new Response('<html>Bad Gateway</html>', { status: 502 }));
    const err = await api.dashboard().catch((e) => e);
    expect(err.message).toBe('요청 실패 (502)');
    expect(err.status).toBe(502);
  });

  it('reports network failures in Korean with status 0', async () => {
    stubFetch(() => Promise.reject(new TypeError('Failed to fetch')));
    const err = await api.meta().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
    expect(err.message).toContain('서버에 연결할 수 없습니다');
  });

  it('builds export URLs without fetching', () => {
    const f = stubFetch(jsonResponse({}));
    expect(api.exportRunUrl(3)).toBe('/api/runs/3/export.csv');
    expect(api.exportDatasetUrl(4)).toBe('/api/datasets/4/export');
    expect(f).not.toHaveBeenCalled();
  });
});

describe('isActive', () => {
  it('is true only for queued and running', () => {
    expect(isActive('queued')).toBe(true);
    expect(isActive('running')).toBe(true);
    expect(isActive('completed')).toBe(false);
    expect(isActive('failed')).toBe(false);
    expect(isActive('cancelled')).toBe(false);
  });
});
