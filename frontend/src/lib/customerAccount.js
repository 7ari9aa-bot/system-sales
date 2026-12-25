/**
 * Customer account (حساب العميل — دين/عربون): the pure rules behind the
 * dashboard screen, kept out of the page so they are testable without a DOM.
 *
 * Sign convention, the backend's one place (customer_accounts/rules.py) and
 * never flipped here: a POSITIVE balance is what the customer owes the shop
 * (دين عليه); a NEGATIVE balance is credit the shop holds for them (عربون له).
 *
 * Money is integer cents everywhere in this module. API amounts arrive as
 * Decimal strings; the screen never does float arithmetic on them.
 */

/** Entry kinds the ledger can hold, in the shopkeeper's words (i18n keys). */
export const ENTRY_LABEL_KEYS = {
  charge: "customerAccount.entry.charge",
  payment: "customerAccount.entry.payment",
  deposit: "customerAccount.entry.deposit",
  deposit_applied: "customerAccount.entry.depositApplied",
  adjustment: "customerAccount.entry.adjustment",
  reversal: "customerAccount.entry.reversal",
};

/** The posting kinds this screen offers. `charge` is the till's, not ours. */
export const POSTING_KINDS = ["payment", "deposit", "adjustment"];

/**
 * Decimal string (or a JSON number the API already rounded to 2dp) to cents.
 * Returns null for anything that is not an exact 2dp money value.
 */
export function toCents(value) {
  if (value === null || value === undefined) return null;
  const text = String(value).trim();
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(text);
  if (!match) return null;
  const cents = Number(match[2]) * 100 + Number((match[3] || "").padEnd(2, "0"));
  if (!Number.isSafeInteger(cents)) return null;
  return match[1] === "-" ? -cents : cents;
}

/** Cents back to the canonical money string the API expects ("250.00"). */
export function centsToMoney(cents) {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/**
 * What the shopkeeper typed, as cents. Arabic-Indic digits and the Arabic
 * decimal separator are accepted (٥٠٠٫٥٠ is 500.50); more than two decimal
 * places is refused rather than rounded — fractions of a piaster do not
 * exist in the ledger, and silently rounding a debt is how disputes start.
 * Returns { cents } or { error: "empty" | "invalid" }.
 */
export function parseAmountInput(raw) {
  const text = String(raw ?? "")
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
    .replace(/٫/g, ".")
    .replace(/,/g, "")
    .trim();
  if (!text) return { error: "empty" };
  const cents = toCents(text);
  if (cents === null) return { error: "invalid" };
  return { cents };
}

/**
 * A balance in the shopkeeper's words: who owes whom, and how much.
 * { kind: "owes" | "credit" | "settled", cents: absolute value }
 */
export function balanceWords(balanceCents) {
  if (balanceCents > 0) return { kind: "owes", cents: balanceCents };
  if (balanceCents < 0) return { kind: "credit", cents: -balanceCents };
  return { kind: "settled", cents: 0 };
}

/**
 * The signed effect one posting has on the balance, in cents.
 * Payment and deposit lower what the customer owes; an adjustment carries
 * its own direction (+ raises the debt, - lowers it).
 */
export function postingEffectCents(kind, amountCents, direction = "raise") {
  if (kind === "payment" || kind === "deposit") return -amountCents;
  if (kind === "adjustment") return direction === "lower" ? -amountCents : amountCents;
  return 0;
}

/**
 * Client-side refusal, mirroring the server's rules so the shopkeeper hears
 * it before the confirmation dialog, not after. The server still decides;
 * this only keeps an obviously impossible posting off the wire.
 * Returns an i18n key suffix under customerAccount.error.*, or null.
 */
export function validatePosting({ kind, amountCents, balanceCents, reason }) {
  if (amountCents === null || amountCents === undefined) return "amountRequired";
  if (amountCents <= 0) return "amountPositive";
  if (kind === "payment") {
    if (balanceCents <= 0) return "paymentNoDebt";
    if (amountCents > balanceCents) return "paymentExceedsDebt";
  }
  if (kind === "adjustment" && !String(reason ?? "").trim()) return "reasonRequired";
  return null;
}

/**
 * Who may do what, mirroring the backend permission names exactly:
 * taking a payment or a deposit is frontline work (`customers:write`);
 * opening credit, setting the limit and adjusting the balance change what
 * the shop is owed (`pos:override` — owner and manager, not the cashier).
 * Unknown access (still loading, or the read failed) FAILS CLOSED: money
 * and reminder controls stay hidden until the grant is actually known.
 * Offering them and relying on the server's 403 was the reminder
 * fail-open QA major — the button existed for staff who may not use it.
 */
export function mayTakeMoney(access) {
  if (!access || access.unknown) return false;
  return Boolean(access.permissions?.has?.("customers:write"));
}

export function mayManageAccount(access) {
  if (!access || access.unknown) return false;
  return Boolean(access.permissions?.has?.("pos:override"));
}
