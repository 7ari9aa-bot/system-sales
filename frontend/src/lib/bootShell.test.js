/**
 * Speed round 2 boot shell guard: index.html must paint a shaped shell
 * before the bundle parses, and CSP must allow its inline script (by
 * sha256 hash in vercel.mjs) — an edited script with a stale hash is
 * silently refused by the browser and the white screen returns.
 */
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const html = readFileSync(new URL("../../index.html", import.meta.url), "utf8");
const vercel = readFileSync(new URL("../../vercel.mjs", import.meta.url), "utf8");
const main = readFileSync(new URL("../main.jsx", import.meta.url), "utf8");
const vite = readFileSync(new URL("../../vite.config.js", import.meta.url), "utf8");
const skeleton = readFileSync(new URL("../components/AppShellSkeleton.jsx", import.meta.url), "utf8");
const indexCss = readFileSync(new URL("../index.css", import.meta.url), "utf8");

describe("boot shell", () => {
  it("ships the shell markup outside #root (prerender replaces root content)", () => {
    expect(html).toContain('id="boot-shell"');
    expect(html.indexOf('id="boot-shell"')).toBeLessThan(html.indexOf('id="root"'));
    expect(html).toContain("boot-app");
    expect(html).toContain("boot-auth");
    expect(html).toContain("boot-marketing");
  });

  it("respects the stored theme and collapsed rail before first paint", () => {
    expect(html).toContain("salesos.theme");
    expect(html).toContain("fihrist:collapsed");
    expect(html).toContain("prefers-color-scheme: dark");
  });

  it("every inline script is CSP-allowed by its sha256 hash", () => {
    const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
    // One inline script since loading-review2 removed the dead market
    // redirect (the server 307 owns `/` before any HTML is served).
    expect(scripts.length).toBeGreaterThanOrEqual(1);
    expect(html).not.toContain("fihrist:country");
    for (const body of scripts) {
      const hash = createHash("sha256").update(body).digest("base64");
      expect(vercel).toContain(`'sha256-${hash}'`);
    }
  });

  it("fonts and preload hints do not block first paint", () => {
    const withoutNoscript = html.replace(/<noscript>[\s\S]*?<\/noscript>/g, "");
    expect(withoutNoscript).not.toMatch(/<link href="https:\/\/fonts\.googleapis\.com[^>]*rel="stylesheet" \/>/);
    expect(html).toContain('<script async src="/dict-preload.js"></script>');
    // Live-review round 2: the boot script INSERTS the fonts stylesheet
    // into <head> before <body> exists. As a plain stylesheet that is
    // render-blocking in engines honouring script-inserted sheets, so
    // it must start media="print" and flip to "all" on load — the same
    // async pattern as the entry CSS. The noscript twin stays for no-JS.
    expect(html).toContain("f.media='print'");
    expect(html).toContain("f.onload=function(){f.media='all'}");
    expect(html).toMatch(/<noscript><link href="https:\/\/fonts\.googleapis\.com/);
    // No other defer/async regression: seo fallback stays deferred.
    expect(html).toContain('<script defer src="/seo-fallback.js"></script>');
  });

  it("canvas and body margin are inline, so no pre-shell frame is white", () => {
    expect(html).toContain("html.boot-app.dark{background:");
    expect(html).toContain("html.boot-marketing{background:#0a0b0c}");
    expect(html).toContain("body{margin:0}");
    // The shell names itself: a brand wordmark, not anonymous bars that
    // read as a blank white page at a glance.
    expect(html).toContain('class="boot-bar boot-logo">FIHRIST<');
  });

  it("entry CSS does not block first paint (round 4 white screen)", () => {
    // Vite's injected stylesheet is render-blocking: with it in <head>
    // the browser paints nothing until ~330KB of CSS arrives, boot
    // shell or not. The build must demote it to media="print" and
    // main.jsx must flip it on and gate shell removal on it applying.
    expect(vite).toContain("asyncEntryCss");
    expect(vite).toContain('media="print" data-async-css');
    expect(main).toContain("data-async-css");
    expect(main).toContain("asyncCss.media = 'all'");
    expect(main).toContain("asyncCss.sheet");
  });

  it("main.jsx removes the shell and primes the session check early", () => {
    expect(main).toContain("boot-shell");
    expect(main).toContain("primeSessionCheck()");
  });

  it("paints a pseudo-shell before the shell markup streams in", () => {
    // #boot-shell markup arrives after the whole ~15k head; a document
    // stalling mid-head painted nothing (white hard refresh). The
    // inline style's html::before/::after paint from ~2k in, under the
    // real shell, and main.jsx retires them with it (.boot-done).
    expect(html).toContain("html.boot-app::before");
    expect(html).toContain("html.boot-app::after");
    expect(html).toContain("html.boot-done::before,html.boot-done::after{display:none}");
    expect(main).toContain("classList.add('boot-done')");
    // Viewport is an early essential, ahead of the boot style.
    expect(html.indexOf('name="viewport"')).toBeLessThan(html.indexOf("#boot-shell{display"));
  });

  it("shell HTML is stale-while-revalidate with a stale-shell recovery (round 3)", () => {
    // must-revalidate made every repeat hard refresh white-wait on the
    // revalidation TTFB before first paint (white flash 3/3 live).
    // SWR paints the cached shell instantly; the boot script must keep
    // the recovery that makes a stale shell safe after a deploy.
    expect(vercel).toContain("public, max-age=0, stale-while-revalidate=86400");
    expect(html).toContain("vite:preloadError");
    // The preload-error handler must NOT preventDefault: Vite's helper
    // then swallows the failure and the dynamic import resolves
    // undefined, so React.lazy crashes reading `.default` of undefined
    // (production /inbox crash 2026-12-10) and the error boundary never
    // sees the chunk error it auto-reloads on. Let it propagate.
    expect(html).not.toContain("vite:preloadError',function(e){e.preventDefault()");
    expect(html).toContain("fihrist:boot-retry");
    expect(html).toContain("cache:'no-store'");
    expect(html).toContain("boot-done");
    // The service worker is the instant-paint mechanism for repeat
    // navigations (SWR alone does not apply to them in Chromium):
    // narrow scope, background refresh, no-store bypass for recovery.
    const sw = readFileSync(new URL("../../public/sw.js", import.meta.url), "utf8");
    expect(sw).toContain('request.mode !== "navigate"');
    expect(sw).toContain('request.cache === "no-store"');
    // Registration is in the inline boot script (head parse), never
    // load-gated in the entry bundle: a refresh before window load
    // left no worker installed and the white wait returned
    // (2026-12-09). updateViaCache:'none' so worker updates are
    // checked against the network, not a stale HTTP cache entry.
    expect(html).toContain("navigator.serviceWorker.register('/sw.js',{updateViaCache:'none'})");
    // Deploy mid-session reaches the open page (stale shell kept the
    // pre-fix WhatsApp row live 2026-12-16): worker notifies, page
    // reloads once, registration re-checks on focus/visibility.
    expect(sw).toContain("fihrist-shell-updated");
    expect(html).toContain("fihrist-shell-updated");
    expect(html).toContain("reg.update()");
    expect(main).not.toContain("serviceWorker.register");
    expect(main).not.toContain("window.addEventListener('load'");
    // The shell cache rule must name the app routes, not only
    // /index.html: Vercel matches headers on the request path, so
    // /dashboard shipped must-revalidate while /index.html shipped
    // stale-while-revalidate (measured on production 2026-12-09).
    expect(vercel).toContain('source: `/(${APP_PATH_PREFIXES.join("|")})/:path*`');
    expect(vercel).toContain('source: `/(${APP_PATH_PREFIXES.join("|")})`');
    expect(vercel).toContain('source: "/sw.js"');
    // Cold-route parity (live 2026-12-14): /brand-marketing/* and
    // /plans must be app routes in the boot shell AND the service
    // worker, not only in the Vercel rewrites — otherwise a cold load
    // paints the public marketing shell / bypasses the shell cache.
    expect(html).toContain("brand-marketing|plans");
    expect(sw).toContain("brand-marketing|plans");
  });

  it("shell is the first body element, ahead of preloads and JSON-LD", () => {
    // A browser paints nothing from a head-only document: everything
    // non-essential that used to precede the shell in <head> now
    // follows it, and the build relocates Vite's injected entry tags
    // after it too. SEO essentials stay in the lean head.
    const shellAt = html.indexOf('id="boot-shell"');
    expect(shellAt).toBeGreaterThan(html.indexOf("</head>"));
    expect(shellAt).toBeLessThan(html.indexOf('<script async src="/dict-preload.js">'));
    expect(shellAt).toBeLessThan(html.indexOf('type="application/ld+json"'));
    expect(html.indexOf("<title>")).toBeLessThan(html.indexOf("</head>"));
    expect(html.indexOf('property="og:title"')).toBeLessThan(html.indexOf("</head>"));
    expect(vite).toContain("modulepreload");
    expect(vite).toContain("injected.join");
  });

  it("React skeleton twin is visibly grey, not white-on-white tokens", () => {
    // Measured 2026-12-09: AppShellSkeleton rendered outside
    // [data-dashboard-theme-scope], where bg-background/bg-card are
    // white and bg-muted is hsl(var(--muted)) with --muted overridden
    // by a hex value (invalid -> transparent bars). The session-check
    // phase was a pure white screen: "white first frame, no skeleton"
    // on normal reload. The twin must carry the boot shell's explicit
    // palette and never go back to those tokens.
    expect(skeleton).toContain("bsk-bg");
    expect(skeleton).toContain("bsk-bar");
    expect(indexCss).toContain(".bsk-bg{background:hsl(0 0% 94%)}");
    expect(indexCss).toContain(".bsk-bar{background:hsl(0 0% 78%)}");
    expect(skeleton).not.toContain("bg-background");
    expect(skeleton).not.toContain("bg-muted");
    expect(skeleton).not.toContain("bg-card");
    expect(skeleton).not.toContain("bg-sidebar");
    // The inline auth shell was white-on-white the same way.
    expect(html).toContain("html.boot-auth{background:#f0f0f0}");
    expect(html).not.toContain("--boot-bg:#fff");
  });

  it("shell removal waits for React's first paint (double rAF)", () => {
    // A single rAF fires before the paint of the first commit;
    // removing the shell there presented a frame with neither shell
    // nor app painted.
    expect(main).toContain("requestAnimationFrame(() => requestAnimationFrame(removeBootShell))");
  });
});
