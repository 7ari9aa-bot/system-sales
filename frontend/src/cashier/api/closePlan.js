/**
 * How a shift is closed, built to the rules the server enforces (pos/service.py::close_session and
 * pos/tender.py::check_close_variance). The server decides; this only keeps an obviously wrong close
 * from being sent and tells the cashier what is still missing.
 *
 *  - A till that does not take payments has no drawer: nothing is counted and nothing is sent.
 *  - A till that does needs the counted cash. The gap is counted minus expected, in whole cents.
 *  - A gap needs its reason when the owner requires one (`pos.variance_reason_required`).
 *  - A gap above the owner's limit needs a manager; a limit of 0 means no limit.
 *
 * Money is compared in integer cents, never as floats.
 */
import { fromMinor, isWireMoney, toMinor, toWire } from "./money";

const REASON_MAX = 500;

/** True when this till counts a drawer at close. */
export const countsDrawer = (rules) => Boolean(rules?.take_payments);

const ARABIC_INDIC = "٠١٢٣٤٥٦٧٨٩";
const EXTENDED_INDIC = "۰۱۲۳۴۵۶۷۸۹";

/**
 * The cash a cashier typed, as plain decimal text, or null when it cannot be read with certainty.
 * Read as typed: Arabic-Indic digits (٥٠٠), the Arabic decimal point (٫), a decimal comma (500,5)
 * and thousands separators (1,000 / ٣٬٥٠٠ / 1 000). A comma or space is a thousands separator only
 * when exactly three digits follow it; "1,00,0" or "1.000,5" are ambiguous, so they are refused
 * rather than guessed, because a guessed count is a made-up cash difference. Zero is a valid count.
 */
export function readCountedCash(raw) {
  if (raw === null || raw === undefined) return null;
  let t = String(raw)
    .trim()
    .replace(/[٠-٩]/g, (d) => String(ARABIC_INDIC.indexOf(d)))
    .replace(/[۰-۹]/g, (d) => String(EXTENDED_INDIC.indexOf(d)))
    .replace(/٫/g, ".");
  if (!t) return null;
  if (/[٬،, \u00a0\u202f]/.test(t)) {
    // groups of exactly three digits after a leading 1-3 digit group: thousands separators
    const m = /^([1-9]\d{0,2})((?:[٬،, \u00a0\u202f]\d{3})+)(\.\d+)?$/.exec(t);
    if (m) {
      t = m[1] + m[2].replace(/[^\d]/g, "") + (m[3] ?? "");
    } else if (!t.includes(".") && /^\d+,\d{1,2}$/.test(t)) {
      t = t.replace(",", ".");
    } else {
      return null;
    }
  }
  return /^\d+(\.\d+)?$/.test(t) ? t : null;
}

/** counted - expected, in cents, or null while either is unknown or the count is not a valid amount. */
export function gapMinor(counted, expected) {
  if (counted === "" || counted == null || expected == null) return null;
  try {
    const typed = readCountedCash(counted);
    if (typed === null) return null;
    const c = toMinor(typed);
    if (c < 0) return null;
    return c - toMinor(expected);
  } catch {
    return null;
  }
}

/** What the screen still needs from the cashier before the close can be sent. Empty list = ready. */
export function closeProblems({ rules, counted, expected, reason, reasonRequired = true, threshold = 0, canApprove = false, blind = false }) {
  if (!countsDrawer(rules)) return [];
  const problems = [];
  const gap = gapMinor(counted, expected);
  if (counted === "" || counted == null) return ["count"];
  // Blind count: the server withheld the expected figure on purpose, so there is no
  // gap to pre-check — a readable count is ready to send and the server judges it.
  if (blind) return readCountedCash(counted) === null ? ["count"] : problems;
  if (gap === null) return ["count"];
  if (gap === 0) return problems;
  const text = String(reason ?? "").trim();
  if (reasonRequired && !text) problems.push("reason");
  if (text.length > REASON_MAX) problems.push("reason_too_long");
  const limit = threshold > 0 ? toMinor(String(threshold)) : 0;
  if (limit > 0 && Math.abs(gap) > limit && !canApprove) problems.push("approval");
  return problems;
}

/** The body of the close request: nothing for a till with no drawer, otherwise the count and the reason (if any gap). */
/**
 * The payment methods that must be counted at close: every non-cash method the shift collected
 * something on. A record-only till has no drawer, so only the methods it actually sold on.
 */
export function methodsToCount(byMethod) {
  return Object.entries(byMethod ?? {})
    // Blind preview: amount is null and the server only names methods with a
    // non-zero net, so a named method is a method to count.
    .filter(([method, amount]) => method !== "cash" && (amount === null || (Number(amount) || 0) !== 0))
    .map(([method]) => method);
}

/** One method's gap (counted - expected) in cents, or null when the count cannot be read. */
export function methodGapMinor(countedText, expected) {
  const counted = readCountedCash(countedText);
  if (counted === null) return null;
  return toMinor(counted) - toMinor(String(expected ?? "0"));
}

/**
 * What still stops a per-method close, in words the closer can act on: a required method with no
 * count, or a count that cannot be read. Empty when nothing is missing.
 */
export function methodProblems({ byMethod, countedMethods = {}, settle = false }) {
  const problems = [];
  const required = settle ? methodsToCount(byMethod) : [];
  for (const method of required) {
    const raw = countedMethods[method];
    if (raw === undefined || String(raw).trim() === "") {
      const expected = byMethod[method];
      problems.push(
        expected == null
          ? `عُدّ ${METHOD_LABEL[method] ?? method}`
          : `عُدّ ${METHOD_LABEL[method] ?? method}: المتوقع ${fromMinor(toMinor(String(expected)))}`,
      );
      continue;
    }
    if (readCountedCash(raw) === null) problems.push(`مبلغ ${METHOD_LABEL[method] ?? method} غير صالح`);
  }
  for (const [method, raw] of Object.entries(countedMethods ?? {})) {
    if (String(raw ?? "").trim() !== "" && readCountedCash(raw) === null) {
      problems.push(`مبلغ ${METHOD_LABEL[method] ?? method} غير صالح`);
    }
  }
  return [...new Set(problems)];
}

const METHOD_LABEL = { cash: "النقدية", card: "البطاقة", wallet: "المحفظة", transfer: "التحويل" };

/** The wire body of a close, per-method counts included. Only what was actually counted is sent. */
export function closeBody({
  rules,
  counted,
  expected,
  reason,
  countedMethods = {},
  settle = false,
  denominations = undefined,
  nextFloat = "",
  depositDestination = "",
}) {
  if (!countsDrawer(rules)) return undefined;
  const body = { counted_cash: toWire(readCountedCash(counted) ?? String(counted)) };
  if (denominations) body.denominations = denominations;
  // Close-out allocation: float left in the drawer; the server derives the
  // removed amount (counted - float) and refuses unallocated cash.
  const floatText = readCountedCash(nextFloat);
  if (floatText !== null && String(nextFloat).trim() !== "") {
    body.next_float = toWire(floatText);
    if (depositDestination) body.deposit_destination = depositDestination;
  }
  const gap = gapMinor(counted, expected);
  const text = String(reason ?? "").trim();
  if (gap !== 0 && text) body.variance_reason = text;
  const wire = {};
  for (const [method, raw] of Object.entries(countedMethods ?? {})) {
    if (String(raw ?? "").trim() === "") continue;
    const value = readCountedCash(raw);
    if (value === null) continue;
    wire[method] = toWire(value);
  }
  if (settle || Object.keys(wire).length) body.counted_methods = wire;
  return body;
}

/** Signed gap as text for the screen ("-20.00" short, "5.00" over) or null. */
export function gapText(counted, expected) {
  const g = gapMinor(counted, expected);
  return g === null ? null : fromMinor(g);
}

export { isWireMoney };
