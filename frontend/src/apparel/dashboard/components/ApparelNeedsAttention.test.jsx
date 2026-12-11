import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

// UX pass Part 2, finding 11 (false transient states): the skeleton only
// showed while BOTH sources were loading (`!live && approvals == null`).
// Whichever answered first with nothing to report flipped the card to the
// all-clear ("جميعها في حالة ممتازة") while the other source — the one that
// might hold the actual alert — was still in flight. The all-clear is an
// assertion about both sources, so it must wait for both.
const state = vi.hoisted(() => ({ live: null, approvals: null }));

vi.mock("@/hooks/useSalesStats", () => ({ default: () => state.live }));
vi.mock("@/hooks/useApprovals", () => ({ default: () => state.approvals }));
vi.mock("@/lib/i18n", () => ({ useI18n: () => ({ lang: "ar" }) }));

import ApparelNeedsAttention from "./ApparelNeedsAttention";

const html = () =>
  renderToStaticMarkup(
    <MemoryRouter>
      <ApparelNeedsAttention />
    </MemoryRouter>,
  );

const ALL_CLEAR = "جميعها في حالة ممتازة";
const LIVE_ZERO = { unread: 0, outOfStock: 0, lowStock: 0, dashboardError: "" };
const APPROVALS_ZERO = { items: [], error: null, retry: () => {} };

describe("ApparelNeedsAttention transient states", () => {
  it("approvals answered empty while sales stats still load: no all-clear yet", () => {
    state.live = null;
    state.approvals = APPROVALS_ZERO;
    expect(html()).not.toContain(ALL_CLEAR);
  });

  it("sales stats answered zero while approvals still load: no all-clear yet", () => {
    state.live = LIVE_ZERO;
    state.approvals = null;
    expect(html()).not.toContain(ALL_CLEAR);
  });

  it("both sources answered with nothing to report: no card at all (live17: stock is not repeated here, an empty all-clear card is dead space)", () => {
    state.live = LIVE_ZERO;
    state.approvals = APPROVALS_ZERO;
    expect(html()).toBe("");
  });

  it("stock shortages alone do not render the card (inventory card + sidebar badge carry them)", () => {
    state.live = { ...LIVE_ZERO, lowStock: 8, outOfStock: 2 };
    state.approvals = APPROVALS_ZERO;
    expect(html()).toBe("");
  });

  it("an alert from the source that answered shows even while the other loads", () => {
    state.live = { ...LIVE_ZERO, unread: 3 };
    state.approvals = null;
    const out = html();
    expect(out).toContain("3 رسائل غير مقروءة");
    expect(out).not.toContain(ALL_CLEAR);
  });
});
