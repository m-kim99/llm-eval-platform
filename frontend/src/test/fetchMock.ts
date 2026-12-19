import { vi } from 'vitest';

type Handler = unknown | ((url: string, init?: RequestInit) => unknown);

export const jsonResponse = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });

/** Route-based fetch mock: keys are path prefixes after /api (matched longest first). */
export function mockFetchRoutes(routes: Record<string, Handler>) {
  const keys = Object.keys(routes).sort((a, b) => b.length - a.length);
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    const path = url.replace(/^\/api/, '').split('?')[0];
    const key = keys.find((k) => path === k || path.startsWith(k + '/') || path.startsWith(k + '?'));
    if (key === undefined) return jsonResponse({ detail: `no mock for ${url}` }, 404);
    const h = routes[key];
    const v = typeof h === 'function' ? (h as (u: string, i?: RequestInit) => unknown)(url, init) : h;
    return v instanceof Response ? v : jsonResponse(v);
  });
  vi.stubGlobal('fetch', fn);
  return fn;
}
