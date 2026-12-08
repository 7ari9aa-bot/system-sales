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
    expect(scripts.length).toBeGreaterThanOrEqual(2);
    for (const body of scripts) {
      const hash = createHash("sha256").update(body).digest("base64");
      expect(vercel).toContain(`'sha256-${hash}'`);
    }
  });

  it("fonts and preload hints do not block first paint", () => {
    const withoutNoscript = html.replace(/<noscript>[\s\S]*?<\/noscript>/g, "");
    expect(withoutNoscript).not.toMatch(/<link href="https:\/\/fonts\.googleapis\.com[^>]*rel="stylesheet" \/>/);
    expect(html).toContain('<script async src="/dict-preload.js"></script>');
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
});
