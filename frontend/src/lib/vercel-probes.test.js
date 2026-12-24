import { describe, expect, it } from "vitest";
import { createVercelConfig } from "../../vercel.mjs";

/**
 * The backend answers its liveness probes at the root (/healthz, /readyz), so the
 * frontend has to hand those two paths to it. Before this, fihrist.world/readyz
 * returned the SPA's 404 and every uptime check reported the site as down.
 */
describe("vercel probe routing", () => {
  const config = createVercelConfig({ environment: "production" });
  const rewrites = config.rewrites ?? [];
  const find = (source) => rewrites.find((r) => r.source === source);

  it("proxies /readyz and /healthz to the backend root", () => {
    for (const path of ["/readyz", "/healthz"]) {
      const rule = find(path);
      expect(rule, `${path} has no rewrite`).toBeTruthy();
      expect(rule.destination).toMatch(/\/readyz$|\/healthz$/);
      expect(rule.destination).not.toContain("/api/v1");
    }
  });

  it("keeps the API prefix on the API rewrites", () => {
    expect(find("/api/v1/:path*")?.destination).toContain("/api/v1/:path*");
  });

  it("leaves a preview build without any backend rewrite", () => {
    const preview = createVercelConfig({ environment: "preview" });
    const sources = (preview.rewrites ?? []).map((r) => r.source);
    expect(sources).not.toContain("/readyz");
    expect(sources).not.toContain("/api/v1/:path*");
  });
});

/**
 * The voice call streams PCM over a websocket to the API. Vercel proxies HTTP
 * rewrites but does not upgrade websockets, so the socket targets the API origin
 * directly — and the browser refuses it unless connect-src names that origin.
 * Measured on production: the call created a session (201), minted a ticket (200),
 * and then nothing reached the server, because this directive blocked it.
 */
describe("content security policy for the voice socket", () => {
  const csp = createVercelConfig({ environment: "production" })
    .headers[0].headers.find((h) => h.key === "Content-Security-Policy").value;
  const connectSrc = csp.match(/connect-src ([^;]+)/)[1].split(/\s+/);

  it("allows the API websocket origin the call actually opens", () => {
    expect(connectSrc).toContain("wss://p01--system-sales--smkyc4wjfbtq.code.run");
  });

  it("still keeps the REST API same-origin and Meta's own hosts", () => {
    expect(connectSrc).toContain("'self'");
    expect(connectSrc).toContain("https://graph.facebook.com");
    expect(connectSrc).not.toContain("ws:");
  });

  it("names no websocket origin when the deployment has no backend", () => {
    const preview = createVercelConfig({ environment: "preview" })
      .headers[0].headers.find((h) => h.key === "Content-Security-Policy").value;
    expect(preview).not.toContain("wss://");
  });
});

describe("root redirect + trailing slash (loading-review2)", () => {
  const config = createVercelConfig({ environment: "production" });

  it("root 307 is shared-cacheable, never pinned on a device", () => {
    const root = config.redirects.find((r) => r.source === "/");
    expect(root.destination).toBe("/eg/ar");
    expect(root.permanent).toBe(false);
    const header = config.headers.find((h) => h.source === "/");
    expect(header).toBeTruthy();
    const cc = header.headers.find((h) => h.key === "Cache-Control").value;
    expect(cc).toContain("s-maxage=86400");
    expect(cc).toContain("max-age=0");
  });

  it("trailing-slash app URLs canonicalise instead of 404ing", () => {
    const sources = config.redirects.map((r) => r.source);
    expect(sources.some((src) => src.includes("dashboard") && src.endsWith(")/"))).toBe(true);
    expect(sources.some((src) => src.includes(":rest+/"))).toBe(true);
    const nested = config.redirects.find((r) => r.source.includes(":rest+/"));
    expect(nested.destination).toBe("/:prefix/:rest+");
  });
});

/**
 * The hosted website-chat widget is the one page shops embed in an
 * iframe on their own site. The blanket rule (frame-ancestors 'none',
 * X-Frame-Options DENY) must exclude exactly that page, and the widget
 * rule must open framing to https shops without loosening anything else.
 */
describe("webchat widget framing", () => {
  const config = createVercelConfig({ environment: "production" });
  const blanket = config.headers[0];
  const widget = config.headers.find((h) => h.source === "/webchat-widget.html");

  it("excludes only the widget page from the blanket deny", () => {
    const re = new RegExp(`^${blanket.source}$`);
    expect(re.test("/dashboard")).toBe(true);
    expect(re.test("/settings/channels")).toBe(true);
    expect(re.test("/webchat-widget.html")).toBe(false);
    expect(re.test("/webchat-widget.js")).toBe(true);
    const csp = blanket.headers.find((h) => h.key === "Content-Security-Policy").value;
    expect(csp).toContain("frame-ancestors 'none'");
  });

  it("lets https shops frame the widget, nothing more", () => {
    expect(widget).toBeTruthy();
    const csp = widget.headers.find((h) => h.key === "Content-Security-Policy").value;
    expect(csp).toContain("frame-ancestors https:");
    expect(csp).toContain("script-src 'self'");
    expect(csp).toContain("connect-src 'self'");
    expect(widget.headers.some((h) => h.key === "X-Frame-Options")).toBe(false);
  });
});
