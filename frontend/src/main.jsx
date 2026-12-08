import React from 'react'
import ReactDOM from 'react-dom/client'
import App from '@/App.jsx'
import GuardianErrorBoundary from '@/components/GuardianErrorBoundary'
import Guardian from '@/components/Guardian'
import { guardianReport } from '@/lib/guardian'
import { initialLang, loadDictionary } from '@/lib/i18n'
import { startErrorTelemetry } from '@/lib/errorTelemetry'
import '@/index.css'
import '@/components/inbox/whatsapp/whatsapp-theme.css'

// الحارس: أي خطأ جافاسكريبت أو promise مرفوض بيتصطاد ويظهر في الشارة
// بدل ما يضيع صامت في الكونسول.
window.addEventListener('error', (e) => {
  guardianReport({ kind: 'window', source: e.filename ? e.filename.split('/').pop() : 'window', message: e.message });
});
window.addEventListener('unhandledrejection', (e) => {
  const reason = e.reason;
  guardianReport({
    kind: 'promise',
    source: 'unhandledrejection',
    message: reason?.message || String(reason ?? 'rejected promise'),
  });
});

// يبعت للأونر كل فشل الحارس بيلتقطه (كان بيضيع في الإنتاج لأن الشارة DEV بس).
startErrorTelemetry()

// First render waits for the ACTIVE language dictionary only (the other
// language is a lazy chunk that downloads on switch). index.html preloads
// that chunk in parallel with the entry bundle, so this await is normally
// already resolved; a failed dictionary fetch must never blank the app —
// render anyway and let t() fall back to caller strings.
loadDictionary(initialLang())
  .catch((e) => guardianReport({ kind: 'i18n', source: 'main', message: e?.message || String(e) }))
  .finally(() => {
    ReactDOM.createRoot(document.getElementById('root')).render(
      <React.StrictMode>
        <GuardianErrorBoundary>
          <App />
          {import.meta.env.DEV && <Guardian />}
        </GuardianErrorBoundary>
      </React.StrictMode>
    )
  })
