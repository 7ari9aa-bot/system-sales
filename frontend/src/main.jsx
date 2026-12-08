import React from 'react'
import ReactDOM from 'react-dom/client'
import App from '@/App.jsx'
import GuardianErrorBoundary from '@/components/GuardianErrorBoundary'
import Guardian from '@/components/Guardian'
import { guardianReport } from '@/lib/guardian'
import { initialLang, loadDictionary } from '@/lib/i18n'
import { startErrorTelemetry } from '@/lib/errorTelemetry'
import { getTokens, prefetchDashboard, primeSessionCheck } from '@/lib/api'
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

// Boot-shell service worker (live-review round 3): serves the cached
// shell instantly for app navigations so a repeat hard refresh paints
// instead of white-waiting on HTML revalidation; refreshes the shell
// in the background. Production only — a dev SW would cache the shell
// across HMR sessions. See public/sw.js for the narrow scope.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}

// First render waits for the ACTIVE language dictionary only (the other
// language is a lazy chunk that downloads on switch). index.html preloads
// that chunk in parallel with the entry bundle, so this await is normally
// already resolved; a failed dictionary fetch must never blank the app —
// render anyway and let t() fall back to caller strings.
// Boot parallelism (speed round 2): the session check and, on the
// dashboard itself, its data start NOW — in parallel with the dictionary
// parse below — instead of after React mounts and /auth/me answers.
// The route chunk preloads via dict-preload.js; the inline boot shell
// covers the paint until first render.
// Entry CSS loads non-blocking (media="print", see asyncEntryCss in
// vite.config.js) so the inline boot shell can paint on a hard refresh
// instead of a white screen. Flip it on now; the shell stays until the
// sheet is actually applied (below), so nothing flashes unstyled.
const asyncCss = document.querySelector('link[data-async-css]');
if (asyncCss) asyncCss.media = 'all';

primeSessionCheck()
if (getTokens() && window.location.pathname === '/dashboard') prefetchDashboard()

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
    // The inline boot shell has done its job once React has painted AND
    // the entry stylesheet is applied; ProtectedRoute's shell skeleton
    // covers any remaining session wait with the same geometry. The
    // timeout is the escape hatch: a stylesheet that never arrives must
    // not strand the shell over a working app.
    const removeBootShell = () => {
      document.getElementById('boot-shell')?.remove();
      // The streaming pseudo-shell (html::before/::after in index.html)
      // paints before #boot-shell markup arrives; retire it with the shell.
      document.documentElement.classList.add('boot-done');
    };
    if (!asyncCss || asyncCss.sheet) {
      requestAnimationFrame(removeBootShell);
    } else {
      const deadline = window.setTimeout(removeBootShell, 3000);
      asyncCss.addEventListener('load', () => {
        window.clearTimeout(deadline);
        requestAnimationFrame(removeBootShell);
      }, { once: true });
      asyncCss.addEventListener('error', () => {
        window.clearTimeout(deadline);
        removeBootShell();
      }, { once: true });
    }
  })
