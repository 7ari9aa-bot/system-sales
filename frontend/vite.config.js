import react from '@vitejs/plugin-react'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import fs from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import { APP_PATH_PREFIXES, legacyPublicRedirects } from './src/lib/public-seo-routes.mjs'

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
 * Emit /dict-preload.js naming the hashed ar/en dictionary chunks.
 *
 * Dictionaries are lazy chunks now (only the active language downloads).
 * Without a preload, the active dictionary fetch would start only after
 * the entry bundle executes and imports the i18n module — a serial round
 * trip on first visit. index.html loads this tiny script in <head>; it
 * reads the stored language and modulepreloads exactly that one chunk in
 * parallel with the entry. The file itself is unhashed and revalidates
 * (max-age=0), so a deploy's new chunk names are picked up immediately;
 * the chunks it names are immutable-cached.
 */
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
      for (const item of Object.values(bundle)) {
        if (item.type !== 'chunk') continue;
        const facade = item.facadeModuleId || '';
        if (facade.endsWith('/src/lib/i18n/ar.js')) chunks.ar = `/${item.fileName}`;
        if (facade.endsWith('/src/lib/i18n/en.js')) chunks.en = `/${item.fileName}`;
      }
      if (!chunks.ar || !chunks.en) {
        throw new Error(`dict-preload: dictionary chunks not found (${JSON.stringify(chunks)})`);
      }
      this.emitFile({
        type: 'asset',
        fileName: 'dict-preload.js',
        source:
          '(function(){try{var c=' + JSON.stringify(chunks) + ';' +
          'var lang=window.localStorage.getItem("salesos.lang")||"en";' +
          'var href=c[lang]||c.en;var l=document.createElement("link");' +
          'l.rel="modulepreload";l.href=href;document.head.appendChild(l);' +
          '}catch(e){}})();\n',
      });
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
    plugins: [react(), productionLikeRouting(), dictPreload()],
    define: {
      'import.meta.env.VITE_CASHIER_PREVIEW': JSON.stringify(cashierPreview || autoPreview ? '1' : ''),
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
