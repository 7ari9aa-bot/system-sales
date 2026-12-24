import { api } from "./api";

/**
 * Read every page of a list endpoint. The server caps a page at 500; a
 * single capped read silently hid every transfer/suggestion/policy past
 * the cap, and filtering that truncated page in the browser then lied
 * about the branch the merchant picked.
 */
async function listAll(path, params = {}) {
  const pageSize = 500;
  const rows = [];
  for (let offset = 0; ; offset += pageSize) {
    const query = new URLSearchParams({ ...params, limit: pageSize, offset });
    const page = await api(`${path}?${query}`);
    rows.push(...page);
    if (page.length < pageSize) return rows;
  }
}

export const supplyChainApi = {
  // Warehouses (D26, round 2): the settings page lists retired rows too
  // (includeInactive) so the owner can reactivate one; every other caller
  // sees active rows only.
  listWarehouses: (includeInactive = false) =>
    api(`/inventory/warehouses${includeInactive ? "?include_inactive=true" : ""}`),
  createWarehouse: (body) => api("/inventory/warehouses", { method: "POST", body }),
  updateWarehouse: (warehouseId, body) =>
    api(`/inventory/warehouses/${warehouseId}`, { method: "PATCH", body }),

  // Locations
  listLocations: (warehouseId) => api(`/inventory/warehouses/${warehouseId}/locations`),
  createLocation: (warehouseId, body) =>
    api(`/inventory/warehouses/${warehouseId}/locations`, { method: "POST", body }),

  // Goods Receipts
  listReceiptsForPo: (orderId) => api(`/purchase-orders/${orderId}/receipts`),
  createReceipt: (orderId, body) =>
    api(`/purchase-orders/${orderId}/receipts`, { method: "POST", body }),
  getReceipt: (receiptId) => api(`/goods-receipts/${receiptId}`),
  postReceipt: (receiptId) => api(`/goods-receipts/${receiptId}/post`, { method: "POST" }),
  cancelReceipt: (receiptId) => api(`/goods-receipts/${receiptId}/cancel`, { method: "POST" }),

  // Transfers
  listTransfers: (status = "") =>
    listAll("/inventory/transfers", status ? { status } : {}),
  getTransfer: (transferId) => api(`/inventory/transfers/${transferId}`),
  createTransfer: (body) => api("/inventory/transfers", { method: "POST", body }),
  shipTransfer: (transferId, body) =>
    api(`/inventory/transfers/${transferId}/ship`, { method: "POST", body }),
  receiveTransfer: (transferId, body) =>
    api(`/inventory/transfers/${transferId}/receive`, { method: "POST", body }),
  approveTransfer: (transferId) =>
    api(`/inventory/transfers/${transferId}/approve`, { method: "POST" }),
  cancelTransfer: (transferId) =>
    api(`/inventory/transfers/${transferId}/cancel`, { method: "POST" }),

  // Replenishment
  listPolicies: (warehouseId = "") =>
    listAll(
      "/inventory/replenishment/policies",
      warehouseId ? { warehouse_id: warehouseId } : {},
    ),
  setPolicy: (body) => api("/inventory/replenishment/policies", { method: "POST", body }),
  listSuggestions: (status = "", warehouseId = "") =>
    listAll("/inventory/replenishment/suggestions", {
      ...(status ? { status } : {}),
      ...(warehouseId ? { warehouse_id: warehouseId } : {}),
    }),
  generateSuggestions: (warehouseId = "") =>
    api(`/inventory/replenishment/generate${warehouseId ? `?warehouse_id=${warehouseId}` : ""}`, {
      method: "POST",
    }),
  // Approving creates the real document: a draft transfer for a transfer
  // suggestion, a draft purchase order for a purchase one (supplier optional).
  approveSuggestion: (id, body = {}) =>
    api(`/inventory/replenishment/suggestions/${id}/approve`, { method: "POST", body }),
  dismissSuggestion: (id) =>
    api(`/inventory/replenishment/suggestions/${id}/dismiss`, { method: "POST" }),

  // Valuation
  getValuation: (warehouseId = "") =>
    api(`/inventory/valuation${warehouseId ? `?warehouse_id=${warehouseId}` : ""}`),

  // Traceability
  getTrackingPolicy: (variantId) => api(`/inventory/variants/${variantId}/tracking-policy`),
  setTrackingPolicy: (variantId, body) =>
    api(`/inventory/variants/${variantId}/tracking-policy`, { method: "POST", body }),
  listLots: (variantId) => api(`/inventory/variants/${variantId}/lots`),
  createLot: (variantId, body) =>
    api(`/inventory/variants/${variantId}/lots`, { method: "POST", body }),
  listSerials: (variantId) => api(`/inventory/variants/${variantId}/serials`),
  createSerials: (variantId, body) =>
    api(`/inventory/variants/${variantId}/serials`, { method: "POST", body }),

  // Checkout Traceability
  getCheckoutTraceability: (variantId) =>
    api(`/inventory/variants/${variantId}/checkout-traceability`),
  markSerialsSold: (variantId, serialCodes) =>
    api(`/inventory/variants/${variantId}/serials/mark-sold`, {
      method: "POST",
      body: { serial_codes: serialCodes },
    }),
  markSerialsReturned: (variantId, serialCodes) =>
    api(`/inventory/variants/${variantId}/serials/mark-returned`, {
      method: "POST",
      body: { serial_codes: serialCodes },
    }),
};
