/**
 * API client for Apparel Inventory Module Envelope
 */

import { apiClient } from "@/lib/api";

export const apparelInventoryApi = {
  getSettings: async () => {
    const res = await apiClient.get("/api/v1/apparel/inventory/settings");
    return res.data;
  },

  updateSettings: async (settings) => {
    const res = await apiClient.put("/api/v1/apparel/inventory/settings", settings);
    return res.data;
  },

  getWarehouses: async () => {
    const res = await apiClient.get("/api/v1/apparel/inventory/warehouses");
    return res.data;
  },

  getBalances: async (params = {}) => {
    const res = await apiClient.get("/api/v1/apparel/inventory/balances", { params });
    return res.data;
  },

  adjustStock: async (adjustmentData) => {
    const res = await apiClient.post("/api/v1/apparel/inventory/adjustments", adjustmentData);
    return res.data;
  },

  getTransfers: async () => {
    const res = await apiClient.get("/api/v1/apparel/inventory/transfers");
    return res.data;
  },
};
