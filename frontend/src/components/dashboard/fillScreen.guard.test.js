import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

// HAMED rule (2026-12-24): every dashboard page except the inbox and
// its channels is white and fills the screen, applied at the shell.
describe("white fill-screen shell rule", () => {
  const layout = read("./DashboardLayout.jsx");

  it("fill applies to all pages except inbox/channels (cashier included)", () => {
    expect(layout).toContain('pathname.startsWith("/inbox/")');
    expect(layout).toContain('pathname.startsWith("/instagram/")');
    expect(layout).toContain('pathname.startsWith("/facebook/")');
    // Cashier work surfaces are full-height already; excluding the
    // other cashier pages left a beige void under each (live 7 pages).
    expect(layout).toContain("const isFillPage = !isFullHeight;");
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

  it("long pages scroll inside the filled screen, command pages do not", () => {
    expect(layout).toContain("isFillPage && !isNoScrollFill");
    expect(layout).toContain("overflow-y-auto [&>*]:min-h-full");
  });

  it("homepage rows distribute content instead of leaving voids", () => {
    const css = read("../../apparel/dashboard/homepage/homepage.css");
    expect(css).toContain(".hp-card .hp-rows { margin-top: auto; flex: 1 1 auto; min-height: min-content; }");
    // Rows stretch to fill but never shrink below their text — the
    // dues/incoming bottom lines overlapped the card border live.
    expect(css).toContain(".hp-card .hp-row { flex: 1 1 auto; min-height: min-content; }");
    expect(css).toContain(".hp-chart-card .hp-chart-wrap svg { width: 100%; height: 100%; min-height: 88px; }");
  });

  it("orders queue fills its height empty and busy", () => {
    const orders = read("../../pages/Orders.jsx");
    expect(orders).toContain("flex min-h-0 flex-1 flex-col rounded-[12px]");
    expect(orders).toContain("grid min-h-0 w-full flex-1 place-items-center");
    expect(orders).toContain("min-h-0 flex-1 divide-y divide-border overflow-y-auto");
  });
});
