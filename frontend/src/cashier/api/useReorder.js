import { useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { reorderRows, reorderTotals, reorderWindowDays } from "./reorderReport";
import { shouldRetryProfit } from "./useProfitReport";

export const REORDER_KEY = ["cashier", "reorder"];

/** One answer from the server, shaped for the table. Kept separate so it can be tested alone. */
export function shapeReorder(data) {
  return {
    windowDays: reorderWindowDays(data),
    rows: reorderRows(data?.rows ?? []),
    totals: reorderTotals(data?.totals),
  };
}

/**
 * تنبيه إعادة الطلب: مقاسات عند حد المحل أو تحته، بسرعة بيعها وأيام تغطيتها. نفس قاعدة
 * الـ403 بتاعة تقارير المدير، وبيتطلب لما تابه يتفتح بس.
 */
export function useReorder({ enabled = true } = {}) {
  return useQuery({
    queryKey: REORDER_KEY,
    enabled,
    staleTime: 0,
    retry: shouldRetryProfit,
    queryFn: async () => shapeReorder(await posApi.reorder()),
  });
}
