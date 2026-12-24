import { useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { profitQuery } from "./profitReport";
import { payablesAging, profitSummary } from "./reportOverview";
import { shouldRetryProfit } from "./useProfitReport";

/**
 * Net profit for a range (gross − recorded expenses), from the server's own
 * summary. Owner-gated like the profit tab: a 403 is a sentence on screen,
 * never a retry loop and never a fake zero — the rest of the overview
 * (sales, payables, top items) still stands without it.
 */
export function useProfitSummary(range, { enabled = true } = {}) {
  const query = profitQuery({ range });
  return useQuery({
    queryKey: ["cashier", "profit-summary", query],
    enabled: enabled && Boolean(range),
    staleTime: 0,
    retry: shouldRetryProfit,
    queryFn: async () => profitSummary(await posApi.profitSummary(query)),
  });
}

/** Supplier payables aging as of the shop's today (server-judged). */
export function usePayablesAging({ enabled = true } = {}) {
  return useQuery({
    queryKey: ["cashier", "payables-aging"],
    enabled,
    staleTime: 30_000,
    retry: shouldRetryProfit,
    queryFn: async () => payablesAging(await posApi.supplierPaymentsAging()),
  });
}
