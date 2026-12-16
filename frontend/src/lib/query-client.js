import { QueryClient } from '@tanstack/react-query';

/**
 * Deliberate freshness defaults (site-speed round, 2026-12-08).
 *
 * TanStack's staleTime:0 default refetched every query on every mount, so
 * each sidebar navigation re-hit the API (through the Vercel proxy hop)
 * instead of painting from cache. 30s stale + 10min gc makes back-and-forth
 * navigation instant while data still refreshes in the background on the
 * next mount after the window. Queries that must be fresher (POS money
 * reads, shifts, stock) already declare their own staleTime — including
 * explicit 0 — and those declarations win over this default. Mutations
 * invalidate their keys as before, so a saved change is never masked by
 * this window.
 *
 * Retry (perf round 2026-12-16): the api layer already rides out the
 * transient window itself — a GET retries gateway 502/503/504, network
 * failures and one timeout with backoff (lib/api.js
 * TRANSIENT_RETRY_DELAYS_MS). TanStack's blanket retry:1 then repeated
 * the WHOLE sequence, so a dead connection spun for ~2x(20s timeout +
 * backoff) before the page could say anything. The predicate below
 * keeps one retry for failures the api layer does not retry (a plain
 * 500, a non-api throw) and never re-retries a failure that already
 * exhausted the api layer's own retries (status 0 network/timeout,
 * gateway statuses) or a definitive answer (4xx).
 */
export function shouldRetryQuery(failureCount, error) {
	if (failureCount >= 1) return false;
	const status = error?.status ?? null;
	if (status === 0) return false; // network/timeout: api layer already retried
	if (status === 502 || status === 503 || status === 504) return false;
	if (status !== null && status >= 400 && status < 500) return false;
	return true;
}

export const queryClientInstance = new QueryClient({
	defaultOptions: {
		queries: {
			staleTime: 30_000,
			gcTime: 10 * 60_000,
			refetchOnWindowFocus: false,
			retry: shouldRetryQuery,
		},
	},
});
