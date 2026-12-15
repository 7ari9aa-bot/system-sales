/** Sidebar clipped (live review 2026-12-15): the nav holds ~25 items
 *  plus section headers (~1178px) in a ~627px viewport slice at
 *  1366x768, so most sections sit below the fold with an item cut in
 *  half at the nav's bottom edge — and nothing said it scrolls: the
 *  scrollbar was thin and border-coloured (near-invisible) and there
 *  was no fade. The sidebar read as clipped/cut off.
 *
 *  Fix: a visible scrollbar on the nav plus top/bottom fade overlays
 *  driven by the pure `resolveSidebarScrollAffordance` rule — fade at
 *  an edge only while more nav is hidden past that edge.
 *
 *  Failing-first: resolveSidebarScrollAffordance does not exist and the
 *  nav carries no fade/scrollbar affordance on unfixed code.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { resolveSidebarScrollAffordance } from "./Sidebar";

describe("resolveSidebarScrollAffordance", () => {
  it("fades only the bottom while lower sections are hidden", () => {
    expect(
      resolveSidebarScrollAffordance({ scrollTop: 0, clientHeight: 627, scrollHeight: 1178 }),
    ).toEqual({ up: false, down: true });
  });

  it("fades both edges mid-scroll", () => {
    expect(
      resolveSidebarScrollAffordance({ scrollTop: 300, clientHeight: 627, scrollHeight: 1178 }),
    ).toEqual({ up: true, down: true });
  });

  it("fades only the top at the end of the nav", () => {
    expect(
      resolveSidebarScrollAffordance({ scrollTop: 551, clientHeight: 627, scrollHeight: 1178 }),
    ).toEqual({ up: true, down: false });
  });

  it("no fade when the whole nav fits", () => {
    expect(
      resolveSidebarScrollAffordance({ scrollTop: 0, clientHeight: 1200, scrollHeight: 1178 }),
    ).toEqual({ up: false, down: false });
  });

  it("no fade without measurable geometry", () => {
    expect(
      resolveSidebarScrollAffordance({ scrollTop: 0, clientHeight: 0, scrollHeight: 0 }),
    ).toEqual({ up: false, down: false });
  });
});

describe("sidebar nav scroll affordance wiring", () => {
  const sidebar = readFileSync(new URL("./Sidebar.jsx", import.meta.url), "utf8");

  it("renders fade overlays at the nav edges", () => {
    expect(sidebar).toContain('data-testid="sidebar-nav-fade-down"');
    expect(sidebar).toContain('data-testid="sidebar-nav-fade-up"');
  });

  it("gives the nav a visible scrollbar thumb", () => {
    expect(sidebar).toContain("scrollbar-color:");
  });
});
