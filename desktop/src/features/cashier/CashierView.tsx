import { useCallback, useEffect, useMemo, useRef, useState, type FC } from 'react'
import { HttpRequestError, type Platform } from '@/platform'
import { buildReceipt } from './escpos'
import { OUTBOX_STATUS_AR, OutboxStore, type OutboxEntry } from './outbox'
import { loadHeldCarts, saveHeldCarts, type HeldCartRecord } from './heldCarts'
import { loadWorkstationPrefs } from '@/shared/workstationPrefs'
import { decimalToCents } from '@/shared/cents'
import {
  UNKNOWN_SHOP_MONEY,
  centsToDecimal,
  formatShopCents,
  formatShopPrice,
  loadShopMoney,
  taxSplit,
  type ShopMoney,
} from './shopMoney'

export interface PosProduct {
  readonly id: string
  readonly name: string
  readonly sku: string
  readonly barcode: string
  readonly price: string
  readonly category: string
  /** Sellable units the server last reported; null when it did not say. */
  readonly available?: number | null
}

export interface PosCartLine {
  readonly product: PosProduct
  readonly quantity: number
}

export interface HeldCart {
  readonly id: string
  readonly note: string
  readonly cart: PosCartLine[]
  readonly timestamp: string
  readonly totalCents: bigint
}

function heldTotalCents(record: HeldCartRecord): bigint {
  return record.lines.reduce(
    (sum, line) => sum + (decimalToCents(line.price) ?? 0n) * BigInt(line.quantity),
    0n,
  )
}

function toHeldCart(record: HeldCartRecord): HeldCart {
  return {
    id: record.id,
    note: record.note,
    timestamp: new Date(record.heldAt).toLocaleTimeString('ar-EG', {
      hour: '2-digit',
      minute: '2-digit',
    }),
    totalCents: heldTotalCents(record),
    cart: record.lines.map((line) => ({
      product: {
        id: line.variantId,
        name: line.name,
        sku: line.sku,
        barcode: line.barcode,
        price: line.price,
        category: line.category,
      },
      quantity: line.quantity,
    })),
  }
}

export interface ShiftState {
  isOpen: boolean
  cashierName: string
  openedAt: string
  openingFloat: string
  totalSalesCents: bigint
  cashSalesCents: bigint
  cardSalesCents: bigint
}

export interface CashierNotice {
  readonly kind: 'success' | 'error'
  readonly text: string
}

// Amounts speak the shop's currency (tenant + settings), loaded at mount.
// Until they load — or if the shop never configured them — amounts are bare
// numbers: this till used to hardwire SAR/15% for every shop.

export const CashierView: FC<{
  readonly platform: Platform
  // The shell's Ctrl+K palette and account menu sit above this screen;
  // while either is open the till's keys must stay inert, or F4 holds /
  // F2 executes behind it.
  readonly paletteOpen?: boolean
  readonly accountMenuOpen?: boolean
}> = ({ platform, paletteOpen = false, accountMenuOpen = false }) => {
  const searchInputRef = useRef<HTMLInputElement>(null)
  const [search, setSearch] = useState('')
  const [cart, setCart] = useState<PosCartLine[]>([])
  // The catalog starts empty and only ever holds rows the server returned.
  // It used to start (and fall back) to six invented SAR products, so an
  // offline till looked stocked and could "sell" goods that do not exist.
  const [products, setProducts] = useState<PosProduct[]>([])
  const [catalogStatus, setCatalogStatus] = useState<'loading' | 'ready' | 'error'>('loading')
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null)
  const [activeRegisterId, setActiveRegisterId] = useState<string | null>(null)
  const [notice, setNotice] = useState<CashierNotice | null>(null)
  const [heldRecords, setHeldRecords] = useState<HeldCartRecord[]>([])
  const heldCarts = useMemo(() => heldRecords.map(toHeldCart), [heldRecords])
  const persistHeld = useCallback(
    (records: HeldCartRecord[]): void => {
      setHeldRecords(records)
      void saveHeldCarts(platform, records).catch(() => {
        setNotice({
          kind: 'error',
          text: 'تعذّر حفظ السلات المعلقة على هذا الجهاز — قد لا تنجو من إعادة التشغيل.',
        })
      })
    },
    [platform],
  )
  useEffect(() => {
    let alive = true
    void loadHeldCarts(platform)
      .then((records) => {
        if (alive) setHeldRecords(records)
      })
      .catch(() => {
        if (alive) {
          setNotice({
            kind: 'error',
            text: 'تعذّرت قراءة السلات المعلقة المحفوظة على هذا الجهاز.',
          })
        }
      })
    return () => {
      alive = false
    }
  }, [platform])
  const [isPaymentOpen, setIsPaymentOpen] = useState(false)
  const [isCheckingOut, setIsCheckingOut] = useState(false)
  // One idempotency key per cart attempt: a retry after a lost response
  // replays safely on the server instead of double-selling, while a changed
  // cart or a completed sale starts a fresh key.
  const checkoutAttemptRef = useRef<{ signature: string; key: string } | null>(null)
  const [shop, setShop] = useState<ShopMoney>(UNKNOWN_SHOP_MONEY)
  const [storeName, setStoreName] = useState('')
  const [tenantId, setTenantId] = useState('')
  const outbox = useMemo(() => new OutboxStore(platform), [platform])
  const [outboxEntries, setOutboxEntries] = useState<readonly OutboxEntry[]>([])
  const [outboxError, setOutboxError] = useState<string | null>(null)
  const formatCents = useCallback((cents: bigint): string => formatShopCents(cents, shop), [shop])

  // Shift state starts closed and unknown. The server's working-session is
  // the only thing allowed to open it; there is no invented shift #42 with
  // invented sales totals behind it.
  const [shift, setShift] = useState<ShiftState>({
    isOpen: false,
    cashierName: '',
    openedAt: '',
    openingFloat: '0.00',
    totalSalesCents: 0n,
    cashSalesCents: 0n,
    cardSalesCents: 0n,
  })
  const [isShiftModalOpen, setIsShiftModalOpen] = useState(false)
  const [openingFloatInput, setOpeningFloatInput] = useState('')
  const [countedCashInput, setCountedCashInput] = useState('')

  // Held Carts Modal
  const [isHeldCartsModalOpen, setIsHeldCartsModalOpen] = useState(false)
  const [holdNoteInput, setHoldNoteInput] = useState('')

  // Returns Modal
  const [isReturnsModalOpen, setIsReturnsModalOpen] = useState(false)
  const [returnReceiptInput, setReturnReceiptInput] = useState('')

  interface ReturnReceiptLine {
    readonly variant_id: string | null
    readonly title?: string | null
    readonly sku?: string | null
    readonly quantity: number
    readonly returned_qty?: number
    readonly unit_price?: string | null
    readonly discount_pct?: string | null
  }
  interface ReturnReceipt {
    readonly id: string
    readonly number: string
    readonly order_id: string
    readonly grand_total?: string | null
    readonly customer_name?: string | null
    readonly fully_returned?: boolean
    readonly lines: readonly ReturnReceiptLine[]
  }
  const [returnResults, setReturnResults] = useState<readonly ReturnReceipt[]>([])
  const [selectedReturnReceipt, setSelectedReturnReceipt] = useState<ReturnReceipt | null>(null)
  const [returnQuantities, setReturnQuantities] = useState<Record<string, number>>({})
  const [returnRefundMethod, setReturnRefundMethod] = useState('')
  const [returnBusy, setReturnBusy] = useState(false)
  // Synchronous twin of returnBusy for the submit guards: state alone
  // cannot stop a rapid double F2 in the same render from submitting twice.
  const returnBusyRef = useRef(false)
  const setReturnBusyBoth = (busy: boolean): void => {
    returnBusyRef.current = busy
    setReturnBusy(busy)
  }
  const [returnError, setReturnError] = useState<string | null>(null)
  // Exchange mode: same original receipt and return quantities, plus the
  // replacement lines. The server settles it atomically
  // (POST pos/sessions/{id}/exchanges) — return, replacement sale, and
  // the difference in one transaction.
  const [exchangeMode, setExchangeMode] = useState(false)
  const [replacement, setReplacement] = useState<PosCartLine[]>([])
  const [replacementSearch, setReplacementSearch] = useState('')
  const [differenceMethod, setDifferenceMethod] = useState<'cash' | 'card'>('cash')
  const [differenceAmount, setDifferenceAmount] = useState('')

  const closeReturns = (): void => {
    setIsReturnsModalOpen(false)
    setReturnReceiptInput('')
    setReturnResults([])
    setSelectedReturnReceipt(null)
    setReturnQuantities({})
    setReturnError(null)
    setExchangeMode(false)
    setReplacement([])
    setReplacementSearch('')
    setDifferenceAmount('')
  }

  const searchReturnReceipts = async (): Promise<void> => {
    const q = returnReceiptInput.trim()
    if (q.length < 3) return
    setReturnBusy(true)
    setReturnError(null)
    setSelectedReturnReceipt(null)
    try {
      const rows = await platform.http.request<ReturnReceipt[]>(
        `pos/receipts/search?q=${encodeURIComponent(q)}&limit=20`,
      )
      const list = Array.isArray(rows) ? rows : []
      setReturnResults(list)
      if (list.length === 0) setReturnError('لا فاتورة بيع مطابقة لهذا البحث.')
    } catch (e) {
      setReturnResults([])
      setReturnError(
        e instanceof Error && /[\u0600-\u06FF]/.test(e.message)
          ? e.message.replace(/^HTTP Error \d+:\s*/, '')
          : 'تعذّر البحث عن الفاتورة على الخادم. تحقق من الاتصال وحاول مجددًا.',
      )
    } finally {
      setReturnBusy(false)
    }
  }

  const selectReturnReceipt = (receipt: ReturnReceipt): void => {
    setSelectedReturnReceipt(receipt)
    setReturnQuantities({})
    setReturnError(
      receipt.fully_returned ? 'هذه الفاتورة مُرتجعة بالكامل، ولا شيء قابلًا للإرجاع منها.' : null,
    )
  }

  const returnCreditCents = (selectedReturnReceipt?.lines ?? []).reduce((sum, line) => {
    const qty = line.variant_id ? (returnQuantities[line.variant_id] ?? 0) : 0
    if (qty === 0 || !line.unit_price) return sum
    const unit = decimalToCents(line.unit_price) ?? 0n
    const discountPct = Number(line.discount_pct ?? 0)
    const discounted =
      Number.isFinite(discountPct) && discountPct > 0
        ? (unit * BigInt(Math.round((100 - discountPct) * 100))) / 10000n
        : unit
    return sum + discounted * BigInt(qty)
  }, 0n)
  const replacementCents = replacement.reduce(
    (sum, line) => sum + (decimalToCents(line.product.price) ?? 0n) * BigInt(line.quantity),
    0n,
  )
  const estimatedNetCents = replacementCents - returnCreditCents

  const submitExchange = async (): Promise<void> => {
    if (returnBusyRef.current) return
    if (!activeSessionId || !selectedReturnReceipt || replacement.length === 0) return
    const returnLines = selectedReturnReceipt.lines
      .filter((line) => line.variant_id && (returnQuantities[line.variant_id] ?? 0) > 0)
      .map((line) => ({
        variant_id: line.variant_id as string,
        quantity: returnQuantities[line.variant_id as string] as number,
      }))
    if (returnLines.length === 0) return
    setReturnBusyBoth(true)
    setReturnError(null)
    try {
      const collected = differenceAmount.trim()
        ? differenceAmount.trim()
        : estimatedNetCents > 0n
          ? centsToDecimal(estimatedNetCents)
          : null
      const result = await platform.http.request<{
        settlement?: { mode?: string; uncollected?: string }
      }>(`pos/sessions/${activeSessionId}/exchanges`, {
        method: 'POST',
        body: {
          order_id: selectedReturnReceipt.order_id,
          return_lines: returnLines,
          new_lines: replacement.map((line) => ({
            variant_id: line.product.id,
            quantity: line.quantity,
          })),
          ...(estimatedNetCents > 0n && collected
            ? { payments: [{ method: differenceMethod, amount: collected }] }
            : {}),
          ...(estimatedNetCents < 0n && returnRefundMethod
            ? { refund_method: returnRefundMethod }
            : {}),
        },
      })
      const mode = result?.settlement?.mode
      setNotice({
        kind: 'success',
        text:
          mode === 'exchange_only'
            ? 'نُفّذ الاستبدال على الخادم بلا فرق نقدي.'
            : mode === 'record_only'
              ? `نُفّذ الاستبدال على الخادم دون تسجيل دفع على هذه المحطة${result?.settlement?.uncollected ? ` — فرق غير محصّل: ${result.settlement.uncollected}` : ''}.`
              : 'نُفّذ الاستبدال على الخادم وسُوّي الفرق.',
      })
      closeReturns()
    } catch (e) {
      setReturnError(
        e instanceof Error && /[\u0600-\u06FF]/.test(e.message)
          ? `رفض الخادم الاستبدال: ${e.message.replace(/^HTTP Error \d+:\s*/, '')}`
          : 'تعذّر تنفيذ الاستبدال على الخادم. لم يتغير شيء — تحقق من الوردية والفاتورة والبديل وحاول مجددًا.',
      )
    } finally {
      setReturnBusyBoth(false)
    }
  }

  // The web till completes a return/exchange with F2 exactly when its
  // complete button is enabled; the desktop modal mirrors that one gate.
  const canCompleteReturn =
    !returnBusy &&
    !!activeSessionId &&
    !!selectedReturnReceipt &&
    Object.values(returnQuantities).some((qty) => qty > 0) &&
    !(exchangeMode && replacement.length === 0)

  const submitReturn = async (): Promise<void> => {
    if (returnBusyRef.current) return
    if (!activeSessionId || !selectedReturnReceipt) return
    const lines = selectedReturnReceipt.lines
      .filter((line) => line.variant_id && (returnQuantities[line.variant_id] ?? 0) > 0)
      .map((line) => ({
        variant_id: line.variant_id as string,
        quantity: returnQuantities[line.variant_id as string] as number,
      }))
    if (lines.length === 0) return
    setReturnBusyBoth(true)
    setReturnError(null)
    try {
      const result = await platform.http.request<{ receipt_number?: string; number?: string }>(
        `pos/sessions/${activeSessionId}/returns`,
        {
          method: 'POST',
          body: {
            order_id: selectedReturnReceipt.order_id,
            lines,
            ...(returnRefundMethod ? { refund_method: returnRefundMethod } : {}),
          },
        },
      )
      const receiptNumber = result?.receipt_number ?? result?.number
      setNotice({
        kind: 'success',
        text: receiptNumber
          ? `نُفّذ المرتجع على الخادم. رقم إيصال المرتجع: ${receiptNumber}`
          : 'نُفّذ المرتجع والاسترداد على الخادم.',
      })
      closeReturns()
    } catch (e) {
      setReturnError(
        e instanceof Error && /[\u0600-\u06FF]/.test(e.message)
          ? `رفض الخادم المرتجع: ${e.message.replace(/^HTTP Error \d+:\s*/, '')}`
          : 'تعذّر تنفيذ المرتجع على الخادم. لم يُسترد شيء — تحقق من الوردية والفاتورة وحاول مجددًا.',
      )
    } finally {
      setReturnBusyBoth(false)
    }
  }

  // Initialize Register & Working Session from Backend. Every failure here
  // is surfaced: a till that cannot reach the server must look broken, not
  // stocked and shifted by invention.
  useEffect(() => {
    let mounted = true
    async function initPos(): Promise<void> {
      try {
        const session = await platform.auth.getSession()
        if (mounted && session?.user?.name) {
          setShift((prev) => ({ ...prev, cashierName: session.user.name }))
        }
        if (mounted && session?.tenant) {
          setStoreName(session.tenant.name)
          setTenantId(session.tenant.id)
        }
        void loadShopMoney(platform).then((money) => {
          if (mounted) setShop(money)
        })
        let regId = session?.register?.id
        if (!regId) {
          const regs = await platform.http.request<Array<{ id: string }>>('pos/registers')
          if (Array.isArray(regs) && regs.length > 0) {
            regId = regs[0]?.id
          }
        }
        if (!mounted) return
        if (!regId) {
          setNotice({
            kind: 'error',
            text: 'لا توجد محطة كاشير مسجّلة لهذا الحساب — لا يمكن البيع حتى تُسجَّل محطة لهذا المتجر.',
          })
          return
        }
        setActiveRegisterId(regId)
        const ws = await platform.http.request<{
          started: boolean
          session?: { id: string; opened_at?: string; opening_float?: string } | null
        }>(`pos/registers/${regId}/working-session`, { method: 'POST', body: {} })
        if (!mounted) return
        if (ws?.started && ws.session) {
          setActiveSessionId(ws.session.id)
          setShift((prev) => ({
            ...prev,
            isOpen: true,
            openedAt: ws.session?.opened_at
              ? new Date(ws.session.opened_at).toLocaleTimeString('ar-SA', { hour: '2-digit', minute: '2-digit' })
              : prev.openedAt,
            openingFloat: ws.session?.opening_float || prev.openingFloat,
          }))
        }
        // started:false is a truthful closed shift; the open-shift flow asks
        // for the drawer's real balance. Nothing is opened locally.
      } catch {
        if (mounted) {
          setNotice({
            kind: 'error',
            text: 'تعذر التحقق من محطة الكاشير وحالة الوردية من الخادم — تحقق من الاتصال ثم أعد فتح الشاشة.',
          })
        }
      }
    }
    void initPos()
    return () => {
      mounted = false
    }
  }, [platform])

  // The offline outbox: load what a previous session queued, replay it now
  // and whenever the network returns. Confirmed sales are announced with
  // their real server receipt numbers; conflicts stay visible in the panel.
  useEffect(() => {
    let mounted = true
    const unsubscribe = outbox.subscribe((entries) => {
      if (mounted) setOutboxEntries(entries)
    })
    const runSync = (): void => {
      void outbox
        .sync()
        .then((confirmed) => {
          if (!mounted || confirmed.length === 0) return
          setNotice({
            kind: 'success',
            text: `تمت مزامنة ${confirmed.length} بيع معلّق — أرقام الفواتير: ${confirmed.map((c) => c.receiptNumber).join('، ')}.`,
          })
        })
        .catch(() => {
          if (mounted) setOutboxError('تعذرت قراءة/كتابة قائمة المبيعات المعلّقة على هذا الجهاز — لا تبع أوفلاين حتى تُصلح.')
        })
    }
    void outbox
      .load()
      .then(runSync)
      .catch(() => {
        if (mounted) setOutboxError('قائمة المبيعات المعلّقة على هذا الجهاز تالفة أو غير قابلة للقراءة — لم تُحذف، وتحتاج مراجعة قبل أي بيع أوفلاين.')
      })
    window.addEventListener('online', runSync)
    return () => {
      mounted = false
      unsubscribe()
      window.removeEventListener('online', runSync)
    }
  }, [outbox])

  // Live Product Search from Backend Stock API. An empty answer is an empty
  // catalog; a failed answer is an error state. Neither becomes demo stock.
  useEffect(() => {
    let mounted = true
    const term = search.trim()
    const timer = setTimeout(() => {
      void (async () => {
        try {
          const stockEndpoint = term ? `pos/stock?term=${encodeURIComponent(term)}` : 'pos/stock'
          const res = await platform.http.request<Array<{
            id?: string
            variant_id?: string
            name?: string
            product_title?: string
            sku?: string
            barcode?: string
            price: string
            category?: string
            available?: number
          }>>(stockEndpoint)

          if (!mounted) return
          if (!Array.isArray(res)) {
            setProducts([])
            setCatalogStatus('error')
            return
          }
          setProducts(res.map((r) => ({
            id: r.variant_id || r.id || '',
            name: r.product_title || r.name || '',
            sku: r.sku || '',
            barcode: r.barcode || '',
            price: r.price || '0.00',
            category: r.category || 'عام',
            available: typeof r.available === 'number' ? r.available : null,
          })))
          setCatalogStatus('ready')
        } catch {
          if (mounted) {
            setProducts([])
            setCatalogStatus('error')
          }
        }
      })()
    }, 200)

    return () => {
      mounted = false
      clearTimeout(timer)
    }
  }, [search, platform.http])

  const addToCart = useCallback((product: PosProduct): void => {
    if (!shift.isOpen) {
      setIsShiftModalOpen(true)
      return
    }
    // Negative stock is never created: the ledger invariant is on-hand >= 0
    // and there is deliberately no allow-negative switch. When the server
    // told us the sellable count, the cart cannot exceed it (queued offline
    // sales of the same variant count against it too). When it did not say,
    // the sale may queue offline and the server decides at sync — a refusal
    // becomes a visible conflict, never a negative balance.
    if (typeof product.available === 'number') {
      const inCart = cart.find((l) => l.product.id === product.id)?.quantity ?? 0
      const queued = outboxEntries
        .filter((e) => e.status !== 'conflict')
        .reduce((sum, e) => sum + e.lines.filter((l) => l.variantId === product.id).reduce((a, l) => a + l.quantity, 0), 0)
      if (inCart + queued + 1 > product.available) {
        setNotice({
          kind: 'error',
          text: `المتاح من «${product.name}» هو ${product.available} فقط (في السلة ${inCart}، معلّق أوفلاين ${queued}) — لا بيع بمخزون سالب.`,
        })
        return
      }
    }
    setCart((prev) => {
      const idx = prev.findIndex((item) => item.product.id === product.id)
      const existing = prev[idx]
      if (idx >= 0 && existing) {
        const next = [...prev]
        next[idx] = { product, quantity: existing.quantity + 1 }
        return next
      }
      return [...prev, { product, quantity: 1 }]
    })
  }, [shift.isOpen, cart, outboxEntries])

  // Hardware barcode scanner bridge. The injected bridge
  // (src/platform/scanner/scan_bridge.js) dispatches `fihrist:scan` with
  // detail { value, durationMs }. This listener used to read detail.code,
  // which is always undefined, so every hardware scan silently did nothing.
  useEffect(() => {
    const handleScan = (e: Event): void => {
      const customEvent = e as CustomEvent<{ value?: string; durationMs?: number }>
      const barcode = customEvent.detail?.value?.trim()
      if (!barcode) return

      void (async () => {
        if (activeSessionId) {
          try {
            const res = await platform.http.request<{
              variant_id?: string
              id?: string
              product_title?: string
              name?: string
              price?: string
              barcode?: string
              sku?: string
              category?: string
            }>(`pos/sessions/${activeSessionId}/scan`, {
              method: 'POST',
              body: { identifier_type: 'barcode', value: barcode },
            })
            if (res && (res.variant_id || res.id)) {
              addToCart({
                id: res.variant_id || res.id || barcode,
                name: res.product_title || res.name || barcode,
                price: res.price || '0.00',
                barcode: res.barcode || barcode,
                sku: res.sku || '',
                category: res.category || 'عام',
              })
              setNotice(null)
              return
            }
          } catch {
            // Fall through to the already-loaded catalog, then to an honest
            // "not found" — never to invented demo stock.
          }
        }

        const found = products.find(
          (prod) => prod.barcode === barcode || prod.sku.toLowerCase() === barcode.toLowerCase(),
        )
        if (found) {
          addToCart(found)
          setNotice(null)
        } else {
          setNotice({
            kind: 'error',
            text: `الباركود ${barcode} غير موجود في مخزون المتجر — لم يُضف أي منتج إلى السلة.`,
          })
        }
      })()
    }

    window.addEventListener('fihrist:scan', handleScan)
    return () => {
      window.removeEventListener('fihrist:scan', handleScan)
    }
  }, [addToCart, activeSessionId, platform.http, products])

  // Enter in the search box is the keyboard-wedge path: scanners focused in
  // the field type the code and send Enter (the bridge deliberately stays
  // silent for editable targets to avoid double-adds). Exact barcode/SKU
  // wins; a single visible match is added; anything else adds nothing and
  // says why.
  const handleSearchEnter = useCallback((): void => {
    const term = search.trim()
    if (!term) return
    const exact = products.find(
      (prod) => prod.barcode === term || prod.sku.toLowerCase() === term.toLowerCase(),
    )
    const visible = products.filter((prod) => {
      const q = term.toLowerCase()
      return prod.name.toLowerCase().includes(q) || prod.barcode.includes(term) || prod.sku.toLowerCase().includes(q)
    })
    const target = exact ?? (visible.length === 1 ? visible[0] : undefined)
    if (target) {
      addToCart(target)
      setSearch('')
      setNotice(null)
      searchInputRef.current?.focus()
    } else {
      setNotice({
        kind: 'error',
        text: visible.length > 1
          ? `يوجد ${visible.length} منتجات مطابقة لـ «${term}» — اختر المنتج من القائمة أو امسح باركوده.`
          : `لا منتج مطابق لـ «${term}» في مخزون المتجر — لم يُضف أي منتج إلى السلة.`,
      })
    }
  }, [addToCart, products, search])

  const updateQuantity = (productId: string, delta: number): void => {
    setCart((prev) => {
      return prev
        .map((item) => {
          if (item.product.id === productId) {
            const nextQty = item.quantity + delta
            return nextQty > 0 ? { ...item, quantity: nextQty } : null
          }
          return item
        })
        .filter((item): item is PosCartLine => item !== null)
    })
  }

  const filteredProducts = products.filter((p) => {
    const q = search.trim().toLowerCase()
    if (!q) return true
    return p.name.toLowerCase().includes(q) || p.barcode.includes(q) || p.sku.toLowerCase().includes(q)
  })

  // Calculate totals (BigInt cents)
  const totalCents = cart.reduce((acc, line) => {
    const [intPart = '0', fracPart = '00'] = line.product.price.split('.')
    const priceCents = BigInt(intPart) * 100n + BigInt((fracPart + '00').slice(0, 2))
    return acc + priceCents * BigInt(line.quantity)
  }, 0n)

  const tax = taxSplit(totalCents, shop)
  const vatCents = tax?.taxCents ?? 0n
  const subtotalCents = tax?.netCents ?? totalCents

  const handleCheckout = useCallback(async (method: 'cash' | 'card'): Promise<void> => {
    if (isCheckingOut || cart.length === 0) return
    const isCash = method === 'cash'
    const methodLabel = isCash ? 'نقدي' : 'بطاقة'

    if (!activeRegisterId || !shift.isOpen) {
      setNotice({
        kind: 'error',
        text: 'لا يمكن إتمام البيع: لا وردية مفتوحة على محطة مسجّلة. افتح الوردية أولًا.',
      })
      return
    }

    const signature = cart.map((line) => `${line.product.id}x${line.quantity}`).join('|')
    if (checkoutAttemptRef.current?.signature !== signature) {
      checkoutAttemptRef.current = {
        signature,
        key: `pos_sale_${Date.now()}_${Math.floor(Math.random() * 1_000_000)}`,
      }
    }

    setIsCheckingOut(true)
    let serverReceipt: string
    try {
      const saleRes = await platform.http.request<{
        order_id?: string
        receipt_number?: string
        grand_total?: string
      }>(`pos/registers/${activeRegisterId}/sales`, {
        method: 'POST',
        headers: { 'Idempotency-Key': checkoutAttemptRef.current.key },
        body: {
          items: cart.map((line) => ({
            variant_id: line.product.id,
            quantity: line.quantity,
          })),
          payments: [{
            method,
            amount: centsToDecimal(totalCents),
          }],
        },
      })
      if (!saleRes?.receipt_number) {
        throw new Error('sale_response_missing_receipt_number')
      }
      serverReceipt = saleRes.receipt_number
    } catch (err) {
      // Definitive refusal (the server looked and said no — stock, shift,
      // tender rules): the sale did not happen, the cart stays, nothing is
      // queued. Transport failure (offline / lost response): the sale is
      // queued durably with the SAME idempotency key and labelled queued —
      // no receipt number, no claim it reached the server. If the queue
      // write itself fails, the cart stays and the failure is the message.
      const definitive =
        err instanceof HttpRequestError &&
        err.status >= 400 && err.status < 500 &&
        err.status !== 401 && err.status !== 408 && err.status !== 429
      if (definitive) {
        setIsCheckingOut(false)
        setNotice({
          kind: 'error',
          text: 'رفض الخادم هذا البيع — لم يُحفظ ولم يُعلّق. السلة محفوظة كما هي؛ راجع السبب ثم أعد المحاولة.',
        })
        return
      }
      try {
        await outbox.enqueue({
          id: checkoutAttemptRef.current.key,
          idempotencyKey: checkoutAttemptRef.current.key,
          registerId: activeRegisterId,
          tenantId,
          method,
          lines: cart.map((line) => ({
            variantId: line.product.id,
            name: line.product.name,
            quantity: line.quantity,
            unitPrice: line.product.price,
          })),
          amount: centsToDecimal(totalCents),
          currency: shop.currency,
          createdAt: new Date().toISOString(),
        })
      } catch {
        setIsCheckingOut(false)
        setNotice({
          kind: 'error',
          text: 'تعذر الوصول للخادم وتعذر حفظ البيع معلّقًا على الجهاز — البيع لم يتم والسلة محفوظة. لا تسلّم البضاعة على هذا البيع.',
        })
        return
      }
      checkoutAttemptRef.current = null
      const hardwareProblems: string[] = []
      if (isCash) {
        try {
          const prefs = await loadWorkstationPrefs(platform)
          await platform.printer.openCashDrawer(prefs.printerName || undefined)
        } catch {
          hardwareProblems.push('تعذر فتح درج النقدية')
        }
      }
      try {
        const prefs = await loadWorkstationPrefs(platform)
        await platform.printer.printRaw(buildReceipt({
          storeName: storeName || 'FIHRIST',
          receiptNumber: null,
          queued: true,
          cashierName: shift.cashierName,
          methodLabel,
          lines: cart.map((line) => ({ name: line.product.name, quantity: line.quantity, unitPrice: line.product.price })),
          total: centsToDecimal(totalCents),
          currency: shop.currency,
          tax: tax ? { ratePercent: tax.ratePercent, amount: centsToDecimal(tax.taxCents), included: tax.included } : null,
        }), prefs.printerName || undefined)
      } catch {
        hardwareProblems.push('تعذرت طباعة إيصال البيع المعلّق')
      }
      setCart([])
      setIsPaymentOpen(false)
      setIsCheckingOut(false)
      setNotice({
        kind: 'error',
        text: `البيع معلّق أوفلاين على هذا الجهاز ولم يصل الخادم بعد — لا رقم فاتورة حتى تتم المزامنة.${hardwareProblems.length > 0 ? ` لكن: ${hardwareProblems.join('، ')}.` : ''}`,
      })
      return
    }

    checkoutAttemptRef.current = null

    // The sale exists now. Hardware failures after this point are reported
    // as exactly that — a saved sale whose drawer/receipt needs attention —
    // not silently swallowed and not allowed to un-save the sale.
    const hardwareProblems: string[] = []
    if (isCash) {
      try {
        const prefs = await loadWorkstationPrefs(platform)
        await platform.printer.openCashDrawer(prefs.printerName || undefined)
      } catch {
        hardwareProblems.push('تعذر فتح درج النقدية')
      }
    }
    try {
      const prefs = await loadWorkstationPrefs(platform)
      await platform.printer.printRaw(buildReceipt({
        storeName: storeName || 'FIHRIST',
        receiptNumber: serverReceipt,
        queued: false,
        cashierName: shift.cashierName,
        methodLabel,
        lines: cart.map((line) => ({ name: line.product.name, quantity: line.quantity, unitPrice: line.product.price })),
        total: centsToDecimal(totalCents),
        currency: shop.currency,
        tax: tax ? { ratePercent: tax.ratePercent, amount: centsToDecimal(tax.taxCents), included: tax.included } : null,
      }), prefs.printerName || undefined)
    } catch {
      hardwareProblems.push('تعذرت طباعة الإيصال')
    }

    setShift((prev) => ({
      ...prev,
      totalSalesCents: prev.totalSalesCents + totalCents,
      cashSalesCents: isCash ? prev.cashSalesCents + totalCents : prev.cashSalesCents,
      cardSalesCents: !isCash ? prev.cardSalesCents + totalCents : prev.cardSalesCents,
    }))

    setNotice({
      kind: hardwareProblems.length > 0 ? 'error' : 'success',
      text: hardwareProblems.length > 0
        ? `حُفظت الفاتورة ${serverReceipt} على الخادم، لكن: ${hardwareProblems.join('، ')}.`
        : `حُفظت الفاتورة ${serverReceipt} بنجاح ودُفع ${formatCents(totalCents)} عبر ${methodLabel}.`,
    })
    setCart([])
    setIsPaymentOpen(false)
    setIsCheckingOut(false)
  }, [platform, activeRegisterId, shift.isOpen, shift.cashierName, cart, totalCents, tax, isCheckingOut, outbox, tenantId, shop.currency, storeName, formatCents])

  // Latest return/exchange completion for the F2 handler below: the submit
  // functions close over quantities/replacement, so the handler reads them
  // through this ref instead of a stale effect closure.
  const completeReturnRef = useRef<() => void>(() => {})
  useEffect(() => {
    completeReturnRef.current = () => {
      void (exchangeMode ? submitExchange() : submitReturn())
    }
  })

  // Hold current cart — durably, in the held-carts document, so a tab
  // switch or restart cannot delete a customer's parked sale.
  const handleHoldCart = useCallback((): void => {
    if (cart.length === 0) return
    const record: HeldCartRecord = {
      id: `held_${Date.now()}`,
      note: holdNoteInput.trim() || `عميل #${heldRecords.length + 1}`,
      heldAt: new Date().toISOString(),
      lines: cart.map((line) => ({
        variantId: line.product.id,
        name: line.product.name,
        sku: line.product.sku,
        barcode: line.product.barcode,
        price: line.product.price,
        category: line.product.category,
        quantity: line.quantity,
      })),
    }
    persistHeld([record, ...heldRecords])
    setCart([])
    setHoldNoteInput('')
    setNotice({ kind: 'success', text: 'عُلّقت السلة وحُفظت على هذه المحطة حتى تُستكمل أو تُلغى.' })
  }, [cart, holdNoteInput, heldRecords, persistHeld])

  // POS F-keys mirror the web till exactly (frontend pos/returns/exchanges):
  // F2 completes — payment here, return/exchange inside that modal — and
  // F4 holds the invoice. No other F-key does anything: a cashier moving
  // between web and desktop must never collect when they meant to hold.
  // Like the web (!dialog), F2/F4 stay inert while another modal is open.
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent): void => {
      // The palette and the account menu own the keyboard while open:
      // their Escape closes only themselves, and no till key acts
      // behind them.
      if (paletteOpen || accountMenuOpen) return

      // Escape closes open modals
      if (e.key === 'Escape') {
        if (isPaymentOpen) {
          setIsPaymentOpen(false)
          e.preventDefault()
          return
        }
        if (isShiftModalOpen) {
          setIsShiftModalOpen(false)
          e.preventDefault()
          return
        }
        if (isHeldCartsModalOpen) {
          setIsHeldCartsModalOpen(false)
          e.preventDefault()
          return
        }
        if (isReturnsModalOpen) {
          closeReturns()
          e.preventDefault()
          return
        }
      }

      const anyModalOpen =
        isPaymentOpen || isShiftModalOpen || isHeldCartsModalOpen || isReturnsModalOpen

      // Plain F-keys only, as on the web: Ctrl+F2 / Alt+F4 are someone
      // else's chord and must never pay or hold.
      const modified = e.ctrlKey || e.altKey || e.metaKey || e.shiftKey

      // F2: complete — pay on the till, execute inside returns/exchange.
      if (e.key === 'F2' && !modified) {
        e.preventDefault()
        if (isReturnsModalOpen) {
          if (canCompleteReturn) {
            completeReturnRef.current()
          }
        } else if (!anyModalOpen && shift.isOpen && cart.length > 0) {
          setIsPaymentOpen(true)
        }
        return
      }

      // F4: hold the current invoice.
      if (e.key === 'F4' && !modified) {
        e.preventDefault()
        if (!anyModalOpen && cart.length > 0) {
          handleHoldCart()
        }
        return
      }

      // Payment modal number shortcuts: 1=Cash, 2=Card. Apple Pay and split
      // payment used to be silently recorded as a plain card payment; until
      // the backend tender rules drive them, they are disabled in the UI and
      // have no shortcut.
      if (isPaymentOpen && !modified) {
        if (e.key === '1') {
          e.preventDefault()
          void handleCheckout('cash')
        } else if (e.key === '2') {
          e.preventDefault()
          void handleCheckout('card')
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => {
      window.removeEventListener('keydown', handleKeyDown)
    }
  }, [
    cart.length,
    shift.isOpen,
    isPaymentOpen,
    isShiftModalOpen,
    isHeldCartsModalOpen,
    isReturnsModalOpen,
    handleHoldCart,
    handleCheckout,
    canCompleteReturn,
    paletteOpen,
    accountMenuOpen,
  ])

  // Restore held cart
  const handleResumeCart = (held: HeldCart): void => {
    setCart(held.cart)
    persistHeld(heldRecords.filter((record) => record.id !== held.id))
    setIsHeldCartsModalOpen(false)
    setNotice({ kind: 'success', text: `تم استرجاع سلة: ${held.note}` })
  }

  // Shift Closeout (Z-Report). The server close is the fact; the printed
  // report is a copy of it. A failed close leaves the shift open on screen
  // because it is still open on the server.
  const handleCloseShift = async (): Promise<void> => {
    if (!activeSessionId) {
      setNotice({ kind: 'error', text: 'لا وردية مفتوحة على الخادم لإقفالها.' })
      return
    }
    try {
      const closeBody: Record<string, string> = {}
      if (countedCashInput.trim()) {
        closeBody['counted_cash'] = countedCashInput.trim()
      }
      await platform.http.request(`pos/sessions/${activeSessionId}/close`, {
        method: 'POST',
        body: Object.keys(closeBody).length > 0 ? closeBody : null,
      })
    } catch {
      setNotice({
        kind: 'error',
        text: 'لم تُقفل الوردية على الخادم — ما زالت مفتوحة. تحقق من الاتصال والعدّ النقدي ثم أعد المحاولة.',
      })
      return
    }

    let printProblem = false
    try {
      const zReport = `\x1B\x40\x1B\x61\x01*** Z-REPORT (SHIFT CLOSEOUT) ***\n` +
        `Cashier: ${shift.cashierName}\n` +
        `Opened: ${shift.openedAt}\n` +
        `Closed: ${new Date().toLocaleTimeString('ar-SA')}\n` +
        `--------------------------------\n` +
        `Opening Float: ${shift.openingFloat}${shop.currency ? ` ${shop.currency}` : ''}\n` +
        `Cash Sales (this station): ${formatCents(shift.cashSalesCents)}\n` +
        `Card Sales (this station): ${formatCents(shift.cardSalesCents)}\n` +
        `Counted Cash: ${countedCashInput}${shop.currency ? ` ${shop.currency}` : ''}\n` +
        `--------------------------------\n` +
        `Shift closed on server.\n\x1D\x56\x00`
      const encoder = new TextEncoder()
      const prefs = await loadWorkstationPrefs(platform)
      await platform.printer.printRaw(encoder.encode(zReport), prefs.printerName || undefined)
    } catch {
      printProblem = true
    }

    setActiveSessionId(null)
    setShift((prev) => ({ ...prev, isOpen: false }))
    setIsShiftModalOpen(false)
    setCountedCashInput('')
    setNotice({
      kind: printProblem ? 'error' : 'success',
      text: printProblem
        ? 'أُقفلت الوردية على الخادم، لكن تعذرت طباعة تقرير الإقفال (Z-Report).'
        : 'أُقفلت الوردية على الخادم وطُبع تقرير الإقفال (Z-Report).',
    })
  }

  const handleOpenShift = async (): Promise<void> => {
    const floatVal = parseFloat(openingFloatInput)
    if (!Number.isFinite(floatVal) || floatVal < 0) {
      setNotice({ kind: 'error', text: 'أدخل عهدة نقدية صحيحة لفتح الوردية.' })
      return
    }
    if (!activeRegisterId) {
      setNotice({ kind: 'error', text: 'لا محطة كاشير مسجّلة — لا يمكن فتح وردية.' })
      return
    }
    try {
      const openRes = await platform.http.request<{
        started: boolean
        session?: { id: string; opening_float?: string } | null
      }>(`pos/registers/${activeRegisterId}/open-day`, {
        method: 'POST',
        body: { opening_float: floatVal.toFixed(2) },
      })
      if (!openRes?.started || !openRes.session?.id) {
        throw new Error('open_day_not_started')
      }
      setActiveSessionId(openRes.session.id)
      setShift((prev) => ({
        isOpen: true,
        cashierName: prev.cashierName,
        openedAt: new Date().toLocaleTimeString('ar-SA', { hour: '2-digit', minute: '2-digit' }),
        openingFloat: openRes.session?.opening_float || floatVal.toFixed(2),
        totalSalesCents: 0n,
        cashSalesCents: 0n,
        cardSalesCents: 0n,
      }))
      setIsShiftModalOpen(false)
      setNotice({
        kind: 'success',
        text: `فُتحت الوردية على الخادم بعهدة نقدية ${floatVal.toFixed(2)}.`,
      })
    } catch {
      // No local-only shift: selling against a shift the server never opened
      // is how drawer cash and recorded sales drift apart.
      setNotice({
        kind: 'error',
        text: 'لم تُفتح الوردية على الخادم — تحقق من الاتصال ثم أعد المحاولة. لا بيع قبل فتحها.',
      })
    }
  }

  // Broadcast live cart state to customer display window
  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return
    const channel = new BroadcastChannel('fihrist-customer-display')

    const broadcast = (): void => {
      const items = cart.map((line) => ({
        id: line.product.id,
        name: line.product.name,
        quantity: line.quantity,
        price: formatShopPrice(line.product.price, shop),
        total: formatShopCents(
          BigInt(Math.round(Number(line.product.price) * 100)) * BigInt(line.quantity),
          shop,
        ),
      }))
      channel.postMessage({
        items,
        subtotal: formatCents(subtotalCents),
        vat: tax ? formatCents(vatCents) : null,
        vatRatePercent: tax?.ratePercent ?? null,
        total: formatCents(totalCents),
        storeName: storeName || 'FIHRIST',
      })
    }

    broadcast()

    channel.onmessage = (e: MessageEvent) => {
      if (e.data && typeof e.data === 'object' && (e.data as { type?: string }).type === 'REQUEST_CURRENT_STATE') {
        broadcast()
      }
    }

    return () => {
      channel.close()
    }
  }, [cart, subtotalCents, vatCents, totalCents, shop, tax, storeName, formatCents])

  return (
    <div className="pos-layout">
      {/* Product Catalog Area */}
      <div className="pos-catalog">
        <div className="pos-search-bar" style={{ gap: '0.5rem' }}>
          <input
            ref={searchInputRef}
            type="text"
            className="pos-search-input"
            placeholder="امسح الباركود أو ابحث بالاسم، الكود، SKU ثم Enter للإضافة..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                handleSearchEnter()
              }
            }}
            autoFocus
          />
          {search && (
            <button
              type="button"
              className="boot__button"
              onClick={() => setSearch('')}
              style={{ background: '#64748b' }}
            >
              مسح
            </button>
          )}

          {/* Quick Shift & Workflow Action Buttons */}
          <button
            type="button"
            className="boot__button"
            style={{ background: shift.isOpen ? '#0f766e' : '#b91c1c', fontSize: '0.85rem', whiteSpace: 'nowrap' }}
            onClick={() => setIsShiftModalOpen(true)}
            title="إدارة الوردية ومطابقة النقدية"
          >
            {shift.isOpen ? 'الوردية مفتوحة' : 'فتح وردية'}
          </button>

          <button
            type="button"
            className="boot__button"
            style={{ background: '#475569', fontSize: '0.85rem', whiteSpace: 'nowrap' }}
            onClick={() => setIsHeldCartsModalOpen(true)}
            title="الفواتير المعلقة في الانتظار"
          >
            المعلقة ({heldCarts.length})
          </button>

          <button
            type="button"
            className="boot__button"
            style={{ background: '#b45309', fontSize: '0.85rem', whiteSpace: 'nowrap' }}
            onClick={() => setIsReturnsModalOpen(true)}
            title="استرجاع واستبدال فاتورة"
          >
            ↩ مرتجع
          </button>

          <button
            type="button"
            className="boot__button"
            style={{ background: '#0284c7', fontSize: '0.85rem', whiteSpace: 'nowrap' }}
            onClick={() => {
              void platform.shell.openCustomerDisplay()
            }}
            title="فتح نافذة شاشة العميل على شاشة ثانوية"
          >
            🖥️ شاشة العميل
          </button>
        </div>

        {notice && (
          <div
            role={notice.kind === 'error' ? 'alert' : 'status'}
            style={{
              padding: '0.75rem 1rem',
              background: notice.kind === 'error' ? '#f9e8e4' : '#dcfce7',
              color: notice.kind === 'error' ? '#9b2c2c' : '#166534',
              borderRadius: 'var(--fh-radius)',
              fontWeight: 600,
            }}
          >
            {notice.text}
          </div>
        )}

        {outboxError && (
          <div role="alert" style={{ padding: '0.75rem 1rem', background: '#f9e8e4', color: '#9b2c2c', borderRadius: 'var(--fh-radius)', fontWeight: 600 }}>
            {outboxError}
          </div>
        )}
        {outboxEntries.length > 0 && (
          <div aria-label="المبيعات المعلّقة أوفلاين" style={{ border: '1px solid var(--fh-line)', borderRadius: 'var(--fh-radius)', padding: '0.75rem 1rem', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <strong>مبيعات معلّقة أوفلاين ({outboxEntries.length}) — لم تصل الخادم بعد</strong>
              <button
                type="button"
                className="boot__button"
                style={{ padding: '0.35rem 0.8rem', fontSize: '0.85rem' }}
                onClick={() => {
                  void outbox.sync().then((confirmed) => {
                    if (confirmed.length > 0) {
                      setNotice({ kind: 'success', text: `تمت مزامنة ${confirmed.length} بيع معلّق — أرقام الفواتير: ${confirmed.map((c) => c.receiptNumber).join('، ')}.` })
                    }
                  })
                }}
              >
                مزامنة الآن
              </button>
            </div>
            {outboxEntries.map((entry) => (
              <div key={entry.id} style={{ display: 'flex', justifyContent: 'space-between', gap: '0.75rem', fontSize: '0.88rem', flexWrap: 'wrap' }}>
                <span>
                  {entry.lines.map((l) => `${l.name} ×${l.quantity}`).join('، ')} — {entry.amount}{entry.currency ? ` ${entry.currency}` : ''} ({entry.method === 'cash' ? 'نقدي' : 'بطاقة'})
                </span>
                <span style={{ fontWeight: 700, color: entry.status === 'conflict' ? '#9b2c2c' : '#92580a' }}>
                  {OUTBOX_STATUS_AR[entry.status]}
                  {entry.attempts > 0 ? ` (محاولات: ${entry.attempts})` : ''}
                  {entry.lastError ? ` — ${entry.lastError}` : ''}
                </span>
                {(entry.status === 'conflict' || entry.status === 'failed') && (
                  <button
                    type="button"
                    className="boot__button"
                    style={{ padding: '0.2rem 0.6rem', fontSize: '0.8rem', background: '#64748b' }}
                    onClick={() => {
                      void outbox.discard(entry.id).catch(() => {
                        setNotice({ kind: 'error', text: 'تعذر حذف هذا البيع المعلّق من الجهاز.' })
                      })
                    }}
                  >
                    حذف بعد المراجعة اليدوية
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {catalogStatus === 'loading' && (
          <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--fh-ink-muted)' }}>
            جارٍ تحميل منتجات المتجر من الخادم…
          </div>
        )}
        {catalogStatus === 'error' && (
          <div role="alert" style={{ padding: '2rem 1rem', textAlign: 'center', color: '#9b2c2c', fontWeight: 600 }}>
            تعذر تحميل المنتجات من الخادم — لا توجد قائمة محلية بديلة. تحقق من الاتصال ثم ابحث مجددًا.
          </div>
        )}
        {catalogStatus === 'ready' && filteredProducts.length === 0 && (
          <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--fh-ink-muted)' }}>
            {search.trim()
              ? `لا منتج مطابق لـ «${search.trim()}» في مخزون المتجر.`
              : 'لا منتجات في مخزون المتجر بعد — أضف منتجات من صفحة المخزون أو من الويب.'}
          </div>
        )}

        <div className="pos-grid">
          {filteredProducts.map((p) => (
            <div
              key={p.id}
              className="pos-product-card"
              onClick={() => addToCart(p)}
              role="button"
              tabIndex={0}
            >
              <div>
                <div style={{ fontSize: '0.75rem', color: 'var(--fh-ink-muted)' }}>{p.category}</div>
                <div className="pos-product-card__title">{p.name}</div>
                <div style={{ fontSize: '0.75rem', direction: 'ltr', textAlign: 'right', color: 'var(--fh-ink-muted)' }}>{p.barcode}</div>
              </div>
              <div className="pos-product-card__price">
                {formatShopPrice(p.price, shop)}
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Cart & Checkout Area */}
      <div className="pos-cart">
        <div className="pos-cart__header">
          <span>سلة المبيعات ({cart.reduce((s, i) => s + i.quantity, 0)})</span>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            {cart.length > 0 && (
              <>
                <button
                  type="button"
                  onClick={handleHoldCart}
                  title="تعليق الفاتورة لحين خدمة عميل آخر (F4)"
                  style={{ background: 'none', border: 'none', color: '#0284c7', cursor: 'pointer', font: 'inherit', fontSize: '0.85rem', fontWeight: 600 }}
                >
                  تعليق [F4]
                </button>
                <button
                  type="button"
                  onClick={() => setCart([])}
                  style={{ background: 'none', border: 'none', color: '#ef4444', cursor: 'pointer', font: 'inherit', fontSize: '0.85rem' }}
                >
                  تفريغ
                </button>
              </>
            )}
          </div>
        </div>

        <div className="pos-cart__items">
          {cart.length === 0 ? (
            <div style={{ textAlign: 'center', color: 'var(--fh-ink-muted)', margin: 'auto', padding: '2rem 1rem' }}>
              السلة فارغة. امسح باركود المنتج أو اختر من القائمة لبدء البيع.
            </div>
          ) : (
            cart.map((line) => (
              <div key={line.product.id} className="pos-cart__item">
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 600, fontSize: '0.9rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {line.product.name}
                  </div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)' }}>
                    {formatShopPrice(line.product.price, shop)} × {line.quantity}
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                  <button
                    type="button"
                    onClick={() => updateQuantity(line.product.id, -1)}
                    style={{ width: '28px', height: '28px', borderRadius: '4px', border: '1px solid var(--fh-line)', background: 'var(--fh-surface)', cursor: 'pointer' }}
                  >
                    -
                  </button>
                  <span style={{ fontWeight: 600, minWidth: '20px', textAlign: 'center' }}>{line.quantity}</span>
                  <button
                    type="button"
                    onClick={() => updateQuantity(line.product.id, 1)}
                    style={{ width: '28px', height: '28px', borderRadius: '4px', border: '1px solid var(--fh-line)', background: 'var(--fh-surface)', cursor: 'pointer' }}
                  >
                    +
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="pos-cart__totals">
          {tax ? (
            <>
              <div className="pos-cart__row">
                <span>{tax.included ? 'المجموع الفرعي (قبل الضريبة)' : 'المجموع الفرعي'}</span>
                <span>{formatCents(subtotalCents)}</span>
              </div>
              <div className="pos-cart__row">
                <span>ضريبة القيمة المضافة ({tax.ratePercent}%{tax.included ? ' — شاملة الأسعار' : ''})</span>
                <span>{formatCents(vatCents)}</span>
              </div>
            </>
          ) : (
            <div className="pos-cart__row">
              <span>الضريبة</span>
              <span>من إعدادات المتجر على الخادم — غير معروفة على هذه المحطة بعد</span>
            </div>
          )}
          <div className="pos-cart__row pos-cart__row--total">
            <span>الإجمالي النهائي</span>
            <span>{formatCents(totalCents)}</span>
          </div>

          <button
            type="button"
            className="pos-btn-checkout"
            disabled={cart.length === 0 || !shift.isOpen}
            style={{ opacity: cart.length === 0 || !shift.isOpen ? 0.5 : 1 }}
            onClick={() => setIsPaymentOpen(true)}
            title="إتمام الدفع واختيار الطريقة (F2)"
          >
            {shift.isOpen ? `دفع [F2] (${formatCents(totalCents)})` : 'الوردية مغلقة - افتح الوردية أولاً'}
          </button>
        </div>
      </div>

      {/* Payment Modal */}
      {isPaymentOpen && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>إتمام الدفع - الفاتورة</h3>
              <button
                type="button"
                onClick={() => setIsPaymentOpen(false)}
                style={{ background: 'none', border: 'none', fontSize: '1.25rem', cursor: 'pointer' }}
              >
                ✕
              </button>
            </div>
            <div className="modal-body">
              <div style={{ textAlign: 'center', marginBottom: '1.5rem' }}>
                <div style={{ fontSize: '0.9rem', color: 'var(--fh-ink-muted)' }}>المبلغ المستحق</div>
                <div style={{ fontSize: '2rem', fontWeight: 800, color: 'var(--fh-accent)' }}>
                  {formatCents(totalCents)}
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '0.75rem' }}>
                <button
                  type="button"
                  className="boot__button"
                  style={{ width: '100%', height: '60px', fontSize: '1.05rem', justifyContent: 'center' }}
                  disabled={isCheckingOut}
                  onClick={() => void handleCheckout('cash')}
                >
                  💵 نقدي [1]
                </button>
                <button
                  type="button"
                  className="boot__button"
                  style={{ width: '100%', height: '60px', fontSize: '1.05rem', justifyContent: 'center', background: '#0284c7' }}
                  disabled={isCheckingOut}
                  onClick={() => void handleCheckout('card')}
                >
                  💳 مدى / بطاقة [2]
                </button>
                {/* Disabled, not faked: these used to be recorded as a plain
                    card payment. They enable when backend tender rules say
                    this till may take them. */}
                <button
                  type="button"
                  className="boot__button"
                  style={{ width: '100%', height: '60px', fontSize: '1.05rem', justifyContent: 'center', background: '#94a3b8', opacity: 0.65 }}
                  disabled
                  title="غير مفعّل على هذه المحطة بعد"
                >
                  Apple Pay — غير مفعّل
                </button>
                <button
                  type="button"
                  className="boot__button"
                  style={{ width: '100%', height: '60px', fontSize: '1.05rem', justifyContent: 'center', background: '#94a3b8', opacity: 0.65 }}
                  disabled
                  title="غير مفعّل على هذه المحطة بعد"
                >
                  دفع مجزأ — غير مفعّل
                </button>
              </div>
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="boot__button"
                style={{ background: '#64748b' }}
                onClick={() => setIsPaymentOpen(false)}
              >
                إلغاء
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Shift Modal (Open / Close Shift Z-Report) */}
      {isShiftModalOpen && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>
                {shift.isOpen ? 'إقفال الوردية ومطابقة النقدية' : 'فتح وردية جديدة'}
              </h3>
              <button
                type="button"
                onClick={() => setIsShiftModalOpen(false)}
                style={{ background: 'none', border: 'none', fontSize: '1.25rem', cursor: 'pointer' }}
              >
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {shift.isOpen ? (
                <>
                  <div style={{ background: 'rgba(0,0,0,0.03)', padding: '1rem', borderRadius: 'var(--fh-radius)', fontSize: '0.9rem' }}>
                    <div><strong>الكاشير: </strong> {shift.cashierName}</div>
                    <div><strong>وقت الفتح: </strong> {shift.openedAt}</div>
                    <div><strong>العهدة الافتتاحية: </strong> {shift.openingFloat}</div>
                    <div><strong>مبيعات نقدية: </strong> {formatCents(shift.cashSalesCents)}</div>
                    <div><strong>مبيعات بطاقة وشبكة: </strong> {formatCents(shift.cardSalesCents)}</div>
                    <div style={{ marginTop: '0.5rem', borderTop: '1px solid var(--fh-line)', paddingTop: '0.5rem', fontWeight: 700, color: 'var(--fh-accent)' }}>
                      النقد المفترض وجوده في الدرج: {formatCents(BigInt(Math.round(parseFloat(shift.openingFloat) * 100)) + shift.cashSalesCents)}
                    </div>
                  </div>

                  <div>
                    <label style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.85rem', fontWeight: 600 }}>
                      أدخل النقد الفعلي بعد العد في الدرج{shop.currency ? ` (${shop.currency})` : ''}
                    </label>
                    <input
                      type="text"
                      className="pos-search-input"
                      placeholder="المبلغ الفعلي في الدرج"
                      value={countedCashInput}
                      onChange={(e) => setCountedCashInput(e.target.value)}
                    />
                  </div>
                </>
              ) : (
                <>
                  <p style={{ margin: 0, color: 'var(--fh-ink-muted)', fontSize: '0.9rem' }}>
                    الوردية الحالية مغلقة. أدخل الرصيد الافتتاحي للعهدة النقدية لبدء عمليات البيع والكاشير.
                  </p>
                  <div>
                    <label style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.85rem', fontWeight: 600 }}>
                      العهدة النقدية الافتتاحية{shop.currency ? ` (${shop.currency})` : ''}
                    </label>
                    <input
                      type="text"
                      className="pos-search-input"
                      value={openingFloatInput}
                      onChange={(e) => setOpeningFloatInput(e.target.value)}
                    />
                  </div>
                </>
              )}
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="boot__button"
                style={{ background: '#64748b' }}
                onClick={() => setIsShiftModalOpen(false)}
              >
                إلغاء
              </button>
              {shift.isOpen ? (
                <button
                  type="button"
                  className="boot__button"
                  style={{ background: '#b91c1c' }}
                  disabled={!countedCashInput.trim()}
                  onClick={() => void handleCloseShift()}
                >
                  إقفال الوردية وطباعة Z-Report
                </button>
              ) : (
                <button
                  type="button"
                  className="boot__button"
                  onClick={() => void handleOpenShift()}
                >
                  فتح الوردية
                </button>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Held Carts Modal */}
      {isHeldCartsModalOpen && (
        <div className="modal-overlay">
          <div className="modal-card">
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>الفواتير المعلقة في الانتظار</h3>
              <button
                type="button"
                onClick={() => setIsHeldCartsModalOpen(false)}
                style={{ background: 'none', border: 'none', fontSize: '1.25rem', cursor: 'pointer' }}
              >
                ✕
              </button>
            </div>
            <div className="modal-body">
              {heldCarts.length === 0 ? (
                <div style={{ textAlign: 'center', color: 'var(--fh-ink-muted)', padding: '2rem 1rem' }}>
                  لا توجد فواتير معلقة حالياً.
                </div>
              ) : (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                  {heldCarts.map((h) => (
                    <div
                      key={h.id}
                      style={{
                        padding: '0.85rem',
                        border: '1px solid var(--fh-line)',
                        borderRadius: 'var(--fh-radius)',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 700 }}>{h.note}</div>
                        <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)' }}>
                          {h.timestamp} • {h.cart.reduce((s, i) => s + i.quantity, 0)} أصناف
                        </div>
                        <div style={{ fontWeight: 600, color: 'var(--fh-accent)', marginTop: '0.25rem' }}>
                          {formatCents(h.totalCents)}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="boot__button"
                        style={{ padding: '0.4rem 0.85rem', fontSize: '0.85rem' }}
                        onClick={() => handleResumeCart(h)}
                      >
                        استرجاع للسلة
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
            <div className="modal-footer">
              <button
                type="button"
                className="boot__button"
                style={{ background: '#64748b' }}
                onClick={() => setIsHeldCartsModalOpen(false)}
              >
                إغلاق
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Returns, wired to the server: search the original sale receipt
          (pos/receipts/search, any shift), pick quantities up to what is
          still returnable, and settle the refund on the CURRENT open
          shift (pos/sessions/{id}/returns). It used to "find" invoice
          REC-2026-4201 for any input and report a refund that never
          happened; then it was honestly disabled. Now it is real, and a
          refusal from the server is shown, never dressed as success. */}
      {isReturnsModalOpen && (
        <div className="modal-overlay">
          <div className="modal-card" style={{ maxWidth: '640px', width: '100%' }}>
            <div className="modal-header">
              <h3 style={{ margin: 0, fontSize: '1.15rem' }}>{exchangeMode ? 'استبدال فاتورة' : 'مرتجع فاتورة'}</h3>
              <button
                type="button"
                onClick={closeReturns}
                style={{ background: 'none', border: 'none', fontSize: '1.25rem', cursor: 'pointer' }}
              >
                ✕
              </button>
            </div>
            <div className="modal-body" style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
              {!activeSessionId && (
                <div role="note" style={{ background: '#f7ecd4', color: '#92580a', padding: '1rem', borderRadius: 'var(--fh-radius)', fontWeight: 600 }}>
                  لا وردية مفتوحة على هذه المحطة. افتح وردية أولًا، فالاسترداد يُسوّى على وردية الكاشير الحالية.
                </div>
              )}
              {returnError && (
                <div role="alert" style={{ background: 'rgba(239,68,68,0.08)', border: '1px solid #ef4444', color: '#991b1b', padding: '0.75rem 1rem', borderRadius: 'var(--fh-radius)' }}>
                  {returnError}
                </div>
              )}
              <div>
                <label style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.85rem', fontWeight: 600 }}>
                  البحث عن الفاتورة الأصلية
                </label>
                <div style={{ display: 'flex', gap: '0.5rem' }}>
                  <input
                    type="text"
                    className="pos-search-input"
                    placeholder="رقم الفاتورة أو اسم العميل أو رقم هاتفه (3 أحرف على الأقل)"
                    value={returnReceiptInput}
                    onChange={(e) => setReturnReceiptInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') void searchReturnReceipts()
                    }}
                    style={{ flex: 1 }}
                  />
                  <button
                    type="button"
                    className="boot__button"
                    style={{ whiteSpace: 'nowrap' }}
                    disabled={returnBusy || returnReceiptInput.trim().length < 3}
                    onClick={() => void searchReturnReceipts()}
                  >
                    {returnBusy ? 'جارٍ البحث…' : 'بحث'}
                  </button>
                </div>
              </div>

              <div style={{ display: 'flex', gap: '0.5rem' }} role="tablist" aria-label="نوع العملية">
                <button
                  type="button"
                  role="tab"
                  aria-selected={!exchangeMode}
                  className="boot__button"
                  style={{ background: exchangeMode ? 'var(--fh-ink-muted)' : 'var(--fh-accent)' }}
                  onClick={() => setExchangeMode(false)}
                >
                  مرتجع واسترداد
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={exchangeMode}
                  className="boot__button"
                  style={{ background: exchangeMode ? 'var(--fh-accent)' : 'var(--fh-ink-muted)' }}
                  onClick={() => setExchangeMode(true)}
                >
                  استبدال بمنتج آخر
                </button>
              </div>

              {returnResults.length > 0 && !selectedReturnReceipt && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', maxHeight: '260px', overflowY: 'auto' }}>
                  {returnResults.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => selectReturnReceipt(r)}
                      style={{
                        textAlign: 'right',
                        padding: '0.75rem 1rem',
                        border: '1px solid var(--fh-line)',
                        borderRadius: 'var(--fh-radius)',
                        background: 'var(--fh-surface)',
                        cursor: 'pointer',
                        font: 'inherit',
                      }}
                    >
                      <strong style={{ fontFamily: 'monospace' }}>{r.number}</strong>
                      {' — '}
                      {r.customer_name ?? 'عميل نقدي'}
                      {' — '}
                      {r.grand_total ? formatShopPrice(r.grand_total, shop) : '—'}
                      {r.fully_returned ? ' — مُرتجعة بالكامل' : ''}
                    </button>
                  ))}
                </div>
              )}

              {selectedReturnReceipt && (
                <div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
                    <strong>
                      فاتورة <span style={{ fontFamily: 'monospace' }}>{selectedReturnReceipt.number}</span>
                    </strong>
                    <button
                      type="button"
                      className="boot__button"
                      style={{ background: '#64748b' }}
                      onClick={() => setSelectedReturnReceipt(null)}
                    >
                      بحث آخر
                    </button>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                    {selectedReturnReceipt.lines.map((line, index) => {
                      const returnable = line.quantity - (line.returned_qty ?? 0)
                      const key = line.variant_id ?? `line-${index}`
                      return (
                        <div
                          key={key}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: '1rem',
                            padding: '0.6rem 0.75rem',
                            border: '1px solid var(--fh-line)',
                            borderRadius: 'var(--fh-radius)',
                          }}
                        >
                          <div>
                            <div style={{ fontWeight: 600 }}>{line.title ?? line.sku ?? 'صنف'}</div>
                            <div style={{ fontSize: '0.8rem', color: 'var(--fh-ink-muted)' }}>
                              بيع {line.quantity} — أُرجع {line.returned_qty ?? 0} — قابل للإرجاع {returnable}
                            </div>
                          </div>
                          <input
                            type="number"
                            min={0}
                            max={returnable}
                            aria-label={`كمية إرجاع ${line.title ?? ''}`}
                            className="pos-search-input"
                            style={{ width: '90px' }}
                            value={returnQuantities[key] ?? 0}
                            disabled={returnable <= 0 || !line.variant_id}
                            onChange={(e) => {
                              const value = Math.max(
                                0,
                                Math.min(returnable, parseInt(e.target.value, 10) || 0),
                              )
                              setReturnQuantities((prev) => ({ ...prev, [key]: value }))
                            }}
                          />
                        </div>
                      )
                    })}
                  </div>
                  <div style={{ marginTop: '1rem' }}>
                    <label style={{ display: 'block', marginBottom: '0.25rem', fontSize: '0.85rem', fontWeight: 600 }}>
                      طريقة الاسترداد
                    </label>
                    <select
                      className="pos-search-input"
                      value={returnRefundMethod}
                      onChange={(e) => setReturnRefundMethod(e.target.value)}
                      style={{ width: '100%', boxSizing: 'border-box' }}
                    >
                      <option value="">وفق سياسة المتجر (كما دُفعت الفاتورة)</option>
                      <option value="cash">نقدي</option>
                      <option value="card">بطاقة</option>
                      <option value="wallet">محفظة</option>
                    </select>
                  </div>

                  {exchangeMode && (
                    <div style={{ marginTop: '1rem', display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
                      <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600 }}>
                        المنتج البديل (من كتالوج المحطة الحالي)
                      </label>
                      <input
                        type="text"
                        className="pos-search-input"
                        placeholder="بحث في المنتجات بالاسم أو الكود أو الباركود…"
                        aria-label="بحث عن المنتج البديل"
                        value={replacementSearch}
                        onChange={(e) => setReplacementSearch(e.target.value)}
                        style={{ width: '100%', boxSizing: 'border-box' }}
                      />
                      {replacementSearch.trim() && (
                        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem', maxHeight: '180px', overflowY: 'auto' }}>
                          {products
                            .filter((product) => {
                              const q = replacementSearch.trim().toLowerCase()
                              return (
                                product.name.toLowerCase().includes(q) ||
                                product.sku.toLowerCase().includes(q) ||
                                product.barcode.includes(q)
                              )
                            })
                            .slice(0, 8)
                            .map((product) => (
                              <button
                                key={product.id}
                                type="button"
                                onClick={() => {
                                  setReplacement((prev) => {
                                    const existing = prev.find((line) => line.product.id === product.id)
                                    return existing
                                      ? prev.map((line) =>
                                          line.product.id === product.id
                                            ? { ...line, quantity: line.quantity + 1 }
                                            : line,
                                        )
                                      : [...prev, { product, quantity: 1 }]
                                  })
                                  setReplacementSearch('')
                                }}
                                style={{
                                  textAlign: 'right',
                                  padding: '0.55rem 0.75rem',
                                  border: '1px solid var(--fh-line)',
                                  borderRadius: 'var(--fh-radius)',
                                  background: 'var(--fh-surface)',
                                  cursor: 'pointer',
                                  font: 'inherit',
                                }}
                              >
                                {product.name} — {formatShopPrice(product.price, shop)}
                              </button>
                            ))}
                        </div>
                      )}
                      {replacement.map((line) => (
                        <div
                          key={line.product.id}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: '1rem',
                            padding: '0.6rem 0.75rem',
                            border: '1px solid var(--fh-accent)',
                            borderRadius: 'var(--fh-radius)',
                          }}
                        >
                          <div style={{ fontWeight: 600 }}>
                            {line.product.name} × {line.quantity} —{' '}
                            {formatCents((decimalToCents(line.product.price) ?? 0n) * BigInt(line.quantity))}
                          </div>
                          <button
                            type="button"
                            className="boot__button"
                            style={{ background: 'var(--fh-danger)', padding: '0.3rem 0.7rem', fontSize: '0.85rem' }}
                            onClick={() =>
                              setReplacement((prev) => prev.filter((l) => l.product.id !== line.product.id))
                            }
                          >
                            إزالة
                          </button>
                        </div>
                      ))}
                      <div style={{ fontSize: '0.9rem', color: 'var(--fh-ink-muted)' }} role="status">
                        قيمة المرتجع التقديرية {formatCents(returnCreditCents)}، وقيمة البديل{' '}
                        {formatCents(replacementCents)}، والفرق التقديري{' '}
                        <strong style={{ color: 'var(--fh-ink)' }}>
                          {estimatedNetCents > 0n
                            ? `يدفع العميل ${formatCents(estimatedNetCents)}`
                            : estimatedNetCents < 0n
                              ? `يُردّ للعميل ${formatCents(-estimatedNetCents)}`
                              : 'لا فرق'}
                        </strong>
                        . الفرق النهائي يحسبه الخادم عند التنفيذ.
                      </div>
                      {estimatedNetCents > 0n && (
                        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                          <input
                            type="text"
                            inputMode="decimal"
                            className="pos-search-input"
                            aria-label="مبلغ الفرق المحصّل"
                            placeholder={centsToDecimal(estimatedNetCents)}
                            value={differenceAmount}
                            onChange={(e) => setDifferenceAmount(e.target.value)}
                            style={{ flex: 1, minWidth: '140px' }}
                          />
                          <select
                            className="pos-search-input"
                            aria-label="طريقة دفع الفرق"
                            value={differenceMethod}
                            onChange={(e) => setDifferenceMethod(e.target.value as 'cash' | 'card')}
                            style={{ flex: 1, minWidth: '140px' }}
                          >
                            <option value="cash">الفرق نقدي</option>
                            <option value="card">الفرق ببطاقة</option>
                          </select>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="modal-footer">
              <button type="button" className="boot__button" style={{ background: '#64748b' }} onClick={closeReturns}>
                إغلاق
              </button>
              <button
                type="button"
                className="boot__button"
                disabled={!canCompleteReturn}
                onClick={() => void (exchangeMode ? submitExchange() : submitReturn())}
              >
                {returnBusy
                  ? exchangeMode
                    ? 'جارٍ تنفيذ الاستبدال…'
                    : 'جارٍ تنفيذ المرتجع…'
                  : exchangeMode
                    ? 'تنفيذ الاستبدال وتسوية الفرق [F2]'
                    : 'تنفيذ المرتجع والاسترداد [F2]'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
