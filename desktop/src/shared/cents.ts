/**
 * Decimal money text to integer cents (BigInt), exactly — never through a
 * float. Reports already did this locally; inventory valued stock with
 * `Number(cost) * quantity`, so the two screens could disagree by a
 * piastre on the same shelf. One implementation, used by both.
 *
 * Accepts the server's decimal strings ("450", "450.5", "450.55", with an
 * optional sign). Anything else is null — an unknown amount, which callers
 * must show as unknown, never as zero.
 */
export function decimalToCents(value: string | number | null | undefined): bigint | null {
  if (value === null || value === undefined) return null
  const text = String(value).trim()
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(text)
  if (!match) return null
  const fraction = match[3] ?? ''
  // More than two fraction digits: round half up on the third digit, the
  // same way a ledger posting would, instead of truncating silently.
  let cents = BigInt(match[2]!) * 100n + BigInt((fraction + '00').slice(0, 2))
  if (fraction.length > 2 && fraction[2]! >= '5') cents += 1n
  return match[1] === '-' ? -cents : cents
}
