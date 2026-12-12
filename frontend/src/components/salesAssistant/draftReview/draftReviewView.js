/**
 * Pure view logic for the L2 draft review card/queue (Phase 11 Team B).
 * Operand grouping, totals, exceptions and expiry text are reused from
 * planApprovalView.js — same plan shapes, same honest rendering. Only
 * the state machine differs: pending-review / dismissed / expired /
 * superseded, with no decided/approved state anywhere.
 */

/**
 * Card state. A pending-review draft past its expiry IS expired on
 * screen even before a server sweep marks it — the owner must never
 * see a dismiss button for a draft the backend will refuse.
 */
export function deriveDraftState(data, now = Date.now()) {
  if (!data) return "invalid";
  if (
    data.status === "pending-review" &&
    (data.isExpired || Date.parse(data.expiresAt) <= now)
  ) {
    return "expired";
  }
  return data.status; // pending-review|dismissed|expired|superseded
}

/**
 * Queue order: drafts still awaiting review first (soonest expiry
 * first, so nothing quietly lapses at the bottom), then terminal
 * states in server order. Stable for equal keys.
 */
export function orderDraftQueue(items, now = Date.now()) {
  return [...(items ?? [])]
    .map((item, index) => ({ item, index, state: deriveDraftState(item, now) }))
    .sort((a, b) => {
      const aPending = a.state === "pending-review" ? 0 : 1;
      const bPending = b.state === "pending-review" ? 0 : 1;
      if (aPending !== bPending) return aPending - bPending;
      if (aPending === 0) {
        const byExpiry = Date.parse(a.item.expiresAt) - Date.parse(b.item.expiresAt);
        if (byExpiry !== 0) return byExpiry;
      }
      return a.index - b.index;
    })
    .map(({ item }) => item);
}

export function pendingReviewCount(items, now = Date.now()) {
  return (items ?? []).filter((item) => deriveDraftState(item, now) === "pending-review")
    .length;
}
