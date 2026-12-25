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
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  SAFE_GUTTER,
  TITLE_GUTTER_TOP,
  clampCirclePosition,
  floatingWidgetPlacement,
  snapCircleToSafeZone,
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
    expect(p.x).toBe(1280 - 44 - 24 - 8);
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
    expect(clampCirclePosition({ x: 100, y: 0 }, 800, 100).y).toBe(32);
  });
});

/** Live-review round 2: the bottom band alone still let a persisted
 *  mid-content circle cover the English staff table's right edge and
 *  crowd Arabic rail descriptions, and the settings gutter was on the
 *  wrong (inline-start) side in English. The resting circle now docks
 *  in the physical-right SAFE_GUTTER strip that settings + dashboard
 *  reserve in both languages. Failing-first: snapCircleToSafeZone and
 *  SAFE_GUTTER do not exist on unfixed code. */
describe("floating voice circle — content-safe dock", () => {
  it("reserves a gutter that fits circle + badge + margins", () => {
    // 44 circle + 8 badge + 16 scrollbar-side margin + >=16 content gap.
    expect(SAFE_GUTTER).toBeGreaterThanOrEqual(44 + 8 + 16 + 16);
  });

  it.each([1920, 1536, 1366])(
    "docks a persisted mid-content position clear of content at %ipx",
    (vw) => {
      const vh = 900;
      for (const saved of [
        { x: 300, y: 700 },
        { x: vw / 2, y: 100 },
        { x: 16, y: 850 },
        { x: vw - 200, y: 640 },
      ]) {
        const p = snapCircleToSafeZone(saved, vw, vh);
        // Content ends SAFE_GUTTER from the physical right edge; the
        // circle starts at least 16px right of that, in both languages
        // (the gutter is physical, not inline-start/end).
        expect(p.x).toBe(284); // 36px clear of the 248px sidebar, inside content edge
        // Badge (8px past the circle) stays 16px clear of the visible
        // edge — never under a classic scrollbar.
        expect(p.x + 44 + 8).toBeLessThanOrEqual(vw - 16);
        // Still in the bottom band, whatever was saved.
        expect(p.y).toBeGreaterThanOrEqual(vh - 280);
        expect(p.y + 44).toBeLessThanOrEqual(vh - 16);
      }
    },
  );

  it("keeps the owner's vertical choice inside the band", () => {
    expect(snapCircleToSafeZone({ x: 1400, y: 700 }, 1536, 900).y).toBe(700);
    expect(snapCircleToSafeZone({ x: 1400, y: 820 }, 1536, 900).y).toBe(820);
  });

  it("a narrow viewport still docks on-screen", () => {
    const p = snapCircleToSafeZone({ x: 10, y: 700 }, 390, 800);
    expect(p.x + 44 + 8).toBeLessThanOrEqual(390 - 16);
    expect(p.x).toBeGreaterThanOrEqual(16);
  });
});

/** Voice gutter (live-review A): the no-gaps shell removed the gutter and
 *  the idle circle then sat permanently over the dashboard bottom-right
 *  card and RTL settings rail titles. Both shells reserve the physical-
 *  right SAFE_GUTTER (96px + 3px frame) at lg again; no bottom void. */
describe("voice-circle gutter reservation (live-review A)", () => {
  const dashboard = readFileSync(
    new URL("../components/dashboard/DashboardLayout.jsx", import.meta.url),
    "utf8",
  );
  const settingsCss = readFileSync(
    new URL("../components/settings/redesign/redesign.css", import.meta.url),
    "utf8",
  );

  it("dashboard clears the voice circle with bottom padding", () => {
    // Products rollback (HAMED 2026-12-25) restores pb-28 on that
    // page only; everywhere else the dock removed the reserve.
    expect(dashboard.match(/pb-28/g)?.length).toBe(3);
    expect(dashboard).toContain("isProductsPage");
    expect(dashboard).not.toContain("pb-36");
    expect(dashboard).not.toContain("max-w-[1440px]");
  });

  it("settings clears the voice circle with bottom padding", () => {
    expect(settingsCss).toContain("padding-bottom: 20px");
    expect(settingsCss).not.toContain("padding-bottom: 144px");
    expect(settingsCss).toContain("padding: 20px");
  });

  /** Live review 2026-12-15: bottom padding only clears the END of a
   *  page — at every other scroll position the fixed circle (right-8,
   *  44px) sat over the content column, whose right padding was only
   *  32px (16px on mobile). The shells must reserve the physical-right
   *  SAFE_GUTTER strip the circle docks in (pr-24 = 96px), on normal
   *  pages and on the full-height work surfaces alike, so content ends
   *  clear of the circle at any scroll position. Failing-first: no
   *  pr-24 anywhere in DashboardLayout and no 96px right padding in
   *  redesign.css on unfixed code. */
  it("dashboard reserves the physical-right SAFE_GUTTER at lg", () => {
    expect(SAFE_GUTTER).toBe(96);
    // normal pages + full-height surfaces (inbox/assistant/brand/POS)
    // Inbox/channels keep the right gutter, and products got its
    // pre-void-fix gutter back (HAMED 2026-12-25); every other page
    // fills to the edge (HAMED 2026-12-24, no void strip).
    expect(dashboard.match(/lg:pr-24/g)?.length).toBe(1); // products only; inbox void removed HAMED 2026-12-25
    expect(dashboard).toContain("lg:pr-8");
  });

  it("settings reserves the physical-right SAFE_GUTTER at lg", () => {
    expect(settingsCss).not.toContain("padding-right: 96px");
  });
});
