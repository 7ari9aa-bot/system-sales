// Live-review cluster A regression pins: settings title column clipping,
// dashboard voids / chart overlap, orders redirect.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { formatAxisValue, formatDayLabel } from "./components/dashboard/sections/SalesAreaChart.jsx";

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

describe("live-review A", () => {
  it("orders is the action queue; old invoice links still land on the sales log", () => {
    const app = read("./App.jsx");
    // /orders became the apparel work queue («يحتاج إجراء») — it is a real
    // page now, not a redirect. The live-review pin that survives is the
    // deep link: an old /orders/<invoiceId> still lands on that invoice
    // in the sales log, never on a new-sale POS screen.
    expect(app).toContain('<Route path="/orders" element={<Orders />} />');
    expect(app).toContain("`/cashier/sales/${rest}`");
    expect(app).not.toContain('path="/orders" element={<Navigate to="/cashier/pos"');
  });

  it("settings title column cannot be clipped by breadcrumb/control", () => {
    const css = read("./components/settings/redesign/redesign.css");
    expect(css).toMatch(/\.rs-search-item-breadcrumb \{[^}]*max-width: 38%/);
    expect(css).toMatch(/\.rs-row-label[^{]*\{[^}]*min-width: 0/);
    expect(css).toMatch(/\.rs-section-rail-head \{[^}]*overflow-wrap: anywhere/);
    expect(css).not.toMatch(/\.rs-row-value \{[^}]*white-space: nowrap/);
  });

  it("dashboard chart fills the stretched card (no bottom void)", () => {
    for (const rel of [
      "./apparel/dashboard/components/ApparelSalesPerformance.jsx",
      "./components/dashboard/sections/SalesPerformance.jsx",
    ]) {
      expect(read(rel)).toContain('"min-h-[200px] flex-1"');
    }
    expect(read("./components/dashboard/ui.jsx")).toContain("flex min-h-0 flex-1 flex-col px-4 pb-4");
  });

  it("chart axis labels stay compact and dots do not crowd the line", () => {
    expect(formatAxisValue(950)).toBe("950");
    expect(formatAxisValue(12500)).toBe("12.5k");
    expect(formatAxisValue(1250000)).toBe("1.3M");
    const chart = read("./components/dashboard/sections/SalesAreaChart.jsx");
    expect(chart).toContain("dot={false}");
    expect(chart).toContain("interval={chartTickInterval(data?.length)}");
  });
  it("chart day labels are short and the axis mirrors in Arabic", () => {
    expect(formatDayLabel("2026-12-09")).toBe("9/12");
    expect(formatDayLabel("2026-01-31")).toBe("31/1");
    const chart = read("./components/dashboard/sections/SalesAreaChart.jsx");
    expect(chart).toContain("tickFormatter={formatDayLabel}");
    expect(chart).toContain('orientation={isRtl ? "right" : "left"}');
    expect(chart).toContain("reversed={isRtl}");
  });

  it("no [object Object] from JSX titles/values in dashboard cards", () => {
    const ui = read("./components/dashboard/ui.jsx");
    expect(ui).toContain('title={typeof title === "string" ? title : undefined}');
    expect(ui).not.toContain("title={String(value)}");
    expect(ui).not.toContain("title={title}");
  });

  it("landing Arabic copy reads RTL, arrows point forward, icons visible", () => {
    const css = read("./index.css");
    expect(css).toContain('.app[data-lang="ar"] .dir-arrow { transform: scaleX(-1); }');
    expect(css).toMatch(/data-lang="ar"[^}]*direction: rtl/);
    expect(css).toContain(".audience-card .icon-tile { color: #fff; }");
    expect(css).toContain(".feature-grid { grid-template-columns: repeat(4, 1fr); }");
    const page = read("./pages/Fihrist.jsx");
    expect(page).toContain("عميل ← محادثة");
    expect(page).not.toContain("عميل → محادثة");
    expect(page).not.toContain("•••");
  });

  it("sidebar brand header does not flip sides between languages", () => {
    const sidebar = read("./components/dashboard/Sidebar.jsx");
    expect(sidebar).toContain('<div dir="ltr" className={cn("h-16 flex items-center');
    expect(sidebar).toContain("left-0 bg-sidebar");
  });
});
