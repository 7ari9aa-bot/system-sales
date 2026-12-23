/* FIHRIST boot-shell service worker (live-review round 3).
 *
 * Why: a repeat hard refresh white-waited on the HTML revalidation
 * round trip before first paint (white flash 3/3 live; production TTFB
 * 0.4-1.1s). Cache-Control stale-while-revalidate does not fix that in
 * Chromium — measured locally, FCP still waited the full 3s HTML delay
 * because SWR is not applied to main-frame navigations. The pattern
 * the big platforms use for an instant app shell is a service worker
 * serving the cached shell for app navigations and refreshing it in
 * the background; that is all this worker does.
 *
 * Scope is deliberately narrow:
 *  - ONLY navigation requests to app/auth routes (the SPA shell).
 *    Marketing/prerendered pages, API calls, assets and everything
 *    else go straight to the network / HTTP cache untouched.
 *  - The shell carries no per-user data (auth is API-side), so serving
 *    it from cache leaks nothing.
 *  - Every navigation also fetches the fresh shell in the background
 *    and replaces the cache, so a deploy is picked up on the NEXT
 *    navigation at the latest.
 *  - A stale shell naming purged hashed assets is recovered by the
 *    boot watchdog in index.html, whose fetch uses cache:"no-store";
 *    that request bypasses this worker's cache and refreshes it.
 */
const CACHE = "fihrist-shell-v4";
const ASSET_CACHE = "fihrist-assets-v1";
const ASSET_LIMIT = 400;
const SHELL_URL = "/index.html";
const APP_ROUTE =
  /^\/(dashboard|inbox|instagram|facebook|customers|notifications|products|inventory|pos|cashier|sales-assistant|marketing|brand-marketing|plans|analytics|owner|usage|website|settings|choose-app|apps|setup|orders|design-system|login|register|forgot-password|reset-password|verify-email|accept-invitation|confirm-email-change)(\/|$)/;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => fetch(SHELL_URL, { cache: "no-store" }).then((r) => r.ok && cache.put(SHELL_URL, r)))
      .then(async () => {
        const clients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        clients.forEach((client) => client.postMessage({ type: "fihrist-shell-updated" }));
        return self.skipWaiting();
      })
      .catch(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE && k !== ASSET_CACHE).map((k) => caches.delete(k))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // The boot watchdog's recovery fetch: never serve it from cache, and
  // refresh the cached shell with what the network answers.
  if (request.cache === "no-store" && APP_ROUTE.test(url.pathname)) {
    event.respondWith(
      fetch(request).then((response) => {
        if (!response.ok) return response;
        const copy = response.clone();
        // Await the put: the recovery reload must never race ahead of
        // the fresh shell landing in cache, or it re-serves the stale
        // shell naming the purged chunk (production /inbox crash
        // 2026-12-11, heal raced and the 60s guard then trapped it).
        return caches.open(CACHE).then((cache) => cache.put(SHELL_URL, copy)).then(() => response);
      }),
    );
    return;
  }

  // Hashed /assets/* are immutable and a stale shell names the
  // PREVIOUS deploy's hashes, which Vercel no longer serves on the
  // domain. Runtime-caching every asset this client has loaded makes
  // any shell it can be served fully loadable — the deploy-mid-session
  // chunk crash cannot happen for a chunk seen before, and a first
  // visit to a lazy route after a deploy heals via the boundary.
  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(
      caches.open(ASSET_CACHE).then(async (cache) => {
        const hit = await cache.match(request);
        if (hit) return hit;
        const response = await fetch(request);
        if (response.ok) {
          // Cache in the background, never on the response path: the
          // awaited put + full keys() scan (up to ASSET_LIMIT entries)
          // used to delay every first-load chunk's execution behind
          // Cache Storage bookkeeping. waitUntil keeps the worker
          // alive until the copy lands, so the deploy-heal guarantee
          // is unchanged.
          const copy = response.clone();
          const caching = cache
            .put(request, copy)
            .then(() => cache.keys())
            .then((keys) =>
              keys.length > ASSET_LIMIT
                ? Promise.all(
                    keys.slice(0, keys.length - ASSET_LIMIT).map((k) => cache.delete(k)),
                  )
                : undefined,
            )
            .catch(() => {});
          // Guarded: if waitUntil ever refuses (event no longer
          // active), the chunk response must still be served — a
          // cache bookkeeping failure is never a page failure.
          try {
            event.waitUntil(caching);
          } catch {
            // Response below is unaffected; the asset simply is not
            // runtime-cached this time.
          }
        }
        return response;
      }),
    );
    return;
  }

  if (request.mode !== "navigate" || !APP_ROUTE.test(url.pathname)) return;

  event.respondWith(
    caches.open(CACHE).then(async (cache) => {
      const cached = await cache.match(SHELL_URL);
      // Clone before returning cached to the navigation: afterwards its
      // body is disturbed and clone() throws, killing the cache refresh.
      const cachedForCompare = cached ? cached.clone() : null;
      const network = fetch(request)
        .then(async (response) => {
          if (!response.ok) return response;
          // A deploy mid-session must reach the open page, not the NEXT
          // navigation: if the fresh shell differs from the cached one,
          // tell open clients so they reload once onto the new build
          // (stale-shell session kept the pre-fix WhatsApp row, 2026-12-16).
          const [freshText, cachedText] = await Promise.all([
            response.clone().text().catch(() => ""),
            cachedForCompare ? cachedForCompare.text().catch(() => "") : Promise.resolve(""),
          ]);
          await cache.put(SHELL_URL, response.clone());
          if (cached && freshText && cachedText && freshText !== cachedText) {
            const clients = await self.clients.matchAll({ type: "window" });
            clients.forEach((client) => client.postMessage({ type: "fihrist-shell-updated" }));
          }
          return response;
        })
        .catch(() => null);
      // Cached shell paints instantly; the network copy refreshes the
      // cache for the next navigation. First visit (no cache yet)
      // waits for the network exactly as before.
      if (cached) {
        event.waitUntil(network);
        return cached;
      }
      return (await network) || Response.error();
    }),
  );
});
