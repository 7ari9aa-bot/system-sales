/**
 * A counter return, planned in the browser and settled by the backend.
 * The backend decides the truth (caps, prices, which tender the money goes back to); this file
 * only builds the request and an ESTIMATE of the refund that follows the backend's own formula:
 *   net(line)    = gross(line) - round_half_up(gross(line) * line_pct / 100)       (what the customer paid)
 *   refund(line) = net(line) - round_half_up(order_level_discount * net(line) / sold_net_subtotal)
 * where order_level_discount is what is left of the order discount after every line discount.
 * Money is integer cents throughout. After the call, the server's refunded_total is what we show.
 */
import { fromMinor, toMinor } from "./money";
import { fmtMoney } from "@/cashier/lib/format";

/** Lines of a sale receipt that can still come back: sold - returned. */
export function returnableLines(saleDetail) {
  return (saleDetail.lines ?? []).map((l) => {
    const sold = Number(l.quantity);
    const returned = Number(l.returned_qty ?? 0);
    return {
      variantId: l.variant_id,
      name: l.title ?? l.sku ?? "—",
      sku: l.sku ?? "",
      // The variant's own size and colour, straight from the receipt: the tables show what
      // was actually sold, so the cashier can verify the piece coming back. A line the
      // server sent without them reads blank, never invented.
      size: l.size ?? "",
      color: l.color ?? "",
      unitPriceMinor: toMinor(l.unit_price),
      linePct: Number(l.discount_pct ?? 0) || 0,
      sold,
      alreadyReturned: returned,
      maxQty: Math.max(0, sold - returned),
      returnQty: 0,
      restock: null, // null = follow the whole return's choice; true/false = this piece's own
      // What state the piece comes back in. The server decides what each one does to stock.
      condition: "sellable",
    };
  });
}

/** Gross of a sold line, in cents: what the lines sum to before ANY discount. */
export function orderSubtotalMinor(saleDetail) {
  return (saleDetail.lines ?? []).reduce((s, l) => s + toMinor(l.unit_price) * Number(l.quantity), 0);
}

function roundHalfUpDiv(numer, denom) {
  return Math.floor((2 * numer + denom) / (2 * denom));
}

/** A line's own discount in cents: gross * pct / 100, rounded half up (pct has at most 2 decimals). */
function lineDiscountMinor(grossMinor, pct) {
  const pctHundredths = Math.round((Number(pct) || 0) * 100); // 50.00 -> 5000
  return pctHundredths > 0 ? roundHalfUpDiv(grossMinor * pctHundredths, 10000) : 0;
}

/** What one sold line was actually charged, in cents (gross minus its own discount). */
function soldNetMinor(l) {
  const gross = toMinor(l.unit_price) * Number(l.quantity);
  return gross - lineDiscountMinor(gross, l.discount_pct);
}

/**
 * Estimated refund for the chosen lines, in cents, mirroring the backend's `_return_line_totals`:
 * the line's own discount comes off first; only the order-level discount (the part of the order
 * discount beyond all the line discounts) is shared out, in proportion to the NET of the lines.
 */
export function estimateRefundMinor(saleDetail, lines) {
  const sold = saleDetail.lines ?? [];
  const gross = orderSubtotalMinor(saleDetail);
  const netBase = sold.reduce((s, l) => s + soldNetMinor(l), 0);
  const orderDiscount = toMinor(saleDetail.order?.discount_total ?? "0");
  const orderLevel = Math.max(orderDiscount - (gross - netBase), 0);
  return lines
    .filter((l) => l.returnQty > 0)
    .reduce((sum, l) => {
      const lineGross = l.unitPriceMinor * l.returnQty;
      const net = lineGross - lineDiscountMinor(lineGross, l.linePct);
      const share = netBase > 0 && orderLevel > 0 ? roundHalfUpDiv(orderLevel * net, netBase) : 0;
      return sum + (net - share);
    }, 0);
}

export const estimateRefund = (saleDetail, lines) => fromMinor(estimateRefundMinor(saleDetail, lines));

/**
 * Per-tender refund preview, mirroring the backend allocation (cash first, then the
 * tenders in the order taken, never more than a tender collected) so the cashier can
 * tell the customer before recording: "700 cash now, 520 back to the card".
 * Card/wallet slices wait for the terminal reference; on-account value is not cash.
 * An estimate: prior partial refunds already consumed part of a tender server-side.
 */
export function refundPreview(saleDetail, lines) {
  let remaining = estimateRefundMinor(saleDetail, lines);
  if (remaining <= 0) return [];
  const tenders = (saleDetail?.tenders ?? []).filter((t) => t.provider !== "exchange_credit");
  const ordered = [...tenders.filter((t) => t.method === "cash"), ...tenders.filter((t) => t.method !== "cash")];
  const out = [];
  for (const t of ordered) {
    if (remaining <= 0) break;
    const take = Math.min(remaining, toMinor(t.amount ?? "0"));
    if (take <= 0) continue;
    remaining -= take;
    out.push({ method: t.method, amount: Number(fromMinor(take)), pending: ["card", "wallet"].includes(t.method) });
  }
  if (remaining > 0) out.push({ method: "uncollected", amount: Number(fromMinor(remaining)), pending: false });
  return out;
}

/**
 * The four conditions a returned piece can come back in (a piece bound for the supplier
 * is "quarantine" until the supplier-returns page documents it — never a fifth path), and what each does to stock. The server
 * owns the effect (``PosService._restock_returned``); these labels only tell the cashier the truth
 * before the piece is accepted, so a torn shirt is never silently put back on the rail.
 */
export const CONDITIONS = [
  { value: "sellable", label: "صالحة للبيع", labelEn: "Sellable", effect: "ترجع للرف وتتاح للبيع", effectEn: "Goes back on the shelf and is available for sale" },
  { value: "quarantine", label: "تحت الفحص", labelEn: "Under inspection", effect: "تُحتسب في المخزن لكنها غير متاحة للبيع", effectEn: "Counted in stock but not available for sale" },
  { value: "damaged", label: "تالفة", labelEn: "Damaged", effect: "تُحتسب في المخزن ومعزولة، غير متاحة للبيع", effectEn: "Counted in stock and quarantined, not available for sale" },
  { value: "writeoff", label: "شطب", labelEn: "Write-off", effect: "لا ترجع إلى المخزون إطلاقاً", effectEn: "Never goes back into stock" },
];

export const conditionLabel = (value, lang = "ar") => {
  // Legacy "supplier" rows: goods now leave only via a supplier-returns
  // document; the piece itself was parked in quarantine. Label history
  // honestly without offering it as a choice again.
  if (value === "supplier") return lang === "en" ? "Held for supplier return" : "محتجزة لمرتجع مورد";
  const c = CONDITIONS.find((x) => x.value === value);
  return c ? (lang === "en" ? c.labelEn : c.label) : value;
};

/** A condition's effect in one line, or "" for an unknown value. */
export const conditionEffect = (value, lang = "ar") => {
  const c = CONDITIONS.find((x) => x.value === value);
  return c ? (lang === "en" ? c.effectEn : c.effect) : "";
};

/** Whether a condition puts the piece back on the shelf as sellable stock. */
export const isSellable = (value) => (value ?? "sellable") === "sellable";

/** This piece's own condition (a jacket sellable, a torn shirt damaged). Unknown values are kept as given. */
export function setLineCondition(lines, variantId, condition) {
  return lines.map((l) => (l.variantId === variantId ? { ...l, condition: String(condition) } : l));
}

/** How the picked pieces split across conditions, in the order of CONDITIONS, for the summary line. */
export function conditionSplit(lines, lang = "ar") {
  return CONDITIONS.map((c) => ({
    ...c,
    label: conditionLabel(c.value, lang),
    units: lines.filter((l) => l.returnQty > 0 && (l.condition ?? "sellable") === c.value).reduce((n, l) => n + l.returnQty, 0),
  })).filter((c) => c.units > 0);
}

/** This piece's own shelf decision (a jacket back on the rail, a torn shirt not). null clears it. */
export function setLineRestock(lines, variantId, restock) {
  return lines.map((l) => (l.variantId === variantId ? { ...l, restock: restock === null ? null : Boolean(restock) } : l));
}

/** What a line shows in its shelf box: its own choice, else the whole return's. */
export const lineRestock = (line, wholeRestock) => (line.restock === null || line.restock === undefined ? Boolean(wholeRestock) : line.restock);

/** The wire shape of one picked line: quantity, the reason, and a shelf choice only when the piece has its own. */
export function wireLine(l, reason) {
  return {
    variant_id: l.variantId,
    quantity: l.returnQty,
    ...(reason ? { reason } : {}),
    ...(l.restock === null || l.restock === undefined ? {} : { restock: Boolean(l.restock) }),
    // Always sent: the backend defaults to sellable, and a torn piece must never fall into that
    // default because the screen forgot to say what it was.
    condition: l.condition ?? "sellable",
  };
}

export function setQty(lines, variantId, qty) {
  return lines.map((l) =>
    l.variantId === variantId ? { ...l, returnQty: Math.min(l.maxQty, Math.max(0, Math.trunc(Number(qty)) || 0)) } : l,
  );
}

export function returnRequest(saleDetail, lines, { restock, reason } = {}) {
  const picked = lines.filter((l) => l.returnQty > 0);
  if (!picked.length) throw new Error("اختر صنفًا واحدًا على الأقل للاسترجاع");
  return {
    orderId: saleDetail.order.id,
    lines: picked.map((l) => wireLine(l, reason)),
    // Only sent once the cashier has a value; otherwise the shop's own default applies on the server.
    ...(restock === undefined || restock === null ? {} : { restock: Boolean(restock) }),
  };
}

export const METHOD_LABEL = { cash: "نقدي", card: "بطاقة", transfer: "تحويل", bank_transfer: "تحويل بنكي", wallet: "محفظة", manual: "آجل" };
export const METHOD_LABEL_EN = { cash: "Cash", card: "Card", transfer: "Transfer", bank_transfer: "Bank transfer", wallet: "Wallet", manual: "Customer account" };
const SUMMARY = {
  ar: {
    refunded: (a) => `تم رد ${a}`,
    pending: (a) => `منها ${a} على البطاقة/المحفظة لا تزال تنتظر تأكيد الماكينة`,
    manual: (a) => `${a} يُرد يدويًا على الماكينة ويُسجَّل رقم المرجع`,
    recordOnly: "أمين الصندوق لا يسجّل مدفوعات، فالمبلغ مسجّل على الفاتورة فقط",
    nothingCollected: "الفاتورة الأصلية لم تحصّل هذا المبلغ، فلا يوجد مبلغ يُرد",
    uncollected: (a) => `منها ${a} لم تُحصَّل أصلًا فلم تُرَد`,
    cashOut: "النقدي خرج من درج الوردية",
  },
  en: {
    refunded: (a) => `Refunded ${a}`,
    pending: (a) => `of which ${a} on card/wallet is still waiting for terminal confirmation`,
    manual: (a) => `${a} is refunded manually on the terminal and the reference number is recorded`,
    recordOnly: "the cashier does not record payments, so the amount is recorded on the invoice only",
    nothingCollected: "the original invoice never collected this amount, so there is nothing to refund",
    uncollected: (a) => `of which ${a} was never collected, so it was not refunded`,
    cashOut: "cash came out of the shift drawer",
  },
};

/**
 * What the server says it did with the money on a return, in the shop's words. The screen prints
 * THIS, never the estimate it computed itself: only the server knows which tenders the original
 * sale collected, how much of each was already refunded, and what it could not give back.
 */
export function returnSettlementSummary(result, lang = "ar") {
  const S = SUMMARY[lang === "en" ? "en" : "ar"];
  const methods = lang === "en" ? METHOD_LABEL_EN : METHOD_LABEL;
  const refunded = Number(result?.refunded ?? 0);
  // A card reversal is promised at the counter and proven at the machine. Saying "تم رد" about it
  // before the cashier confirms the reference tells the customer they were paid back when they
  // were not, so the pending part is named separately.
  // A cash-only shop's manual rows appear in BOTH awaiting_confirmation
  // (manual: true) and terminal_only — the same money, named once below
  // as the manual reversal, never counted again as pending.
  const pending = (result?.awaiting_confirmation ?? [])
    .filter((row) => !row.manual)
    .reduce((sum, row) => sum + Number(row.amount ?? 0), 0);
  const manual = (result?.terminal_only ?? []).reduce(
    (sum, row) => sum + Number(row.amount ?? 0),
    0,
  );
  const withPending = (text) => (pending > 0 ? `${text} — ${S.pending(fmtMoney(pending))}` : text);
  const withManual = (text) => (manual > 0 ? `${text} — ${S.manual(fmtMoney(manual))}` : text);
  const uncollected = Number(result?.refund_uncollected ?? 0);
  const byMethod = result?.refund_by_method ?? {};
  const parts = [];
  if (result?.refund_mode === "record_only") {
    parts.push(S.recordOnly);
  } else if (result?.refund_mode === "nothing_collected") {
    parts.push(S.nothingCollected);
  } else {
    // ``refunded`` from the server is already the money that actually went back; the pending card
    // slice is reported separately below, so subtracting it here counted it twice and showed zero.
    const confirmed = refunded;
    parts.push(withPending(withManual(S.refunded(fmtMoney(confirmed)))));
  }
  const methodParts = Object.entries(byMethod)
    .map(([method, value]) => `${methods[method] ?? method} ${value}`)
    .join(" · ");
  if (methodParts) parts.push(methodParts);
  if (uncollected > 0) parts.push(S.uncollected(fmtMoney(uncollected)));
  if (byMethod.cash) parts.push(S.cashOut);
  return parts.join(" — ");
}

/** A plain-language reason for the backend's refusals; anything unknown is passed through, never hidden. */
const ERRORS = {
  ar: {
    differentSession: "هذه الفاتورة بيعت في وردية أخرى. المرتجع يتم على الوردية المفتوحة نفسها التي تم فيها البيع.",
    sessionClosed: "الوردية مغلقة. افتح الوردية أولًا لتسجيل المرتجع.",
    alreadyReturned: "تم استرجاع هذه الكمية من قبل. حدّث الفاتورة وراجع المتاح.",
    shelfQty: "الكمية المطلوب إرجاعها للرف أكبر من الخارج منها فعلًا. أعد المحاولة دون إرجاع إلى المخزون.",
    methodNotEnabled: "طريقة الدفع الأصلية للفاتورة غير مسموح بالاسترداد عليها في هذا البروفايل.",
    failed: "تعذّر تنفيذ المرتجع",
  },
  en: {
    differentSession: "This invoice was sold in a different shift. The return is recorded on the same open shift the sale was made in.",
    sessionClosed: "The shift is closed. Open the shift first to record the return.",
    alreadyReturned: "This quantity was already returned. Refresh the invoice and check what is available.",
    shelfQty: "The quantity to put back on the shelf is more than actually left it. Try again without restocking.",
    methodNotEnabled: "Refunding to the invoice's original payment method is not allowed in this profile.",
    failed: "Could not process the return",
  },
};

export function returnErrorMessage(err, lang = "ar") {
  const E = ERRORS[lang === "en" ? "en" : "ar"];
  const m = String(err?.message ?? err ?? "");
  if (/different session/i.test(m)) return E.differentSession;
  if (/session is closed/i.test(m)) return E.sessionClosed;
  if (/already returned/i.test(m)) return E.alreadyReturned;
  if (/still out of the shelf/i.test(m)) return E.shelfQty;
  if (/refund methods .* not enabled/i.test(m)) return E.methodNotEnabled;
  return m || E.failed;
}

/** One sold line's charged total in cents from a returnable line (gross minus its own discount). */
function soldNetMinorOf(l) {
  const gross = l.unitPriceMinor * l.sold;
  return gross - lineDiscountMinor(gross, l.linePct);
}

/** One piece's charged price in cents, rounded half up like the backend's per-line figure. */
function unitNetMinor(l) {
  return l.sold > 0 ? roundHalfUpDiv(soldNetMinorOf(l), l.sold) : l.unitPriceMinor;
}

/** The shape the return tables render (they predate the backend: barcode/size/colour are optional there). */
export function tableLine(l) {
  return {
    ...l,
    key: l.variantId,
    barcode: l.sku,
    code: l.sku,
    size: l.size ?? "",
    color: l.color ?? "",
    qty: l.sold,
    // What the customer really paid: the line's own discount comes off, so a 300 shirt sold at 10% off
    // reads 270 here, the same figure the refund estimate and the server use.
    unitNet: Number(fromMinor(unitNetMinor(l))),
    total: Number(fromMinor(soldNetMinorOf(l))),
  };
}

/**
 * Send the return; if the backend says the SAME intent is still being processed (409 "in progress"),
 * wait and re-send the same intent: the backend then replays the first answer, so nothing is refunded twice.
 */
export async function sendReturn(send, { tries = 4, waitMs = 1200, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
  let last;
  for (let i = 0; i < tries; i += 1) {
    try {
      return await send();
    } catch (e) {
      last = e;
      if (!/in progress/i.test(String(e?.message ?? e))) throw e;
      await sleep(waitMs);
    }
  }
  throw last;
}
