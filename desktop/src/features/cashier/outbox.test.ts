import { describe, expect, it, vi } from 'vitest'

import { createNoopPlatform, HttpRequestError, type Platform } from '@/platform'
import { OutboxStore, type OutboxEntry } from './outbox'
import { buildLabels, buildReceipt } from './escpos'
import { formatShopCents, taxSplit } from './shopMoney'

function entryInput(key = 'key-1'): Omit<OutboxEntry, 'status' | 'attempts' | 'lastError'> {
  return {
    id: `id-${key}`,
    idempotencyKey: key,
    registerId: 'reg-1',
    tenantId: 't1',
    method: 'cash',
    lines: [{ variantId: 'v1', name: 'قميص', quantity: 2, unitPrice: '100.00' }],
    amount: '200.00',
    currency: 'EGP',
    createdAt: '2026-12-15T10:00:00Z',
  }
}

function platformWith(request: Platform['http']['request'], backing = new Map<string, string>()): Platform {
  return { ...createNoopPlatform({ storageBacking: backing }), http: { request } }
}

describe('OutboxStore', () => {
  it('persists a queued sale across a restart and dedupes by idempotency key', async () => {
    const backing = new Map<string, string>()
    const offline = platformWith(vi.fn().mockRejectedValue(new Error('network_down')), backing)
    const store = new OutboxStore(offline)
    await store.enqueue(entryInput())
    await store.enqueue(entryInput())
    expect(store.list()).toHaveLength(1)
    expect(store.list()[0]?.status).toBe('pending')

    const restarted = new OutboxStore(platformWith(vi.fn(), backing))
    const loaded = await restarted.load()
    expect(loaded).toHaveLength(1)
    expect(loaded[0]?.idempotencyKey).toBe('key-1')
  })

  it('sync confirms with the server receipt and removes the entry', async () => {
    const request = vi.fn().mockResolvedValue({ receipt_number: 'REC-1' })
    const store = new OutboxStore(platformWith(request))
    await store.enqueue(entryInput())
    const confirmed = await store.sync()
    expect(confirmed[0]?.receiptNumber).toBe('REC-1')
    expect(store.list()).toHaveLength(0)
    expect(request).toHaveBeenCalledWith(
      'pos/registers/reg-1/sales',
      expect.objectContaining({ headers: { 'Idempotency-Key': 'key-1' } }),
    )
  })

  it('a definitive server refusal becomes a visible conflict, never a drop', async () => {
    const request = vi
      .fn()
      .mockRejectedValue(new HttpRequestError(409, JSON.stringify({ detail: 'insufficient stock' })))
    const store = new OutboxStore(platformWith(request))
    await store.enqueue(entryInput())
    await store.sync()
    expect(store.list()[0]?.status).toBe('conflict')
    expect(store.list()[0]?.lastError).toContain('insufficient stock')
    await store.discard('id-key-1')
    expect(store.list()).toHaveLength(0)
  })

  it('transport failure marks failed and stops; pending sales cannot be discarded', async () => {
    const store = new OutboxStore(platformWith(vi.fn().mockRejectedValue(new Error('network_down'))))
    await store.enqueue(entryInput())
    await expect(store.discard('id-key-1')).rejects.toThrow('outbox_entry_not_discardable')
    await store.sync()
    expect(store.list()[0]?.status).toBe('failed')
    expect(store.list()[0]?.attempts).toBe(1)
  })

  it('a corrupt document is an error, not an empty queue', async () => {
    const backing = new Map([['outbox.json', '{broken']])
    const store = new OutboxStore(platformWith(vi.fn(), backing))
    await expect(store.load()).rejects.toThrow('outbox_document_corrupt')
  })

  it('demotes a crashed syncing entry back to pending on load', async () => {
    const backing = new Map<string, string>()
    const store = new OutboxStore(platformWith(vi.fn(), backing))
    await store.enqueue(entryInput())
    const doc = JSON.parse(backing.get('outbox.json') ?? '{}') as { entries: OutboxEntry[] }
    doc.entries[0] = { ...doc.entries[0]!, status: 'syncing' }
    backing.set('outbox.json', JSON.stringify(doc))
    const restarted = new OutboxStore(platformWith(vi.fn(), backing))
    expect((await restarted.load())[0]?.status).toBe('pending')
  })
})

describe('escpos builders', () => {
  it('queued receipt carries no invented receipt number', () => {
    const bytes = buildReceipt({
      storeName: 'متجر',
      receiptNumber: null,
      queued: true,
      cashierName: 'أحمد',
      methodLabel: 'نقدي',
      lines: [{ name: 'قميص', quantity: 1, unitPrice: '100.00' }],
      total: '100.00',
      currency: 'EGP',
      tax: null,
    })
    const text = new TextDecoder().decode(bytes)
    expect(text).toContain('OFFLINE - QUEUED')
    expect(text).not.toContain('Receipt:')
    expect(bytes[0]).toBe(0x1b)
  })

  it('labels print exactly the requested copies with a CODE128 symbol', () => {
    const bytes = buildLabels({
      name: 'قميص', sku: 'SH-1', barcode: '628100100101', price: '185.00', currency: 'EGP', copies: 3,
    })
    const text = new TextDecoder().decode(bytes)
    expect(text.split('628100100101').length - 1).toBe(3)
    expect(() => buildLabels({ name: 'x', sku: '', barcode: '1', price: '1', currency: null, copies: 0 })).toThrow()
    expect(() => buildLabels({ name: 'x', sku: '', barcode: '', price: '1', currency: null, copies: 1 })).toThrow()
  })
})

describe('shop money', () => {
  it('tax split follows the shop rate, not a hardwired 15%', () => {
    const eg = taxSplit(11400n, { currency: 'EGP', taxRatePercent: '14', pricesIncludeTax: true })
    expect(eg?.taxCents).toBe(1400n)
    expect(taxSplit(10000n, { currency: null, taxRatePercent: null, pricesIncludeTax: null })).toBeNull()
  })

  it('unknown currency formats as a bare amount, never SAR', () => {
    expect(formatShopCents(12345n, { currency: null, taxRatePercent: null, pricesIncludeTax: null })).toBe('123.45')
    expect(formatShopCents(12345n, { currency: 'EGP', taxRatePercent: null, pricesIncludeTax: null })).not.toContain('ر.س')
  })
})
