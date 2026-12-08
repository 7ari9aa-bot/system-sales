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
 */
export const queryClientInstance = new QueryClient({
	defaultOptions: {
		queries: {
			staleTime: 30_000,
			gcTime: 10 * 60_000,
			refetchOnWindowFocus: false,
			retry: 1,
		},
	},
});
