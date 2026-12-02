/** Section 14's Analysis settings page.
 *
 * The page exists because two numbers decided what a report MEANT before a row was counted and
 * neither could be seen: the trailing window (`days=30` on the route) and the low-stock unit count
 * (a constant in the stock read model). What is worth pinning here is not the layout but the two
 * promises that keep the page from becoming the duplicate editor the map forbids:
 *
 * 1. the window is edited on this page, the stock rule is only SHOWN and linked to section 09;
 * 2. every row carries its source, so a factory default can never read as the owner's decision.
 */
import { describe, expect, test } from "vitest";
import {
  ANALYSIS_SETTINGS_ENDPOINT,
  STOCK_RULE_HOME,
  describeDefaults,
  sourceLabel,
} from "./AnalysisSettingsPanel";

const t = (key) => key;

const payload = {
  window_days: 30,
  window_days_source: "default",
  window_days_key: "analytics.default_window_days",
  low_stock_threshold: 2,
  low_stock_threshold_source: "tenant",
  low_stock_key: "inventory.safety_stock_default",
  timezone: "Africa/Cairo",
  timezone_source: "tenant",
  timezone_stored: "Africa/Cairo",
};

describe("describeDefaults", () => {
  test("the window is the row this page edits, and it names its key", () => {
    const [window] = describeDefaults(payload);
    expect(window.id).toBe("window");
    expect(window.value).toBe("30");
    expect(window.key).toBe("analytics.default_window_days");
    expect(window.editableHere).toBe(true);
  });

  test("the stock rule is shown but never edited here", () => {
    const stock = describeDefaults(payload).find((row) => row.id === "stock");
    expect(stock.value).toBe("2");
    expect(stock.editableHere).toBe(false);
    expect(stock.key).toBe("inventory.safety_stock_default");
    // One home, and it is section 09 — the page links there instead of copying the control.
    expect(STOCK_RULE_HOME).toBe("/settings/inventory/stock-limits");
  });

  test("each row carries the layer that answered, not only the number", () => {
    const rows = describeDefaults(payload);
    expect(rows.find((row) => row.id === "window").source).toBe("default");
    expect(rows.find((row) => row.id === "stock").source).toBe("tenant");
  });

  test("a payload missing a value renders no row rather than a zero", () => {
    const rows = describeDefaults({ ...payload, low_stock_threshold: undefined });
    expect(rows.map((row) => row.id)).not.toContain("stock");
  });

  test("a non-object payload renders nothing instead of throwing", () => {
    expect(describeDefaults(null)).toEqual([]);
    expect(describeDefaults("error")).toEqual([]);
  });

  test("the endpoint is the one the router serves", () => {
    expect(ANALYSIS_SETTINGS_ENDPOINT).toBe("/analytics/analysis-settings");
  });
});

describe("sourceLabel", () => {
  test("a factory default reads as a factory default", () => {
    expect(sourceLabel("default", t)).toBe("settings.analytics.analysis.sourceDefault");
  });

  test("a value the shop set reads as the shop's", () => {
    expect(sourceLabel("tenant", t)).toBe("settings.analytics.analysis.sourceTenant");
  });

  test("an unknown source is shown as it arrived, never dressed as a choice", () => {
    expect(sourceLabel("warehouse", t)).toBe("warehouse");
    expect(sourceLabel(undefined, t)).toBe("settings.analytics.analysis.sourceUnknown");
  });
});
