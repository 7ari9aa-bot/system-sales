/**
 * One-transaction exchange: lines coming back + replacement lines + the price difference.
 *
 * The difference is real money. The server refuses a replacement that costs more unless the
 * request carries the tender that covers it, and refunds the difference across the original
 * tenders when the replacement costs less - so this file refuses the same things first, in Arabic,
 * before any request: no line, a method the till does not accept, a missing reference, an amount
 * that does not cover the difference, or a difference nobody settled.
 *
 * A till with `pos.take_payments` off moves no money at all (`record_only`): nothing is collected
 * and nothing is refunded, and the request says so by carrying no payments and no refund.
 */
import { fromMinor, toMinor } from "./money";
import { buildTender } from "./tenderPlan";
import { estimateRefundMinor, wireLine } from "./returnPlan";
import { fmtMoney, uiDir } from "@/cashier/lib/format";

/** difference = replacement total - estimated return value (cents). Replacement total is the backend quote. */
export function differenceMinor(saleDetail, returnLines, newTotal) {
  return toMinor(newTotal ?? "0") - estimateRefundMinor(saleDetail, returnLines);
}

export function settlementKind(diffMinor) {
  return diffMinor > 0 ? "pay" : diffMinor < 0 ? "refund" : "even";
}

/** What the cashier must do about the difference, in one line the screen can print. */
export function settlementPrompt(kind, diffMinor, { takePayments = false } = {}) {
  if (kind === "even") return "الاستبدال يجري من غير تحصيل ولا رد";
  if (!takePayments) return "أمين الصندوق لا يسجّل مدفوعات: يُسجَّل الفرق على الفاتورة فقط، ولا يُحصَّل ولا يُرد من هنا";
  return kind === "pay"
    ? `لازم تحصّل ${fromMinor(diffMinor)} من العميل قبل ما تتم الاستبدال`
    : `${fromMinor(-diffMinor)} ترجع للعميل على وسيلة الدفع الأصلية`;
}

/**
 * The request body. `differenceMinor` is the value the screen already showed; the tender lines are
 * only used when the customer owes money and the till records payments.
 */
export function exchangeRequest(
  saleDetail,
  returnLines,
  newLines,
  { restock, reason, rules = null, differenceMinor: diffMinor = null, tenderLines = [], refundMethod = null } = {},
) {
  const back = returnLines.filter((l) => l.returnQty > 0);
  if (!back.length) throw new Error("اختر صنفًا واحدًا على الأقل لإرجاعه");
  if (!newLines.length) throw new Error("اختر صنفًا بديلًا واحدًا على الأقل");
  const body = {
    orderId: saleDetail.order.id,
    returnLines: back.map((l) => wireLine(l, reason)),
    newLines: newLines.map((l) => ({ variant_id: l.variantId, quantity: l.qty })),
    ...(restock === undefined || restock === null ? {} : { restock: Boolean(restock) }),
  };

  // A till that takes no payments records the exchange and moves nothing.
  if (!rules?.take_payments) return body;

  const kind = settlementKind(Number(diffMinor) || 0);
  if (kind === "pay") {
    const plan = buildTender(rules, fromMinor(Number(diffMinor)), tenderLines);
    if (!plan.ok) throw new Error(plan.message);
    return { ...body, payments: plan.payload.payments };
  }
  if (kind === "refund") {
    // No method = the server gives it back across the tenders the sale actually collected.
    return { ...body, ...(refundMethod ? { refundMethod } : {}) };
  }
  return body;
}

/**
 * What the server says it did with the money, in the shop's words. The screen prints THIS, never a
 * difference it computed itself: only the server knows which tenders the original sale collected
 * and how much of each was still refundable.
 */
export function settlementSummary(result, lang) {
  const en = (lang ?? (uiDir() === "ltr" ? "en" : "ar")) === "en";
  const money = (v) => fmtMoney(Number(v) || 0);
  const amount = Number(result?.settled_amount ?? 0);
  const byMethod = result?.settled_by_method ?? {};
  const uncollected = Number(result?.uncollected ?? 0);
  const methods = Object.entries(byMethod)
    .map(([method, value]) => `${(en ? METHOD_LABEL_EN : METHOD_LABEL)[method] ?? method} ${value}`)
    .join(" · ");
  // A card reversal is promised at the counter and proven at the machine, and a cash-only shop
  // reverses it by hand. Neither is money returned yet, so neither may be announced as refunded.
  // Manual terminal rows are the same money as terminal_only; count once.
  const pending = (result?.awaiting_confirmation ?? [])
    .filter((row) => !row.manual)
    .reduce((sum, row) => sum + Number(row.amount ?? 0), 0);
  const manual = (result?.terminal_only ?? []).reduce(
    (sum, row) => sum + Number(row.amount ?? 0),
    0,
  );
  const parts = [];
  if (result?.settlement === "collected") {
    parts.push(en ? `Collected the difference: ${money(amount)}` : `اتحصّل فرق ${money(amount)}`);
  } else if (result?.settlement === "refunded") {
    // ``refunded`` from the server is money that already left the shop or was confirmed on the
    // machine; pending money is reported apart. Subtracting it a second time here turned
    // "50 cash back + 50 pending on the machine" into "0 refunded".
    const confirmed = Number(result?.refunded ?? amount);
    parts.push(en ? `Refunded the difference: ${money(confirmed)}` : `اترد فرق ${money(confirmed)}`);
    if (pending > 0) {
      parts.push(
        en
          ? `${money(pending)} of it still awaits terminal confirmation`
          : `منها ${money(pending)} لا تزال تنتظر تأكيد الماكينة`,
      );
    }
    if (manual > 0) {
      parts.push(
        en
          ? `${money(manual)} is refunded manually on the terminal and its reference recorded`
          : `${money(manual)} يترد يدويًا على الماكينة ويُسجَّل رقم المرجع`,
      );
    }
  } else if (result?.settlement === "exchange_only") {
    parts.push(en ? "Exchange with no difference" : "استبدال بدون فرق");
  } else if (result?.settlement === "record_only") {
    // The till records no payments, but the difference is not imaginary: it sits on the new
    // invoice. Naming the amount is the whole point of the confirmation.
    const gap = Number(result?.uncollected ?? 0);
    parts.push(
      gap > 0
        ? en
          ? `The difference is recorded on the invoice only (this till records no payments): ${money(gap)}`
          : `الفرق مسجّل على الفاتورة فقط (أمين الصندوق لا يسجّل مدفوعات): ${money(gap)}`
        : en
          ? "The difference is recorded on the invoice only (this till records no payments)"
          : "الفرق مسجّل على الفاتورة فقط (أمين الصندوق لا يسجّل مدفوعات)",
    );
  } else {
    parts.push(
      en
        ? "The difference is recorded on the invoice only (this till records no payments)"
        : "الفرق مسجّل على الفاتورة فقط (أمين الصندوق لا يسجّل مدفوعات)",
    );
  }
  if (methods) parts.push(methods);
  if (uncollected > 0 && result?.settlement !== "record_only") {
    parts.push(
      en
        ? `${money(uncollected)} of it was never collected, so it was not refunded`
        : `منها ${money(uncollected)} لم تُحصَّل أصلًا فلم تُرَد`,
    );
  }
  return parts.join(" — ");
}

const METHOD_LABEL = {
  cash: "نقدي",
  card: "بطاقة",
  transfer: "تحويل",
  bank_transfer: "تحويل بنكي",
  wallet: "محفظة",
  credit_gift: "رصيد المتجر/بطاقة هدية",
  manual: "حساب العميل",
};

const METHOD_LABEL_EN = {
  cash: "Cash",
  card: "Card",
  transfer: "Transfer",
  bank_transfer: "Bank transfer",
  wallet: "Wallet",
  credit_gift: "Store credit/gift card",
  manual: "Customer account",
};

/** Backend refusals in plain Arabic; anything unknown is passed through, never hidden. */
export function exchangeErrorMessage(err) {
  const m = String(err?.message ?? err ?? "");
  if (/exchanges ride the open drawer|session is closed/i.test(m)) return "الوردية مغلقة. افتح الوردية أولًا لتسجيل الاستبدال.";
  if (/insufficient|not enough stock|out of stock/i.test(m)) return "الكمية المطلوبة من الصنف البديل غير متوفرة في المخزون.";
  if (/collect the difference/i.test(m)) return "لازم تحصّل فرق السعر قبل إتمام الاستبدال.";
  if (/does not record payments/i.test(m)) return "أمين الصندوق لا يسجّل مدفوعات، فلا يمكن تحصيل أو رد فرق من هنا.";
  return m ? m : "تعذّر تنفيذ الاستبدال";
}

export { sendReturn as sendExchange } from "./returnPlan";
