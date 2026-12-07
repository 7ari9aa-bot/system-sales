import { useQuery } from "@tanstack/react-query";
import { catalogApi } from "./catalogApi";
import { BUILT_IN_OPTIONS, DEFAULT_SEASONS, normaliseOptions } from "@/cashier/lib/shopOptions";
import { ALL_SHOWN, normaliseScreens } from "@/cashier/lib/stockScreens";

export const SHOP_OPTIONS_KEY = ["shop-options"];
export const SHOP_SEASONS_KEY = ["shop-seasons"];

/** The shop's own size sets and colours. Never empty: until the answer arrives, or if it fails, the built-in lists. */
export function useShopOptions() {
  const q = useQuery({
    queryKey: SHOP_OPTIONS_KEY,
    staleTime: 5 * 60 * 1000,
    retry: 1,
    queryFn: async () => normaliseOptions(await catalogApi.shopOptions()),
  });
  return { options: q.data ?? BUILT_IN_OPTIONS, isLoading: q.isLoading };
}

/** The shop's managed seasons (G13). Never empty: a shop with no managed seasons sees the four seasons plus all-year, and a failed read falls back to the same list instead of an empty picker. Retired rows are filtered out — an old product keeps its label, but the form offers only live seasons. */
export function useShopSeasons() {
  const q = useQuery({
    queryKey: SHOP_SEASONS_KEY,
    staleTime: 5 * 60 * 1000,
    retry: 1,
    queryFn: async () =>
      (await catalogApi.shopSeasons())
        .filter((r) => r?.is_active !== false && typeof r?.name === "string" && r.name.trim())
        .map((r) => r.name),
  });
  const seasons = q.data?.length ? q.data : DEFAULT_SEASONS;
  return { seasons, isLoading: q.isLoading };
}

export const STOCK_SCREENS_KEY = ["stock-screens"];

/**
 * Which optional stock screens the shop shows. Never undefined: until the answer arrives, or if it
 * cannot be read, every screen is shown (what the shop had before the switches), so a failed read
 * never takes a screen from its owner.
 */
export function useStockScreens() {
  const q = useQuery({
    queryKey: STOCK_SCREENS_KEY,
    staleTime: 5 * 60 * 1000,
    retry: 1,
    queryFn: async () => normaliseScreens(await catalogApi.stockScreens()),
  });
  return q.data ?? ALL_SHOWN;
}
