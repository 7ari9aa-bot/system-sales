import { activeTenant } from "@/lib/activeTenant";

/** The store/brand name of the account's active workspace, or null when the
 * workspace cannot be resolved (no membership, or more than one and no token
 * claim to pick one).
 *
 * This is the tenant name the owner gave at registration — never derived
 * from the email. The email local part names the PERSON at most (the
 * registration fallback for `full_name`); it never names the store. */
export function brandNameOf(user) {
  const name = activeTenant(user)?.name;
  return typeof name === "string" && name.trim() !== "" ? name.trim() : null;
}

/** The email local part with separators turned into spaces — the last-resort
 * label when neither a brand name nor a personal name is stored. */
export function emailLocalLabel(user) {
  return (
    String(user?.email || "")
      .split("@")[0]
      ?.replace(/[._-]+/g, " ")
      .trim() || ""
  );
}

/** The primary label for every account surface: the BRAND name, never the
 * email. Fallback chain: brand → the person's full_name → email local part.
 * The email address itself only ever appears as a secondary line inside the
 * opened account menu, never as the primary label. */
export function accountPrimaryName(user) {
  return brandNameOf(user) || String(user?.full_name || "").trim() || emailLocalLabel(user) || "";
}
