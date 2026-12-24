import { useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { periodRange } from "@/cashier/lib/period";
import { shouldRetryProfit } from "./useProfitReport";

export const CUSTODY_KEY = ["cashier", "cashier-custody"];

/** Cairo's UTC offset ("+02:00"/"+03:00") on a shop date, DST included. */
function cairoOffset(dateKey) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "Africa/Cairo",
    timeZoneName: "longOffset",
  }).formatToParts(new Date(`${dateKey}T12:00:00Z`));
  const raw = parts.find((p) => p.type === "timeZoneName")?.value ?? "GMT+02:00";
  const match = raw.match(/GMT([+-]\d{2}:\d{2})/);
  return match ? match[1] : "+02:00";
}

/**
 * The page period as the custody endpoint's half-open [start, end):
 * Cairo midnights, end exclusive, so "today" is [today, tomorrow) and a
 * shift closed at 01:00 Cairo counts in its shop day, never in both.
 * (A bare date would be read as UTC midnight by the server and shave
 * the first hours off every period.)
 */
export function custodyRange(period = "7d", now = new Date(), range = null) {
  const { since, until } = range ?? periodRange(period, now);
  const endKey = new Date(Date.parse(`${until}T00:00:00Z`) + 86_400_000).toISOString().slice(0, 10);
  return {
    start: `${since}T00:00:00${cairoOffset(since)}`,
    end: `${endKey}T00:00:00${cairoOffset(endKey)}`,
  };
}

/**
 * عهدة الكاشير: who was answerable for what cash, from shifts closed in
 * the period. Manager-only on the server (pos:override) — it names who
 * was short — so it is asked for only while its tab is open, and a 403
 * is a sentence, not a retry loop (same rule as the profit report).
 */
export function useCashierCustody(period, { enabled = true, range = null } = {}) {
  const { start, end } = custodyRange(period, new Date(), range);
  return useQuery({
    queryKey: [...CUSTODY_KEY, start, end],
    enabled,
    staleTime: 0,
    retry: shouldRetryProfit,
    queryFn: async () => (await posApi.cashierCustody(start, end)) ?? [],
  });
}
