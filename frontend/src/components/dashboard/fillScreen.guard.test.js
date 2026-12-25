import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

// HAMED rule (2026-12-24): every dashboard page except the inbox and
// its channels is white and fills the screen, applied at the shell.
describe("white fill-screen shell rule", () => {
  const layout = read("./DashboardLayout.jsx");

  it("fill applies to all pages except inbox/channels and cashier", () => {
    expect(layout).toContain('pathname.startsWith("/inbox/")');
    expect(layout).toContain('pathname.startsWith("/instagram/")');
    expect(layout).toContain('pathname.startsWith("/facebook/")');
    expect(layout).toContain(
      'const isFillPage = !isFullHeight && !pathname.startsWith("/cashier")',
    );
  });

  it("shell is white and exactly viewport-height on desktop", () => {
    expect(layout).toContain('isFillPage ? "bg-white" : "bg-background"');
    expect(layout).toContain("lg:h-dvh lg:overflow-hidden");
    expect(layout).toContain("min-h-0 bg-white lg:overflow-hidden");
  });

  it("model pages have no grey top header and model padding", () => {
    expect(layout).toContain("isDashboardHome && !isFillPage");
    expect(layout).toContain("lg:pb-7 lg:pl-7 lg:pr-7 lg:pt-7");
  });

  it("long pages scroll inside the filled screen; customers/orders do not", () => {
    expect(layout).toContain("isFillPage && !isNoScrollFill");
    expect(layout).toContain("overflow-y-auto [&>*]:min-h-full");
    // The homepage is taller than a 1366x768 window populated: it must
    // scroll internally or its last row clips unreachable. Only
    // customers/orders keep the no-scroll distribution.
    expect(layout).toContain(
      'const isNoScrollFill = pathname === "/customers" || pathname === "/orders";',
    );
  });

  it("homepage cards size to content instead of stretching into voids", () => {
    const css = read("../../apparel/dashboard/homepage/homepage.css");
    expect(css).toContain(".hp-grid { display: grid; gap: 8px; align-items: start; }");
    expect(css).toContain(".hp-chart-card .hp-chart-wrap svg { width: 100%; height: auto; }");
  });

  it("orders queue fills only with rows; the long detail scrolls itself", () => {
    const orders = read("../../pages/Orders.jsx");
    // Populated queue owns the height and its list scrolls; the
    // empty card sizes to its message (HAMED 2026-12-25, #538).
    expect(orders).toContain('visibleOrders?.length ? "flex-1" : "shrink-0"');
    expect(orders).toContain("min-h-0 flex-1 divide-y divide-border overflow-y-auto");
    // The detail is a long page inside the overflow-hidden shell:
    // it must own a scroll region or its bottom is clipped away
    // unreachable (HAMED live, 2026-12-25).
    expect(orders).toContain('data-testid={selectedId ? "orders-detail-scroll" : undefined}');
    expect(orders).toContain('selectedId && "scrollbar-thin overflow-y-auto pb-8"');
  });
});
