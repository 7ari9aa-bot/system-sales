/**
 * Variants of one product, fetched only when its catalog row expands.
 *
 * The list read (useCatalogPage -> toProductRow) aggregates a model and
 * drops the per-variant colour/size/stock the matrix needs. The detail
 * read already exists — GET /products/{id}, the same one the editor
 * opens with, variants carrying their shelf stock — so expanding a row
 * costs one small request for that product instead of fattening every
 * list page. The key sits under ["cashier", "catalog"], so archiving,
 * restoring and edit saves invalidate it with the rest of the catalog.
 */
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function useProductVariants(productId) {
  return useQuery({
    queryKey: ["cashier", "catalog", "product", String(productId ?? ""), "variants"],
    enabled: Boolean(productId),
    staleTime: 15_000,
    queryFn: async () => {
      const product = await api(`/products/${encodeURIComponent(String(productId))}`);
      return Array.isArray(product?.variants) ? product.variants : [];
    },
  });
}
