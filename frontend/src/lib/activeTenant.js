import { getTokens } from "@/lib/api";
import { activeApp } from "@/lib/apps";

/** Which workspace a settings screen is acting on.
 *
 * One answer, or none. Auth lives in an httpOnly session cookie now, so the JWT claim is read
 * only when the tokens are actually exposed (kept for the desktop shell); otherwise the answer is
 * the active app — the app the profile-card switcher / the last-used app resolved (lib/apps.js) —
 * and, for a single-membership account, that one membership. With more than one membership and
 * no active app the screens get `null` and disable their writes rather than guess — writing a
 * shop name, a currency or an offboarding export into the WRONG shop is not a mistake anyone
 * can undo from the UI. A multi-tenant account WITH an active app is no longer read-degraded:
 * its writes go to the active app's tenant.
 */
export function activeTenantId(user) {
  try {
    const payload = getTokens()?.access_token?.split(".")[1];
    const normalized = payload?.replace(/-/g, "+").replace(/_/g, "/");
    const tokenTenant = normalized
      ? JSON.parse(window.atob(normalized.padEnd(Math.ceil(normalized.length / 4) * 4, "="))).tenant_id
      : null;
    if (tokenTenant) return tokenTenant;
  } catch {
    // a token this browser cannot decode is not a reason to act on a guess
  }
  const app = activeApp(user);
  if (app?.tenant_id) return app.tenant_id;
  return user?.tenants?.length === 1 ? user.tenants[0].id : null;
}

/** The membership row for the workspace above: `{ id, name, slug, role_code }`, or null. */
export function activeTenant(user) {
  const id = activeTenantId(user);
  if (!id) return null;
  return user?.tenants?.find((item) => item.id === id) || null;
}
