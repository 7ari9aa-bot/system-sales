/**
 * ESC/POS byte builders for the receipt printer and the label printer.
 *
 * These produce the exact bytes the native RAW spool path sends. Text is
 * encoded as UTF-8; Arabic shaping on thermal printers is a printer
 * codepage/firmware matter, so amounts, codes and the receipt number — the
 * parts that must be machine-true — are ASCII, and the barcode is a real
 * CODE128 symbol (GS k), not printed digits pretending to scan.
 */

const ESC = 0x1b
const GS = 0x1d
const LF = 0x0a

class Bytes {
  private chunks: number[] = []
  private encoder = new TextEncoder()

  raw(...bytes: number[]): this {
    this.chunks.push(...bytes)
    return this
  }

  text(value: string): this {
    for (const b of this.encoder.encode(value)) this.chunks.push(b)
    return this
  }

  line(value = ''): this {
    return this.text(value).raw(LF)
  }

  build(): Uint8Array {
    return Uint8Array.from(this.chunks)
  }
}

function init(b: Bytes): Bytes {
  return b.raw(ESC, 0x40) // ESC @ initialize
}

function align(b: Bytes, mode: 0 | 1 | 2): Bytes {
  return b.raw(ESC, 0x61, mode) // ESC a n
}

function bold(b: Bytes, on: boolean): Bytes {
  return b.raw(ESC, 0x45, on ? 1 : 0) // ESC E n
}

function cut(b: Bytes): Bytes {
  return b.raw(LF, LF, GS, 0x56, 0x00) // feed + GS V full cut
}

/** CODE128 with HRI digits below. Rejects anything CODE128 cannot carry. */
function barcode128(b: Bytes, value: string): Bytes {
  const code = value.trim()
  if (!code || code.length > 48 || ![...code].every((c) => c.charCodeAt(0) >= 32 && c.charCodeAt(0) < 127)) {
    throw new Error('barcode_not_code128_encodable')
  }
  const data = new TextEncoder().encode(`{B${code}`)
  return b
    .raw(GS, 0x68, 80) // GS h barcode height
    .raw(GS, 0x77, 2) // GS w module width
    .raw(GS, 0x48, 2) // GS H HRI below
    .raw(GS, 0x6b, 73, data.length) // GS k CODE128
    .raw(...data)
    .raw(LF)
}

export interface ReceiptPrint {
  readonly storeName: string
  /** Server receipt number, or null for a queued offline sale. A queued
   *  receipt must never carry an invented number. */
  readonly receiptNumber: string | null
  readonly queued: boolean
  readonly cashierName: string
  readonly methodLabel: string
  readonly lines: readonly { name: string; quantity: number; unitPrice: string }[]
  readonly total: string
  readonly currency: string | null
  /** Null when the shop's tax settings are unknown — no invented split. */
  readonly tax: { ratePercent: string; amount: string; included: boolean } | null
}

export function buildReceipt(print: ReceiptPrint): Uint8Array {
  const money = (v: string): string => (print.currency ? `${v} ${print.currency}` : v)
  const b = init(new Bytes())
  align(b, 1)
  bold(b, true).line(print.storeName).line('FIHRIST')
  bold(b, false)
  if (print.queued) {
    bold(b, true).line('OFFLINE - QUEUED, NOT YET ON SERVER')
    bold(b, false).line('No receipt number until sync confirms')
  } else if (print.receiptNumber) {
    b.line(`Receipt: ${print.receiptNumber}`)
  }
  if (print.cashierName) b.line(`Cashier: ${print.cashierName}`)
  b.line(`Method: ${print.methodLabel}`)
  align(b, 0).line('--------------------------------')
  for (const line of print.lines) {
    b.line(line.name)
    b.line(`  ${line.quantity} x ${money(line.unitPrice)}`)
  }
  b.line('--------------------------------')
  if (print.tax) {
    b.line(
      `VAT ${print.tax.ratePercent}%${print.tax.included ? ' (included)' : ''}: ${money(print.tax.amount)}`,
    )
  }
  bold(b, true).line(`Total: ${money(print.total)}`)
  bold(b, false)
  align(b, 1).line('Thank you')
  if (!print.queued && print.receiptNumber) barcode128(b, print.receiptNumber)
  return cut(b).build()
}

export interface LabelPrint {
  readonly name: string
  readonly sku: string
  readonly barcode: string
  readonly price: string
  readonly currency: string | null
  readonly copies: number
}

/** One job, exactly `copies` labels. The count is validated here so a typo
 *  in the UI can never spool five hundred labels or zero. */
export function buildLabels(print: LabelPrint): Uint8Array {
  if (!Number.isInteger(print.copies) || print.copies < 1 || print.copies > 500) {
    throw new Error('label_copies_out_of_range')
  }
  if (!print.barcode.trim()) throw new Error('label_barcode_missing')
  const b = init(new Bytes())
  for (let i = 0; i < print.copies; i += 1) {
    align(b, 1)
    bold(b, true).line(print.name)
    bold(b, false)
    if (print.sku) b.line(print.sku)
    bold(b, true).line(print.currency ? `${print.price} ${print.currency}` : print.price)
    bold(b, false)
    barcode128(b, print.barcode)
    cut(b)
  }
  return b.build()
}

export function buildTestPage(printerName: string): Uint8Array {
  const b = init(new Bytes())
  align(b, 1)
  bold(b, true).line('FIHRIST PRINTER TEST')
  bold(b, false).line('--------------------------------')
  align(b, 0)
  b.line(`Printer: ${printerName || 'Default'}`)
  b.line('ESC/POS RAW path')
  barcode128(b, 'FIHRIST-TEST')
  return cut(b).build()
}
