/**
 * Reorder alert, read from GET /reports/reorder: sizes at or under the shop's own reorder
 * level, with how fast they are leaving and how many days what is left covers. The server
 * decides the level, the velocity and the refusal: on a small sample days_of_cover and
 * velocity_per_day arrive null, and they stay null here -- the screen says "بيع قليل"
 * instead of printing a guessed number.
 */
import { materialText } from "@/cashier/lib/material";

/** A rate the server already rounded, or null when it refused to judge. */
const rateValue = (v) => {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export function reorderRows(apiRows = []) {
  return (apiRows ?? []).map((r) => ({
    id: `${r.variant_id}:${r.warehouse_id}`,
    variantId: r.variant_id,
    warehouseId: r.warehouse_id,
    branch: r.branch ?? "",
    model: r.model ?? "",
    season: r.season ?? "",
    material: materialText(r.material),
    size: r.size ?? "",
    colour: r.colour ?? "",
    unitsOnHand: Number(r.units_on_hand ?? 0),
    reorderLevel: Number(r.reorder_level ?? 0),
    levelSource: r.level_source ?? "",
    status: r.status ?? "",
    deficit: Number(r.deficit ?? 0),
    suggestedQuantity: Number(r.suggested_quantity ?? 0),
    netUnitsSoldWindow: Number(r.net_units_sold_window ?? 0),
    velocityPerDay: rateValue(r.velocity_per_day),
    daysOfCover: rateValue(r.days_of_cover),
    smallSample: r.small_sample === true,
  }));
}

export function reorderTotals(apiTotals) {
  const t = apiTotals ?? {};
  return {
    alerts: Number(t.alerts ?? 0),
    outOfStock: Number(t.out_of_stock ?? 0),
    low: Number(t.low ?? 0),
    suggestedUnits: Number(t.suggested_units ?? 0),
    smallSample: Number(t.small_sample ?? 0),
    quietVariants: Number(t.quiet_variants ?? 0),
  };
}

export const reorderWindowDays = (data) => {
  const n = Number(data?.window_days);
  return Number.isFinite(n) && n > 0 ? n : null;
};
