/**
 * Failing-first: the redesign's registry autosave.
 *
 * Every toggle/select on the new pages writes its key the moment it moves
 * (autosave, quiet "✓ تم الحفظ") through the existing POST /settings/bulk —
 * never through a local-only setValue that needs a second Save click, and
 * never through a dead control. These pure helpers are what the handlers
 * call, so the call shape is pinned here.
 */
import { describe, expect, test, vi } from "vitest";
import {
  effectiveValues,
  saveRegistryKey,
  REDESIGN_REGISTRY_KEYS,
} from "./useRegistryAutosave";

describe("effectiveValues", () => {
  test("flattens the /settings/effective answer to plain values", () => {
    expect(
      effectiveValues({
        "print.barcode_format": { value: "ean13" },
        "notifications.low_stock_alert": { value: true },
      })
    ).toEqual({ "print.barcode_format": "ean13", "notifications.low_stock_alert": true });
  });

  test("an empty answer is an empty map, not a crash", () => {
    expect(effectiveValues(null)).toEqual({});
    expect(effectiveValues({})).toEqual({});
  });
});

describe("saveRegistryKey", () => {
  test("writes one key to POST /settings/bulk at tenant scope", async () => {
    const api = vi.fn(() => Promise.resolve([]));
    await saveRegistryKey(api, "print.barcode_format", "ean13");
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith("/settings/bulk", {
      method: "POST",
      body: { scope: "tenant", settings: { "print.barcode_format": "ean13" } },
    });
  });

  test("a failed write surfaces the error instead of pretending it saved", async () => {
    const api = vi.fn(() => Promise.reject(new Error("nope")));
    await expect(saveRegistryKey(api, "print.barcode_format", "ean13")).rejects.toThrow("nope");
  });
});

describe("REDESIGN_REGISTRY_KEYS", () => {
  test("every key the redesign writes is a real, direct-writable registry key", () => {
    // No approval-gated billing keys, no dead keys (brand_color /
    // default_language / fiscal_year_start_month have no reader), no key
    // without a backend reader.
    expect(REDESIGN_REGISTRY_KEYS).toEqual(
      expect.arrayContaining([
        "notifications.low_stock_alert",
        "notifications.order_received",
        "notifications.digest_mode",
        "notifications.email_enabled",
        "notifications.push_enabled",
        "inventory.low_stock_threshold",
        "team.session_timeout_minutes",
        "print.barcode_format",
        "catalog.barcode_auto_generate",
        "einvoice.eta_enabled",
        "einvoice.prices_include_vat",
        "einvoice.vat_category",
        "einvoice.default_payment_method",
        "einvoice.split_payment_rule",
        "einvoice.unit_code",
        "einvoice.delivery_mode",
        "einvoice.warn_hours_before_deadline",
      ])
    );
    for (const key of REDESIGN_REGISTRY_KEYS) {
      expect(key).not.toMatch(/brand_color|default_language|fiscal_year|billing\.auto_renew/);
    }
  });
});
