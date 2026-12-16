import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("review3-b cashier/returns/sales/inbox", () => {
  it("picked return line name is not struck through", () => {
    expect(read("./cashier/components/returns/ReturnOriginalTable.jsx")).not.toContain("line-through");
  });
  it("return cancel is locked while approval is in flight", () => {
    const bar = read("./cashier/components/returns/ReturnActionsBar.jsx");
    expect(bar).toContain("disabled={!hasDraft || busy || readOnly}");
    expect(read("./cashier/routes/_authed/returns.index.jsx")).toContain("busy={busy}");
  });
  it("sales and returns log date ranges cannot invert", () => {
    expect(read("./cashier/components/sales/SalesLogFilters.jsx")).toContain("max={filters.to || undefined}");
    expect(read("./cashier/components/sales/SalesLogFilters.jsx")).toContain("min={filters.from || undefined}");
    expect(read("./cashier/components/returns/ReturnLogFilters.jsx")).toContain("max={to || undefined}");
    expect(read("./cashier/components/returns/ReturnLogFilters.jsx")).toContain("min={from || undefined}");
  });
  it("inbox Arabic times use Latin numerals like the rest of the app", () => {
    expect(read("./components/inbox/messengerChat.js")).toContain("ar-EG-u-nu-latn");
    expect(read("./components/inbox/whatsapp/CoexistenceBanner.jsx")).toContain("ar-EG-u-nu-latn");
  });
});
