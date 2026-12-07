// @vitest-environment jsdom
/**
 * The categories panel reads the catalogue's real list — and the list lives
 * at GET /categories, not /catalog/categories. The backend never mounted the
 * longer path, so the page 404'd ("Not Found") and showed an empty list even
 * when categories existed.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiState = vi.hoisted(() => ({
  rows: [{ id: "c1", name: "قمصان", parent_id: null }],
  calls: [],
}));

vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path, opts = {}) => {
    apiState.calls.push({ path, ...opts });
    if (path === "/categories" && opts.method === "POST") {
      const created = { id: "c2", name: opts.body.name, parent_id: null };
      apiState.rows.push(created);
      return created;
    }
    if (path === "/categories") return [...apiState.rows];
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

import CategoriesPanel from "./CategoriesPanel";

afterEach(() => {
  cleanup();
  apiState.calls.length = 0;
  apiState.rows = [{ id: "c1", name: "قمصان", parent_id: null }];
});

describe("CategoriesPanel", () => {
  it("loads the list from /categories, never /catalog/categories", async () => {
    render(<CategoriesPanel />);
    await waitFor(() => expect(screen.getByText("قمصان")).toBeTruthy());
    expect(apiState.calls.map((c) => c.path)).toContain("/categories");
    expect(apiState.calls.map((c) => c.path)).not.toContain("/catalog/categories");
    expect(screen.queryByText("Not Found")).toBeNull();
  });

  it("shows the empty text — not a Not Found banner — when there are no categories", async () => {
    apiState.rows = [];
    render(<CategoriesPanel />);
    await waitFor(() =>
      expect(screen.getByText("settings.catalog.categories.empty")).toBeTruthy(),
    );
    expect(screen.queryByText("Not Found")).toBeNull();
  });

  it("adds a category through POST /categories", async () => {
    render(<CategoriesPanel />);
    await waitFor(() => expect(screen.getByText("قمصان")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("settings.catalog.categories.newName"), {
      target: { value: "بناطيل" },
    });
    fireEvent.click(screen.getByText("settings.catalog.categories.add"));
    await waitFor(() => expect(screen.getByText("بناطيل")).toBeTruthy());
    expect(
      apiState.calls.some((c) => c.path === "/categories" && c.method === "POST"),
    ).toBe(true);
  });
});
