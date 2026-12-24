import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { activityPageFromApi, activityQuery } from "./activityAdapter";

export const ACTIVITY_KEY = ["cashier", "activity"];

/**
 * The operations log, newest first, filtered ON THE SERVER and paged by an opaque
 * cursor. `filters` = { term, kinds, employeeId, from, to, exceptionsOnly,
 * amountMin, amountMax }.
 */
export function useActivity(filters, { enabled = true } = {}) {
  return useInfiniteQuery({
    enabled,
    queryKey: [...ACTIVITY_KEY, "feed", filters],
    initialPageParam: "",
    queryFn: async ({ pageParam }) =>
      activityPageFromApi(await posApi.activityFeed(activityQuery({ ...filters, cursor: pageParam }))),
    getNextPageParam: (last) => last.next ?? undefined,
  });
}

function filterQuery(filters = {}) {
  const p = new URLSearchParams(activityQuery(filters));
  p.delete("limit");
  return p.toString();
}

/** Counts for the same filters the feed shows (cards + exception totals). */
export function useActivitySummary(filters = {}) {
  return useQuery({
    queryKey: [...ACTIVITY_KEY, "summary", filters],
    queryFn: async () => (await posApi.activitySummary(filterQuery(filters))) ?? { counts: {} },
  });
}

/** Everyone who ever acted, former employees included (server-side list). */
export function useActivityActors() {
  return useQuery({
    queryKey: [...ACTIVITY_KEY, "actors"],
    queryFn: async () => (await posApi.activityActors()) ?? [],
  });
}

/** Per-actor exception review for the window. */
export function useActivityExceptions({ from = "", to = "" } = {}) {
  const p = new URLSearchParams();
  if (from) p.set("date_from", from);
  if (to) p.set("date_to", to);
  return useQuery({
    queryKey: [...ACTIVITY_KEY, "exceptions", from, to],
    queryFn: async () => (await posApi.activityExceptions(p.toString())) ?? { actors: [] },
  });
}

/** Server-side CSV of ALL filtered rows (activity:export on the backend). */
export async function downloadActivityCsv(filters, locale = "ar") {
  const p = new URLSearchParams(filterQuery(filters));
  p.set("locale", locale);
  await posApi.activityExportCsv(p.toString());
}
