// @vitest-environment jsdom
/**
 * Page-sweep A (2026-12-07): the records panel is the read-only list behind
 * the purchasing and automation settings pages: it asks the endpoint it is
 * given for the rows, shows the empty text when there are none, and shows the
 * error text only when the call really fails. An empty list is not a failure
 * — the panel must never turn "no rows yet" into an error banner.
 *
 * NOTE (assembly): this file lives apart from InventoryRecordsPanel.test.jsx
 * on purpose — that file uses the REAL I18nProvider, this one mocks
 * @/lib/i18n, and the two mock strategies cannot share one module.
 */
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiState = vi.hoisted(() => ({
  calls: [],
  rows: [],
  failWith: null,
}));

vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path, opts = {}) => {
    apiState.calls.push({ path, ...opts });
    if (apiState.failWith) throw apiState.failWith;
    return [...apiState.rows];
  }),
}));

/**
 * Mock translator that honours the real translator's contract: t(key, "")
 * returns "" for a missing key. The panel's gate check relies on it
 * (see gateReason.js): with a mock that returns the key for every call,
 * every error looks like a known gate reason and the raw message never
 * renders. A call with no string fallback still returns the key itself.
 */
const tFn = vi.hoisted(
  () => (key, fallback) => (typeof fallback === "string" ? fallback : key),
);

vi.mock("@/lib/i18n", () => ({
  useT: () => tFn,
  useI18n: () => ({ lang: "ar" }),
}));

import InventoryRecordsPanel from "./InventoryRecordsPanel";

const PROPS = {
  endpoint: "/suppliers",
  titleKey: "settings.purchasing.suppliers.title",
  descKey: "settings.purchasing.suppliers.desc",
  emptyKey: "settings.purchasing.suppliers.empty",
  loadingKey: "settings.purchasing.suppliers.loading",
  loadErrorKey: "settings.purchasing.suppliers.loadError",
  footerKey: "settings.purchasing.suppliers.whereToEdit",
  columns: [
    { key: "name" },
    { key: "phone", kind: "num" },
    { key: "status", kind: "badge" },
  ],
};

afterEach(() => {
  cleanup();
  apiState.calls.length = 0;
  apiState.rows = [];
  apiState.failWith = null;
});

describe("InventoryRecordsPanel", () => {
  it("asks the endpoint it was given and shows the empty text when there is nothing", async () => {
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() =>
      expect(screen.getByText("settings.purchasing.suppliers.empty")).toBeTruthy(),
    );
    expect(apiState.calls.map((c) => c.path)).toEqual(["/suppliers"]);
    expect(screen.queryByText("Not Found")).toBeNull();
  });

  it("lists the rows the endpoint returns", async () => {
    apiState.rows = [{ id: "s1", name: "مورد القماش", phone: "0100", status: "active" }];
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("مورد القماش")).toBeTruthy());
  });

  it("shows the failure message when the call really fails", async () => {
    apiState.failWith = new Error("Not Found");
    render(<InventoryRecordsPanel {...PROPS} />);
    await waitFor(() => expect(screen.getByText("Not Found")).toBeTruthy());
  });
});
