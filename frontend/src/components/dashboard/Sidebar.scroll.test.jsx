/** Sidebar scroll after navigation (Luna live finding 8, speed round 2):
 *  the nav stayed scrolled down after navigating, hiding the top items
 *  (home / inbox / customers) even when the new page's item sits at the
 *  top. Root cause: nothing ever reconciled the nav's scrollTop with the
 *  active item — the shell stays mounted across routes so a scroll made
 *  to reach a low item persists forever, and a remount (back from
 *  /settings, which has its own layout) resets it to 0 with the active
 *  low item out of view.
 *
 *  The rule (resolveSidebarScrollTop): preserve the scroll while the
 *  active item is visible (the owner put it there); when the active item
 *  is above the visible area and fits in the first screenful, go back to
 *  0 so the top items show; otherwise scroll the minimum that reveals
 *  the active item.
 *
 *  Failing-first: resolveSidebarScrollTop does not exist on unfixed code.
 */
import { describe, expect, it } from "vitest";
import { resolveSidebarScrollTop } from "./Sidebar";

const base = { clientHeight: 600, itemHeight: 36 };

describe("resolveSidebarScrollTop", () => {
  it("preserves the scroll while the active item is visible", () => {
    expect(resolveSidebarScrollTop({ ...base, scrollTop: 300, itemTop: 500 })).toBeNull();
    expect(resolveSidebarScrollTop({ ...base, scrollTop: 0, itemTop: 100 })).toBeNull();
  });

  it("returns to the top when the active item is hidden above and fits the first screen", () => {
    // Navigated (from a card / back from settings) to a top item while the
    // nav was left scrolled down: top items must not stay hidden.
    expect(resolveSidebarScrollTop({ ...base, scrollTop: 400, itemTop: 60 })).toBe(0);
    expect(resolveSidebarScrollTop({ ...base, scrollTop: 400, itemTop: 380 })).toBe(0);
  });

  it("scrolls the minimum down when the active item is below the visible area", () => {
    // Remount reset scrollTop to 0; active item at 900 in a 600px nav.
    const target = resolveSidebarScrollTop({ ...base, scrollTop: 0, itemTop: 900 });
    expect(target).toBe(900 + 36 - 600 + 16);
  });

  it("aligns a deep item hidden above without jumping to 0", () => {
    const target = resolveSidebarScrollTop({ ...base, scrollTop: 1200, itemTop: 900 });
    expect(target).toBe(900 - 16);
  });

  it("does nothing without measurable geometry", () => {
    expect(resolveSidebarScrollTop({ ...base, scrollTop: 300, itemTop: null })).toBeNull();
    expect(
      resolveSidebarScrollTop({ scrollTop: 300, clientHeight: 0, itemTop: 60, itemHeight: 36 }),
    ).toBeNull();
  });
});
