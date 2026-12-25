import react from '@vitejs/plugin-react'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import fs from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import { APP_PATH_PREFIXES, legacyPublicRedirects } from './src/lib/public-seo-routes.mjs'
import { DASHBOARD_ROUTE_PREFIXES, AUTH_ROUTE_PREFIXES } from './src/lib/routeKind.js'

const dirname = path.dirname(fileURLToPath(import.meta.url));


/**
 * `vite preview` falls back to index.html for every unknown URL, which hides
 * the prerendered pages and the real 404 that Vercel serves in production.
 * This plugin makes preview behave like production: prerendered folders are
 * served as-is, SPA screens fall back to index.html, anything else is a 404.
 * It only runs for `vite preview`; the build and the deployed site never use it.
 */
function productionLikeRouting() {
  return {
    name: 'production-like-routing',
    configurePreviewServer(server) {
      const dist = path.resolve(dirname, 'dist');
      const appPrefix = new RegExp(`^/(${APP_PATH_PREFIXES.join('|')})(/|$)`);
      const legacy = new Map(legacyPublicRedirects().map((r) => [r.source, r.destination]));
      server.middlewares.use((req, res, next) => {
        const url = (req.url || '/').split('?')[0];
        if (!['GET', 'HEAD'].includes(req.method || 'GET') || url.startsWith('/api/') || url.startsWith('/auth/')) return next();
        if (path.extname(url) || url.endsWith('/')) return next();
        const moved = legacy.get(url);
        if (moved) {
          res.statusCode = 308;
          res.setHeader('location', moved);
          res.end();
          return;
        }
        const prerendered = path.join(dist, url, 'index.html');
        if (fs.existsSync(prerendered)) {
          res.setHeader('content-type', 'text/html; charset=utf-8');
          res.end(fs.readFileSync(prerendered));
          return;
        }
        if (appPrefix.test(url)) return next();
        res.statusCode = 404;
        res.setHeader('content-type', 'text/html; charset=utf-8');
        res.end(fs.readFileSync(path.join(dist, '404.html')));
      });
    },
  };
}


/**
 * Emit /dict-preload.js: preload hints that run in parallel with the
 * entry bundle instead of after it.
 *
 * 1. The active language dictionary (only that one — dictionaries are
 *    lazy chunks; without a preload the fetch would start only after
 *    the entry executes and imports the i18n module).
 * 2. The current route's page chunk. Every page is lazy, and on a hard
 *    refresh the chunk download used to start only after /auth/me
 *    answered (ProtectedRoute gates the Outlet), serialising
 *    entry -> me -> chunk -> data. Preloading by pathname overlaps the
 *    chunk with the entry parse and the session check. Specifiers must
 *    match App.jsx's lazy() imports or Vite emits a second copy.
 *
 * The file itself is unhashed and revalidates (max-age=0), so a deploy's
 * new chunk names are picked up immediately; the chunks it names are
 * immutable-cached. It loads async: hints must never block first paint
 * (the inline boot shell in index.html owns that).
 */
const ROUTE_CHUNKS = [
  ["/dashboard", "/src/pages/Home.jsx"],
  ["/customers", "/src/pages/Customers.jsx"],
  ["/orders", "/src/pages/Orders.jsx"],
  ["/notifications", "/src/pages/Notifications.jsx"],
  ["/cashier", "/src/cashier/CashierApp.jsx"],
  ["/inbox", "/src/pages/Inbox.jsx"],
  ["/sales-assistant", "/src/pages/SalesAssistant.jsx"],
  ["/analytics", "/src/pages/Analytics.jsx"],
  ["/settings", "/src/components/settings/redesign/SettingsRedesignLayout.jsx"],
  ["/login", "/src/pages/Login.jsx"],
];
// Marketing pages render through the Fihrist chunk; anything that is not
// an app/auth screen preloads it.
const MARKETING_CHUNK = "/src/pages/Fihrist.jsx";
const APP_PATH = new RegExp('^(' + [...DASHBOARD_ROUTE_PREFIXES, ...AUTH_ROUTE_PREFIXES].join('|') + ')(/|$)');

function dictPreload() {
  return {
    name: 'dict-preload',
    configureServer(server) {
      // Dev has no hashed chunks; serve a stub so index.html stays quiet.
      server.middlewares.use('/dict-preload.js', (_req, res) => {
        res.setHeader('content-type', 'text/javascript');
        res.end('/* dev stub: dictionaries load through Vite directly */');
      });
    },
    generateBundle(_options, bundle) {
      const chunks = {};
      const routes = {};
      let marketing = null;
      let providers = null;
      for (const item of Object.values(bundle)) {
        if (item.type !== 'chunk') continue;
        const facade = item.facadeModuleId || '';
        if (facade.endsWith('/src/lib/i18n/ar.js')) chunks.ar = `/${item.fileName}`;
        if (facade.endsWith('/src/lib/i18n/en.js')) chunks.en = `/${item.fileName}`;
        for (const [prefix, suffix] of ROUTE_CHUNKS) {
          if (facade.endsWith(suffix)) routes[prefix] = `/${item.fileName}`;
        }
        if (facade.endsWith(MARKETING_CHUNK)) marketing = `/${item.fileName}`;
        if (facade.endsWith('/src/components/AppProviders.jsx')) providers = `/${item.fileName}`;
      }
      if (!chunks.ar || !chunks.en) {
        throw new Error(`dict-preload: dictionary chunks not found (${JSON.stringify(chunks)})`);
      }
      const missing = ROUTE_CHUNKS.filter(([prefix]) => !routes[prefix]).map(([p]) => p);
      if (missing.length || !marketing || !providers) {
        throw new Error(`dict-preload: route chunks not found (${missing.join(',')}${marketing ? '' : ' marketing'})`);
      }
      this.emitFile({
        type: 'asset',
        fileName: 'dict-preload.js',
        source:
          '(function(){try{var c=' + JSON.stringify(chunks) + ';var r=' + JSON.stringify(routes) + ';var marketing=' + JSON.stringify(marketing) + ';var providers=' + JSON.stringify(providers) + ';' +
          // Same rule as initialLang() in src/lib/i18n/index.jsx: stored
          // language, else Arabic browser -> ar. Keep the two in step or
          // the preload fetches a dictionary first render never waits for.
          'var lang=window.localStorage.getItem("salesos.lang");' +
          'if(lang!=="ar"&&lang!=="en"){var alt=window.localStorage.getItem("fh_locale")||window.localStorage.getItem("fihrist.locale");' +
          'lang=alt?(alt.toLowerCase().indexOf("en")===0?"en":"ar"):(((navigator.language||"").toLowerCase().indexOf("ar")===0)?"ar":"en");}' +
          'function pre(href){if(!href)return;var l=document.createElement("link");l.rel="modulepreload";l.href=href;document.head.appendChild(l);}' +
          // NOTE: RegExp.source has no delimiters — embedding it bare produced
          // `(^\/dashboard...).test(p)`, a SyntaxError that silently killed
          // the whole preload script (found by screenshot run 2026-12-09).
          'var p=window.location.pathname;var isApp=(/' + APP_PATH.source + '/).test(p);' +
          // Marketing never renders with the dashboard dictionary (main.jsx
          // does not await it there), so preloading it on the landing was
          // ~80KB gzip of pure waste competing with the hero.
          'if(isApp){pre(c[lang]||c.en);pre(providers);}' +
          'var hit=null;' +
          'for(var k in r){if(p===k||p.indexOf(k+"/")===0){hit=r[k];break;}}' +
          'if(!hit&&!isApp)hit=marketing;' +
          'pre(hit);' +
          '}catch(e){}})();\n',
      });
    },
  };
}


/**
 * Live-review round 4 — the boot shell never painted on a hard refresh.
 * Production HTML carried the shell and CSP allowed its inline script
 * (verified by curl), but Vite injects the entry stylesheet
 * (~330KB raw) as a render-blocking <link rel="stylesheet"> in <head>:
 * the browser paints NOTHING — a white screen — until that CSS arrives,
 * inline shell or not. The speed round's blocked-JS screenshot missed
 * it because the CSS was already cached/local.
 *
 * The entry CSS now loads with media="print" (downloads in parallel,
 * blocks nothing) and main.jsx flips it to media="all" and only removes
 * the boot shell once the sheet is applied, so first paint is the shell
 * and there is no unstyled flash either. A <noscript> twin keeps the
 * no-JS prerender styled. Inline onload handlers are refused by CSP,
 * hence the media flip from the bundle instead.
 */
function asyncEntryCss() {
  return {
    name: 'async-entry-css',
    apply: 'build',
    transformIndexHtml: {
      order: 'post',
      handler(html) {
        const demoted = html.replace(
          /<link rel="stylesheet" crossorigin href="(\/assets\/[^"]+\.css)">/g,
          '<link rel="stylesheet" crossorigin href="$1" media="print" data-async-css>' +
            '<noscript><link rel="stylesheet" crossorigin href="$1"></noscript>',
        );
        // Live-review round 2: Vite injects the entry script, ~21
        // modulepreloads and the entry CSS into <head>, ahead of the
        // boot shell — and a browser paints nothing from a head-only
        // document, so every byte before <body> is white-screen time on
        // a hard refresh. Relocate the injected tags to just after the
        // shell markup (before #root): the shell paints first, preload
        // discovery follows a few hundred bytes later, and the module
        // script is deferred by spec either way.
        const injected = [];
        const stripped = demoted.replace(
          /<script type="module" crossorigin src="\/assets\/[^"]+"><\/script>|<link rel="modulepreload" crossorigin href="\/assets\/[^"]+">|<link rel="stylesheet" crossorigin href="\/assets\/[^"]+" media="print" data-async-css><noscript><link rel="stylesheet" crossorigin href="\/assets\/[^"]+"><\/noscript>/g,
          (tag) => {
            injected.push(tag);
            return '';
          },
        );
        if (!injected.length || !stripped.includes('<div id="root">')) return demoted;
        return stripped.replace('<div id="root">', `${injected.join('\n    ')}\n    <div id="root">`);
      },
    },
  };
}

export default defineConfig(({ mode }) => {
  // Vite does NOT populate process.env from .env files while evaluating this
  // config — without loadEnv a developer's VITE_API_PROXY_TARGET in .env is
  // silently ignored and the proxy stays on the default. loadEnv reads the
  // same .env files the app code gets (third arg: all vars, not just VITE_).
  const env = loadEnv(mode, process.cwd(), '');
  const apiProxyTarget = env.VITE_API_PROXY_TARGET || process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000';
  // حارس أمان: وضع معاينة الكاشير يتخطى تسجيل الدخول، فممنوع منعاً باتاً أن يُبنى مع الإنتاج.
  const cashierPreview = (env.VITE_CASHIER_PREVIEW || process.env.VITE_CASHIER_PREVIEW) === '1';
  const deployEnv = process.env.VERCEL_ENV || '';
  if (cashierPreview && (deployEnv === 'production' || (!deployEnv && process.env.NODE_ENV === 'production' && process.env.CI_ALLOW_CASHIER_PREVIEW !== '1' && process.env.VERCEL))) {
    throw new Error('VITE_CASHIER_PREVIEW=1 bypasses login and must never be enabled for a production build.');
  }
  // على Vercel Preview فقط (VERCEL_ENV=preview) يتفعل وضع معاينة الكاشير تلقائياً بدون أي إعداد يدوي.
  // الإنتاج (VERCEL_ENV=production) والتطوير المحلي والـ CI لا يتأثرون أبداً.
  const autoPreview = deployEnv === 'preview';
  const apiProxy = {
    '/api': { target: apiProxyTarget, changeOrigin: true },
    '/auth': { target: apiProxyTarget, changeOrigin: true },
    // مواقع العملاء المنشورة بتتخدم من الـbackend على الجذر (docs/SITES_SERVING.md)
    '/sites': { target: apiProxyTarget, changeOrigin: true },
  };

  // الفرونت إند الجديد (بدون Base44) — alias @ على src، وفي التطوير
  // طلبات /api و /auth بتتوجه للـbackend المحلي على :8000 عشان مفيش CORS.
  return {
    plugins: [react(), productionLikeRouting(), dictPreload(), asyncEntryCss()],
    define: {
      'import.meta.env.VITE_CASHIER_PREVIEW': JSON.stringify(cashierPreview || autoPreview ? '1' : ''),
      // Error telemetry release: without this every event said "unknown" and
      // a stale bundle could not be told from the current one (2026-12-13).
      'import.meta.env.VITE_BUILD_SHA': JSON.stringify(process.env.VERCEL_GIT_COMMIT_SHA || env.VITE_BUILD_SHA || ''),
    },
    resolve: {
      alias: { '@': path.resolve(dirname, 'src') },
    },
    server: {
      port: 3000,
      proxy: apiProxy,
    },
    // Keep API calls same-origin in browser checks against the built app too.
    preview: {
      proxy: apiProxy,
    },
  };
});
