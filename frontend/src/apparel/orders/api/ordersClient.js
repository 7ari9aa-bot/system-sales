/**
 * API client for Apparel Orders Module Envelope
 */

import { apiClient } from "@/lib/api";

export const apparelOrdersApi = {
  getSettings: async () => {
    const res = await apiClient.get("/api/v1/apparel/orders/settings");
    return res.data;
  },

  updateSettings: async (settings) => {
    const res = await apiClient.put("/api/v1/apparel/orders/settings", settings);
    return res.data;
  },

  listOrders: async (params = {}) => {
    const res = await apiClient.get("/api/v1/apparel/orders", { params });
    return res.data;
  },

  getOrderDetail: async (orderId) => {
    const res = await apiClient.get(`/api/v1/apparel/orders/${orderId}`);
    return res.data;
  },

  updateOrderStatus: async (orderId, statusData) => {
    const res = await apiClient.put(`/api/v1/apparel/orders/${orderId}/status`, statusData);
    return res.data;
  },
};
