import { HttpRequestError, type Platform } from '@/platform'

/**
 * The offline outbox: sales taken while the server is unreachable, kept in a
 * durable local document until the server confirms them.
 *
 * Honesty rules this module exists to keep:
 * - A queued sale is NOT a saved sale. It has no receipt number, and the UI
 *   must say "معلّقة — لم تصل الخادم بعد" until sync returns one.
 * - Every entry carries the idempotency key it was first attempted with, so
 *   a retry after a lost response replays on the server instead of
 *   double-selling (the sales endpoint honours Idempotency-Key).
 * - Negative stock is never created locally or asked of the server: the
 *   ledger invariant is on-hand >= 0 (there is deliberately no
 *   allow-negative switch). If the shelf emptied while the till was offline,
 *   the server refuses at sync time and the entry lands in `conflict`,
 *   visible, for a human to resolve — it is never dropped silently and
 *   never force-posted.
 * - States are explicit and persisted: pending -> syncing -> (removed on
 *   server receipt) | failed (retryable transport) | conflict (definitive
 *   server refusal). A crash mid-sync leaves `syncing` on disk; on load it
 *   is demoted to `pending`, because the idempotency key makes the replay
 *   safe either way.
 */

export type OutboxStatus = 'pending' | 'syncing' | 'failed' | 'conflict'

export interface OutboxSaleLine {
  readonly variantId: string
  readonly name: string
  readonly quantity: number
  readonly unitPrice: string
}

export interface OutboxEntry {
  readonly id: string
  readonly idempotencyKey: string
  readonly registerId: string
  readonly tenantId: string
  readonly method: 'cash' | 'card'
  readonly lines: readonly OutboxSaleLine[]
  /** Amount the customer handed over, decimal string in the shop currency. */
  readonly amount: string
  readonly currency: string | null
  readonly createdAt: string
  readonly status: OutboxStatus
  readonly attempts: number
  readonly lastError: string | null
  /** Server receipt once synced; the entry is then removed, this is for the caller. */
  readonly receiptNumber?: string
}

const DOCUMENT = 'outbox.json'
const VERSION = 1

interface OutboxDocument {
  readonly version: number
  readonly entries: OutboxEntry[]
}

function isEntry(value: unknown): value is OutboxEntry {
  if (!value || typeof value !== 'object') return false
  const e = value as Record<string, unknown>
  return (
    typeof e['id'] === 'string' &&
    typeof e['idempotencyKey'] === 'string' &&
    typeof e['registerId'] === 'string' &&
    Array.isArray(e['lines']) &&
    typeof e['amount'] === 'string' &&
    typeof e['createdAt'] === 'string'
  )
}

export class OutboxStore {
  private entries: OutboxEntry[] = []
  private loaded = false
  private syncing = false
  private listeners = new Set<(entries: readonly OutboxEntry[]) => void>()

  constructor(private readonly platform: Platform) {}

  subscribe(listener: (entries: readonly OutboxEntry[]) => void): () => void {
    this.listeners.add(listener)
    listener(this.entries)
    return () => this.listeners.delete(listener)
  }

  list(): readonly OutboxEntry[] {
    return this.entries
  }

  /** Load from disk. A corrupt document is an error, never an empty queue:
   *  silently "losing" queued sales is exactly the failure this prevents. */
  async load(): Promise<readonly OutboxEntry[]> {
    const raw = await this.platform.storage.read(DOCUMENT)
    if (raw === null || raw.trim() === '') {
      this.entries = []
    } else {
      let parsed: unknown
      try {
        parsed = JSON.parse(raw)
      } catch {
        throw new Error('outbox_document_corrupt')
      }
      const doc = parsed as Partial<OutboxDocument>
      if (doc.version !== VERSION || !Array.isArray(doc.entries) || !doc.entries.every(isEntry)) {
        throw new Error('outbox_document_corrupt')
      }
      // A previous process died mid-sync: demote to pending and replay —
      // the idempotency key makes that safe whether or not it landed.
      this.entries = doc.entries.map((e) =>
        e.status === 'syncing' ? { ...e, status: 'pending' as const } : e,
      )
    }
    this.loaded = true
    this.emit()
    return this.entries
  }

  private emit(): void {
    for (const listener of this.listeners) listener(this.entries)
  }

  private async persist(): Promise<void> {
    const doc: OutboxDocument = { version: VERSION, entries: this.entries }
    await this.platform.storage.write(DOCUMENT, JSON.stringify(doc))
    this.emit()
  }

  private async replace(entry: OutboxEntry): Promise<void> {
    this.entries = this.entries.map((e) => (e.id === entry.id ? entry : e))
    await this.persist()
  }

  /** Queue a sale that could not reach the server. Persisted before it is
   *  reported queued: if the write fails, this throws and the caller keeps
   *  the cart — the sale exists nowhere, and the UI must say so. */
  async enqueue(input: Omit<OutboxEntry, 'status' | 'attempts' | 'lastError'>): Promise<OutboxEntry> {
    if (!this.loaded) await this.load()
    const existing = this.entries.find((e) => e.idempotencyKey === input.idempotencyKey)
    if (existing) return existing
    const entry: OutboxEntry = { ...input, status: 'pending', attempts: 0, lastError: null }
    this.entries = [...this.entries, entry]
    await this.persist()
    return entry
  }

  /** Drop an entry a human resolved by hand (conflict/failed only — a
   *  pending sale is money the till took; it is never deleted from here). */
  async discard(id: string): Promise<void> {
    const entry = this.entries.find((e) => e.id === id)
    if (!entry) return
    if (entry.status === 'pending' || entry.status === 'syncing') {
      throw new Error('outbox_entry_not_discardable')
    }
    this.entries = this.entries.filter((e) => e.id !== id)
    await this.persist()
  }

  /**
   * Replay queued sales in order. Returns the entries the server confirmed
   * (with receipt numbers) so the UI can announce them. Transport failures
   * stop the run (still offline — later entries would fail the same way);
   * definitive refusals (4xx other than 401/408/429) become `conflict` and
   * the run continues past them.
   */
  async sync(): Promise<OutboxEntry[]> {
    if (!this.loaded) await this.load()
    if (this.syncing) return []
    this.syncing = true
    const confirmed: OutboxEntry[] = []
    try {
      for (const queued of [...this.entries]) {
        if (queued.status === 'conflict') continue
        const entry: OutboxEntry = {
          ...queued,
          status: 'syncing',
          attempts: queued.attempts + 1,
        }
        await this.replace(entry)
        try {
          const res = await this.platform.http.request<{ receipt_number?: string }>(
            `pos/registers/${entry.registerId}/sales`,
            {
              method: 'POST',
              headers: { 'Idempotency-Key': entry.idempotencyKey },
              body: {
                items: entry.lines.map((l) => ({ variant_id: l.variantId, quantity: l.quantity })),
                payments: [{ method: entry.method, amount: entry.amount }],
              },
            },
          )
          if (!res?.receipt_number) throw new Error('sale_response_missing_receipt_number')
          this.entries = this.entries.filter((e) => e.id !== entry.id)
          await this.persist()
          confirmed.push({ ...entry, receiptNumber: res.receipt_number })
        } catch (err) {
          if (err instanceof HttpRequestError && isDefinitiveRefusal(err.status)) {
            await this.replace({
              ...entry,
              status: 'conflict',
              lastError: serverRefusalText(err),
            })
            continue
          }
          await this.replace({
            ...entry,
            status: 'failed',
            lastError: err instanceof Error ? err.message : String(err),
          })
          break
        }
      }
    } finally {
      this.syncing = false
    }
    return confirmed
  }
}

function isDefinitiveRefusal(status: number): boolean {
  // 401 = session gone (re-login, then retry), 408/429 = try again later.
  // Everything else 4xx is the server looking at this exact sale and
  // refusing it — insufficient stock above all. 5xx is retryable.
  return status >= 400 && status < 500 && status !== 401 && status !== 408 && status !== 429
}

function serverRefusalText(err: HttpRequestError): string {
  try {
    const parsed = JSON.parse(err.body) as { detail?: unknown }
    if (typeof parsed.detail === 'string' && parsed.detail.trim()) return parsed.detail
    if (Array.isArray(parsed.detail)) {
      const messages = parsed.detail
        .map((d) => (d && typeof d === 'object' ? (d as { msg?: unknown }).msg : null))
        .filter((m): m is string => typeof m === 'string')
      if (messages.length > 0) return messages.join('؛ ')
    }
  } catch {
    // fall through to the raw body below
  }
  return err.body.trim() || `HTTP ${err.status}`
}

export const OUTBOX_STATUS_AR: Record<OutboxStatus, string> = {
  pending: 'معلّقة — لم تصل الخادم بعد',
  syncing: 'جارٍ المزامنة…',
  failed: 'فشلت المزامنة — ستُعاد المحاولة',
  conflict: 'تعارض — رفضها الخادم وتحتاج مراجعة',
}
