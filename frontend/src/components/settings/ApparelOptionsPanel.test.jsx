// @vitest-environment jsdom
/**
 * The apparel options panel reads the shop's size sets, colours, seasons and
 * collections. Those live under /apparel/* — the backend never mounted the
 * /catalog/apparel/* spellings this panel used, so the whole load 404'd
 * ("Not Found") and the page showed the banner inside the lists section.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiState = vi.hoisted(() => ({ calls: [] }));

vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path, opts = {}) => {
    apiState.calls.push({ path, ...opts });
    if (path === "/apparel/options") {
      return {
        customised: true,
        size_sets: { "قمصان": ["S", "M", "L"] },
        colours: [{ name: "أبيض", hex: "#ffffff" }],
      };
    }
    if (path === "/apparel/seasons") {
      return [{ id: "s1", name: "صيف 2026", position: 0, is_active: true }];
    }
    if (path === "/apparel/collections") return [];
    // Anything else is a route the backend never mounted: FastAPI's 404.
    const err = new Error("Not Found");
    err.status = 404;
    throw err;
  }),
}));

const tFn = vi.hoisted(() => (key) => key);

vi.mock("@/lib/i18n", () => ({
  useT: () => tFn,
  useI18n: () => ({ lang: "ar" }),
}));

import ApparelOptionsPanel from "./ApparelOptionsPanel";

afterEach(() => {
  cleanup();
  apiState.calls.length = 0;
});

describe("ApparelOptionsPanel", () => {
  it("loads sizes, colours, seasons and collections from /apparel/*", async () => {
    render(<ApparelOptionsPanel />);
    await waitFor(() => expect(screen.getByDisplayValue("صيف 2026")).toBeTruthy());
    expect(screen.getByDisplayValue("قمصان")).toBeTruthy();
    expect(screen.getByDisplayValue("أبيض")).toBeTruthy();
    for (const path of ["/apparel/options", "/apparel/seasons", "/apparel/collections"]) {
      expect(apiState.calls.map((c) => c.path)).toContain(path);
    }
    expect(apiState.calls.map((c) => c.path).filter((p) => p.startsWith("/catalog/"))).toEqual(
      [],
    );
    expect(screen.queryByText("Not Found")).toBeNull();
  });
});
