import type { Platform } from '@/platform'

/**
 * Held carts, durably: a cart the cashier parked for a customer who went
 * back to the rail must survive a tab switch, a restart, and a power cut —
 * the same durability the offline outbox already has. They used to live in
 * page state, so switching to the inbox silently deleted a customer's
 * half-built sale.
 *
 * Stored in the allowlisted local document `held-carts.json`. Prices are
 * the catalog prices at hold time, kept as decimal text; on resume the
 * cart is rebuilt from them and the server still prices the sale.
 */

export const HELD_CARTS_DOCUMENT = 'held-carts.json'

export interface HeldCartLine {
  readonly variantId: string
  readonly name: string
  readonly sku: string
  readonly barcode: string
  readonly price: string
  readonly category: string
  readonly quantity: number
}

export interface HeldCartRecord {
  readonly id: string
  readonly note: string
  readonly heldAt: string
  readonly lines: readonly HeldCartLine[]
}

function isLine(value: unknown): value is HeldCartLine {
  if (!value || typeof value !== 'object') return false
  const line = value as Record<string, unknown>
  return (
    typeof line['variantId'] === 'string' &&
    typeof line['name'] === 'string' &&
    typeof line['price'] === 'string' &&
    typeof line['quantity'] === 'number' &&
    line['quantity'] > 0
  )
}

function isRecord(value: unknown): value is HeldCartRecord {
  if (!value || typeof value !== 'object') return false
  const record = value as Record<string, unknown>
  return (
    typeof record['id'] === 'string' &&
    typeof record['note'] === 'string' &&
    typeof record['heldAt'] === 'string' &&
    Array.isArray(record['lines']) &&
    record['lines'].length > 0 &&
    record['lines'].every(isLine)
  )
}

export function parseHeldCarts(raw: string | null): HeldCartRecord[] {
  if (!raw) return []
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return []
    const carts = (parsed as { carts?: unknown }).carts
    return Array.isArray(carts) ? carts.filter(isRecord) : []
  } catch {
    return []
  }
}

export async function loadHeldCarts(platform: Platform): Promise<HeldCartRecord[]> {
  return parseHeldCarts(await platform.storage.read(HELD_CARTS_DOCUMENT))
}

export async function saveHeldCarts(
  platform: Platform,
  carts: readonly HeldCartRecord[],
): Promise<void> {
  await platform.storage.write(
    HELD_CARTS_DOCUMENT,
    JSON.stringify({ version: 1, carts }),
  )
}
