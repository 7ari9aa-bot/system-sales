/**
 * Pure view logic for the plan approval card (Phase 7 Team B).
 * No React, no fetching: state derivation, grouped summary, high-impact
 * flags and expiry text — all unit-testable with an explicit `now`.
 * Input is PlanApprovalCardData from planApprovalContract.js.
 */

/**
 * Card state. A pending request past its expiry IS expired on screen
 * even before the server sweep marks it — the owner must never see an
 * approve button for a plan the backend will refuse.
 */
export function deriveCardState(data, now = Date.now()) {
  if (!data) return "invalid";
  if (data.status === "pending" && (data.isExpired || Date.parse(data.expiresAt) <= now)) {
    return "expired";
  }
  // Server says not decidable (plan missing, already handled, ...):
  // never offer buttons the backend would refuse.
  if (data.status === "pending" && data.decidable !== true) return "not_decidable";
  return data.status; // pending|approved|rejected|expired|superseded|reapproval_required|not_decidable
}

export function isDecided(state) {
  return state === "approved" || state === "rejected";
}

/** Approving needs an explicit second confirm when it cannot be undone
 *  or when it moves money / leaves the store (L4). */
export function approveNeedsConfirm(data) {
  return data.risk === "L4" || data.reversibility === "irreversible";
}

/**
 * Grouped summary: one row per entity+field with count and summed
 * money/quantity operands, so a 40-row plan reads as a few lines.
 * Order is first-seen (server order is the plan's order).
 */
export function groupChanges(changes) {
  const groups = [];
  const byKey = new Map();
  for (const change of changes ?? []) {
    const key = `${change.entity}\u0000${change.field}`;
    let group = byKey.get(key);
    if (!group) {
      group = {
        key,
        entity: change.entity,
        field: change.field,
        count: 0,
        amountMinorTotal: null,
        quantityTotal: null,
        items: [],
      };
      byKey.set(key, group);
      groups.push(group);
    }
    group.count += 1;
    if (change.amountMinor !== null) {
      group.amountMinorTotal = (group.amountMinorTotal ?? 0) + change.amountMinor;
    }
    if (change.quantity !== null) {
      group.quantityTotal = (group.quantityTotal ?? 0) + change.quantity;
    }
    group.items.push(change);
  }
  return groups;
}

/** Totals across the whole plan for the summary line. */
export function planTotals(data) {
  let amountMinorTotal = null;
  let quantityTotal = null;
  for (const change of data.changes) {
    if (change.amountMinor !== null) {
      amountMinorTotal = (amountMinorTotal ?? 0) + change.amountMinor;
    }
    if (change.quantity !== null) {
      quantityTotal = (quantityTotal ?? 0) + change.quantity;
    }
  }
  return { changeCount: data.changes.length, amountMinorTotal, quantityTotal };
}

/**
 * Why this plan deserves a careful read, as i18n-key suffixes the card
 * renders as labelled badges (never colour alone). Display only — the
 * backend risk level remains the authority.
 */
export function highImpactReasons(data) {
  // Risk and reversibility already render as their own badges; impact
  // badges add only what those do not say (money moving, exceptions).
  const reasons = [];
  if (data.changes.some((change) => change.amountMinor !== null && change.amountMinor !== 0)) {
    reasons.push("money");
  }
  if (data.exceptions.length > 0) reasons.push("exceptions");
  return reasons;
}

/** Short hash for the card; the full hash stays in the title/tooltip. */
export function shortHash(hash) {
  const value = String(hash ?? "");
  return value.length > 12 ? `${value.slice(0, 8)}…${value.slice(-4)}` : value;
}

/**
 * Remaining approval window as {kind, value} for i18n rendering:
 * minutes under an hour (L4 TTL is 15m), hours above. Null when past.
 */
export function expiryRemaining(expiresAt, now = Date.now()) {
  const ms = Date.parse(expiresAt) - now;
  if (!Number.isFinite(ms) || ms <= 0) return null;
  const minutes = Math.ceil(ms / 60_000);
  if (minutes < 60) return { kind: "minutes", value: minutes };
  return { kind: "hours", value: Math.ceil(minutes / 60) };
}

/** Display value for a before/after operand. Objects never dump as raw
 *  JSON with ids; the server label/summary carries the human meaning. */
export function operandDisplay(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "✓" : "✗";
  if (typeof value === "object") return "…";
  return String(value);
}
