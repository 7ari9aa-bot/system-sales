import { describe, expect, it } from 'vitest'

import { decimalToCents } from './cents'
import { parseCsvRows } from './csv'
import { activityLabel, permissionLabel } from './labels'
import { parseWorkstationPrefs } from './workstationPrefs'
import { parseHeldCarts } from '@/features/cashier/heldCarts'

describe('decimalToCents is exact, never a float', () => {
  it('parses server decimal text to integer cents', () => {
    expect(decimalToCents('450')).toBe(45000n)
    expect(decimalToCents('450.5')).toBe(45050n)
    expect(decimalToCents('450.55')).toBe(45055n)
    expect(decimalToCents('-12.30')).toBe(-1230n)
    expect(decimalToCents('0.005')).toBe(1n)
  })

  it('reads unknown amounts as unknown, not zero', () => {
    expect(decimalToCents(null)).toBeNull()
    expect(decimalToCents(undefined)).toBeNull()
    expect(decimalToCents('')).toBeNull()
    expect(decimalToCents('abc')).toBeNull()
  })
})

describe('parseCsvRows reads real CSV', () => {
  it('keeps quoted commas, escaped quotes, CRLF, and BOM intact', () => {
    const rows = parseCsvRows(
      '﻿المنتج,السعر\r\n"كاب، أسود",150\r\n"وشاح ""صوف""",220\r\n',
    )
    expect(rows).toEqual([
      ['المنتج', 'السعر'],
      ['كاب، أسود', '150'],
      ['وشاح "صوف"', '220'],
    ])
  })

  it('keeps a newline inside quotes inside its cell', () => {
    expect(parseCsvRows('a,b\n"x\ny",2')).toEqual([
      ['a', 'b'],
      ['x\ny', '2'],
    ])
  })
})

describe('formal-Arabic labels for server codes', () => {
  it('names real permission codes and leaves unknown ones visible', () => {
    expect(permissionLabel('inventory:read')).toBe('قراءة المخزون')
    expect(permissionLabel('settings:write')).toBe('تعديل الإعدادات')
    expect(permissionLabel('purchasing:read')).toBe('قراءة المشتريات والموردون')
    expect(permissionLabel('future:thing')).toBe('future:thing')
  })

  it('names the activity kinds the server emits', () => {
    expect(activityLabel('exchange')).toBe('استبدال')
    expect(activityLabel('supplier_payment')).toBe('دفعة لمورد')
    expect(activityLabel('mystery')).toBe('mystery')
  })
})

describe('durable documents parse defensively', () => {
  it('workstation prefs keep only known string fields', () => {
    expect(parseWorkstationPrefs('{"lastTab":"inbox","printerName":"EPSON","x":1}')).toEqual({
      lastTab: 'inbox',
      printerName: 'EPSON',
    })
    expect(parseWorkstationPrefs('not json')).toEqual({})
    expect(parseWorkstationPrefs(null)).toEqual({})
  })

  it('held carts drop malformed records instead of crashing the till', () => {
    const raw = JSON.stringify({
      version: 1,
      carts: [
        {
          id: 'h1',
          note: 'عميل',
          heldAt: '2026-12-16T10:00:00Z',
          lines: [
            {
              variantId: 'v1',
              name: 'تيشيرت',
              sku: 'T1',
              barcode: '',
              price: '450.00',
              category: 'ملابس',
              quantity: 2,
            },
          ],
        },
        { id: 'bad', lines: [] },
        'garbage',
      ],
    })
    const carts = parseHeldCarts(raw)
    expect(carts).toHaveLength(1)
    expect(carts[0]?.id).toBe('h1')
    expect(parseHeldCarts(null)).toEqual([])
  })
})
