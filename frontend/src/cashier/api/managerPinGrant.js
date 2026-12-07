/**
 * A manager-PIN override grant, kept in memory only (D15, settings round 2).
 *
 * A cashier who is not a manager can still void an invoice (or do any other
 * override-gated POS action) once a manager approves with their PIN: the
 * backend mints a grant token bound to that cashier and that tenant, valid
 * for 10 minutes. The token lives here — a module variable, never
 * localStorage, never a cookie — so closing the tab or reloading the page
 * drops it, and no other tab can pick it up. posApi attaches it to every
 * POS call while it is live; after its expiry the header is simply not
 * sent and the backend refuses the override again.
 */
const GRANT_HEADER = "X-Manager-PIN-Grant";

let grant = null; // { token, expiresAt }

export function setManagerPinGrant(token, expiresInSeconds = 600) {
  grant = {
    token: String(token),
    expiresAt: Date.now() + Math.max(0, Number(expiresInSeconds) || 0) * 1000,
  };
}

export function clearManagerPinGrant() {
  grant = null;
}

/** The live token, or null once expired / never set / revoked. */
export function getManagerPinGrant() {
  if (!grant) return null;
  if (Date.now() >= grant.expiresAt) {
    grant = null;
    return null;
  }
  return grant.token;
}

export function managerPinGrantHeaders(headers = {}) {
  const token = getManagerPinGrant();
  if (!token) return headers;
  return { ...headers, [GRANT_HEADER]: token };
}

export { GRANT_HEADER };
