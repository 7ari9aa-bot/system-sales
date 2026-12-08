import { describe, expect, it } from "vitest";
import {
  CATALOG_POLICY,
  INVENTORY_ORDERS,
  PRICING_POLICY,
  PURCHASING,
  STAFF_POLICY,
  clusterDefaults,
  clusterKeys,
} from "./registryClusters";

const keys = (c) => clusterKeys(c);

describe("registry clusters (settings v2 slice B audit homes)", () => {
  it("shop folded: inventory 11 + orders 2, purchasing 5, catalog policy 4", () => {
    expect(keys(INVENTORY_ORDERS)).toEqual([
      "inventory.auto_reserve",
      "inventory.expiry_alert_days",
      "inventory.dead_stock_days",
      "inventory.reserve_ttl_minutes",
      "inventory.fifo_enabled",
      "inventory.track_locations",
      "inventory.show_warehouse_transfers",
      "inventory.show_channel_allocation",
      "inventory.quality_check_on_receipt",
      "inventory.stocktake_approval_required",
      "inventory.safety_stock_default",
      "orders.reserve_on",
      "orders.deduct_stock_on",
    ]);
    expect(keys(PURCHASING)).toHaveLength(5);
    expect(keys(CATALOG_POLICY)).toEqual([
      "catalog.sku_format",
      "catalog.size_system",
      "catalog.show_out_of_stock",
      "catalog.max_variants_per_product",
    ]);
  });

  it("returns pricing policy 4; staff team 3 + managers_see_profit + branch/shift 4", () => {
    expect(keys(PRICING_POLICY)).toEqual([
      "pricing.price_lists_enabled",
      "pricing.quantity_tiers_enabled",
      "pricing.round_prices_to",
      "pricing.allow_price_below_cost",
    ]);
    expect(keys(STAFF_POLICY)).toEqual([
      "team.default_role",
      "team.require_2fa",
      "team.allow_member_invites",
      "reports.managers_see_profit",
      "branch.auto_close_shift",
      "branch.shift_end_time",
      "branch.notify_manager_on_variance",
      "branch.allow_independent_purchasing",
    ]);
  });

  it("defaults mirror the backend registry", () => {
    const d = clusterDefaults([...INVENTORY_ORDERS, ...STAFF_POLICY, ...PRICING_POLICY]);
    expect(d["inventory.auto_reserve"]).toBe(true);
    expect(d["orders.reserve_on"]).toBe("create");
    expect(d["orders.deduct_stock_on"]).toBe("confirm");
    expect(d["team.default_role"]).toBe("cashier");
    expect(d["team.require_2fa"]).toBe(false);
    expect(d["branch.shift_end_time"]).toBe("23:59");
    expect(d["pricing.round_prices_to"]).toBe("none");
    expect(d["reports.managers_see_profit"]).toBe(true);
  });

  it("every field has an Arabic label and a control id", () => {
    for (const f of [...INVENTORY_ORDERS, ...PURCHASING, ...CATALOG_POLICY, ...PRICING_POLICY, ...STAFF_POLICY]) {
      expect(f.label).toMatch(/[\u0600-\u06FF]/);
      expect(f.controlId).toBeTruthy();
    }
  });
});
