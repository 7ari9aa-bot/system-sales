/** Title gutter (Luna live finding 5, speed round 2): the idle floating
 *  circle covered page titles at the top-right. The default spot is
 *  bottom-24, so the only way up there is a dragged/saved position — and
 *  the clamp allowed y=8, right in the 64px header / page-title band.
 *  The clamp now reserves a top gutter (TITLE_GUTTER_TOP) so the circle
 *  (and its dismiss badge above it) can never sit over a page title,
 *  wherever it was dragged or saved. Layering and dismiss/restore are
 *  untouched — pinned by their own test files.
 *
 *  Failing-first: on unfixed code clampCirclePosition({x,y:8}) returns
 *  y=8 and TITLE_GUTTER_TOP does not exist.
 */
import { describe, expect, it } from "vitest";
import {
  TITLE_GUTTER_TOP,
  clampCirclePosition,
  floatingWidgetPlacement,
} from "./FloatingVoiceCall";

describe("floating voice circle — page-title gutter", () => {
  it("reserves a gutter below the 64px header/title band", () => {
    expect(TITLE_GUTTER_TOP).toBeGreaterThanOrEqual(64);
  });

  it("pushes a saved top-right position into the bottom band", () => {
    // Live-review round 4: below-the-title-band was not enough — the
    // circle then covered every title/search/button that scrolled
    // under it. 800px viewport: bottom band starts at 800 - 280.
    const p = clampCirclePosition({ x: 5000, y: 8 }, 1280, 800);
    expect(p.y).toBe(520);
    expect(p.x).toBe(1280 - 44 - 16 - 8);
  });

  it("never lets a drag above the bottom band, but leaves band spots alone", () => {
    expect(clampCirclePosition({ x: 100, y: -50 }, 1280, 800).y).toBe(520);
    expect(clampCirclePosition({ x: 100, y: 300 }, 1280, 800).y).toBe(520);
    expect(clampCirclePosition({ x: 100, y: 600 }, 1280, 800)).toEqual({ x: 100, y: 600 });
  });

  it("placement of a saved top position also lands below the gutter", () => {
    const p = floatingWidgetPlacement({
      pos: { x: 1200, y: 0 },
      viewportWidth: 1280,
      viewportHeight: 800,
      wide: false,
    });
    expect(p.top).toBe(520);
  });

  it("a viewport too short for the gutter still keeps the circle on-screen", () => {
    // 100px tall: maxY = 100 - 44 - 16 = 40 < gutter; on-screen wins.
    expect(clampCirclePosition({ x: 100, y: 0 }, 800, 100).y).toBe(40);
  });
});
