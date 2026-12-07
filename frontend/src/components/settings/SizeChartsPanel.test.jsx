// @vitest-environment jsdom
/**
 * G13: size charts are managed from the attributes settings page — create
 * a chart with a system, add a measurement row to it, retire it.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.setConfig({ testTimeout: 120000 });

const apiState = vi.hoisted(() => ({
  rows: [{ id: "c1", name: "قمصان رجالي", size_system: "EU", size_set_id: null, rows: [], is_active: true }],
  calls: [],
}));

vi.mock("@/lib/api", () => ({
  api: vi.fn(async (path, opts = {}) => {
    apiState.calls.push({ path, ...opts });
    if (opts.method === "POST") {
      const created = { id: "c2", ...opts.body, rows: [], is_active: true };
      apiState.rows.push(created);
      return created;
    }
    if (opts.method === "PATCH") {
      const row = apiState.rows.find((r) => path.endsWith(r.id));
      Object.assign(row, opts.body);
      return { ...row };
    }
    return [...apiState.rows];
  }),
}));

const tFn = vi.hoisted(() => (key) => key);

vi.mock("@/lib/i18n", () => ({
  useT: () => tFn,
  useI18n: () => ({ lang: "ar" }),
}));

import SizeChartsPanel from "./SizeChartsPanel";

afterEach(() => {
  cleanup();
  apiState.calls.length = 0;
});

describe("SizeChartsPanel", () => {
  it("lists the charts and creates one with a system", async () => {
    render(<SizeChartsPanel />);
    await waitFor(() => expect(screen.getByText("قمصان رجالي")).toBeTruthy());
    // The system shows twice: on the row and as an <option> in the add form.
    expect(screen.getAllByText("EU").length).toBeGreaterThan(0);
    fireEvent.change(screen.getByLabelText("settings.catalog.sizeCharts.nameLabel"), {
      target: { value: "أحذية" },
    });
    fireEvent.click(screen.getByText("settings.catalog.sizeCharts.addButton"));
    await waitFor(() =>
      expect(
        apiState.calls.some(
          (c) => c.method === "POST" && c.body?.name === "أحذية" && c.body?.size_system === "EU"
        )
      ).toBe(true)
    );
    expect(screen.getByText("أحذية")).toBeTruthy();
  });

  it("adds a measurement row to an open chart", async () => {
    render(<SizeChartsPanel />);
    await waitFor(() => expect(screen.getByText("قمصان رجالي")).toBeTruthy());
    fireEvent.click(screen.getByText("قمصان رجالي"));
    fireEvent.change(screen.getByPlaceholderText("settings.catalog.sizeCharts.rowSize"), {
      target: { value: "M" },
    });
    fireEvent.change(screen.getByPlaceholderText("settings.catalog.sizeCharts.rowMeasures"), {
      target: { value: "chest_cm=104, length_cm=70" },
    });
    fireEvent.click(screen.getByText("settings.catalog.sizeCharts.addRow"));
    await waitFor(() =>
      expect(
        apiState.calls.some(
          (c) =>
            c.method === "PATCH" &&
            c.body?.rows?.[0]?.size === "M" &&
            c.body.rows[0].measures.chest_cm === 104
        )
      ).toBe(true)
    );
  });
});
