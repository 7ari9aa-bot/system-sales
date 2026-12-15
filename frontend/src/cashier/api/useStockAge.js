import { useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { stockAgeBuckets, stockAgeRows, stockAgeTotals } from "./stockAgeReport";
import { shouldRetryProfit } from "./useProfitReport";

export const STOCK_AGE_KEY = ["cashier", "stock-age"];

/** One answer from the server, shaped for the tables. Kept separate so it can be tested alone. */
export function shapeStockAge(data) {
  return {
    buckets: stockAgeBuckets(data?.buckets ?? []),
    rows: stockAgeRows(data?.rows ?? []),
    rowsTruncated: Number(data?.rows_truncated ?? 0),
    totals: stockAgeTotals(data?.totals),
  };
}

/**
 * عمر المخزون: شرائح عمر الرف وقيمتها بالتكلفة وأقدم المقاسات. نفس قاعدة الـ403 بتاعة
 * الربح (فيه تكلفة شراء)، وبيتطلب لما تابه يتفتح بس.
 */
export function useStockAge({ enabled = true } = {}) {
  return useQuery({
    queryKey: STOCK_AGE_KEY,
    enabled,
    staleTime: 0,
    retry: shouldRetryProfit,
    queryFn: async () => shapeStockAge(await posApi.stockAge()),
  });
}
