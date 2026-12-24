import { describe, expect, it, vi } from "vitest";
import { supplyChainApi } from "./supplyChainApi";
import { api } from "./api";

vi.mock("./api", () => ({
  api: vi.fn(),
}));

describe("supplyChainApi client", () => {
  it("calls listWarehouses", async () => {
    vi.mocked(api).mockResolvedValueOnce([{ id: "wh1" }]);
    const res = await supplyChainApi.listWarehouses();
    expect(api).toHaveBeenCalledWith("/inventory/warehouses");
    expect(res).toEqual([{ id: "wh1" }]);
  });

  it("calls listLocations and createLocation", async () => {
    vi.mocked(api).mockResolvedValueOnce([]);
    await supplyChainApi.listLocations("wh1");
    expect(api).toHaveBeenCalledWith("/inventory/warehouses/wh1/locations");

    vi.mocked(api).mockResolvedValueOnce({ id: "loc1" });
    await supplyChainApi.createLocation("wh1", { name: "Bin A" });
    expect(api).toHaveBeenCalledWith("/inventory/warehouses/wh1/locations", {
      method: "POST",
      body: { name: "Bin A" },
    });
  });

  it("calls goods receipts endpoints", async () => {
    vi.mocked(api).mockResolvedValueOnce([]);
    await supplyChainApi.listReceiptsForPo("po1");
    expect(api).toHaveBeenCalledWith("/purchase-orders/po1/receipts");

    vi.mocked(api).mockResolvedValueOnce({ id: "gr1" });
    await supplyChainApi.createReceipt("po1", { note: "test" });
    expect(api).toHaveBeenCalledWith("/purchase-orders/po1/receipts", {
      method: "POST",
      body: { note: "test" },
    });

    vi.mocked(api).mockResolvedValueOnce({ id: "gr1", status: "posted" });
    await supplyChainApi.postReceipt("gr1");
    expect(api).toHaveBeenCalledWith("/goods-receipts/gr1/post", { method: "POST" });
  });

  it("calls transfers endpoints", async () => {
    vi.mocked(api).mockResolvedValueOnce([]);
    await supplyChainApi.listTransfers("draft");
    expect(api).toHaveBeenCalledWith("/inventory/transfers?status=draft&limit=500&offset=0");

    vi.mocked(api).mockResolvedValueOnce({ id: "tr1" });
    await supplyChainApi.createTransfer({ from_warehouse_id: "w1" });
    expect(api).toHaveBeenCalledWith("/inventory/transfers", {
      method: "POST",
      body: { from_warehouse_id: "w1" },
    });

    vi.mocked(api).mockResolvedValueOnce({ id: "tr1", status: "shipped" });
    await supplyChainApi.shipTransfer("tr1", { carrier: "DHL" });
    expect(api).toHaveBeenCalledWith("/inventory/transfers/tr1/ship", {
      method: "POST",
      body: { carrier: "DHL" },
    });
  });

  it("calls replenishment endpoints", async () => {
    vi.mocked(api).mockResolvedValueOnce([]);
    await supplyChainApi.listSuggestions("open");
    expect(api).toHaveBeenCalledWith(
      "/inventory/replenishment/suggestions?status=open&limit=500&offset=0",
    );

    vi.mocked(api).mockResolvedValueOnce({ generated_count: 3 });
    await supplyChainApi.generateSuggestions("wh1");
    expect(api).toHaveBeenCalledWith("/inventory/replenishment/generate?warehouse_id=wh1", {
      method: "POST",
    });

    vi.mocked(api).mockResolvedValueOnce({ status: "approved" });
    await supplyChainApi.approveSuggestion("sug1");
    expect(api).toHaveBeenCalledWith("/inventory/replenishment/suggestions/sug1/approve", {
      method: "POST",
      body: {},
    });
  });

  it("walks every page of a capped list instead of truncating", async () => {
    const fullPage = Array.from({ length: 500 }, (_, i) => ({ id: `tr${i}` }));
    vi.mocked(api).mockResolvedValueOnce(fullPage);
    vi.mocked(api).mockResolvedValueOnce([{ id: "tr500" }]);
    const rows = await supplyChainApi.listTransfers();
    expect(rows).toHaveLength(501);
    expect(api).toHaveBeenCalledWith("/inventory/transfers?limit=500&offset=500");
  });

  it("calls valuation endpoint", async () => {
    vi.mocked(api).mockResolvedValueOnce({ total_value: "100.00" });
    await supplyChainApi.getValuation("wh1");
    expect(api).toHaveBeenCalledWith("/inventory/valuation?warehouse_id=wh1");
  });

  it("calls traceability endpoints", async () => {
    vi.mocked(api).mockResolvedValueOnce({ mode: "batch" });
    await supplyChainApi.getTrackingPolicy("v1");
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/tracking-policy");

    vi.mocked(api).mockResolvedValueOnce({ mode: "batch" });
    await supplyChainApi.setTrackingPolicy("v1", { mode: "batch" });
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/tracking-policy", {
      method: "POST",
      body: { mode: "batch" },
    });

    vi.mocked(api).mockResolvedValueOnce([]);
    await supplyChainApi.listLots("v1");
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/lots");

    vi.mocked(api).mockResolvedValueOnce([]);
    await supplyChainApi.listSerials("v1");
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/serials");
  });

  it("calls checkout traceability endpoints", async () => {
    vi.mocked(api).mockResolvedValueOnce({ mode: "serial", serials: [] });
    await supplyChainApi.getCheckoutTraceability("v1");
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/checkout-traceability");

    vi.mocked(api).mockResolvedValueOnce({ ok: true });
    await supplyChainApi.markSerialsSold("v1", ["SN1", "SN2"]);
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/serials/mark-sold", {
      method: "POST",
      body: { serial_codes: ["SN1", "SN2"] },
    });

    vi.mocked(api).mockResolvedValueOnce({ ok: true });
    await supplyChainApi.markSerialsReturned("v1", ["SN1"]);
    expect(api).toHaveBeenCalledWith("/inventory/variants/v1/serials/mark-returned", {
      method: "POST",
      body: { serial_codes: ["SN1"] },
    });
  });
});
