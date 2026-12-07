// @vitest-environment jsdom
/**
 * Page-sweep B (2026-12-07): plan-gate rendering tests for InventoryRecordsPanel.
 * Kept in a separate file from InventoryRecordsPanel.test.jsx on purpose —
 * that file uses the REAL I18nProvider, this one mocks @/lib/i18n, and the
 * two mock strategies cannot share one module. (Same split as
 * InventoryRecordsPanel.empty.test.jsx from sweep A.)
 */
 *
 * Live 2026-12-07: a Starter shop saw a pink banner with the raw code
 * "not_entitled". The gate itself is CORRECT — segments are the targeting half
 * of a campaign, so GET /segments is gated on growth.marketing, which only the
 * business/enterprise plans include (plan_applications.py). What is wrong is
 * the rendering: the panel printed the ApiError message verbatim, and the
 * backend's message for a gate refusal IS the reason code (the Arabic
 * catalogue has no line for it, so build_error_body leaves it raw).
 *
 * The established pattern is WorkspaceApplicationsCard.reasonLabel: a gate
 * reason is translated through `workspace.apps.reason.<code>` and shown with a
 * lock, muted — never as a raw code in an error banner. A refusal the panel
 * does not recognise (e.g. the 404s on the sibling pages) still renders
 * exactly as before.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", () => ({ api: (...args) => apiMock(...args) }));

const translator = vi.hoisted(() => {
  const dict = {
    "settings.customers.segments.title": "Customer segments",
    "settings.customers.segments.desc": "The segments.",
    "settings.customers.segments.empty": "No segments yet.",
    "settings.customers.segments.loading": "Loading…",
    "settings.customers.segments.loadError": "Could not load the segments.",
    "settings.customers.segments.whereToEdit": "Created on the segments screen.",
    "workspace.apps.reason.not_entitled": "Not included in your subscription",
    "workspace.apps.reason.not_installed": "In your subscription, not installed in this business",
  };
  return (key, varsOrFallback) => {
    let text = dict[key];
    if (text == null) {
      if (typeof varsOrFallback === "string") return varsOrFallback;
      if (varsOrFallback && typeof varsOrFallback === "object") {
        text = key;
        return text.replace(/\{(\w+)\}/g, (_, name) =>
          varsOrFallback[name] != null ? String(varsOrFallback[name]) : `{${name}}`,
        );
      }
      return key;
    }
    if (varsOrFallback && typeof varsOrFallback === "object") {
      text = text.replace(/\{(\w+)\}/g, (_, name) =>
        varsOrFallback[name] != null ? String(varsOrFallback[name]) : `{${name}}`,
      );
    }
    return text;
  };
});

vi.mock("@/lib/i18n", () => ({
  useT: () => translator,
  useI18n: () => ({ lang: "en" }),
}));

import InventoryRecordsPanel from "./InventoryRecordsPanel";

afterEach(() => {
  cleanup();
  apiMock.mockReset();
});

const PROPS = {
  endpoint: "/segments",
  titleKey: "settings.customers.segments.title",
  descKey: "settings.customers.segments.desc",
  emptyKey: "settings.customers.segments.empty",
  loadingKey: "settings.customers.segments.loading",
  loadErrorKey: "settings.customers.segments.loadError",
  footerKey: "settings.customers.segments.whereToEdit",
  columns: [{ key: "name" }, { key: "status", kind: "badge" }],
};

describe("InventoryRecordsPanel — plan gate", () => {
  it("a not_entitled refusal reads as a locked feature, never as the raw code", async () => {
    apiMock.mockRejectedValue(
      Object.assign(new Error("not_entitled"), { code: "permission_denied", status: 403 }),
    );
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() =>
      expect(screen.getByText("Not included in your subscription")).toBeTruthy(),
    );
    expect(screen.queryByText("not_entitled")).toBeNull();
    expect(screen.queryByText("Could not load the segments.")).toBeNull();
  });

  it("an unrecognised refusal still renders exactly as before", async () => {
    apiMock.mockRejectedValue(
      Object.assign(new Error("Not Found"), { code: "not_found", status: 404 }),
    );
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("Not Found")).toBeTruthy());
    expect(screen.queryByText("Not included in your subscription")).toBeNull();
  });

  it("segments that load render their rows", async () => {
    apiMock.mockResolvedValue([{ id: "s1", name: "VIP", status: "active" }]);
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("VIP")).toBeTruthy());
  });

  it("no segments is the empty state", async () => {
    apiMock.mockResolvedValue([]);
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("No segments yet.")).toBeTruthy());
  });
});
