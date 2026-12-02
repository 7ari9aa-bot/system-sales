import { useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import {
  describeMovements,
  fetchAllMovements,
  movementsFromApi,
  movementsQuery,
} from "./movementsAdapter";
import { STOCK_LIMIT, stockQuery, stockRowFromApi } from "./stockAdapter";

export const MOVEMENTS_KEY = ["cashier", "movements"];

/**
 * The stock ledger of one variant, newest first. Only runs once a variant is chosen.
 *
 * Pass the branch the grid is filtered to: the row the owner clicked says that branch's pieces, so
 * a ledger summing every branch would not add up to it.
 */
export function useVariantMovements(variantId, warehouseId = "") {
  const query = movementsQuery({ variantId, warehouseId });
  return useQuery({
    queryKey: [...MOVEMENTS_KEY, query],
    queryFn: async () => movementsFromApi(await posApi.movements(query)),
    enabled: !!variantId,
  });
}

/**
 * The WHOLE stock ledger (newest first) with each row's product, colour/size and SKU filled in.
 *
 * Walked page by page, not read as one window: the screen filters, totals and exports what it holds,
 * so a single page made every number on it a number about the window. The stock list is read once,
 * because it only answers "which variant is this row about".
 */
export function useAllMovements({ reason } = {}) {
  return useQuery({
    queryKey: [...MOVEMENTS_KEY, "all", { reason: reason ?? "" }],
    queryFn: async () => {
      const [ledger, stock] = await Promise.all([
        fetchAllMovements((query) => posApi.movements(query), { reason }),
        posApi.stock(stockQuery({ limit: STOCK_LIMIT })),
      ]);
      const variants = new Map(stock.map(stockRowFromApi).map((r) => [r.id, r]));
      return describeMovements(movementsFromApi(ledger), variants);
    },
    placeholderData: (previous) => previous,
  });
}
