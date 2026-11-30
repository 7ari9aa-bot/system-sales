/**
 * API client for Apparel Catalog Module Envelope
 */

import { apiClient } from "@/lib/api";

export const apparelCatalogApi = {
  getSettings: async () => {
    const res = await apiClient.get("/api/v1/apparel/catalog/settings");
    return res.data;
  },

  updateSettings: async (settings) => {
    const res = await apiClient.put("/api/v1/apparel/catalog/settings", settings);
    return res.data;
  },

  listProducts: async (params = {}) => {
    const res = await apiClient.get("/api/v1/apparel/catalog/products", { params });
    return res.data;
  },

  getProductDetail: async (productId) => {
    const res = await apiClient.get(`/api/v1/apparel/catalog/products/${productId}`);
    return res.data;
  },

  createProduct: async (productData) => {
    const res = await apiClient.post("/api/v1/apparel/catalog/products", productData);
    return res.data;
  },

  updateProduct: async (productId, updateData) => {
    const res = await apiClient.put(`/api/v1/apparel/catalog/products/${productId}`, updateData);
    return res.data;
  },

  archiveProduct: async (productId) => {
    const res = await apiClient.delete(`/api/v1/apparel/catalog/products/${productId}`);
    return res.data;
  },

  generateMatrix: async (productId, matrixData) => {
    const res = await apiClient.post(`/api/v1/products/${productId}/matrix`, matrixData);
    return res.data;
  },

  assignBarcodes: async (productId, variantIds = null) => {
    const res = await apiClient.post(`/api/v1/products/${productId}/barcodes`, {
      variant_ids: variantIds,
    });
    return res.data;
  },

  getPrintLabelsUrl: (productId, size = "medium", copies = 1) => {
    return `/api/v1/products/${productId}/labels?size=${size}&copies=${copies}`;
  },
};
