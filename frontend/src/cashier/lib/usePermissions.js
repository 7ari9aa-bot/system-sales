/**
 * What the signed-in cashier may write, read from the SAME fact the Settings Center reads.
 *
 * The cashier screens decided nothing: every write control was drawn for everyone, so a `staff`
 * member saw «حفظ» on stock, pressed it, and the API answered 403 (measured live on
 * fihrist.world: POST /inventory/movements 403 and PUT /settings/* 403). The grant already
 * exists — `/roles/me` returns the caller's own codes, computed by the same dependency that
 * gates every route — and `lib/settingsAccess.js` already caches that one read.
 *
 * This module is the cashier half: one cached read, one rule. It is NOT the authorization
 * boundary and must never be treated as one — the server still refuses every request on its
 * own. Disabling a control is courtesy; the 403 is the rule.
 */
import { useEffect, useState } from "react";
import { loadSettingsAccess } from "@/lib/settingsAccess";

/** The codes the cashier's write paths are gated by, spelled exactly as the backend spells them. */
export const INVENTORY_WRITE = "inventory:write";
export const PRODUCTS_WRITE = "products:write";
export const CUSTOMERS_WRITE = "customers:write";
// المصروفات بتتكتب على `orders:write` (expenses/router.py)، والموردين على `inventory:write`
// (purchasing/router.py) — الأسماء دي من الخادم نفسه، مش اختراع للواجهة.
export const ORDERS_WRITE = "orders:write";
// تخفيض الموسم على `pos:override` في الخادم (core/profit_report.py ProfitGate).
export const POS_OVERRIDE = "pos:override";
// Purchases 100%: mirror purchasing/router.py EXACTLY — read is
// purchasing:read OR inventory:write, write is inventory:write, pay is
// purchasing:pay alone. There is no purchasing:write code server-side,
// and inventory:write does NOT imply pay (that was the old FE-only rule
// that enabled a pay button the server then 403'd).
export const PURCHASING_READ = "purchasing:read";
export const PURCHASING_PAY = "purchasing:pay";

/**
 * May this member do `action` ("read" | "write" | "pay") in purchasing?
 * Unknown access stays permissive (server 403 decides), same rule as mayWrite.
 */
export function mayPurchase(access, action) {
  if (!access || access.unknown) return true;
  const has = (code) => Boolean(access.permissions?.has?.(code));
  if (action === "read") return has(PURCHASING_READ) || has(INVENTORY_WRITE);
  if (action === "write") return has(INVENTORY_WRITE);
  if (action === "pay") return has(PURCHASING_PAY);
  return false;
}

/**
 * May this member perform `code`? Pure, so the rule is testable without a browser.
 *
 * Unknown is NOT denial: while `/roles/me` is still loading — or after it failed on a flaky
 * network — the control stays usable and the server's own 403 decides. Reading an unknown
 * answer as "no permission" would lock a real owner out of their own stock screen.
 */
export function mayWrite(access, code) {
  if (!access || access.unknown) return true;
  return Boolean(access.permissions?.has?.(code));
}

/**
 * The caller's access for a cashier screen: `{ roleCode, permissions:Set }`, or
 * `{ unknown: true }` when the read failed, or `null` while it is still in flight.
 */
export function usePermissions() {
  const [access, setAccess] = useState(null);

  useEffect(() => {
    let live = true;
    loadSettingsAccess()
      .then((answer) => {
        if (live) setAccess(answer);
      })
      .catch(() => {
        if (live) setAccess({ unknown: true });
      });
    return () => {
      live = false;
    };
  }, []);

  return access;
}
