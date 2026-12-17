import { useEffect, useState, type FC } from 'react'
import type { AppInfo, Platform, PrinterDevice, UpdateCheckResult } from '@/platform'
import { buildTestPage } from '@/features/cashier/escpos'
import { parseRuntimeConfig } from '@/platform/runtime'
import { loadWorkstationPrefs, saveWorkstationPrefs } from '@/shared/workstationPrefs'

/**
 * Workstation settings: the receipt printer, the server address, and the
 * app version/updater state.
 *
 * The printer choice is persisted in the workstation preferences document
 * and the cashier, drawer, and label printing all read it back — it used
 * to live in this page's state, so "choosing" a printer changed nothing
 * once the page was left. The server address is validated and proven to
 * answer before it is saved: a typo here used to cut the till off from
 * its shop with no warning.
 */

const cardStyle = {
  border: '1px solid var(--fh-line)',
  borderRadius: 'var(--fh-radius)',
  padding: '1.25rem',
  background: 'var(--fh-surface)',
  display: 'flex',
  flexDirection: 'column',
  gap: '1rem',
} as const

const headingStyle = { margin: 0, fontSize: '1.05rem', color: 'var(--fh-accent)' } as const
const labelStyle = { display: 'block', fontSize: '0.9rem', marginBottom: '0.35rem' } as const

export const SettingsView: FC<{
  readonly platform: Platform
  readonly currentApiUrl: string | null
  readonly onSaveUrl: (url: string) => void
}> = ({ platform, currentApiUrl, onSaveUrl }) => {
  const [printers, setPrinters] = useState<PrinterDevice[]>([])
  const [selectedPrinter, setSelectedPrinter] = useState<string>('')
  const [printerSaved, setPrinterSaved] = useState(false)
  const [serverUrl, setServerUrl] = useState(currentApiUrl ?? '')
  const [hardwareStatus, setHardwareStatus] = useState<string | null>(null)
  const [serverStatus, setServerStatus] = useState<string | null>(null)
  const [testingServer, setTestingServer] = useState(false)

  const [appInfo, setAppInfo] = useState<AppInfo | null>(null)
  const [isCheckingUpdate, setIsCheckingUpdate] = useState(false)
  const [updateResult, setUpdateResult] = useState<UpdateCheckResult | null>(null)
  const [updateMessage, setUpdateMessage] = useState<string | null>(null)

  useEffect(() => {
    void platform.shell.appInfo().then(setAppInfo).catch(() => {})
    void (async () => {
      const prefs = await loadWorkstationPrefs(platform)
      try {
        const list = await platform.printer.listPrinters()
        setPrinters(list)
        // The saved choice wins; the system default (empty) is a choice
        // too, never silently replaced by the first enumerated printer.
        setSelectedPrinter(prefs.printerName ?? '')
      } catch (e: unknown) {
        // An enumeration failure is not "no printers": say which it is.
        setSelectedPrinter(prefs.printerName ?? '')
        setHardwareStatus(
          `تعذّرت قراءة طابعات النظام: ${e instanceof Error ? e.message : String(e)}`,
        )
      }
    })()
  }, [platform])

  const handleSelectPrinter = (name: string): void => {
    setSelectedPrinter(name)
    setPrinterSaved(false)
    void saveWorkstationPrefs(platform, { printerName: name })
      .then(() => setPrinterSaved(true))
      .catch(() =>
        setHardwareStatus('تعذّر حفظ اختيار الطابعة على هذا الجهاز.'),
      )
  }

  const handleTestDrawer = async (): Promise<void> => {
    try {
      await platform.printer.openCashDrawer(selectedPrinter || undefined)
      setHardwareStatus('تم إرسال نبضة فتح درج النقدية بنجاح.')
    } catch (e: unknown) {
      setHardwareStatus(`تعذّر فتح درج النقدية: ${String(e)}`)
    }
  }

  const handleTestPrint = async (): Promise<void> => {
    try {
      await platform.printer.printRaw(
        buildTestPage(selectedPrinter),
        selectedPrinter || undefined,
      )
      setHardwareStatus('تم إرسال أمر طباعة الإيصال التجريبي بنجاح.')
    } catch (e: unknown) {
      setHardwareStatus(`تعذّر إرسال أمر الطباعة: ${String(e)}`)
    }
  }

  const handleSaveServer = async (): Promise<void> => {
    const parsed = parseRuntimeConfig(serverUrl)
    if (!parsed.ok) {
      setServerStatus(
        parsed.reason === 'insecure'
          ? 'العنوان غير آمن: يلزم https لخادم خارج هذا الجهاز. لم يُحفظ شيء.'
          : 'العنوان غير صالح. اكتبه بصيغة عنوان آمن يبدأ بـhttps ثم أعد المحاولة. لم يُحفظ شيء.',
      )
      return
    }
    if (parsed.apiBaseUrl === currentApiUrl) {
      setServerStatus('هذا هو العنوان الحالي نفسه — لا تغيير لحفظه.')
      return
    }
    setTestingServer(true)
    setServerStatus('جارٍ اختبار الاتصال بالعنوان الجديد قبل الحفظ…')
    try {
      const answers = platform.runtime.testApiBaseUrl
        ? await platform.runtime.testApiBaseUrl(parsed.apiBaseUrl)
        : false
      if (!answers) {
        setServerStatus(
          'لم يردّ الخادم على هذا العنوان، فلم يُحفظ. تحقق من العنوان والاتصال، فحفظ عنوان لا يردّ يقطع المحطة عن المتجر.',
        )
        return
      }
      onSaveUrl(parsed.apiBaseUrl)
      setServerStatus('ردّ الخادم على العنوان الجديد وحُفظ. ستُعاد قراءة الجلسة على العنوان الجديد.')
    } catch {
      setServerStatus('تعذّر اختبار الاتصال بالعنوان الجديد، فلم يُحفظ شيء.')
    } finally {
      setTestingServer(false)
    }
  }

  const handleCheckUpdate = async (): Promise<void> => {
    setIsCheckingUpdate(true)
    setUpdateMessage(null)
    try {
      const res = await platform.updater.check()
      setUpdateResult(res)
      if (res.status === 'not_configured') {
        // No updater is wired in this build. Saying "latest version" here
        // would be inventing a check that never ran.
        setUpdateMessage('التحديث التلقائي غير مفعّل في هذا الإصدار بعد — لم يتم التحقق من وجود إصدار أحدث.')
      } else if (res.available) {
        setUpdateMessage(`يتوفر إصدار جديد: v${res.version ?? 'أحدث'}!`)
      } else {
        setUpdateMessage('أنت تستخدم أحدث إصدار معتمد من تطبيق فهرست.')
      }
    } catch {
      setUpdateMessage('تعذّر التحقق من التحديثات — تحقق من الاتصال ثم أعد المحاولة.')
    } finally {
      setIsCheckingUpdate(false)
    }
  }

  const handleInstallUpdate = async (): Promise<void> => {
    try {
      setUpdateMessage('جارٍ تنزيل وتثبيت التحديث...')
      await platform.updater.downloadAndInstall()
    } catch (e: unknown) {
      setUpdateMessage(
        String(e).includes('updater_not_configured')
          ? 'التحديث التلقائي غير مفعّل في هذا الإصدار بعد.'
          : 'حدث خطأ أثناء تثبيت التحديث.',
      )
    }
  }

  return (
    <div className="workstation__content" style={{ maxWidth: '720px' }}>
      {hardwareStatus && (
        <div
          role={hardwareStatus.startsWith('تعذّر') ? 'alert' : 'status'}
          style={{
            padding: '0.75rem 1rem',
            background: hardwareStatus.startsWith('تعذّر') ? '#f9e8e4' : '#dcfce7',
            color: hardwareStatus.startsWith('تعذّر') ? '#9b2c2c' : '#166534',
            borderRadius: 'var(--fh-radius)',
            fontWeight: 600,
          }}
        >
          {hardwareStatus}
        </div>
      )}

      <div style={cardStyle}>
        <h3 style={headingStyle}>إدارة الطابعات الحرارية ودرج النقدية</h3>

        <div>
          <label htmlFor="receipt-printer" style={labelStyle}>
            طابعة الفواتير (حرارية 58 أو 80 مم)
          </label>
          <select
            id="receipt-printer"
            className="pos-search-input"
            style={{ width: '100%' }}
            value={selectedPrinter}
            onChange={(e) => handleSelectPrinter(e.target.value)}
          >
            <option value="">طابعة النظام الافتراضية</option>
            {printers.map((p) => (
              <option key={p.name} value={p.name}>
                {p.name}
              </option>
            ))}
            {selectedPrinter && !printers.some((p) => p.name === selectedPrinter) && (
              <option value={selectedPrinter}>{selectedPrinter} (محفوظة، غير ظاهرة الآن)</option>
            )}
          </select>
          <p style={{ margin: '0.4rem 0 0', fontSize: '0.82rem', color: 'var(--fh-ink-muted)' }}>
            {printerSaved
              ? 'حُفظ الاختيار على هذا الجهاز، وسيستعمله الكاشير والدرج والملصقات.'
              : 'يُحفظ الاختيار على هذا الجهاز ويستعمله الكاشير والدرج والملصقات.'}
          </p>
        </div>

        <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
          <button type="button" className="boot__button" onClick={() => void handleTestPrint()}>
            طباعة إيصال فحص تجريبي
          </button>
          <button
            type="button"
            className="boot__button"
            style={{ background: 'var(--fh-ink-muted)' }}
            onClick={() => void handleTestDrawer()}
          >
            فتح درج النقدية
          </button>
        </div>
      </div>

      <div style={cardStyle}>
        <h3 style={headingStyle}>ربط خادم المنصة</h3>

        <div>
          <label htmlFor="server-url" style={labelStyle}>عنوان الخادم</label>
          <input
            id="server-url"
            type="text"
            className="pos-search-input"
            style={{ width: '100%', boxSizing: 'border-box', direction: 'ltr', textAlign: 'end' }}
            value={serverUrl}
            onChange={(e) => setServerUrl(e.target.value)}
            placeholder="api.yourstore.com"
          />
          <p style={{ margin: '0.4rem 0 0', fontSize: '0.82rem', color: 'var(--fh-ink-muted)' }}>
            تغيير هذا العنوان يوجّه المحطة كلها إلى خادم آخر. يُختبر الاتصال بالعنوان الجديد
            قبل الحفظ، ولا يُحفظ عنوان لا يردّ.
          </p>
        </div>

        {serverStatus && (
          <div
            role={serverStatus.includes('لم يُحفظ') || serverStatus.includes('غير') ? 'alert' : 'status'}
            style={{
              padding: '0.75rem 1rem',
              background: 'rgba(15, 107, 92, 0.08)',
              border: '1px solid var(--fh-line)',
              borderRadius: 'var(--fh-radius)',
              fontSize: '0.9rem',
            }}
          >
            {serverStatus}
          </div>
        )}

        <button
          type="button"
          className="boot__button"
          disabled={testingServer}
          onClick={() => void handleSaveServer()}
        >
          {testingServer ? 'جارٍ اختبار الاتصال…' : 'اختبار الاتصال وحفظ العنوان'}
        </button>
      </div>

      <div style={cardStyle}>
        <h3 style={headingStyle}>إصدار النظام والتحديث التلقائي</h3>

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', background: 'rgba(0,0,0,0.02)', padding: '0.75rem 1rem', borderRadius: 'var(--fh-radius)' }}>
          <div>
            <div style={{ fontWeight: 700 }}>{appInfo?.productName ?? 'Fihrist Desktop'}</div>
            <div style={{ fontSize: '0.85rem', color: 'var(--fh-ink-muted)' }}>
              {appInfo
                ? `الإصدار الحالي: v${appInfo.version} (${appInfo.os}) — ${appInfo.identifier}`
                : 'تعذّرت قراءة معلومات التطبيق من النظام.'}
            </div>
          </div>
          <button
            type="button"
            className="boot__button"
            disabled={isCheckingUpdate}
            onClick={() => void handleCheckUpdate()}
          >
            {isCheckingUpdate ? 'جارٍ الفحص...' : 'فحص التحديثات الآن'}
          </button>
        </div>

        {updateMessage && (
          <div style={{ padding: '0.75rem 1rem', background: updateResult?.available ? '#fef3c7' : '#f1f5f9', color: updateResult?.available ? '#92400e' : 'var(--fh-ink)', borderRadius: 'var(--fh-radius)', fontSize: '0.9rem' }}>
            {updateMessage}
            {updateResult?.available && (
              <div style={{ marginTop: '0.5rem' }}>
                <button
                  type="button"
                  className="boot__button"
                  style={{ background: '#059669', fontSize: '0.85rem' }}
                  onClick={() => void handleInstallUpdate()}
                >
                  تنزيل وتثبيت التحديث الآن
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
