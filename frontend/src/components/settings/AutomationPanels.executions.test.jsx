// @vitest-environment jsdom
/**
 * Page 11 — /settings/automation/execution-attempts (ExecutionsPanel).
 *
 * Live 2026-12-07: the page showed "تعذّر تحميل التنفيذات." on a healthy shop.
 * The panel called GET /automation (and /automation/{id}/executions), but the
 * backend never mounted /automation — the automation router's prefix is
 * /workflows, so every call 404'd. The fix is pointing the panel at the route
 * that exists. (Worker A fixed the same wrong prefix on the workflows/rules/
 * triggers pages; this file is the executions page, which is worker B's.)
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ api: (...args) => apiMock(...args) }));

const translator = vi.hoisted(() => {
  const dict = {
    "settings.automation.executions.title": "Execution attempts",
    "settings.automation.executions.desc": "Executions per workflow.",
    "settings.automation.executions.empty": "No workflows yet.",
    "settings.automation.executions.none": "No executions recorded for this workflow.",
    "settings.automation.executions.loading": "Loading…",
    "settings.automation.executions.loadError": "Could not load the executions.",
    "settings.automation.executions.whereToEdit": "Recorded by the engine.",
  };
  return (key, varsOrFallback) => {
    let text = dict[key];
    if (text == null) text = typeof varsOrFallback === "string" ? varsOrFallback : key;
    return text;
  };
});

vi.mock("@/lib/i18n", () => ({
  useT: () => translator,
  useI18n: () => ({ lang: "en" }),
}));

import ExecutionsPanel from "./AutomationPanels";

afterEach(() => {
  cleanup();
  apiMock.mockReset();
});

const WORKFLOWS = [{ id: "w1", name: "Welcome flow" }];
const RUNS = [
  {
    id: "e1",
    status: "failed",
    workflow_version: 2,
    started_at: "2026-12-01T10:00:00Z",
    error: "boom",
  },
];

describe("ExecutionsPanel", () => {
  it("lists workflows from /workflows and their attempts from /workflows/{id}/executions", async () => {
    apiMock.mockImplementation((path) => {
      if (path === "/workflows") return Promise.resolve(WORKFLOWS);
      if (path === "/workflows/w1/executions") return Promise.resolve(RUNS);
      return Promise.resolve([]);
    });
    render(<ExecutionsPanel />);

    await waitFor(() => expect(screen.getByText("Welcome flow")).toBeTruthy());
    expect(screen.getByText("failed")).toBeTruthy();
    expect(screen.getByText("boom")).toBeTruthy();
    expect(screen.getByText(/v2 · 2026-12-01T10:00:00Z/)).toBeTruthy();

    const called = apiMock.mock.calls.map(([path]) => path);
    expect(called).toContain("/workflows");
    expect(called).toContain("/workflows/w1/executions");
    expect(called.some((path) => path.startsWith("/automation"))).toBe(false);
  });

  it("no workflows is an empty state, not an error", async () => {
    apiMock.mockResolvedValue([]);
    render(<ExecutionsPanel />);
    await waitFor(() => expect(screen.getByText("No workflows yet.")).toBeTruthy());
    expect(screen.queryByText("Could not load the executions.")).toBeNull();
  });

  it("a refused workflow list shows the load error", async () => {
    apiMock.mockRejectedValue(
      Object.assign(new Error("Not Found"), { code: "not_found", status: 404 }),
    );
    render(<ExecutionsPanel />);
    await waitFor(() =>
      expect(screen.getByText("Could not load the executions.")).toBeTruthy(),
    );
  });
});
