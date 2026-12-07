// @vitest-environment jsdom
/**
 * Team access narrows who may reach which branch. The page used to fetch the
 * branches from GET /hierarchy/locations — a route the backend never had
 * (locations live under their workspace) — so it 404'd ("Not Found") and then
 * claimed "no branches defined yet" even though Main Branch exists. The
 * branches are read the way BranchesPanel already does: workspaces first,
 * then each workspace's locations.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiState = vi.hoisted(() => ({
  calls: [],
  workspaces: [{ id: "w1", name: "المتجر" }],
}));

vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path, opts = {}) => {
    apiState.calls.push({ path, ...opts });
    if (path === "/hierarchy/workspaces") return { items: apiState.workspaces };
    if (path === "/hierarchy/workspaces/w1/locations") {
      return { items: [{ id: "l1", name: "Main Branch", code: "MAIN" }] };
    }
    if (path === "/users") {
      return [{ id: "u1", email: "owner@example.com", full_name: "المالك" }];
    }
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

import TeamAccessSection from "./TeamAccessSection";

afterEach(() => {
  cleanup();
  apiState.calls.length = 0;
  apiState.workspaces = [{ id: "w1", name: "المتجر" }];
});

describe("TeamAccessSection", () => {
  it("lists the branches that exist instead of a Not Found banner", async () => {
    render(<TeamAccessSection />);
    await waitFor(() => expect(screen.getByText("Main Branch")).toBeTruthy());
    expect(apiState.calls.map((c) => c.path)).not.toContain("/hierarchy/locations");
    expect(apiState.calls.map((c) => c.path)).toContain("/hierarchy/workspaces");
    expect(apiState.calls.map((c) => c.path)).toContain(
      "/hierarchy/workspaces/w1/locations",
    );
    expect(screen.queryByText("Not Found")).toBeNull();
    expect(screen.queryByText("team.access.noLocations")).toBeNull();
  });

  it("says there are no branches only when the workspaces really have none", async () => {
    apiState.workspaces = [];
    render(<TeamAccessSection />);
    await waitFor(() =>
      expect(screen.getByText("team.access.noLocations")).toBeTruthy(),
    );
    expect(screen.queryByText("Not Found")).toBeNull();
  });
});
