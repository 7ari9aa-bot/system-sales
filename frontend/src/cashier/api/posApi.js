/**
 * Typed-ish client for /api/v1/pos. Thin on purpose: transport, cookies, CSRF and
 * 401-refresh already live in lib/api.js. This file owns three guarantees:
 *
 *  1. MONEY: every amount goes through toWire(); a negative or malformed value
 *     throws BEFORE a request is made.
 *  2. RETRY SAFETY: every money-moving call needs an `intent` and sends its key as
 *     `Idempotency-Key`. The same intent re-sent = the same key = the server replays
 *     the first answer. A new deliberate sale = a new intent. (Backend allow-list:
 *     /api/v1/pos in core/idempotency.py.)
 *  3. SHAPE: obviously-wrong input (empty cart, qty <= 0)
 *     is rejected locally with a clear message.
 */
import { api as apiBase, apiUrl, fetchWithTimeout } from "@/lib/api";
import { validReceiptEmail } from "./receiptEmail";
import { toWire } from "./money";
import { managerPinGrantHeaders } from "./managerPinGrant";

/**
 * Every POS call goes through this wrapper so a live manager-PIN grant
 * (D15) rides along: the grant elevates the override-gated endpoints
 * (void, discount ceiling, variance approval, working another's shift)
 * for ten minutes after a manager approves with their PIN. With no grant
 * live the header is simply absent and the calls are unchanged.
 */
const api = (path, opts) => apiBase(path, { ...opts, headers: managerPinGrantHeaders(opts?.headers) });

export const MAX_REORDER_LEVEL = 1_000_000;

/** One user intention (one Pay tap). Keep it until the call SUCCEEDS, then drop it. */
export function newIntent() {
  const rand =
    globalThis.crypto?.randomUUID?.() ??
    `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
  return { key: `pos-${rand}` };
}

const seg = (v) => encodeURIComponent(String(v));

/** Rows per request when walking a ledger list (the server caps a page at 500). */
export const LEDGER_PAGE = 500;
/** Stop a runaway loop: more pages than this means something is wrong, not that the shop is huge. */
export const LEDGER_MAX_PAGES = 200;

/**
 * Every row of a paged list, page by page (deep-audit D-02).
 *
 * Purchases, supplier returns, supplier payments and expenses used to ask for
 * `?limit=500` once and never page, so search, filters, summaries and the CSV
 * export silently described only the newest 500 rows. The endpoints all take
 * `limit`/`offset`, so walk them like the catalog already does: the last page
 * is the first one shorter than the page size (or the one that reaches a
 * `total` when the envelope carries one). An `{ items, ... }` envelope keeps
 * its other fields (expenses totals describe the whole filtered set, not the
 * page) with `items` replaced by every row. A list that never ends fails
 * loudly instead of truncating quietly.
 */
export async function fetchAllPages(fetchPage, { pageSize = LEDGER_PAGE } = {}) {
  const all = [];
  let envelope = null;
  for (let page = 0; page < LEDGER_MAX_PAGES; page += 1) {
    const res = await fetchPage(page * pageSize, pageSize);
    const rows = Array.isArray(res) ? res : (res?.items ?? []);
    if (!Array.isArray(res) && res && typeof res === "object") envelope = res;
    all.push(...rows);
    const total = Number(res?.total);
    if (rows.length < pageSize || (Number.isFinite(total) && total > 0 && all.length >= total)) {
      return envelope ? { ...envelope, items: all } : all;
    }
  }
  throw new Error("القائمة لا تنتهي. أبلغ الدعم الفني قبل الاعتماد على أرقامها.");
}

const paged = (path, query) =>
  fetchAllPages(
    (offset, limit) => api(`${path}?limit=${limit}&offset=${offset}${query ? `&${query}` : ""}`),
  );

function needIntent(intent) {
  if (!intent || typeof intent.key !== "string" || intent.key.length < 8) {
    throw new TypeError("posApi: a money call needs an intent (use newIntent()) so a retry cannot double-charge");
  }
  return { "Idempotency-Key": intent.key };
}

function lines(list, what = "item") {
  if (!Array.isArray(list) || list.length === 0) throw new RangeError(`posApi: at least one ${what} is required`);
  return list.map((l) => {
    if (!l?.variant_id) throw new TypeError(`posApi: every ${what} needs a variant_id`);
    if (!Number.isInteger(l.quantity) || l.quantity < 1) throw new RangeError(`posApi: ${what} quantity must be an integer >= 1`);
    return { ...l, variant_id: String(l.variant_id) };
  });
}

const compact = (o) => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));
const opt = (v) => (v === undefined || v === null ? undefined : toWire(v));

function post(path, body, headers = {}) {
  return api(path, { method: "POST", body, headers });
}

export const posApi = {
  /* ---- setup / reads (no money, no intent) ---- */
  listProfiles: () => api("/pos/profiles"),
  /** Customers by name / phone. The server needs at least one character; an empty term lists the newest. */
  searchCustomers: (term = "", limit = 8) => api(`/customers?search=${encodeURIComponent(term)}&limit=${limit}`),
  listRegisters: () => api("/pos/registers"),
  listSessions: (query = "") => api(`/pos/sessions${query ? `?${query}` : ""}`),
  getSession: (id) => api(`/pos/sessions/${seg(id)}`),
  closePreview: (id) => api(`/pos/sessions/${seg(id)}/close-preview`),
  report: (id) => api(`/pos/sessions/${seg(id)}/report`),
  /* ---- catalog (read-only): products with variants, and stock per variant/warehouse ---- */
  // Every product, page by page: one capped request hid every product past 500 from the
  // SKU-uniqueness read, with no message (deep-audit D-02).
  products: () => paged("/products", ""),
  // One window of the product list; the sales screen walks them all (fetchAllProducts).
  productsPage: (offset, limit) => api(`/products?limit=${limit}&offset=${offset}`),
  // One window of the balance list. The server caps a page at 500 rows (422 above that) and
  // orders pages by (variant_id, warehouse_id), so the catalog walks it page by page
  // (fetchAllBalances) instead of asking for one big page that can never arrive.
  stockBalancesPage: (offset, limit) => api(`/inventory/balances?limit=${limit}&offset=${offset}`),
  receipts: (id, limit = 100, offset = 0) => api(`/pos/sessions/${seg(id)}/receipts?limit=${limit}&offset=${offset}`),
  /** Every receipt of every shift, one page — the logs' read (no per-shift fan-out). */
  allReceipts: (limit = 200, offset = 0) => api(`/pos/receipts?limit=${limit}&offset=${offset}`),
  /** The vault ledger: balance, all-history totals, one filtered page. */
  vaultLedger: (limit = 100, offset = 0, filters = {}) => {
    const q = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    for (const [k, v] of Object.entries(filters)) if (v) q.set(k, String(v));
    return api(`/pos/cash-movements?${q.toString()}`);
  },
  reverseCashMovement: async (movementId, reason) =>
    post(`/pos/cash-movements/${seg(movementId)}/reverse`, { reason: String(reason ?? "").trim() }),
  reopenSession: async (id, reason) =>
    post(`/pos/sessions/${seg(id)}/reopen`, { reason: String(reason ?? "").trim() }),
  forceCloseSession: async (id, body) => post(`/pos/sessions/${seg(id)}/force-close`, body),
  receipt: (id) => api(`/pos/receipts/${seg(id)}`),
  sessionItems: (id, offset = 0, limit = 60) => api(`/pos/sessions/${seg(id)}/items?limit=${limit}&offset=${offset}`),
  searchReceipts: (q, limit = 20, signal) => api(`/pos/receipts/search?q=${encodeURIComponent(q)}&limit=${limit}`, { signal }),
  heldCarts: (id) => api(`/pos/sessions/${seg(id)}/held-carts`),
  dailyReport: (query = "") => api(`/pos/reports/daily${query ? `?${query}` : ""}`),
  /** Sales per shop day over [since, until] (YYYY-MM-DD, inclusive), newest first. */
  salesReport: (since, until) => api(`/pos/reports/sales?since=${since}&until=${until}`),
  /** Best sellers over [since, until] by net revenue (returns taken off). No cost or profit. */
  topProducts: (since, until, limit = 20) => api(`/pos/reports/top-products?since=${since}&until=${until}&limit=${limit}`),
  /** Profit by model, colour and size over the server's half-open [start, end); `query` comes from profitQuery(). */
  profitByVariant: (query = "") => api(`/reports/profit/by-variant${query ? `?${query}` : ""}`),
  /** Period summary: gross profit, recorded expenses, net profit over the same query range. */
  profitSummary: (query = "") => api(`/reports/profit${query ? `?${query}` : ""}`),
  /** The same profit cut by product, size, colour and branch; `query` comes from profitQuery(). */
  profitRollups: (query = "") => api(`/reports/profit/rollups${query ? `?${query}` : ""}`),

  /** What sold against what is left, per model, colour and size, over [start, end); `query` comes from profitQuery(). */
  sellThrough: (query = "") => api(`/reports/sell-through${query ? `?${query}` : ""}`),
  /** What a season would cost per size at this percent. Writes nothing; returns the token apply needs. */
  seasonMarkdownPreview: (body) => post("/catalog/season-markdown/preview", body),
  /** Writes the previewed prices, all or nothing. 409 when the catalog moved since the preview. */
  seasonMarkdownApply: (body) => post("/catalog/season-markdown/apply", body),
  /** Sizes with stock and no sale for N days; `days` (7..730) overrides the shop's own setting for one look. */
  deadStock: (days) => api(`/reports/dead-stock${days ? `?days=${encodeURIComponent(String(days))}` : ""}`),
  /** Age buckets of the shelf with value at cost, and the oldest sizes. As of now, no period. */
  stockAge: () => api("/reports/stock-age"),
  /** Sizes at or under the shop's reorder level, with selling rate and days of cover. */
  reorder: () => api("/reports/reorder"),
  /** Per cashier over [start, end): closed shifts, expected vs counted cash, shortage/overage. Manager-only. */
  cashierCustody: (start, end) =>
    api(`/pos/reports/cashier-custody?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`),

  /** Has today been started on this register? Read-only: { started, session|null }. It never opens a day. */
  workingSession: async (registerId) => post(`/pos/registers/${seg(registerId)}/working-session`, {}),
  /** Start the day with the drawer's real opening balance (required). A second call keeps the first figure. */
  openDay: async (registerId, openingFloat, denominations) =>
    post(
      `/pos/registers/${seg(registerId)}/open-day`,
      compact({
        opening_float: openingFloat == null ? undefined : String(openingFloat),
        denominations,
      }),
    ),

  /* ---- shift ---- */
  // A till that takes payments counts its drawer: `body` is { counted_cash, variance_reason? } (see closePlan.js).
  // A till that does not has no drawer and sends nothing, exactly as before.
  closeSession: async (id, body) => post(`/pos/sessions/${seg(id)}/close`, body ?? {}),
  drawer: (id) => api(`/pos/sessions/${seg(id)}/drawer`),
  listCashMovements: (id) => api(`/pos/sessions/${seg(id)}/cash-movements`),
  addCashMovement: async (id, { reason, amount, notes, category }, intent) =>
    post(
      `/pos/sessions/${seg(id)}/cash-movements`,
      compact({
        reason,
        amount: toWire(amount),
        notes: notes ? String(notes).trim() : undefined,
        category: category || undefined,
      }),
      needIntent(intent),
    ),
  /* Reverse a CONFIRMED sale. Not a return: the sale never happened, so stock, money and the
     reports all go back. Needs a reason, and the server checks pos:override for another's shift. */
  /**
   * Record the terminal's own proof that a card/wallet reversal happened.
   *
   * A non-cash refund is written `pending`: the money leaves the shop's terminal, not this
   * database, so until the cashier types the reference the till does not claim the customer was
   * paid back. This is the other half of that promise.
   */
  listPendingRefunds: () => api("/pos/refunds/pending"),
  // The body is handed over as an OBJECT: api() stringifies it. Stringifying here too sent a JSON
  // *string* to a route that expects a model, so every reject from the counter died with a 422 and
  // the service fixes never ran.
  rejectRefund: (refundId, body) =>
    api(`/pos/refunds/${refundId}/reject`, { method: "POST", body }),
  confirmRefund: async (refundId, externalReference) =>
    post(`/pos/refunds/${seg(refundId)}/confirm`, {
      external_reference: String(externalReference ?? "").trim(),
    }),
  voidSale: async (id, { orderId, reason }, intent) =>
    post(
      `/pos/sessions/${seg(id)}/voids`,
      { order_id: String(orderId), reason: String(reason ?? "").trim() },
      needIntent(intent),
    ),
  collectRemaining: async (id, { orderId, amount, method, reference }, intent) =>
    post(
      `/pos/sessions/${seg(id)}/collections`,
      {
        order_id: String(orderId),
        amount: String(amount),
        method: String(method),
        ...(reference ? { reference: String(reference) } : {}),
      },
      needIntent(intent),
    ),
  priceAdjustment: async (id, { orderId, amount, reason }, intent) =>
    post(
      `/pos/sessions/${seg(id)}/price-adjustments`,
      { order_id: String(orderId), amount: String(amount), reason: String(reason ?? "").trim() },
      needIntent(intent),
    ),
  handoverSession: async (id, { newCashierId, countedCash, varianceReason, denominations } = {}, intent) =>
    post(
      `/pos/sessions/${seg(id)}/handover`,
      compact({
        new_cashier_id: String(newCashierId),
        denominations,
        // A drawer that takes payments is COUNTED before it changes hands.
        counted_cash: countedCash === undefined || countedCash === null || countedCash === ""
          ? undefined
          : toWire(countedCash),
        variance_reason: varianceReason ? String(varianceReason).trim() : undefined,
      }),
      needIntent(intent),
    ),

  /* ---- cart ---- */
  scan: (id, { identifierType, value }) =>
    post(`/pos/sessions/${seg(id)}/scan`, { identifier_type: identifierType, value: String(value) }),
  quote: async (id, { items, discountTotal, couponCode, customerId, customerPhone, customerName }) =>
    post(
      `/pos/sessions/${seg(id)}/quote`,
      compact({
        items: lines(items),
        discount_total: opt(discountTotal),
        coupon_code: String(couponCode ?? "").trim() || undefined,
        customer_id: customerId || undefined,
        // The typed phone/name travel with the quote exactly as with the
        // sale, so offer eligibility is judged against the customer the
        // sale will resolve — not only against a picked one.
        customer_phone: String(customerPhone ?? "").trim() || undefined,
        customer_name: String(customerName ?? "").trim() || undefined,
      }),
    ),
  holdCart: async (id, { items, customerId, discountTotal, label }) =>
    post(
      `/pos/sessions/${seg(id)}/held-carts`,
      compact({ items: lines(items), customer_id: customerId, discount_total: opt(discountTotal), label }),
    ),
  getHeldCart: (heldId) => api(`/pos/held-carts/${seg(heldId)}`),
  releaseHeldCart: (heldId) => api(`/pos/held-carts/${seg(heldId)}`, { method: "DELETE" }),

  /* ---- expenses (backend/app/modules/expenses) ---- */
  expenseCategories: () => api("/expenses/categories"),
  createExpenseCategory: (name) => post("/expenses/categories", { name: String(name ?? "").trim() }),
  listExpenses: (query = "") => paged("/expenses", query),
  // Posting books the expense AND (if cash) the drawer pay-out: a retry must not do it twice.
  createExpense: async (payload, intent) => post("/expenses", payload, needIntent(intent)),
  voidExpense: async (id, { reason }, intent) =>
    post(`/expenses/${seg(id)}/void`, { reason: String(reason ?? "").trim() }, needIntent(intent)),

  /* ---- stock screen read model (backend/app/modules/pos/stock_view.py) ---- */
  stock: (query = "") => api(`/pos/stock${query ? `?${query}` : ""}`),
  // One window of the stock view (it carries the barcodes the product list lacks); see fetchAllStock.
  stockPage: (offset, limit) => api(`/pos/stock?limit=${limit}&offset=${offset}`),
  // The totals belong to the same shelf the grid shows: a branch filter that stops at the rows
  // would leave the card above the grid describing the whole chain.
  stockSummary: (warehouseId = "") =>
    api(`/pos/stock/summary${warehouseId ? `?warehouse_id=${encodeURIComponent(warehouseId)}` : ""}`),
  // Every branch's totals in one call; the branches page must not fan out
  // one summary request per branch.
  stockSummariesByWarehouse: () => api("/pos/stock/summary/by-warehouse"),
  // A PUT that SETS a value is idempotent by nature (sending it twice leaves the same level), so it
  // carries no Idempotency-Key. The level is checked here first: the server rejects a bad one too,
  // but a typo should not cost a round trip.
  setReorderLevel: (variantId, level) => {
    if (!Number.isInteger(level) || level < 0 || level > MAX_REORDER_LEVEL) {
      throw new RangeError(`posApi: reorder level must be a whole number from 0 to ${MAX_REORDER_LEVEL}`);
    }
    return api(`/pos/stock/${seg(variantId)}/reorder-level`, { method: "PUT", body: { reorder_level: level } });
  },

  /** One level for a whole model: every active size of the product takes it. */
  setProductReorderLevel: (productId, level) => {
    if (!Number.isInteger(level) || level < 0 || level > MAX_REORDER_LEVEL) {
      throw new RangeError(`posApi: reorder level must be a whole number from 0 to ${MAX_REORDER_LEVEL}`);
    }
    return api(`/pos/stock/products/${seg(productId)}/reorder-level`, {
      method: "PUT",
      body: { reorder_level: level },
    });
  },

  /* ---- physical stocktake (backend/app/modules/inventory, via /pos/stocktakes) ----
   * Saving counts SETS values, so it is idempotent by nature. Approve and cancel change stock / close
   * the count: they carry an intent so a retried tap is replayed by the server, never applied twice. */
  stocktakes: () => api("/pos/stocktakes"),
  stocktake: (id) => api(`/pos/stocktakes/${seg(id)}`),
  openStocktake: (note, intent) =>
    post("/pos/stocktakes", compact({ note: note ? String(note).trim().slice(0, 255) : undefined }), needIntent(intent)),
  saveStocktakeCounts: (id, counts) => {
    if (!Array.isArray(counts) || counts.length === 0) throw new TypeError("posApi: nothing to save");
    for (const c of counts) {
      const q = c.counted_qty;
      if (q !== null && (!Number.isInteger(q) || q < 0 || q > 1_000_000)) {
        throw new RangeError("posApi: a count must be a whole number from 0 to 1,000,000, or null");
      }
    }
    return api(`/pos/stocktakes/${seg(id)}/counts`, { method: "PUT", body: { counts } });
  },
  approveStocktake: (id, intent) => post(`/pos/stocktakes/${seg(id)}/approve`, {}, needIntent(intent)),
  cancelStocktake: (id, intent) => post(`/pos/stocktakes/${seg(id)}/cancel`, {}, needIntent(intent)),

  /* ---- stock ledger (backend/app/modules/inventory, GET /inventory/movements): read-only here ---- */
  movements: (query = "") => api(`/inventory/movements${query ? `?${query}` : ""}`),

  /* ---- activity (backend/app/modules/activity): the operations log ---- */
  activityFeed: (query = "") => api(`/activity${query ? `?${query}` : ""}`),
  activitySummary: (query = "") => api(`/activity/summary${query ? `?${query}` : ""}`),
  activityActors: () => api("/activity/actors"),
  activityExceptions: (query = "") => api(`/activity/exceptions${query ? `?${query}` : ""}`),
  // Server-side CSV of ALL filtered rows; fetched with the session cookie and handed
  // to the browser as a file (a plain link would not carry the cookie cross-origin).
  activityExportCsv: async (query = "") => {
    const res = await fetchWithTimeout(apiUrl(`/activity/export.csv${query ? `?${query}` : ""}`), {
      credentials: "include",
    });
    if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status });
    const blob = await res.blob();
    const href = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = href;
    a.download = "operations-log.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(href);
  },

  /* ---- purchasing (backend/app/modules/purchasing) ---- */
  listSuppliers: () => api("/suppliers"),
  getSupplier: (id) => api(`/suppliers/${seg(id)}`),
  createSupplier: async (body, intent) => post("/suppliers", body, needIntent(intent)),
  updateSupplier: (id, body) => api(`/suppliers/${seg(id)}`, { method: "PATCH", body }),
  listPurchaseOrders: (query = "") => paged("/purchase-orders", query),
  // Receiving moves stock AND cost exactly once: a retried Save must replay, not double the shelf.
  createPurchaseOrder: async (payload, intent) => post("/purchase-orders", payload, needIntent(intent)),
  receivePurchaseOrder: async (id, intent) => post(`/purchase-orders/${seg(id)}/receive`, undefined, needIntent(intent)),
  cancelPurchaseOrder: async (id, intent) => post(`/purchase-orders/${seg(id)}/cancel`, undefined, needIntent(intent)),
  // Partial receiving: a draft goods receipt says what arrived (good /
  // damaged), posting it is the moment stock and cost move — both guarded
  // by one intent key per user action, like every other stock write.
  createGoodsReceipt: async (orderId, payload, intent) =>
    post(`/purchase-orders/${seg(orderId)}/receipts`, payload, needIntent(intent)),
  postGoodsReceipt: async (receiptId, intent) => post(`/goods-receipts/${seg(receiptId)}/post`, undefined, needIntent(intent)),
  cancelGoodsReceipt: async (receiptId, intent) => post(`/goods-receipts/${seg(receiptId)}/cancel`, undefined, needIntent(intent)),
  listGoodsReceipts: (orderId) => api(`/purchase-orders/${seg(orderId)}/receipts`),
  listSupplierPayments: (query = "") => paged("/supplier-payments", query),
  createSupplierPayment: async (payload, intent) => post("/supplier-payments", payload, needIntent(intent)),
  listSupplierReturns: (query = "") => paged("/supplier-returns", query),
  createSupplierReturn: async (payload, intent) => post("/supplier-returns", payload, needIntent(intent)),
  acceptSupplierReturn: async (id, body, intent) => post(`/supplier-returns/${seg(id)}/accept`, body ?? {}, needIntent(intent)),
  rejectSupplierReturn: async (id, intent) => post(`/supplier-returns/${seg(id)}/reject`, undefined, needIntent(intent)),
  cancelSupplierReturn: async (id, intent) => post(`/supplier-returns/${seg(id)}/cancel`, undefined, needIntent(intent)),
  linkSupplierReturnReplacement: async (id, body, intent) =>
    api(`/supplier-returns/${seg(id)}/replacement`, { method: "PATCH", body, headers: needIntent(intent) }),
  // Purchases 100% (SPEC 2026-12-23): draft edit, close-short, mark-sent
  // (the send itself is the person's tap in WhatsApp/print — never auto),
  // and payment reversal. Same intent discipline as every money call.
  updatePurchaseOrder: async (id, payload, intent) =>
    api(`/purchase-orders/${seg(id)}`, { method: "PATCH", body: payload, headers: needIntent(intent) }),
  closeShortPurchaseOrder: async (id, payload, intent) =>
    post(`/purchase-orders/${seg(id)}/close-short`, payload ?? {}, needIntent(intent)),
  sendPurchaseOrder: async (id, payload, intent) =>
    post(`/purchase-orders/${seg(id)}/send`, payload ?? {}, needIntent(intent)),
  reverseSupplierPayment: async (id, payload, intent) =>
    post(`/supplier-payments/${seg(id)}/reverse`, payload ?? {}, needIntent(intent)),
  // Purchases 100% read models: the server summary/aging/document/labels
  // are the truth — the screens must not re-derive them from a list page.
  getPurchaseOrder: (id) => api(`/purchase-orders/${seg(id)}`),
  purchaseOrdersSummary: () => api("/purchase-orders/summary"),
  supplierPaymentsAging: (supplierId = "") =>
    api(`/supplier-payments/aging${supplierId ? `?supplier_id=${seg(supplierId)}` : ""}`),
  exportPurchaseOrdersCsv: (query = "") =>
    api(`/purchase-orders/export.csv${query ? `?${query}` : ""}`, { responseType: "text" }),
  purchaseOrderDocument: (id) => api(`/purchase-orders/${seg(id)}/document`),
  purchaseOrderBarcodeLabels: (id) => api(`/purchase-orders/${seg(id)}/barcode-labels`),
  assignMissingBarcodes: async (id, intent) =>
    post(`/purchase-orders/${seg(id)}/barcode-labels/assign-missing`, {}, needIntent(intent)),
  variantCost: (id) => api(`/variant-costs/${seg(id)}`),
  variantCostHistory: (id) => api(`/variant-costs/${seg(id)}/history`),

  /* ---- money (intent required) ---- */
  /** Record a sale: what was sold, to whom, at what discount. `payments` and `onAccount` go only when the till records payments. */
  recordSale: async (registerId, { items, customerId, customerPhone, customerName, discountTotal, couponCode, note, payments, onAccount }, intent) =>
    post(
      `/pos/registers/${seg(registerId)}/sales`,
      compact({
        items: lines(items),
        customer_id: customerId,
        // Optional: books the invoice to the customer who owns this number (created if new).
        customer_phone: String(customerPhone ?? "").trim() || undefined,
        customer_name: String(customerName ?? "").trim() || undefined,
        discount_total: opt(discountTotal),
        coupon_code: String(couponCode ?? "").trim() || undefined,
        note: String(note ?? "").trim() || undefined,
        // Only for a till that records payments (see tenderPlan.js); the server refuses them otherwise.
        payments: payments?.length ? payments : undefined,
        on_account: onAccount ? true : undefined,
      }),
      needIntent(intent),
    ),
  /** Queue "email me this receipt". The server sends it from a worker; this only asks. */
  emailReceipt: (receiptId, email) => {
    const address = String(email ?? "").trim();
    if (!validReceiptEmail(address)) throw new TypeError("posApi: a single valid email address is required");
    return post(`/pos/receipts/${seg(receiptId)}/email`, { email: address });
  },
  // The shop's own choices for returns (restock default, reasons, windows), resolved for this till.
  returnPolicy: (id) => api(`/pos/sessions/${seg(id)}/return-policy`),
  // The same choices with no shift open: the read-only screens start from the shop-wide values.
  returnPolicyTenant: () => api("/pos/return-policy"),
  returnSale: async (id, { orderId, lines: l, restock }, intent) =>
    post(
      `/pos/sessions/${seg(id)}/returns`,
      compact({ order_id: orderId, lines: lines(l, "return line"), restock }),
      needIntent(intent),
    ),
  exchange: async (id, { orderId, returnLines, newLines, restock, payments, refund, refundMethod }, intent) =>
    post(
      `/pos/sessions/${seg(id)}/exchanges`,
      compact({
        order_id: orderId,
        return_lines: lines(returnLines, "return line"),
        new_lines: lines(newLines, "new line"),
        restock,
        // The money half: what the customer pays for a dearer replacement, or how a cheaper one
        // gives the difference back. The server refuses a dearer replacement without payments.
        payments: payments?.length ? payments : undefined,
        refund: refund?.length ? refund : undefined,
        refund_method: refundMethod ?? undefined,
      }),
      needIntent(intent),
    ),
};
