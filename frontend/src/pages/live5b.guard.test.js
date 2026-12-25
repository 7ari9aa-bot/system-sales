import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live5b returns/notifications truth", () => {
  it("returns loading totals are unknown, not zeros", () => {
    const route = read("../cashier/routes/_authed/returns.index.jsx");
    expect(route).toContain("loadingTotals ? { pieces: null, value: null }");
    expect(read("../cashier/components/returns/ReturnOriginalTable.jsx")).toContain("fmtMoneyOrDash(totals.value)");
    expect(read("../cashier/components/returns/ReturnItemsTable.jsx")).toContain("fmtMoneyOrDash(totals.value)");
  });
  it("view-only returns disable preparing controls", () => {
    const route = read("../cashier/routes/_authed/returns.index.jsx");
    expect(route.match(/readOnly=\{!session\}/g)?.length).toBeGreaterThanOrEqual(4);
    for (const f of ["ReturnOriginalTable", "ReturnItemsTable", "ReturnSettlementBar", "ReturnActionsBar"]) {
      expect(read(`../cashier/components/returns/${f}.jsx`)).toContain("readOnly");
    }
    expect(read("../cashier/components/returns/ReturnOriginalTable.jsx")).toContain("disabled={readOnly}");
    expect(read("../cashier/components/returns/ReturnReasonSelect.jsx")).toContain("disabled={disabled}");
  });
  it("notification counters match visible list and old dates are absolute", () => {
    const page = read("./Notifications.jsx");
    expect(page).toContain('state === "unread" ? entry.unread : entry.total');
    expect(page).toContain("7 * 86400");
    const header = read("../components/dashboard/Header.jsx");
    expect(header).toContain("slice(0, 5)");
    expect(header).not.toContain("kindFilter");
    expect(read("../lib/i18n/ar.js")).toContain("آخر 7 أيام");
  });
});
