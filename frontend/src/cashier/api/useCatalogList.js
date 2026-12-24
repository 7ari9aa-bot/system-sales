// قراءة الكتالوج للتعديل والأرشفة: المنتجات من /products (مش من أرصدة المخزن).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { posApi } from "@/cashier/api/posApi";
import { catalogApi } from "@/cashier/api/catalogApi";
import { toProductRow } from "@/cashier/lib/productRows";

const LIST_KEY = ["cashier", "catalog", "productList"];
export const PAGE_SIZE = 50;

export function useCatalogProducts() {
  return useQuery({
    queryKey: LIST_KEY,
    staleTime: 30_000,
    queryFn: async () => {
      const res = await posApi.products();
      const list = Array.isArray(res) ? res : (res?.items ?? []);
      return list.map(toProductRow);
    },
  });
}

/**
 * صفحة من الكتالوج من السيرفر: البحث والفلترة والترتيب والعدّ كلهم في قاعدة البيانات.
 * قبل كده الشاشة كانت بتجيب أول 500 منتج وبتدوّر فيهم، فمحل عنده 3000 منتج مايشوفش الباقي.
 */
export function useCatalogPage(filters, page = 0, pageSize = PAGE_SIZE) {
  const params = {
    term: filters?.term ?? "",
    status: filters?.status ?? "",
    categoryId: filters?.categoryId ?? "",
    brandId: filters?.brandId ?? "",
    season: filters?.season ?? "",
    sort: filters?.sort ?? "newest",
    limit: pageSize,
    offset: page * pageSize,
  };
  return useQuery({
    queryKey: [...LIST_KEY, "page", params],
    staleTime: 15_000,
    // Returning to the page re-reads the catalog (another till may have
    // edited prices); a failed background refresh keeps rows + says stale.
    refetchOnWindowFocus: true,
    placeholderData: (previous) => previous,
    queryFn: async () => {
      const res = await catalogApi.productsPage(params);
      const items = Array.isArray(res) ? res : (res?.items ?? []);
      return {
        rows: items.map((item) => toProductRow(item, params.term)),
        total: Number(res?.total ?? items.length),
        hasMore: Boolean(res?.has_more),
      };
    },
  });
}

/** أرشفة منتج أو رجوعه للبيع: نفس الـPATCH، والحالة هي اللي بتتغيّر. */
export function useSetProductStatus() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, status }) => catalogApi.updateProduct(id, { status }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: LIST_KEY });
      qc.invalidateQueries({ queryKey: ["cashier", "catalog"] });
    },
  });
}

const invalidateCatalog = (qc) => {
  qc.invalidateQueries({ queryKey: LIST_KEY });
  qc.invalidateQueries({ queryKey: ["cashier", "catalog"] });
  qc.invalidateQueries({ queryKey: ["cashier", "taxonomy"] });
};

/** Bulk edit (price/category/season/archive/restore) — one server transaction. */
export function useBulkUpdateProducts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input) => catalogApi.bulkUpdate(input),
    onSuccess: () => invalidateCatalog(qc),
  });
}

/** Copy a product to a draft with fresh codes (no quantities). */
export function useDuplicateProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, copyImages, idempotencyKey }) =>
      catalogApi.duplicateProduct(id, { copyImages, idempotencyKey }),
    onSuccess: () => invalidateCatalog(qc),
  });
}

/** Categories/brands/seasons with product counts, for the taxonomy dialog. */
export function useTaxonomyOverview(enabled = false) {
  return useQuery({
    queryKey: ["cashier", "taxonomy", "overview"],
    enabled,
    staleTime: 10_000,
    queryFn: () => catalogApi.taxonomyOverview(),
  });
}

/** Rename/merge/delete one taxonomy row; the catalog re-reads after. */
export function useTaxonomyMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ op, kind, id, name, targetId }) =>
      op === "mergeLooseSeason"
        ? catalogApi.mergeLooseSeason(name, targetId)
        : op === "rename"
          ? catalogApi.renameTaxonomy(kind, id, name)
          : op === "merge"
            ? catalogApi.mergeTaxonomy(kind, id, targetId)
            : catalogApi.deleteTaxonomy(kind, id),
    onSuccess: () => invalidateCatalog(qc),
  });
}
