import { APP_PATH_PREFIXES, legacyPublicRedirects } from "./src/lib/public-seo-routes.mjs";

const PRODUCTION_API_ORIGIN = "https://p01--system-sales--smkyc4wjfbtq.code.run";

function normalizeApiOrigin(value) {
  if (!value) return null;

  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error("BACKEND_API_ORIGIN must be a valid HTTPS origin.");
  }

  if (
    parsed.protocol !== "https:" ||
    parsed.username ||
    parsed.password ||
    parsed.pathname !== "/" ||
    parsed.search ||
    parsed.hash
  ) {
    throw new Error("BACKEND_API_ORIGIN must be an HTTPS origin without credentials or a path.");
  }

  return parsed.origin;
}

export function createVercelConfig({
  environment = process.env.VERCEL_ENV,
  backendApiOrigin = process.env.BACKEND_API_ORIGIN,
} = {}) {
  // Production keeps its existing API unless the deployment explicitly
  // overrides it. Preview has no backend by default: pointing a preview at
  // production can turn ordinary QA actions into live customer-data writes.
  const configuredOrigin = backendApiOrigin?.trim();
  const apiOrigin = normalizeApiOrigin(
    configuredOrigin || (environment === "production" ? PRODUCTION_API_ORIGIN : ""),
  );
  if (environment !== "production" && apiOrigin === PRODUCTION_API_ORIGIN) {
    throw new Error("Non-production deployments cannot route to the production backend.");
  }

  const rewrites = [];
  if (apiOrigin) {
    rewrites.push(
      {
        source: "/api/v1/:path*",
        destination: `${apiOrigin}/api/v1/:path*`,
      },
      {
        source: "/auth/:path*",
        destination: `${apiOrigin}/auth/:path*`,
      },
      // The backend answers its probes at the root (/healthz, /readyz) so a load
      // balancer can reach them without the API prefix. Without these two the
      // frontend owned those paths and every probe got a 404 from index.html.
      {
        source: "/healthz",
        destination: `${apiOrigin}/healthz`,
      },
      {
        source: "/readyz",
        destination: `${apiOrigin}/readyz`,
      },
    );
  }
  // Only real SPA screens fall back to index.html (dashboard, cashier, auth...).
  // Public marketing pages are prerendered files, so Vercel serves them before
  // any rewrite. Everything else must be a true 404, otherwise every mistyped
  // URL answers 200 with the home page (a "soft 404" that Google penalises).
  rewrites.push({
    source: `/(${APP_PATH_PREFIXES.join("|")})/:path*`,
    destination: "/index.html",
  });
  rewrites.push({
    source: `/(${APP_PATH_PREFIXES.join("|")})`,
    destination: "/index.html",
  });

  // The voice call streams audio over a websocket straight to the API: the Vercel proxy
  // forwards HTTP but does not upgrade websockets, so the socket goes to the API origin
  // itself. Without it in connect-src the browser refuses the connection before it leaves
  // the page, and the call dies with no request in the server log at all.
  const connectSources = [
    "'self'",
    "https://connect.facebook.net",
    "https://www.facebook.com",
    "https://graph.facebook.com",
    apiOrigin ? apiOrigin.replace(/^https:/, "wss:") : "",
  ]
    .filter(Boolean)
    .join(" ");

  // The sha256 hash allows index.html's inline boot-shell script under
  // CSP — without it the browser refuses it. (The old inline market
  // redirect was dead code: `/` is answered by the redirect below
  // before any HTML, so it never ran — removed loading-review2.)
  // bootShell.test.js recomputes the hash from index.html.
  return {
    // HAMED 2026-12-11: publish main only. Preview/branch deployments
    // burned the daily Vercel limit; branches are batched into one
    // merge to main, and only main deploys. Project setting
    // previewDeploymentsDisabled is also on (API-verified).
    git: {
      deploymentEnabled: {
        "*": false,
        main: true,
      },
    },
    headers: [
      {
        // Everything except the hosted website-chat widget, which shops
        // embed in an iframe on their own site (its own rule below).
        source: "/((?!webchat-widget\\.html$).*)",
        headers: [
          {
            key: "Content-Security-Policy",
            value: `default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; script-src 'self' 'sha256-Ku6fUXWJf3hbQE1mIX9EhktUiiYvc8Lmx6RaEbGLtzU=' 'sha256-zGjcAL0IlgoFgm0/kb40CZkXf/qtaefLfOI5fuAJbZA=' https://connect.facebook.net; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob: https:; media-src 'self' data: blob: https:; connect-src ${connectSources}; frame-src 'self' https://www.facebook.com https://web.facebook.com; worker-src 'self' blob:; upgrade-insecure-requests`,
          },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          // The assistant dictates questions with the browser's speech recognition, which needs the
          // microphone for THIS origin only. Camera and location stay off; no third party gets any.
          { key: "Permissions-Policy", value: "camera=(), microphone=(self), geolocation=()" },
          { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
        ],
      },
      {
        // The one page allowed inside someone else's iframe: the hosted
        // website-chat widget. No X-Frame-Options, frame-ancestors open
        // to https shops; everything else stays locked to this origin.
        source: "/webchat-widget.html",
        headers: [
          {
            key: "Content-Security-Policy",
            value:
              "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors https:; form-action 'self'; script-src 'self'; style-src 'unsafe-inline'; img-src https: data:; connect-src 'self'",
          },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
          { key: "Cache-Control", value: "public, max-age=0, must-revalidate" },
        ],
      },
      // Vite fingerprints every /assets/* file name with a content hash, so a
      // changed file is a NEW URL and the old one can be cached forever.
      // Without this rule Vercel served max-age=0/must-revalidate and every
      // repeat visit revalidated all ~22 initial assets (measured
      // 2026-12-08) — the single biggest repeat-visit cost on mobile.
      {
        source: "/assets/(.*)",
        headers: [
          { key: "Cache-Control", value: "public, max-age=31536000, immutable" },
        ],
      },
      // The HTML shell names the current hashed assets. It used to be
      // max-age=0 + must-revalidate, so every repeat hard refresh
      // white-waited on the revalidation round trip before first paint
      // (live-review round 3: white flash 3/3, TTFB 0.4-1.1s measured).
      // stale-while-revalidate lets shared caches / subresources use
      // the shell while revalidating. It does NOT paint navigations
      // instantly in Chromium (measured round 3: FCP still waited the
      // full HTML delay) — the boot-shell service worker
      // (public/sw.js) is what paints repeat navigations instantly. The stale-shell risk (pointing at purged hashed
      // assets after a deploy) is covered in index.html: the boot
      // script watches for /assets/* load failures, vite:preloadError
      // and a shell still up after 20s, and forces one
      // cache-bypassing reload (60s loop guard). must-revalidate must
      // NOT come back here: it forbids serving stale and reinstates
      // the white wait. The shell carries no per-user data (auth is
      // API-side), so serving it stale leaks nothing.
      {
        source: "/index.html",
        headers: [
          { key: "Cache-Control", value: "public, max-age=0, stale-while-revalidate=86400" },
        ],
      },
      // Boot-white root cause (2026-12-09): the rule above only matched
      // the literal /index.html URL. App navigations arrive as
      // /dashboard, /settings, ... and Vercel matches headers against
      // the REQUEST path, not the rewrite destination — production
      // proved it: /index.html carried stale-while-revalidate while
      // /dashboard carried max-age=0, must-revalidate (the platform
      // default), so every repeat navigation without a controlling
      // service worker white-waited on revalidation. The shell rule
      // must name the app routes themselves, mirroring the rewrites.
      {
        source: `/(${APP_PATH_PREFIXES.join("|")})/:path*`,
        headers: [
          { key: "Cache-Control", value: "public, max-age=0, stale-while-revalidate=86400" },
        ],
      },
      {
        source: `/(${APP_PATH_PREFIXES.join("|")})`,
        headers: [
          { key: "Cache-Control", value: "public, max-age=0, stale-while-revalidate=86400" },
        ],
      },
      // The root 307 was uncacheable (loading-review2): every visit to
      // `/` paid a full round trip for a redirect that only changes
      // when geo detection lands. Shared caches may hold it a day and
      // serve stale while revalidating; browsers revalidate (max-age=0)
      // so a market change is never pinned on a device.
      {
        source: "/",
        headers: [
          {
            key: "Cache-Control",
            value: "public, max-age=0, s-maxage=86400, stale-while-revalidate=86400",
          },
        ],
      },
      // The boot-shell service worker must never be served stale: a
      // cached worker would keep serving an old shell strategy past a
      // deploy that changes it. Browsers cap SW script cache at 24h,
      // but explicit revalidation makes updates land on next visit.
      {
        source: "/sw.js",
        headers: [
          { key: "Cache-Control", value: "public, max-age=0, must-revalidate" },
        ],
      },
      // Plain-text and Markdown files for AI assistants: explicit UTF-8 so Arabic
      // is read correctly, and a short cache so edits reach crawlers quickly.
      {
        source: "/(.*)\\.md",
        headers: [
          { key: "Content-Type", value: "text/markdown; charset=utf-8" },
          { key: "Cache-Control", value: "public, max-age=0, s-maxage=3600, must-revalidate" },
        ],
      },
      {
        source: "/(llms[a-z-]*\\.txt)",
        headers: [
          { key: "Content-Type", value: "text/plain; charset=utf-8" },
          { key: "Cache-Control", value: "public, max-age=0, s-maxage=3600, must-revalidate" },
        ],
      },
    ],
    rewrites,
    // The pre-country addresses (/pricing, /en/pricing...) moved under /{country}/{lang}/. A
    // permanent redirect keeps old bookmarks and indexed links alive instead of a 404.
    redirects: [
      // `/` is not a page: it is the visitor's market. Answering here, in the
      // routing layer, means the browser gets a 307 before any HTML — no
      // interstitial, no flash of a screen that says "taking you somewhere".
      // Not permanent: this is the seam where geo detection will land, and a
      // 308 would be cached in browsers past that change.
      { source: "/", destination: "/eg/ar", permanent: false },
      // Trailing-slash app URLs 404'd (loading-review2): the rewrites
      // match /dashboard and /dashboard/:path* but a bare /dashboard/
      // fell through to the static 404. Canonicalise to no-slash.
      {
        source: `/:prefix(${APP_PATH_PREFIXES.join("|")})/`,
        destination: "/:prefix",
        permanent: false,
      },
      {
        source: `/:prefix(${APP_PATH_PREFIXES.join("|")})/:rest+/`,
        destination: "/:prefix/:rest+",
        permanent: false,
      },
      ...legacyPublicRedirects().map((r) => ({ ...r, permanent: true })),
    ],
    // Unknown paths get the static 404 page with a real 404 status.
    // (Vercel only applies this after files and rewrites have been tried.)
  };
}

export const config = createVercelConfig();
