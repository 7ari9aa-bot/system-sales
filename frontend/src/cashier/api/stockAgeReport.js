/**
 * Stock age, read from GET /reports/stock-age: age buckets of the shelf with their value at
 * cost, and the oldest sizes by name. The server decides every figure and the bucket edges;
 * this file only shapes the answer. An unknown cost stays null, never zero (same rule as
 * dead stock).
 */
import { costValue, daysValue } from "./deadStockReport";
import { materialText } from "@/cashier/lib/material";

export function stockAgeBuckets(apiBuckets = []) {
  return (apiBuckets ?? []).map((b) => ({
    id: b.bucket,
    bucket: b.bucket,
    fromDays: Number(b.from_days ?? 0),
    toDays: b.to_days === null || b.to_days === undefined ? null : Number(b.to_days),
    variants: Number(b.variants ?? 0),
    unitsOnHand: Number(b.units_on_hand ?? 0),
    value: costValue(b.stock_value_at_cost) ?? 0,
    withoutCost: Number(b.variants_without_cost ?? 0),
    costIsComplete: b.cost_is_complete === true,
  }));
}

export function stockAgeRows(apiRows = []) {
  return (apiRows ?? []).map((r) => ({
    id: r.variant_id,
    model: r.model ?? "",
    season: r.season ?? "",
    material: materialText(r.material),
    brandId: r.brand_id ?? null,
    size: r.size ?? "",
    colour: r.colour ?? "",
    unitsOnHand: Number(r.units_on_hand ?? 0),
    daysOnShelf: daysValue(r.days_on_shelf),
    bucket: r.bucket ?? "",
    costKnown: r.cost_known === true && r.stock_value_at_cost != null,
    unitCost: costValue(r.unit_cost),
    value: costValue(r.stock_value_at_cost),
  }));
}

export function stockAgeTotals(apiTotals) {
  const t = apiTotals ?? {};
  return {
    variants: Number(t.variants ?? 0),
    unitsOnHand: Number(t.units_on_hand ?? 0),
    value: costValue(t.stock_value_at_cost) ?? 0,
    withoutCost: Number(t.variants_without_cost ?? 0),
    costIsComplete: t.cost_is_complete === true,
  };
}
