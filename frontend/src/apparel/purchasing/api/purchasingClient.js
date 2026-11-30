/**
 * API client for Apparel Purchasing Module Envelope
 */

import { apiClient } from "@/lib/api";

export const apparelPurchasingApi = {
  getSettings: async () => {
    const res = await apiClient.get("/api/v1/apparel/purchasing/settings");
    return res.data;
  },

  updateSettings: async (settings) => {
    const res = await apiClient.put("/api/v1/apparel/purchasing/settings", settings);
    return res.data;
  },

  listSuppliers: async () => {
    const res = await apiClient.get("/api/v1/apparel/purchasing/suppliers");
    return res.data;
  },

  createSupplier: async (supplierData) => {
    const res = await apiClient.post("/api/v1/apparel/purchasing/suppliers", supplierData);
    return res.data;
  },

  listOrders: async () => {
    const res = await apiClient.get("/api/v1/apparel/purchasing/orders");
    return res.data;
  },

  createOrder: async (orderData) => {
    const res = await apiClient.post("/api/v1/apparel/purchasing/orders", orderData);
    return res.data;
  },

  receiveOrder: async (orderId) => {
    const res = await apiClient.post(`/api/v1/apparel/purchasing/orders/${orderId}/receive`);
    return res.data;
  },
};
