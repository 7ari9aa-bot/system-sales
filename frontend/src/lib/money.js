/**
 * The one money parser (maintainer review MNT-03).
 *
 * There used to be two functions both named `moneyCents`: the orders one
 * returned a Number, rejected more than two decimals and silently read a
 * sub-cent amount as 0; the homepage one returned a BigInt and rounded
 * half away from zero. Same name, different type, different behaviour on
 * exactly the inputs money code must not guess about.
 *
 * Now the behaviour is defined once, here:
 * - Input is a Decimal string from the API (numbers are stringified).
 * - More than two decimals round half away from zero to cents — a
 *   sub-cent amount is small money, never zero money.
 * - Invalid / empty / null input is 0, never NaN.
 * - `moneyCents` returns a Number (orders/customers comparisons and sums);
 *   `moneyCentsExact` returns a BigInt (homepage exact display/sums).
 *   The name now says which type you get.
 *
 * Display formatting is deliberately not unified here yet: orders and
 * customers render through lib/regional `formatCurrency` (float, grouped),
 * the homepage through exact string grouping in
 * apparel/dashboard/homepage/format.js. Parsing — the part that decides
 * whether cash is still owed — is the same everywhere from now on.
 */

function parseCentsExact(value) {
  const text = String(value ?? "").trim();
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(text);
  if (!match) {
    // Non-plain-decimal input (e.g. "1e3" from a JSON number): fall back to
    // numeric rounding rather than inventing a second grammar; anything
    // non-finite is invalid money and reads as 0.
    const n = Number(value);
    return Number.isFinite(n) ? BigInt(Math.round(n * 100)) : 0n;
  }
  const [, sign, whole, frac = ""] = match;
  let cents = BigInt(whole) * 100n + BigInt((frac + "00").slice(0, 2) || "0");
  if (frac.length > 2 && frac[2] >= "5") cents += 1n;
  return sign === "-" ? -cents : cents;
}

/** Decimal string -> integer cents as BigInt, rounding half away from zero. */
export function moneyCentsExact(value) {
  return parseCentsExact(value);
}

/** Decimal string -> integer cents as Number. Invalid input is 0. */
export function moneyCents(value) {
  return Number(parseCentsExact(value));
}

/** BigInt cents -> the Decimal string form ("128399.90"). */
export function centsToMoneyExact(cents) {
  const negative = cents < 0n;
  const abs = negative ? -cents : cents;
  const whole = abs / 100n;
  const frac = String(abs % 100n).padStart(2, "0");
  return `${negative ? "-" : ""}${whole}.${frac}`;
}

/** Number cents -> the Decimal string the API expects. */
export function centsMoney(cents) {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(Math.trunc(cents));
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}
