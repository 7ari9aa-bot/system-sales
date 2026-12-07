/**
 * Client for the manager-PIN flow (D15, settings round 2).
 *
 * The PIN itself is never stored on this side: set/change sends the digits
 * once over the session and the backend keeps only a hash. verifyPin mints
 * a 10-minute grant (kept in memory only — see managerPinGrant.js) that
 * posApi then attaches to override-gated POS calls. A wrong PIN, a manager
 * without a PIN, and a manager without the override permission are all
 * refused identically by the backend, so the UI cannot tell the cashier
 * which half failed — that is deliberate.
 */
import { api } from "@/lib/api";
import {
  clearManagerPinGrant,
  getManagerPinGrant,
  setManagerPinGrant,
} from "./managerPinGrant";

export const managerPins = {
  /** Managers who may approve with a PIN: [{ user_id, name }] — never whether they have a PIN. */
  listManagers: () => api("/pos/manager-pins/managers"),
  /** Whether the signed-in manager already has a PIN: { has_pin }. */
  getMe: () => api("/pos/manager-pins/me"),
  /** Set a PIN (first time), or change it when current_pin is also given. */
  setPin: ({ pin, currentPin }) =>
    api("/pos/manager-pins", {
      method: "POST",
      body: { pin, ...(currentPin ? { current_pin: currentPin } : {}) },
    }),
  /** Remove the signed-in manager's PIN (current PIN required). */
  deletePin: ({ currentPin }) =>
    api("/pos/manager-pins/me", { method: "DELETE", body: { current_pin: currentPin } }),
  /** Verify a manager's PIN; on success stores the grant and returns it. */
  verifyPin: async ({ managerUserId, pin }) => {
    const res = await api("/pos/manager-pins/verify", {
      method: "POST",
      body: { manager_user_id: managerUserId, pin },
    });
    setManagerPinGrant(res?.grant_token, res?.expires_in_seconds);
    return res;
  },
  /** End the live grant early (the cashier signs out, the till changes hands). */
  revokeGrant: async () => {
    const token = getManagerPinGrant();
    clearManagerPinGrant();
    if (token) {
      await api("/pos/manager-pins/revoke", { method: "POST", body: { grant_token: token } });
    }
  },
};
