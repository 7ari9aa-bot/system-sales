import { useEffect, useState, type FC } from 'react'

export interface CustomerCartItem {
  readonly id: string
  readonly name: string
  readonly quantity: number
  readonly price: string
  readonly total: string
}

export interface CustomerDisplayState {
  readonly items: readonly CustomerCartItem[]
  readonly subtotal: string
  readonly vat: string | null
  readonly vatRatePercent: string | null
  readonly total: string
  readonly storeName: string
}

const DEFAULT_STATE: CustomerDisplayState = {
  items: [],
  subtotal: '0.00',
  vat: null,
  vatRatePercent: null,
  total: '0.00',
  storeName: 'FIHRIST',
}

/**
 * The customer-facing second screen. Same dark split layout it always
 * intended, but styled for real: it used Tailwind utility classes in an
 * app with no Tailwind, so it rendered essentially unstyled, and it drew
 * a simulated QR code claiming ZATCA e-invoice compliance for every
 * shop, Egyptian ones included. The QR card is gone — a real invoice QR
 * belongs to a real issued invoice, not to a cart preview. Amounts and
 * the store name arrive from the cashier over BroadcastChannel, already
 * formatted in the shop's own currency.
 */
export const CustomerDisplayView: FC = () => {
  const [data, setData] = useState<CustomerDisplayState>(DEFAULT_STATE)
  const [currentTime, setCurrentTime] = useState(new Date())

  useEffect(() => {
    const timer = setInterval(() => setCurrentTime(new Date()), 1000)
    return () => clearInterval(timer)
  }, [])

  useEffect(() => {
    if (typeof BroadcastChannel === 'undefined') return
    const channel = new BroadcastChannel('fihrist-customer-display')
    channel.onmessage = (event: MessageEvent<CustomerDisplayState>) => {
      if (event.data && typeof event.data === 'object' && Array.isArray(event.data.items)) {
        setData(event.data)
      }
    }
    channel.postMessage({ type: 'REQUEST_CURRENT_STATE' })
    return () => {
      channel.close()
    }
  }, [])

  const hasItems = data.items.length > 0

  return (
    <div
      dir="rtl"
      style={{
        display: 'flex',
        flexDirection: 'column',
        height: '100vh',
        width: '100vw',
        background: '#0b1120',
        color: '#e2e8f0',
        fontFamily: 'var(--fh-font)',
        userSelect: 'none',
        overflow: 'hidden',
      }}
    >
      <header
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: '1px solid #1e293b',
          background: 'rgba(15, 23, 42, 0.9)',
          padding: '1rem 2rem',
          flexShrink: 0,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
          <div
            style={{
              display: 'flex',
              height: '2.5rem',
              width: '2.5rem',
              alignItems: 'center',
              justifyContent: 'center',
              borderRadius: '0.75rem',
              background: '#059669',
              fontWeight: 700,
              color: '#fff',
            }}
          >
            ف
          </div>
          <div>
            <h1 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#fff', margin: 0 }}>
              {data.storeName}
            </h1>
            <p style={{ fontSize: '0.75rem', color: '#94a3b8', margin: 0 }}>شاشة العميل — مرحبًا بك</p>
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', fontSize: '0.875rem', color: '#94a3b8' }}>
          <span
            style={{
              borderRadius: '999px',
              background: 'rgba(16, 185, 129, 0.1)',
              padding: '0.25rem 0.75rem',
              fontSize: '0.75rem',
              fontWeight: 500,
              color: '#34d399',
              border: '1px solid rgba(16, 185, 129, 0.2)',
            }}
          >
            مباشر
          </span>
          <span>
            {currentTime.toLocaleTimeString('ar-EG', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
          </span>
        </div>
      </header>

      <main style={{ display: 'flex', flex: 1, overflow: 'hidden', padding: '1.5rem', gap: '1.5rem' }}>
        <section
          style={{
            display: 'flex',
            flex: 1,
            flexDirection: 'column',
            borderRadius: '1rem',
            border: '1px solid #1e293b',
            background: 'rgba(15, 23, 42, 0.6)',
            padding: '1.25rem',
          }}
        >
          <h2 style={{ margin: '0 0 1rem 0', fontSize: '1rem', fontWeight: 600, color: '#cbd5e1' }}>
            قائمة الأصناف
          </h2>
          {hasItems ? (
            <div style={{ flex: 1, overflowY: 'auto' }}>
              <table style={{ width: '100%', textAlign: 'right', fontSize: '0.875rem', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid #1e293b', fontSize: '0.75rem', color: '#94a3b8' }}>
                    <th style={{ paddingBottom: '0.75rem' }}>الصنف</th>
                    <th style={{ paddingBottom: '0.75rem', textAlign: 'center' }}>الكمية</th>
                    <th style={{ paddingBottom: '0.75rem', textAlign: 'center' }}>سعر الوحدة</th>
                    <th style={{ paddingBottom: '0.75rem', textAlign: 'left' }}>الإجمالي</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((item) => (
                    <tr key={item.id} style={{ color: '#e2e8f0', borderBottom: '1px solid rgba(30, 41, 59, 0.6)' }}>
                      <td style={{ padding: '0.85rem 0', fontWeight: 500 }}>{item.name}</td>
                      <td style={{ padding: '0.85rem 0', textAlign: 'center', color: '#94a3b8', fontSize: '1rem' }}>
                        {item.quantity}
                      </td>
                      <td style={{ padding: '0.85rem 0', textAlign: 'center', color: '#cbd5e1' }}>{item.price}</td>
                      <td style={{ padding: '0.85rem 0', textAlign: 'left', fontWeight: 700, color: '#fff', fontSize: '1rem' }}>
                        {item.total}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div
              style={{
                display: 'flex',
                flex: 1,
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                textAlign: 'center',
              }}
            >
              <p style={{ fontSize: '1.125rem', fontWeight: 500, color: '#cbd5e1', margin: 0 }}>
                مرحبًا بكم في متجرنا
              </p>
              <p style={{ fontSize: '0.875rem', color: '#64748b', marginTop: '0.25rem' }}>
                تظهر مشترياتكم هنا مباشرة أثناء إدخالها عند الكاشير
              </p>
            </div>
          )}
        </section>

        <aside
          style={{
            display: 'flex',
            width: '24rem',
            flexDirection: 'column',
            justifyContent: 'space-between',
            borderRadius: '1rem',
            border: '1px solid #1e293b',
            background: 'rgba(15, 23, 42, 0.6)',
            padding: '1.5rem',
          }}
        >
          <div>
            <h2 style={{ fontSize: '1rem', fontWeight: 600, color: '#cbd5e1', margin: '0 0 1rem 0' }}>
              ملخص الحساب
            </h2>
            <div
              style={{
                borderRadius: '0.75rem',
                background: 'rgba(2, 6, 23, 0.6)',
                padding: '1rem',
                border: '1px solid rgba(30, 41, 59, 0.8)',
                display: 'flex',
                flexDirection: 'column',
                gap: '0.6rem',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.875rem', color: '#94a3b8' }}>
                <span>المجموع الفرعي:</span>
                <span style={{ color: '#e2e8f0' }}>{data.subtotal}</span>
              </div>
              {data.vat !== null && (
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.875rem', color: '#94a3b8' }}>
                  <span>
                    ضريبة القيمة المضافة{data.vatRatePercent ? ` (${data.vatRatePercent}%)` : ''}:
                  </span>
                  <span style={{ color: '#e2e8f0' }}>{data.vat}</span>
                </div>
              )}
              <div style={{ borderTop: '1px solid #1e293b', margin: '0.25rem 0' }} />
              <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between' }}>
                <span style={{ fontSize: '1rem', fontWeight: 600, color: '#fff' }}>المبلغ المطلوب:</span>
                <span style={{ fontSize: '1.875rem', fontWeight: 800, color: '#34d399' }}>{data.total}</span>
              </div>
            </div>
          </div>
          <div style={{ marginTop: '1rem', textAlign: 'center' }}>
            <p style={{ fontSize: '0.75rem', color: '#94a3b8', margin: 0 }}>سعداء بخدمتكم دائمًا</p>
          </div>
        </aside>
      </main>
    </div>
  )
}
