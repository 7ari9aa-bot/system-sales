// @vitest-environment jsdom
/**
 * D26 (settings round 2): the warehouses page is an editor, not a
 * read-only list. The owner adds a second warehouse here, renames it,
 * retires it (two-step confirm) and reactivates it — retired rows stay
 * listed so reactivation is possible.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WarehousesSettings from "./WarehousesSettings";

vi.setConfig({ testTimeout: 120000 });

const apiMock = vi.hoisted(() => ({
  rows: [
    { id: "w1", name: "المخزن الرئيسي", code: "MAIN", address: "القاهرة", is_active: true },
    { id: "w2", name: "مخزن قديم", code: "OLD", address: "", is_active: false },
  ],
  created: null,
  updated: null,
}));

vi.mock("@/lib/supplyChainApi", () => ({
  supplyChainApi: {
    listWarehouses: vi.fn(async () => apiMock.rows),
    createWarehouse: vi.fn(async (body) => {
      apiMock.created = body;
      return { id: "w3", ...body, is_active: true };
    }),
    updateWarehouse: vi.fn(async (id, body) => {
      apiMock.updated = { id, body };
      return { id, ...body };
    }),
  },
}));

const tFn = vi.hoisted(() => (key) => key);

vi.mock("@/lib/i18n", () => ({
  useT: () => tFn,
  useI18n: () => ({ lang: "ar" }),
}));

function draw() {
  return render(<WarehousesSettings />);
}

beforeEach(() => {
  apiMock.created = null;
  apiMock.updated = null;
});

afterEach(() => {
  cleanup();
});

describe("WarehousesSettings", () => {
  it("lists active and retired warehouses, retired rows stay visible", async () => {
    draw();
    await waitFor(() => expect(screen.getByText("المخزن الرئيسي")).toBeTruthy());
    expect(screen.getByText("مخزن قديم")).toBeTruthy();
    expect(screen.getByText("settings.inventory.warehouses.retired")).toBeTruthy();
  });

  it("adds a warehouse with just a name (the code is derived by the backend)", async () => {
    const { supplyChainApi } = await import("@/lib/supplyChainApi");
    draw();
    await waitFor(() => expect(screen.getByText("المخزن الرئيسي")).toBeTruthy());
    const [nameInput] = screen.getAllByLabelText("settings.inventory.warehouses.nameLabel");
    fireEvent.change(nameInput, { target: { value: "مخزن الفرع" } });
    fireEvent.click(screen.getByText("settings.inventory.warehouses.addButton"));
    await waitFor(() =>
      expect(supplyChainApi.createWarehouse).toHaveBeenCalledWith({ name: "مخزن الفرع" })
    );
  });

  it("retiring asks twice, then patches is_active false", async () => {
    const { supplyChainApi } = await import("@/lib/supplyChainApi");
    draw();
    await waitFor(() => expect(screen.getByText("المخزن الرئيسي")).toBeTruthy());
    fireEvent.click(screen.getByText("settings.inventory.warehouses.deactivate"));
    expect(supplyChainApi.updateWarehouse).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("settings.inventory.warehouses.confirmDeactivate"));
    await waitFor(() =>
      expect(supplyChainApi.updateWarehouse).toHaveBeenCalledWith("w1", { is_active: false })
    );
  });

  it("a retired warehouse offers reactivation", async () => {
    const { supplyChainApi } = await import("@/lib/supplyChainApi");
    draw();
    await waitFor(() => expect(screen.getByText("مخزن قديم")).toBeTruthy());
    fireEvent.click(screen.getByText("settings.inventory.warehouses.reactivate"));
    await waitFor(() =>
      expect(supplyChainApi.updateWarehouse).toHaveBeenCalledWith("w2", { is_active: true })
    );
  });
});
