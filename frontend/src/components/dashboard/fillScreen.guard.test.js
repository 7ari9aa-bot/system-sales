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
    expect(layout).toContain('isFillPage ? "bg-card" : "bg-background"');
    expect(layout).toContain("lg:h-dvh lg:overflow-hidden");
    expect(layout).toContain("min-h-0 bg-card lg:overflow-hidden");
  });

  it("long pages scroll inside the filled screen, command pages do not", () => {
    expect(layout).toContain("isFillPage && !isNoScrollFill");
    expect(layout).toContain("overflow-y-auto [&>*]:min-h-full");
  });

  it("homepage rows distribute content instead of leaving voids", () => {
    const css = read("../../apparel/dashboard/homepage/homepage.css");
    expect(css).toContain(".hp-card .hp-row { flex: 1 1 0; min-height: 0; }");
    expect(css).toContain(".hp-chart-card .hp-chart-wrap svg { height: 100%; }");
  });

  it("orders queue fills its height empty and busy", () => {
    const orders = read("../../pages/Orders.jsx");
    expect(orders).toContain("flex min-h-0 flex-1 flex-col rounded-[12px]");
    expect(orders).toContain("grid min-h-0 flex-1 place-items-center");
    expect(orders).toContain("min-h-0 flex-1 divide-y divide-border overflow-y-auto");
  });
});
