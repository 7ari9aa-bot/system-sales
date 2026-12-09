import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { posApi } from "./posApi";
import { buildCatalog, searchCatalog } from "./catalogAdapter";
import { fetchAllBalances, fetchAllItems, fetchAllProducts, fetchAllStock, mergeSessionItems, withBarcodes } from "./sessionCatalog";
import { clampQty, restoreRemovedLine } from "./checkout";
import { discountRefusal } from "./discountRule";
import { createSaleSession } from "./saleSession";
import { receiptFromApi } from "./receiptAdapter";
import { sellableCustomers } from "./customerRule";
import { heldFromApi, holdPayload, restoreHeld } from "./heldCarts";
import { listRowIsComplete, rowFromDetail, rowFromList, saleReceipts } from "./salesLog";
import { invoiceFromApi, returnsOf } from "./invoiceDetail";
import { returnRows } from "./returnsLog";
import { exchangeRows } from "./exchangesLog";
import { salesRows, topProductRows } from "./salesReport";
import { periodRange } from "@/cashier/lib/period";
import { fromMinor } from "./money";
import { invoiceDiscountMinor, latestOnly } from "./latest";

export const CATALOG_KEY = ["cashier", "catalog"];
export const HELD_KEY = (sessionId) => ["cashier", "held", sessionId];

/** Carts parked on this shift, oldest first. */
export function useHeldCarts(sessionId, catalog) {
  return useQuery({
    queryKey: HELD_KEY(sessionId),
    queryFn: async () => heldFromApi((await posApi.heldCarts(sessionId)) ?? [], catalog),
    enabled: Boolean(sessionId),
    staleTime: 0,
  });
}

/** Sellable variants with live stock, straight from the backend. */
export async function fetchCatalog() {
  const [products, balances, stock] = await Promise.all([
    // Every page: a single capped request dropped every product past 500 with no message.
    fetchAllProducts((offset, limit) => posApi.productsPage(offset, limit)),
    // The balances list is walked page by page (the server caps a page at 500 rows): one
    // big request used to answer 422, which left the purchases/suppliers screens with an
    // empty catalog while the till — which never asks for balances — kept selling.
    fetchAllBalances((offset, limit) => posApi.stockBalancesPage(offset, limit)),
    fetchAllStock((offset, limit) => posApi.stockPage(offset, limit)),
  ]);
  const rows = Array.isArray(balances) ? balances : balances?.items;
  // The product list carries no barcode; the stock view does (purchases, suppliers and supplier returns
  // search this catalog by scanned code).
  return withBarcodes(buildCatalog(products, rows), stock);
}

/**
 * What THIS shift's till may sell: item groups, warehouse stock and ladder price from the server,
 * looks (barcode/colour/size) from the catalog. Use this on the sales screen; the plain
 * `useCatalog` is for screens that really mean "everything, every warehouse".
 */
export const SESSION_CATALOG_KEY = (sessionId) => ["cashier", "catalog", "session", sessionId];
export async function fetchSessionCatalog(sessionId) {
  // Stock and price come from the till's own paged item list, so the shop-wide balances are NOT
  // fetched here: they are not needed, and their 5,000-row cap would otherwise stop a shop with
  // a big catalogue from selling at all. Only the looks (name, barcode, colour, size) come from
  // the product list; `mergeSessionItems` replaces stock and price with the till's figures.
  const [products, items, stock] = await Promise.all([
    fetchAllProducts((offset, limit) => posApi.productsPage(offset, limit)),
    fetchAllItems((offset, limit) => posApi.sessionItems(sessionId, offset, limit)),
    fetchAllStock((offset, limit) => posApi.stockPage(offset, limit)),
  ]);
  // The product list carries no barcode; the stock view does. Without it a scanned code finds nothing
  // on the exchange screen (and the invoice table prints a blank cell).
  const looks = withBarcodes(buildCatalog(products, []), stock);
  return mergeSessionItems(looks, items);
}
export function useSessionCatalog(sessionId) {
  return useQuery({
    queryKey: SESSION_CATALOG_KEY(sessionId),
    queryFn: () => fetchSessionCatalog(sessionId),
    enabled: Boolean(sessionId),
    staleTime: 30_000,
  });
}

/** Refetched after every sale, and on demand where stock must be exact (restoring a held cart). */
export function useCatalog({ enabled = true } = {}) {
  return useQuery({ queryKey: CATALOG_KEY, queryFn: fetchCatalog, staleTime: 30_000, enabled });
}

const lineOf = (v) => ({
  lineId: `${v.id}`,
  variantId: v.id,
  code: v.sku,
  barcode: v.barcode,
  name: v.productName,
  color: v.color,
  hex: undefined,
  size: v.size,
  stock: v.stock,
  price: v.sellPrice,
  qty: 1,
  discountPct: 0,
  discount: 0,
  serialCodes: v.serialCodes || null,
  lotId: v.lotId || null,
  lotCode: v.lotCode || null,
});

/**
 * The cart + money side of one sale. The screen shows `quote.total` (computed by the backend)
 * and never sums prices itself. A newer quote request wins: a slow earlier answer cannot
 * overwrite the total of a cart that has changed since.
 */
export function usePosSale({ sessionId, registerId, catalog = [], onSold, loadFreshCatalog }) {
  const [lines, setLines] = useState([]);
  const [invoiceDiscount, setInvoiceDiscount] = useState("");
  // A free-text remark on the invoice; it travels with the sale and is emptied when the invoice is.
  const [note, setNote] = useState("");
  const [quote, setQuote] = useState({ subtotal: "0.00", discountTotal: "0.00", total: "0.00", loading: false, error: null });
  const [paying, setPaying] = useState(false);
  const [payError, setPayError] = useState(null);
  const sale = useMemo(() => (sessionId ? createSaleSession(sessionId, registerId) : null), [sessionId, registerId]);

  // Each line carries its own discount percentage to the server (stored on the sale line, so a
  // return refunds what THAT line paid).
  const cart = useMemo(
    () =>
      lines.map((l) => ({
        variantId: l.variantId,
        qty: l.qty,
        discountPct: l.discountPct,
        ...(l.serialCodes?.length ? { serial_codes: l.serialCodes } : {}),
        ...(l.lotId ? { lot_id: l.lotId } : {}),
      })),
    [lines],
  );

  // `discountTotal` is the INVOICE-level discount only: the server adds the lines' own discounts,
  // so sending the combined figure would count them twice. The screen shows the server's quote.
  const invoiceCents = useMemo(() => invoiceDiscountMinor(invoiceDiscount), [invoiceDiscount]);
  const discountTotal = invoiceCents > 0 ? fromMinor(invoiceCents) : undefined;

  const runQuote = useMemo(
    () =>
      latestOnly(
        (q) => setQuote({ ...q, loading: false, error: null }),
        (e) => setQuote((q) => ({ ...q, loading: false, error: discountRefusal(e?.message) || "تعذّر حساب الإجمالي" })),
      ),
    [],
  );

  useEffect(() => {
    if (!sale || cart.length === 0) {
      runQuote.cancel();
      setQuote({ subtotal: "0.00", discountTotal: "0.00", total: "0.00", loading: false, error: null });
      return;
    }
    setQuote((q) => ({ ...q, loading: true, error: null }));
    runQuote(() => sale.quote({ cart, discountTotal }));
  }, [sale, cart, discountTotal, runQuote]);

  // The verdict is computed from the CURRENT lines (not inside setState, which runs later), so the
  // cashier is told right away why a click did nothing.
  const linesRef = useRef(lines);
  linesRef.current = lines;
  const add = useCallback((variant) => {
    if (variant.stock <= 0) return { ok: false, reason: "نافد من المخزون" };
    const existing = linesRef.current.find((l) => l.variantId === variant.id);
    if (!existing) {
      setLines((prev) => (prev.some((l) => l.variantId === variant.id) ? prev : [...prev, lineOf(variant)]));
      return { ok: true };
    }
    if (existing.qty >= variant.stock) return { ok: false, reason: `المتاح ${variant.stock} فقط` };
    setLines((prev) => prev.map((l) => (l.variantId === variant.id ? { ...l, qty: clampQty(l.qty + 1, variant.stock) } : l)));
    return { ok: true };
  }, []);

  const setQty = useCallback((lineId, value) => setLines((prev) => prev.map((l) => (l.lineId === lineId ? { ...l, qty: clampQty(value, l.stock) || 1 } : l))), []);
  const stepQty = useCallback((lineId, delta) => setLines((prev) => prev.map((l) => (l.lineId === lineId ? { ...l, qty: clampQty(l.qty + delta, l.stock) || 1 } : l))), []);
  const setLineDiscount = useCallback((lineId, pct) => setLines((prev) => prev.map((l) => (l.lineId === lineId ? { ...l, discountPct: pct, discount: +((l.price * l.qty * pct) / 100).toFixed(2) } : l))), []);
  const remove = useCallback((lineId) => setLines((prev) => prev.filter((l) => l.lineId !== lineId)), []);
  /**
   * Undo a delete: put the SAME line back (its quantity and discount) where it was, not a fresh one-piece line at the end.
   * Stock is re-read from the live catalog: it may have dropped since, so the quantity is clamped, never over-sold.
   */
  const restoreLine = useCallback((line, index, liveStock = line.stock) => {
    const r = restoreRemovedLine(linesRef.current, line, index, liveStock);
    if (r.ok) setLines(r.lines);
    return { ok: r.ok, reason: r.reason, clamped: r.clamped };
  }, []);
  const clear = useCallback(() => {
    setLines([]);
    setInvoiceDiscount("");
    setNote("");
    setPayError(null);
  }, []);


  /** Park the current cart on the backend and empty the screen. The cart is only cleared after the backend accepted it. */
  const hold = useCallback(
    async ({ label, customerId } = {}) => {
      if (!sessionId || cart.length === 0) throw new Error("لا توجد أصناف لتعليقها");
      const saved = await posApi.holdCart(sessionId, holdPayload({ cart, customerId, discountTotal, label }));
      setLines([]);
      setInvoiceDiscount("");
      return saved;
    },
    [sessionId, cart, discountTotal],
  );

  /**
   * Bring a held cart back. Re-checks price and stock now; deletes the parked copy ONLY after the lines are
   * on the screen, so an error can never lose the cart. A 404 on delete means it was already released.
   */
  const restore = useCallback(
    async (heldId) => {
      const cartData = await posApi.getHeldCart(heldId);
      // Stock may have changed since the screen last loaded it (another till, another cashier): ask again NOW.
      const fresh = loadFreshCatalog ? await loadFreshCatalog() : catalog;
      const r = restoreHeld(cartData, fresh);
      if (!r.canRelease) return { ...r, released: false };
      setLines(r.lines);
      setInvoiceDiscount(r.discount > 0 ? String(r.discount) : "");
      try {
        await posApi.releaseHeldCart(heldId);
      } catch (e) {
        if (e?.status !== 404) return { ...r, released: false, releaseError: e?.message || "تعذّر حذف النسخة المعلقة" };
      }
      return { ...r, released: true };
    },
    [catalog, loadFreshCatalog],
  );

  /**
   * The current invoice, ready for the offline queue: the body `recordSale` takes plus the key it
   * must replay under (the key of a tap that already left the screen, if there was one).
   */
  const offlineSale = useCallback(
    ({ customerId, customerPhone, customerName } = {}) =>
      sale.offlineSnapshot({ cart, discountTotal, customerId, customerPhone, customerName, note }),
    [sale, cart, discountTotal, note],
  );

  /** Record the sale. `payments`/`onAccount` are sent only by a till that records payments (see tenderPlan.js). */
  const confirm = useCallback(
    async ({ customerId, cashier, customerName, customerPhone, payments, onAccount } = {}) => {
      if (!sale) throw new Error("لا توجد جلسة بيع");
      setPaying(true);
      setPayError(null);
      try {
        const { detail, customerNotice } = await sale.confirm({
          cart,
          discountTotal,
          customerId,
          customerPhone,
          customerName,
          note,
          payments,
          onAccount,
        });
        const names = Object.fromEntries(catalog.map((v) => [v.id, v.productName]));
        const receipt = receiptFromApi(detail, { cashier, customerName, names });
        setLines([]);
        setInvoiceDiscount("");
        setNote("");
        onSold?.(receipt);
        // The sale is recorded either way; the notice only says the typed phone was not attached.
        return { ...receipt, customerNotice };
      } catch (e) {
        setPayError(discountRefusal(e?.message) || "تعذّر إتمام البيع");
        throw e;
      } finally {
        setPaying(false);
      }
    },
    [sale, cart, discountTotal, catalog, onSold, note],
  );

  const scan = useCallback((value) => posApi.scan(sessionId, { identifierType: "barcode", value }), [sessionId]);

  return { lines, scan, hold, restore, quote, discountTotal, invoiceDiscount, setInvoiceDiscount, note, setNote, add, setQty, stepQty, setLineDiscount, remove, restoreLine, clear, confirm, offlineSale, paying, payError, searchCatalog };
}

/**
 * List rows -> log rows. The list endpoint carries the log facts, so this
 * is normally zero extra requests; a row from an older backend (deploy
 * skew: the frontend lands before the API) falls back to its detail read,
 * a few at a time, exactly as before.
 */
async function logRows(client, sales, extra = {}) {
  const rows = new Array(sales.length);
  const incomplete = [];
  sales.forEach((r, i) => {
    if (listRowIsComplete(r)) rows[i] = { ...rowFromList(r, extra), sessionId: r.session_id ?? null };
    else incomplete.push(i);
  });
  for (let k = 0; k < incomplete.length; k += 6) {
    const chunk = incomplete.slice(k, k + 6);
    const batch = await Promise.all(chunk.map((i) => client.receipt(sales[i].id)));
    batch.forEach((d, j) => {
      const i = chunk[j];
      rows[i] = { ...rowFromDetail(d, extra), sessionId: sales[i].session_id ?? null };
    });
  }
  return rows.sort((a, b) => String(b.date).localeCompare(String(a.date)));
}

/** Every sale receipt of one shift, newest first — one list request. */
export function useShiftSales(sessionId, { cashier = "" } = {}) {
  return useQuery({
    queryKey: ["cashier", "shift-sales", sessionId, cashier],
    enabled: Boolean(sessionId),
    staleTime: 10_000,
    queryFn: async () => {
      const list = saleReceipts((await posApi.receipts(sessionId)) ?? []);
      return logRows(posApi, list.map((r) => ({ ...r, session_id: r.session_id ?? sessionId })), { cashier });
    },
  });
}

/**
 * Every sale receipt of every shift, newest first — the "كل الورديات" view of the sales log:
 * one receipts list per session, in parallel, and no per-invoice detail fan-out. Reading past
 * sales must not force the reader to pick shifts one by one, and must not need any shift open.
 */
export async function fetchAllShiftSales(client = posApi, sessions = null) {
  const list = sessions ?? ((await client.listSessions()) ?? []);
  const perSession = await Promise.all(list.map(async (s) => ((await client.receipts(s.id)) ?? []).map((r) => ({ ...r, session_id: r.session_id ?? s.id }))));
  return logRows(client, saleReceipts(perSession.flat()));
}

export function useAllShiftSales(shifts, { enabled = true } = {}) {
  return useQuery({
    queryKey: ["cashier", "all-shift-sales", (shifts ?? []).map((s) => s.id).join(",")],
    enabled: enabled && (shifts ?? []).length > 0,
    staleTime: 10_000,
    queryFn: () => fetchAllShiftSales(posApi, shifts),
  });
}

/** One sale with its returns. `sessionId` (in the link) lets us find the return receipts of the same order. */
export function useInvoice(receiptId, sessionId, { cashier = "" } = {}) {
  return useQuery({
    queryKey: ["cashier", "invoice", receiptId, sessionId, cashier],
    enabled: Boolean(receiptId),
    staleTime: 5_000,
    queryFn: async () => {
      const sale = await posApi.receipt(receiptId);
      const list = sessionId ? ((await posApi.receipts(sessionId)) ?? []) : [];
      const mine = list.filter((r) => r.kind === "return" && r.order_id === sale.order.id);
      const details = Object.fromEntries(await Promise.all(mine.map(async (r) => [r.id, await posApi.receipt(r.id)])));
      return invoiceFromApi(sale, { returns: returnsOf(sale.order.id, list, details), cashier });
    },
  });
}

/** Sales of the OPEN shift (the only ones the backend lets us return), newest first, with number + total. */
export function useReturnableSales(sessionId) {
  return useQuery({
    queryKey: ["cashier", "returnable", sessionId ?? "all"],
    staleTime: 0,
    queryFn: () => (sessionId ? fetchSessionReturnableSales(sessionId) : fetchReturnableSales()),
  });
}

/** Every sale receipt of one shift, completed with its detail (total, pieces, payment, return state). */
async function fetchSessionReturnableSales(sessionId) {
  const list = saleReceipts((await posApi.receipts(sessionId)) ?? []);
  const rows = [];
  for (let i = 0; i < list.length; i += 6) {
    const batch = await Promise.all(list.slice(i, i + 6).map((r) => posApi.receipt(r.id)));
    rows.push(...batch);
  }
  return rows.sort((a, b) => String(b.receipt.issued_at).localeCompare(String(a.receipt.issued_at)));
}

/**
 * Every sale receipt of every shift, newest first — the session-free quick-pick list.
 * A return does not have to be made on the shift that sold the goods, and looking an old
 * invoice up needs no shift to be open at all: without this the read-only screen's
 * quick picks were empty and the reason dropdown vanished with them. Same fan-out the
 * sales/returns/exchanges logs already use (one receipts list per session, details in
 * batches of six).
 */
export async function fetchReturnableSales(client = posApi, sessions = null) {
  const list = sessions ?? ((await client.listSessions()) ?? []);
  const perSession = await Promise.all(list.map(async (s) => ((await client.receipts(s.id)) ?? []).map((r) => ({ ...r, session_id: r.session_id ?? s.id }))));
  const sales = saleReceipts(perSession.flat());
  const rows = [];
  for (let i = 0; i < sales.length; i += 6) {
    const batch = await Promise.all(sales.slice(i, i + 6).map((r) => client.receipt(r.id)));
    rows.push(...batch);
  }
  return rows.sort((a, b) => String(b.receipt.issued_at).localeCompare(String(a.receipt.issued_at)));
}

/** Fewest characters the server accepts for a receipt search (it answers 422 below this). */
export const RECEIPT_SEARCH_MIN = 3;

/**
 * Find an original sale on ANY shift by its number. A return does not have to be made on the
 * shift that sold the goods, and needs no shift to be open at all. The server
 * counts units already returned across every shift, so each result carries a detail the
 * return screen can use exactly like one from the open shift's own list.
 */
export function useReceiptSearch(term) {
  const q = String(term ?? "").trim();
  return useQuery({
    queryKey: ["cashier", "receipt-search", q],
    enabled: q.length >= RECEIPT_SEARCH_MIN,
    staleTime: 0,
    queryFn: async () => {
      const found = saleReceipts((await posApi.searchReceipts(q)) ?? []);
      return Promise.all(found.map((r) => posApi.receipt(r.id)));
    },
  });
}

/** Every return receipt of every shift (list endpoint only), linked to its original invoice. */
export async function fetchReturnsLog(client = posApi) {
  const sessions = (await client.listSessions()) ?? [];
  const lists = await Promise.all(sessions.map(async (s) => ((await client.receipts(s.id)) ?? []).map((r) => ({ ...r, session_id: r.session_id ?? s.id }))));
  const all = lists.flat();
  const saleByOrder = new Map(all.filter((r) => r.kind === "sale").map((r) => [r.order_id, r.id]));
  const returns = all.filter((r) => r.kind === "return");
  const details = {};
  for (let i = 0; i < returns.length; i += 6) {
    const batch = await Promise.all(returns.slice(i, i + 6).map((r) => client.receipt(r.id)));
    batch.forEach((d, j) => { details[returns[i + j].id] = d; });
  }
  return returnRows(all, details).map((r) => ({ ...r, saleReceiptId: saleByOrder.get(r.invoiceId) }));
}

/** Every exchange of every shift: the new sale receipts that carry the stored link, with both halves read. */
export async function fetchExchangesLog(client = posApi) {
  const sessions = (await client.listSessions()) ?? [];
  const lists = await Promise.all(sessions.map(async (s) => ((await client.receipts(s.id)) ?? []).map((r) => ({ ...r, session_id: r.session_id ?? s.id }))));
  const all = lists.flat();
  const ids = all.filter((r) => r.kind === "sale" && r.exchange_return_receipt_id).flatMap((r) => [r.id, r.exchange_return_receipt_id]);
  const details = {};
  for (let i = 0; i < ids.length; i += 6) {
    const batch = await Promise.all(ids.slice(i, i + 6).map((id) => client.receipt(id)));
    batch.forEach((d, j) => { details[ids[i + j]] = d; });
  }
  return exchangeRows(all, details);
}

export function useExchangesLog() {
  return useQuery({ queryKey: ["cashier", "exchanges-log"], staleTime: 0, queryFn: () => fetchExchangesLog() });
}

/** Sales per shop day for a period (the backend counts each day from the receipts). */
export function useSalesReport(period, enabled = true) {
  const { since, until } = periodRange(period);
  return useQuery({
    queryKey: ["cashier", "sales-report", since, until],
    enabled,
    staleTime: 0,
    queryFn: async () => salesRows((await posApi.salesReport(since, until)) ?? []),
  });
}

/** Best sellers for a period (ranked by net revenue on the server). */
export function useTopProducts(period, enabled = true) {
  const { since, until } = periodRange(period);
  return useQuery({
    queryKey: ["cashier", "top-products", since, until],
    enabled,
    staleTime: 0,
    queryFn: async () => topProductRows((await posApi.topProducts(since, until)) ?? []),
  });
}

export function useReturnsLog() {
  return useQuery({ queryKey: ["cashier", "returns-log"], staleTime: 0, queryFn: () => fetchReturnsLog() });
}

/** The profile this shift runs under (null when the shift has none): the source of require_customer. */
export function useShiftProfile(profileId) {
  return useQuery({
    queryKey: ["cashier", "profile", profileId],
    enabled: Boolean(profileId),
    staleTime: 60_000,
    queryFn: async () => ((await posApi.listProfiles()) ?? []).find((p) => p.id === profileId) ?? null,
  });
}

/** What the shop's owner decided about returns for this shift's till: the screen starts from it. */
export function useReturnPolicy(sessionId) {
  return useQuery({
    queryKey: ["cashier", "return-policy", sessionId ?? "tenant"],
    staleTime: 60_000,
    // No shift open: the shop-wide choices, so the reason list and the restock default are
    // still there in read-only mode instead of vanishing with the session.
    queryFn: () => (sessionId ? posApi.returnPolicy(sessionId) : posApi.returnPolicyTenant()),
  });
}

/** Customers matching what the cashier typed (name or phone). Off until there is something to search. */
export function useCustomerSearch(term) {
  const t = (term ?? "").trim();
  return useQuery({
    queryKey: ["cashier", "customer-search", t],
    enabled: t.length >= 2,
    staleTime: 15_000,
    queryFn: async () => sellableCustomers(await posApi.searchCustomers(t)),
  });
}
