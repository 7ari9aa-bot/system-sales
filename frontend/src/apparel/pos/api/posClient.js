// عميل استدعاءات الـ API لغلاف كاشير الملابس (Apparel POS API Client)
import { api } from "@/lib/api";

/** استرجاع المنتجات المتاحة للبيع السريع والبحث بالاسم أو الباركود */
export async function searchPosProducts(query = "") {
  const q = encodeURIComponent(query.trim());
  return await api(`/pos/search?q=${q}`);
}

/** فحص الوردية الحالية للكاشير */
export async function fetchCurrentShift() {
  return await api("/pos/shifts/current");
}

/** فتح وردية كاشير جديدة بمبلغ عهدة أولي */
export async function openShift({ startingCash = 0, notes = "" }) {
  return await api("/pos/shifts/open", {
    method: "POST",
    body: { starting_cash: startingCash, notes },
  });
}

/** إغلاق الوردية الحالية وتسليم النقدية */
export async function closeShift({ actualCash = 0, notes = "" }) {
  return await api("/pos/shifts/close", {
    method: "POST",
    body: { actual_cash: actualCash, notes },
  });
}

/** إنشاء وحفظ فاتورة بيع جديدة */
export async function checkoutSale({
  items = [],
  payments = [],
  customer = null,
  discount = 0,
  notes = "",
}) {
  return await api("/pos/checkout", {
    method: "POST",
    body: {
      items,
      payments,
      customer_id: customer?.id || null,
      discount_amount: discount,
      notes,
    },
  });
}

/** معالجة طلب استرجاع أو استبدال مقاس */
export async function processReturnOrExchange({
  originalInvoiceId,
  returnedItems = [],
  newItems = [],
  differencePayment = null,
  reason = "",
}) {
  return await api("/pos/returns", {
    method: "POST",
    body: {
      original_invoice_id: originalInvoiceId,
      returned_items: returnedItems,
      new_items: newItems,
      difference_payment: differencePayment,
      reason,
    },
  });
}

/** استرجاع إعدادات الكاشير الخاصة بقطاع الملابس */
export async function fetchPosSettings() {
  return await api("/pos/settings");
}

/** حفظ وتحديث إعدادات الكاشير */
export async function updatePosSettings(settings) {
  return await api("/pos/settings", {
    method: "PUT",
    body: settings,
  });
}

/** سجل فواتير المبيعات */
export async function fetchSalesInvoices({ limit = 50, page = 1, search = "" } = {}) {
  const params = new URLSearchParams({ limit, page, search });
  return await api(`/pos/invoices?${params.toString()}`);
}
