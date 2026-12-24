import { useOptionalLang, useOptionalT } from "@/lib/i18n";
import { PAYMENT_LABEL, RECEIPT_LABEL, RETURN_STATUS_LABEL, SETTLEMENT_LABEL } from "@/cashier/api/purchasingAdapter";

// Warm, non-white surfaces sized by task (HAMED): the table/lines are the
// big surface; summary, side columns and money are small warm strips.
// Token classes only — no fixed light hex, so dark mode follows.
export const CARD = "rounded-lg border border-border bg-surface-subtle";
export const CARD_SOFT = "rounded-lg border border-border bg-surface";
export const STRIP = "rounded-lg border border-border bg-muted/60";
export const ERROR_ALERT =
  "rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs font-semibold text-destructive";
export const WARN_ALERT =
  "rounded-md border border-warning/50 bg-warning-soft px-3 py-2 text-xs font-semibold text-foreground";

const TONE = {
  done: "bg-success-soft text-success border-success/40",
  progress: "bg-accent-soft text-foreground border-border",
  waiting: "bg-warning-soft text-foreground border-warning/50",
  cancelled: "bg-muted text-muted-foreground border-border",
};
export const RECEIPT_TONE = {
  received: TONE.done,
  closed_short: TONE.progress,
  partially_received: TONE.progress,
  approved: TONE.waiting,
  sent: TONE.waiting,
  draft: TONE.waiting,
  cancelled: TONE.cancelled,
};
export const PAYMENT_TONE = { paid: TONE.done, partial: TONE.progress, unpaid: TONE.waiting };

export function Pill({ tone, children }) {
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-semibold ${tone ?? TONE.cancelled}`}>
      {children}
    </span>
  );
}

/** Receipt/payment state labels in the active language (never raw keys). */
export function useStateLabels() {
  const t = useOptionalT();
  return {
    receipt: (state) => t(`pur.receipt.${state}`, RECEIPT_LABEL[state] ?? state ?? "—"),
    payment: (state) => t(`pur.payment.${state}`, PAYMENT_LABEL[state] ?? state ?? "—"),
    returnStatus: (state) => t(`pur.return.${state}`, RETURN_STATUS_LABEL[state] ?? state ?? "—"),
    settlement: (state) => t(`pur.settlement.${state}`, SETTLEMENT_LABEL[state] ?? state ?? "—"),
  };
}

export const useDir = () => (useOptionalLang() === "ar" ? "rtl" : "ltr");

/** Small money block: label + value; `big` is the one actionable number. */
export function MoneyBlock({ label, value, big = false, tone = "" }) {
  return (
    <div className={`${big ? "bg-primary-soft" : "bg-surface"} rounded-lg border border-border px-3 py-2`}>
      <p className="text-[11px] text-muted-foreground">{label}</p>
      <p className={`num font-heading font-bold ${big ? "text-xl" : "text-base"} ${tone}`}>{value}</p>
    </div>
  );
}

const METHOD_KEYS = {
  cash: ["pur.methodCash", "نقدي"], card: ["pur.methodCard", "بطاقة"],
  wallet: ["pur.methodWallet", "محفظة إلكترونية"], bank_transfer: ["pur.methodBank", "تحويل بنكي"],
  cheque: ["pur.methodCheque", "شيك آجل"],
};
export const methodLabel = (t, method) => {
  const [key, fallback] = METHOD_KEYS[method] ?? [null, method ?? "—"];
  return key ? t(key, fallback) : fallback;
};
