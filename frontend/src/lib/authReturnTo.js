// Shared by the auth pages (Login, Register, and any page that resumes a flow
// after sign-in, e.g. the MCP OAuth consent page). Keep the redirect
// validation in one place — it is security-sensitive and easy to drift.

// Resolve a raw ?returnTo= value to a safe same-origin path, else "/dashboard".
// Pure (takes the raw value, not window) so the app picker and the code
// screens can validate the returnTo they carry in their own query string.
//
// The same-origin check alone is not enough: a value like /.//evil.com or
// /\evil.com parses same-origin but normalizes to a protocol-relative
// //evil.com when assigned to location.href — an open redirect. So require the
// resolved path to be exactly one leading slash (no "//" prefix, no backslash).
export function resolveReturnTo(raw) {
  if (!raw) return "/dashboard";
  // Tests run in node with no window: any fixed origin validates the same way.
  const origin = typeof window !== "undefined" ? window.location.origin : "http://localhost";
  try {
    const url = new URL(raw, origin);
    if (url.origin !== origin) return "/dashboard";
    // Only access_token/clear_access_token are still URL-read by app-params.js, but the
    // whole bootstrap set stays stripped: one going back to a URL read must not silently
    // become injectable again. Normal app-flow params (e.g. the OAuth consent ctx) are kept.
    for (const p of ["access_token", "clear_access_token", "app_id", "app_base_url", "functions_version", "from_url"]) {
      url.searchParams.delete(p);
    }
    const path = url.pathname + url.search;
    if (!path.startsWith("/") || path.startsWith("//") || path.includes("\\")) return "/dashboard";
    return path;
  } catch {
    return "/dashboard";
  }
}

// Resolve ?returnTo= to a safe same-origin path, else "/dashboard".
export function safeReturnTo() {
  return resolveReturnTo(new URLSearchParams(window.location.search).get("returnTo"));
}
