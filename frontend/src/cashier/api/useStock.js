import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { catalogApi } from "./catalogApi";
import { posApi } from "./posApi";
import { fetchStockRows, materialChoices, seasonChoices, stockQuery, stockRowFromApi, stockSummaryFromApi } from "./stockAdapter";
import { dedupeCategories } from "@/cashier/lib/categoryList";

export const STOCK_KEY = ["cashier", "stock"];

/**
 * The stock grid: EVERY variant matching the filters, not one capped page.
 *
 * Search and the status filter are applied ON THE SERVER (so a filter reaches variants beyond what
 * is loaded and the status can never disagree with the backend rule); the paging is the client's,
 * because the endpoint caps a page at 1,000 and this list is also what the CSV export, the labels
 * and the stocktake sheet read.
 */
export function useStock(filters, enabled = true) {
  const query = stockQuery(filters);
  return useQuery({
    queryKey: [...STOCK_KEY, "rows", query],
    queryFn: async () => (await fetchStockRows(filters, (qs) => posApi.stock(qs))).map(stockRowFromApi),
    enabled,
    placeholderData: (previous) => previous, // keep the old rows on screen while a filter loads
  });
}

/**
 * Totals over EVERY active variant (not the visible page): pieces, alerts, shelf value at cost/retail.
 * Pass a warehouse to read THAT branch's totals, so the cards above a filtered grid describe the
 * same shelf the grid does.
 */
export function useStockSummary(warehouseId = "") {
  return useQuery({
    queryKey: [...STOCK_KEY, "summary", warehouseId || "all"],
    queryFn: async () => stockSummaryFromApi(await posApi.stockSummary(warehouseId)),
    // No placeholder here on purpose: keeping the previous answer meant the cards showed the old
    // branch's (or the whole chain's) totals under a grid that had already moved to another shelf.
    // A dash for the moment it takes is honest; a wrong number is not.
  });
}

/**
 * The shop's branches, for the warehouse filter. One warehouse is the normal case and the filter is
 * hidden then (it would be a dropdown with a single answer); it appears with the second branch.
 * Cached like the categories: a branch is created in settings, not on the stock screen.
 */
export function useStockWarehouses() {
  return useQuery({
    queryKey: [...STOCK_KEY, "warehouses"],
    queryFn: async () =>
      (await catalogApi.warehouses())
        .filter((w) => w && w.id && w.is_active !== false)
        .map((w) => ({ id: w.id, name: w.name || w.code || "فرع" })),
    staleTime: 5 * 60 * 1000,
  });
}

/** Change a variant's reorder level; the grid, the alert count and the dashboard card re-read after. */
export function useSetReorderLevel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ variantId, level }) => posApi.setReorderLevel(variantId, level),
    onSuccess: () => qc.invalidateQueries({ queryKey: STOCK_KEY }),
  });
}

/** One reorder level for every active size of a model (a clothing size run). */
export function useSetProductReorderLevel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ productId, level }) => posApi.setProductReorderLevel(productId, level),
    onSuccess: () => qc.invalidateQueries({ queryKey: STOCK_KEY }),
  });
}

/** Real categories for the filter (id + name): the grid filters by id on the server.
 * Same-name rows collapse to one entry (see categoryList): the starter tree plants a leaf per branch. */
export function useStockCategories() {
  return useQuery({
    queryKey: [...STOCK_KEY, "categories"],
    queryFn: async () => dedupeCategories((await catalogApi.categories()) ?? []),
    staleTime: 5 * 60 * 1000,
  });
}

/**
 * The seasons this shop has used, for the season filter. Read with NO filter, so picking one season
 * does not make the others vanish from the list. Cached like the categories: it changes only when
 * a product's season is edited.
 */
export function useStockSeasons(enabled = true) {
  return useQuery({
    queryKey: [...STOCK_KEY, "seasons"],
    enabled,
    queryFn: async () => seasonChoices((await posApi.stock(stockQuery())).map(stockRowFromApi)),
    staleTime: 5 * 60 * 1000,
  });
}


/**
 * The materials (fabrics) this shop has used, for the material filter and for the product form's
 * suggestions. Read with NO filter, for the same reason as the seasons: picking one material must
 * not make the others vanish from the list. Cached like the categories: it changes only when a
 * product's material is edited.
 */
export function useStockMaterials(enabled = true) {
  return useQuery({
    queryKey: [...STOCK_KEY, "materials"],
    enabled,
    queryFn: async () => materialChoices((await posApi.stock(stockQuery())).map(stockRowFromApi)),
    staleTime: 5 * 60 * 1000,
  });
}
