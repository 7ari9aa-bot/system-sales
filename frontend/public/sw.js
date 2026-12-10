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
const CACHE = "fihrist-shell-v2";
const SHELL_URL = "/index.html";
const APP_ROUTE =
  /^\/(dashboard|inbox|instagram|facebook|customers|products|inventory|pos|cashier|sales-assistant|marketing|analytics|owner|usage|website|settings|choose-app|apps|setup|orders|login|register|forgot-password|reset-password|verify-email|accept-invitation|confirm-email-change)(\/|$)/;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => fetch(SHELL_URL, { cache: "no-store" }).then((r) => r.ok && cache.put(SHELL_URL, r)))
      .then(() => self.skipWaiting())
      .catch(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))),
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
        if (response.ok) {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(SHELL_URL, copy));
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
      const network = fetch(request)
        .then((response) => {
          if (response.ok) cache.put(SHELL_URL, response.clone());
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
