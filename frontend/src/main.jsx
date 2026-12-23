import React from 'react'
import ReactDOM from 'react-dom/client'
import App from '@/App.jsx'
import GuardianErrorBoundary from '@/components/GuardianErrorBoundary'
import Guardian from '@/components/Guardian'
import { guardianReport } from '@/lib/guardian'
import { initialLang, loadDictionary } from '@/lib/i18n'
import { startErrorTelemetry } from '@/lib/errorTelemetry'
import { getTokens, prefetchAnalytics, prefetchDashboard, primeSessionCheck } from '@/lib/api'
import { isMarketingPath } from '@/lib/routeKind'
import '@/index.css'
import '@/design/tokens.css'
// ds component CSS is NOT imported here: its only consumer today is the
// /design-system gallery, so it rides that lazy chunk instead of taxing
// every landing visit (bundle budget, phase 1 2026-12-23). When the
// dashboard shell adopts ds components (phase 2), import it there.
// Channel replica palettes (whatsapp-theme/channel-theme) are NOT
// imported here: they only paint inbox/instagram/facebook surfaces,
// so they ride those lazy route chunks instead of taxing every
// page's entry CSS. Content unchanged — loading location only.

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

// Boot-shell service worker registration lives in index.html's inline
// boot script, NOT here: registering on window 'load' from the entry
// bundle meant a refresh before load (or before the 440KB entry even
// executed) left no worker installed, so the next navigation
// white-waited on HTML revalidation again (2026-12-09 live review).
// The inline script registers during head parse, in parallel with
// everything else. See public/sw.js for the narrow scope.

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

// Marketing renders from its own copy (fh_locale), never the dashboard
// dictionary, and its header only needs the session cookie's presence —
// so a landing visitor neither downloads/awaits the dictionary nor fires
// /auth/me. Navigating into the app is a full load from marketing links,
// which takes the normal path below.
const marketing = isMarketingPath(window.location.pathname)
if (!marketing) primeSessionCheck()
if (getTokens() && window.location.pathname === '/dashboard') prefetchDashboard()
// Analytics hard load: start the cards request now, in parallel with the
// dictionary parse and session check — it used to start only after the
// page chunk mounted, serialising the whole waterfall before data.
if (getTokens() && window.location.pathname === '/analytics') {
  prefetchAnalytics(new URLSearchParams(window.location.search).get('period') || '7d')
}

(marketing ? Promise.resolve() : loadDictionary(initialLang()))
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
    // Double rAF: a single rAF fires BEFORE the paint of React's first
    // commit, so removing the shell there could present a frame with
    // neither shell nor app painted (white flash, measured 2026-12-09).
    // The inner rAF runs after that paint has landed.
    const afterPaint = () => requestAnimationFrame(() => requestAnimationFrame(removeBootShell));
    if (!asyncCss || asyncCss.sheet) {
      afterPaint();
    } else {
      const deadline = window.setTimeout(removeBootShell, 3000);
      asyncCss.addEventListener('load', () => {
        window.clearTimeout(deadline);
        afterPaint();
      }, { once: true });
      asyncCss.addEventListener('error', () => {
        window.clearTimeout(deadline);
        removeBootShell();
      }, { once: true });
    }
  })
