import assert from "node:assert/strict";
import { createVercelConfig } from "../vercel.mjs";

const production = createVercelConfig({ environment: "production" });
const previewWithoutApi = createVercelConfig({ environment: "preview" });
const previewWithStaging = createVercelConfig({
  environment: "preview",
  backendApiOrigin: "https://api-staging.example.test",
});

// Every response except the hosted webchat widget, which shops embed in
// an iframe on their own site and which carries its own rule below.
const globalRule = production.headers?.find(
  (rule) => rule.source === "/((?!webchat-widget\\.html$).*)",
);
assert.ok(globalRule, "Vercel must apply the security policy to every response");

const widgetRule = production.headers?.find((rule) => rule.source === "/webchat-widget.html");
assert.ok(widgetRule, "The webchat widget must carry its own header rule");
const widgetHeaders = new Map(widgetRule.headers.map(({ key, value }) => [key.toLowerCase(), value]));
assert.equal(widgetHeaders.has("x-frame-options"), false, "Widget must stay embeddable (no X-Frame-Options)");
assert.ok(
  widgetHeaders.get("content-security-policy")?.includes("frame-ancestors https:"),
  "Widget CSP must allow https shops to frame it",
);
assert.ok(
  widgetHeaders.get("content-security-policy")?.includes("object-src 'none'"),
  "Widget CSP keeps object-src locked",
);

const headers = new Map(globalRule.headers.map(({ key, value }) => [key.toLowerCase(), value]));
for (const header of [
  "content-security-policy",
  "referrer-policy",
  "x-content-type-options",
  "x-frame-options",
  "permissions-policy",
  "strict-transport-security",
]) {
  assert.ok(headers.has(header), `Missing required response header: ${header}`);
}

const csp = headers.get("content-security-policy");
for (const directive of [
  "default-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "frame-ancestors 'none'",
  "script-src 'self'",
  "upgrade-insecure-requests",
]) {
  assert.ok(csp.includes(directive), `CSP is missing ${directive}`);
}

// Dictation in the sales assistant needs the microphone for our own origin. A blanket
// microphone=() silently blocks it in Chrome without ever asking the user.
const permissions = headers.get("permissions-policy");
assert.ok(/(^|,\s*)microphone=\(self\)/.test(permissions), `microphone must be allowed for self only, got: ${permissions}`);
assert.ok(/(^|,\s*)camera=\(\)/.test(permissions), "camera must stay blocked");
assert.ok(/(^|,\s*)geolocation=\(\)/.test(permissions), "geolocation must stay blocked");

assert.equal(headers.get("x-content-type-options"), "nosniff");
assert.equal(headers.get("x-frame-options"), "DENY");
assert.ok(csp.includes("connect-src 'self'"), "API requests should stay same-origin through the Vercel proxy");
assert.ok(
  csp.includes("wss://p01--system-sales--smkyc4wjfbtq.code.run"),
  "The voice socket connects to the API origin, so the CSP must allow it",
);
assert.ok(
  production.rewrites.some((rule) => rule.destination.startsWith("https://p01--system-sales--smkyc4wjfbtq.code.run/")),
  "Production must keep its configured backend proxy",
);
assert.equal(
  previewWithoutApi.rewrites.some((rule) => rule.source.startsWith("/api/")),
  false,
  "Preview must not route API requests to production by default",
);
assert.ok(
  previewWithStaging.rewrites.some((rule) => rule.destination.startsWith("https://api-staging.example.test/")),
  "A preview can use an explicitly configured staging backend",
);
assert.throws(
  () => createVercelConfig({
    environment: "preview",
    backendApiOrigin: "https://p01--system-sales--smkyc4wjfbtq.code.run",
  }),
  /Non-production deployments cannot route to the production backend/,
);
assert.equal(
  previewWithStaging.rewrites.some((rule) => rule.destination.includes("api-production-8f51")),
  false,
  "Preview must not fall back to production when a staging backend is configured",
);

console.log("Vercel security headers and production/preview API isolation are valid.");

// Hashed build assets are immutable by construction (content hash in the
// file name): they must carry a year-long immutable cache, and the HTML
// shell that names them must revalidate so deploys are picked up.
const assetRule = production.headers?.find((rule) => rule.source === "/assets/(.*)");
assert.ok(assetRule, "Vercel must cache hashed /assets/* immutably");
assert.equal(
  assetRule.headers.find((h) => h.key === "Cache-Control")?.value,
  "public, max-age=31536000, immutable",
);
const shellRule = production.headers?.find((rule) => rule.source === "/index.html");
assert.ok(shellRule, "index.html must carry a cache rule");
// Live-review round 3: stale-while-revalidate so repeat hard refreshes
// paint the cached shell instantly instead of white-waiting on
// revalidation; the boot script's stale-shell recovery covers the
// purged-asset risk. must-revalidate would reinstate the white flash.
assert.equal(
  shellRule.headers.find((h) => h.key === "Cache-Control")?.value,
  "public, max-age=0, stale-while-revalidate=86400",
);
// Boot-white root cause (2026-12-09): headers match the REQUEST path,
// not the rewrite destination, so an /index.html-only rule left
// /dashboard on the platform default must-revalidate (measured on
// production). Every app-route shell rule must carry the same value.
const appShellRules = production.headers?.filter((rule) =>
  rule.source.includes("dashboard") && rule.source.includes("settings"),
);
assert.equal(appShellRules?.length, 2, "app routes must carry shell cache rules (bare + nested)");
for (const rule of appShellRules) {
  assert.equal(
    rule.headers.find((h) => h.key === "Cache-Control")?.value,
    "public, max-age=0, stale-while-revalidate=86400",
  );
}
// The SPA rewrite must never swallow asset misses: a purged chunk must 404
// as a chunk, not answer 200 with index.html (HTML parse error in disguise).
assert.equal(
  production.rewrites.some((rule) => rule.source.includes("assets")),
  false,
  "No rewrite may match /assets/*",
);
