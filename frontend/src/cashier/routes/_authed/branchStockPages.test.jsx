/**
 * Branch stock pages (warehouses / transfers / replenishment): each function
 * has its own independent page and route, wired to the real backend engines
 * through supplyChainApi, with write gates matching the server permissions.
 * The inventory matrix carries the «وارد» column from the server read model.
 */
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const FRONTEND = new URL("../../../../", import.meta.url);
const read = (rel) => readFileSync(new URL(`src/${rel}`, FRONTEND), "utf8");

describe("independent branch pages are routed and reachable", () => {
  it("registers the three routes in the cashier app", () => {
    const app = read("cashier/CashierApp.jsx");
    expect(app).toContain('path="inventory/warehouses"');
    expect(app).toContain('path="inventory/transfers"');
    expect(app).toContain('path="inventory/replenishment"');
  });

  it("each page opens with the full-width hero banner", () => {
    for (const page of [
      "cashier/routes/_authed/inventory.warehouses.jsx",
      "cashier/routes/_authed/inventory.transfers.jsx",
      "cashier/routes/_authed/inventory.replenishment.jsx",
    ]) {
      expect(read(page)).toContain("<PageHero");
    }
  });
});

describe("pages call the real engines, gated like the server", () => {
  it("warehouses page creates/retires through the API with settings:write", () => {
    const page = read("cashier/routes/_authed/inventory.warehouses.jsx");
    expect(page).toContain("supplyChainApi.createWarehouse");
    expect(page).toContain("supplyChainApi.updateWarehouse");
    expect(page).toContain("SETTINGS_WRITE");
    expect(page).toContain("warehouse-create-readonly");
  });

  it("transfers page ships and receives through the lifecycle endpoints", () => {
    const page = read("cashier/routes/_authed/inventory.transfers.jsx");
    expect(page).toContain("supplyChainApi.createTransfer");
    expect(page).toContain("supplyChainApi.shipTransfer");
    expect(page).toContain("supplyChainApi.receiveTransfer");
    expect(page).toContain("colourSizeMatrix");
    expect(page).toContain("في الطريق");
  });

  it("replenishment page generates, approves into a document, and sets policies", () => {
    const page = read("cashier/routes/_authed/inventory.replenishment.jsx");
    expect(page).toContain("supplyChainApi.generateSuggestions");
    expect(page).toContain("supplyChainApi.approveSuggestion");
    expect(page).toContain("supplyChainApi.setPolicy");
    expect(page).toContain("replenishment-generate-readonly");
  });

  it("the API client carries approve/cancel transfer", () => {
    const api = read("lib/supplyChainApi.js");
    expect(api).toContain("/approve");
    expect(api).toContain("/cancel");
  });
});

describe("incoming column in inventory", () => {
  it("the adapter reads incoming from the server row, never derives it", () => {
    const adapter = read("cashier/api/stockAdapter.js");
    expect(adapter).toContain("raw.incoming");
    expect(adapter).toContain("incomingTransfers");
  });

  it("the size matrix draws the وارد column", () => {
    const matrix = read("cashier/components/inventory/SizeMatrixTable.jsx");
    expect(matrix).toContain("totalIncoming");
    expect(matrix).toContain("وارد");
  });
});
