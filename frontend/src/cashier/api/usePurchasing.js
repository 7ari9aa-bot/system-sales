import { useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { createIntentStore } from "./intentStore";
import { CATALOG_KEY } from "./usePosSale";
import { SHIFTS_KEY, SHIFT_STATE_KEY } from "./useShifts";
import { orderFromApi, returnFromApi, supplierFromApi } from "./purchasingAdapter";
import { buildCatalog } from "./catalogAdapter";
import { fetchAllProducts, fetchAllStock, withBarcodes } from "./sessionCatalog";

export const SUPPLIERS_KEY = ["cashier", "suppliers"];
export const ORDERS_KEY = ["cashier", "purchase-orders"];
export const RETURNS_KEY = ["cashier", "supplier-returns"];
export const PAYMENTS_KEY = ["cashier", "supplier-payments"];

/**
 * Variants a purchase/return may name: active AND draft products (goods often
 * arrive before the model is published), never archived ones. The sellable
 * catalog (`useCatalog`) is active-only, which forced the owner to leave the
 * invoice, publish the product, come back and retype it (deep-audit D-17).
 */
export function usePurchasingCatalog({ enabled = true } = {}) {
  return useQuery({
    queryKey: ["cashier", "catalog", "purchasing"],
    staleTime: 30_000,
    enabled,
    queryFn: async () => {
      const [products, stock] = await Promise.all([
        fetchAllProducts((offset, limit) => posApi.productsPage(offset, limit)),
        fetchAllStock((offset, limit) => posApi.stockPage(offset, limit)),
      ]);
      return withBarcodes(buildCatalog(products, [], ["active", "draft"]), stock);
    },
  });
}

export function useSuppliers() {
  return useQuery({
    queryKey: SUPPLIERS_KEY,
    queryFn: async () => ((await posApi.listSuppliers()) ?? []).map(supplierFromApi),
  });
}

/** `variants` maps variant id -> catalog entry (names/colour/size); `suppliers` maps supplier id -> name. */
export function usePurchaseOrders({ suppliers = {}, variants = {}, enabled = true } = {}) {
  return useQuery({
    queryKey: [...ORDERS_KEY, Object.keys(suppliers).length, Object.keys(variants).length],
    queryFn: async () => ((await posApi.listPurchaseOrders()) ?? []).map((o) => orderFromApi(o, { suppliers, variants })),
    enabled,
  });
}

export function useSupplierReturns({ suppliers = {}, variants = {}, orders = {}, enabled = true } = {}) {
  return useQuery({
    queryKey: [...RETURNS_KEY, Object.keys(suppliers).length, Object.keys(variants).length, Object.keys(orders).length],
    queryFn: async () => ((await posApi.listSupplierReturns()) ?? []).map((r) => returnFromApi(r, { suppliers, variants, orders })),
    enabled,
  });
}

export function useSupplierPayments() {
  return useQuery({ queryKey: PAYMENTS_KEY, queryFn: async () => (await posApi.listSupplierPayments()) ?? [] });
}

function useRefresh() {
  const qc = useQueryClient();
  // Receiving changes stock and a payment/refund changes the drawer, so everything derived from them is re-read.
  return () =>
    Promise.all(
      [SUPPLIERS_KEY, ORDERS_KEY, RETURNS_KEY, PAYMENTS_KEY, CATALOG_KEY, SHIFTS_KEY, SHIFT_STATE_KEY, ["cashier", "goods-receipts"]].map((queryKey) =>
        qc.invalidateQueries({ queryKey }),
      ),
    );
}

/**
 * One Idempotency-Key per user intention (see intentStore.js): the same content re-sent reuses the key so the
 * server replays; changed content, after the user fixed a refusal, gets a new one. The store lives in a ref: a
 * plain Map built in the hook body would be new on every render.
 */
function useIntentMutation(call) {
  const refresh = useRefresh();
  const store = useRef(null);
  if (!store.current) store.current = createIntentStore();
  return useMutation({
    mutationFn: async ({ slot, ...args }) => {
      const key = slot ?? "new";
      const intent = store.current.take(key, args);
      const result = await call(args, intent);
      store.current.done(key);
      return result;
    },
    onSuccess: refresh,
  });
}

export const useCreateSupplier = () => useIntentMutation(({ payload }, intent) => posApi.createSupplier(payload, intent));

export function useUpdateSupplier() {
  const refresh = useRefresh();
  return useMutation({ mutationFn: ({ id, body }) => posApi.updateSupplier(id, body), onSuccess: refresh });
}

export const useCreatePurchaseOrder = () => useIntentMutation(({ payload }, intent) => posApi.createPurchaseOrder(payload, intent));

/** Draft goods receipts against one order (partial receiving documents). */
export function useGoodsReceipts(orderId, { enabled = true } = {}) {
  return useQuery({
    queryKey: ["cashier", "goods-receipts", orderId],
    queryFn: async () => (await posApi.listGoodsReceipts(orderId)) ?? [],
    enabled: enabled && Boolean(orderId),
  });
}

export const useCreateGoodsReceipt = () =>
  useIntentMutation(({ orderId, payload }, intent) => posApi.createGoodsReceipt(orderId, payload, intent));
export const usePostGoodsReceipt = () =>
  useIntentMutation(({ receiptId }, intent) => posApi.postGoodsReceipt(receiptId, intent));
export const useCancelGoodsReceipt = () =>
  useIntentMutation(({ receiptId }, intent) => posApi.cancelGoodsReceipt(receiptId, intent));

/**
 * «تأكيد الاستلام» as ONE intention: draft the receipt, then post it.
 * Both calls derive their keys from the one intent, so a retry after a
 * lost response replays the same receipt and the same posting instead of
 * drafting a second receipt for the same goods.
 */
export const useConfirmGoodsReceipt = () =>
  useIntentMutation(async ({ orderId, payload }, intent) => {
    const receipt = await posApi.createGoodsReceipt(orderId, payload, intent);
    return posApi.postGoodsReceipt(receipt.id, { key: `${intent.key}-post` });
  });
export const useCancelPurchaseOrder = () => useIntentMutation(({ id }, intent) => posApi.cancelPurchaseOrder(id, intent));
export const useReceivePurchaseOrder = () => useIntentMutation(({ id }, intent) => posApi.receivePurchaseOrder(id, intent));
export const usePaySupplier = () => useIntentMutation(({ payload }, intent) => posApi.createSupplierPayment(payload, intent));
export const useCreateSupplierReturn = () => useIntentMutation(({ payload }, intent) => posApi.createSupplierReturn(payload, intent));
export const useAcceptSupplierReturn = () =>
  useIntentMutation(({ id, payload = {} }, intent) => posApi.acceptSupplierReturn(id, payload, intent));
export const useRejectSupplierReturn = () => useIntentMutation(({ id }, intent) => posApi.rejectSupplierReturn(id, intent));
