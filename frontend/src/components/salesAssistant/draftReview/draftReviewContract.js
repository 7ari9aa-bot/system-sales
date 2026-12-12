/**
 * FIHRIST v2 Phase 11 — L2 DRAFT REVIEW client contract.
 *
 * Review/dismiss ONLY. This surface is deliberately NOT an approval:
 * Phase 10 proved L2 drafts take no approval record (policy/runtime/DB
 * all refuse), so this card never offers an approve action and never
 * queues anything. The writes are a hash-bound review-mark and a
 * hash-bound dismiss, both screen-only. Wording on the card must
 * never promise otherwise.
 *
 * FLAG OFF BY DEFAULT: nothing renders or fetches unless
 * VITE_FIHRIST_V2_DRAFT_REVIEW_CARD=1. This frontend flag is separate
 * from the backend AI_V2_DRAFT_REVIEW flag (off|shadow, default off);
 * both must be enabled deliberately, and a backend 404 here is silent.
 *
 * === REAL BACKEND CONTRACT (Team A, reconciled at integration) ===
 * This file is the ONLY place that knows the wire shape. All paths
 * under /api/v1 with tenant auth context:
 *
 *   GET  /ai/v2/draft-reviews?limit=50
 *     -> { items: [card], count, truncated: bool, executed: false }
 *   GET  /ai/v2/draft-reviews/{plan_id} -> card
 *   POST /ai/v2/draft-reviews/{plan_id}/review
 *   POST /ai/v2/draft-reviews/{plan_id}/dismiss
 *     body { expected_changes_hash }  (closed schema — a client-sent
 *     screen_confirmed is refused 422; channel is server-derived)
 *     -> card + { action: "reviewed"|"dismissed"|"expired",
 *                 idempotent_replay: bool }
 *
 *   card = { plan_id, task_id, task_status, capability, risk:
 *     "l2_draft", approval_kind: "none", approval_status:
 *     "not_requested_l2_draft", status: "prepared"|"dismissed"|
 *     "expired"|"superseded", state: "prepared"|"reviewed"|
 *     "dismissed"|"expired"|"superseded", reviewable, is_expired,
 *     reviewed_at, dismissed_at, changes_hash, prepared_at,
 *     operands_as_of, drift_checked, drift_detected,
 *     drift_checked_at, drifted_scope_ids[], drift_check_reason,
 *     prepare_era: "shadow", draft_only: true,
 *     apply_available: false, amount_minor_total, quantity_total,
 *     created_at, expires_at, currency, executed: false,
 *     execution_queued: false,
 *     plan: { plan_id, status, summary, changes[] {entity, entity_id,
 *       field, before, after, amount_minor, quantity}, changes_hash,
 *       scope, exceptions[], risk, capability, expires_at, ... } }
 *
 *   task_status: "waiting_input" (review task awaiting the merchant)
 *     | "cancelled" (dismissed) | "expired" | null (legacy plan with
 *     no task row). A queued/running/waiting_approval/completed/
 *     failed task status on an L2 draft is a claimable-work lie and
 *     fails closed below.
 *
 * Shadow era, honestly: every L2 prepare is shadow-only today, so the
 * backend stamps prepare_era "shadow" with draft_only true and
 * apply_available false. Surfacing those drafts is exactly what
 * enabling BOTH flags means — a draft-only review list, nothing
 * executed, no apply path, 60m TTL bounding any backlog. A shadow
 * payload WITHOUT the draft-only stamps, or with apply available,
 * still fails closed. (Per-tenant enable-time era stamp remains a
 * named backend residual before any tenant flag-on.)
 *
 * Fail-closed normalization: unknown capability (anything but the
 * four L2 caps — import staging and L3/L4 plans do NOT belong here),
 * risk other than l2_draft, approval_kind/approval_status claiming
 * an approval exists, executed/execution_queued true, missing
 * plan_id/hash/expiry, unknown status/state (incl. approved/
 * rejected — an L2 draft can be neither), plan/card hash or plan_id
 * disagreement, and claimable task statuses all normalize to null
 * (error state, no dismiss button) — never a guess. Dismissed is its
 * own terminal vocabulary, never "rejected". Operands render from
 * the stored plan only, never model prose (the summary is carried
 * but not rendered); prepared_at is the as-prepared timestamp and
 * drift_checked false is labelled as not rechecked, never as fresh.
 * Phase 12: the LIST never rechecks drift (drift_check_reason
 * "detail_only" — the purchase reader scans the whole branch, the
 * product reader is per-card); opening a card's details fetches the
 * detail read, which re-reads the current snapshot server-side and
 * hash-compares it with the prepared one. Clean, drifted,
 * unchecked and check-failed are four distinct labels; operands on
 * screen never change either way.
 *
 * Errors (unified envelope, ApiError status/code): 404 not_found
 * (also flag-off / cross-tenant / no permission — silent in the
 * queue), 409 draft_hash_mismatch, 409 draft_not_reviewable, 400/422
 * validation_error. Acting after expiry is NOT an error: it returns
 * 200 with action "expired".
 */
import { api } from "@/lib/api";

/** The four L2 prepare capabilities this surface may render. */
export const DRAFT_REVIEW_CAPABILITIES = new Set([
  "product.plan_update",
  "product.plan_variant_add",
  "purchase.plan_draft",
  "stock.adjustment_prepare",
]);

export const DRAFT_REVIEW_CARD_FLAG = "VITE_FIHRIST_V2_DRAFT_REVIEW_CARD";

/** Pure so the OFF default is testable without stubbing import.meta. */
export function draftReviewCardEnabled(env) {
  return env?.[DRAFT_REVIEW_CARD_FLAG] === "1";
}

export function isDraftReviewCardEnabled() {
  return draftReviewCardEnabled(import.meta.env);
}

// Backend state -> card status. "reviewed" is still pending-review
// (the mark is not a decision; dismiss stays available).
const STATE_MAP = {
  prepared: "pending-review",
  reviewed: "pending-review",
  dismissed: "dismissed",
  expired: "expired",
  superseded: "superseded",
};

// Real review-task statuses -> label keys. Anything claimable or
// approval-shaped on an L2 draft fails closed (null payload).
const TASK_STATUS_MAP = {
  waiting_input: "waiting_review",
  cancelled: "cancelled",
  expired: "expired",
};

function finiteOrNull(value) {
  const n = typeof value === "number" ? value : Number(value);
  return value === null || value === undefined || value === "" || !Number.isFinite(n)
    ? null
    : n;
}

/** Raw backend card -> DraftReviewData | null (fail-closed). */
export function normalizeDraftReview(raw) {
  if (!raw || typeof raw !== "object") return null;
  if (raw.executed !== false || raw.execution_queued !== false) return null;
  // No approval exists or is being asked for — anything else is not
  // this surface.
  if (raw.approval_kind !== "none") return null;
  if (raw.approval_status !== "not_requested_l2_draft") return null;
  // Shadow-era drafts surface only as explicitly draft-only cards.
  if (raw.prepare_era !== "shadow") return null;
  if (raw.draft_only !== true || raw.apply_available !== false) return null;
  const plan = raw.plan && typeof raw.plan === "object" ? raw.plan : null;
  if (!plan) return null;

  const capability = String(raw.capability ?? "");
  if (!DRAFT_REVIEW_CAPABILITIES.has(capability)) return null;
  if (plan.capability !== capability) return null;
  if (String(raw.risk ?? "").toLowerCase() !== "l2_draft") return null;
  if (String(plan.risk ?? "").toLowerCase() !== "l2_draft") return null;

  const planId = raw.plan_id ?? null;
  const changesHash = raw.changes_hash ?? null;
  const expiresAt = raw.expires_at ?? null;
  const state = String(raw.state ?? "").trim().toLowerCase();
  const status = STATE_MAP[state] ?? null;
  if (!planId || !changesHash || !status) return null;
  if (plan.plan_id !== planId) return null;
  if (plan.changes_hash !== changesHash) return null;
  if (!expiresAt || Number.isNaN(Date.parse(expiresAt))) return null;
  // Plan status and card state must agree; approved/rejected can
  // never appear for an L2 draft and refuse here.
  const planStatus = String(raw.status ?? "").trim().toLowerCase();
  if (planStatus !== String(plan.status ?? "").trim().toLowerCase()) return null;
  if (status === "pending-review" && planStatus !== "prepared") return null;
  if (status !== "pending-review" && planStatus !== status && !(status === "expired" && planStatus === "prepared")) {
    return null;
  }

  const taskStatusRaw =
    raw.task_status === null || raw.task_status === undefined
      ? null
      : String(raw.task_status).trim().toLowerCase();
  if (taskStatusRaw !== null && !(taskStatusRaw in TASK_STATUS_MAP)) return null;

  const scope = plan.scope && typeof plan.scope === "object" ? plan.scope : {};
  const rawChanges = Array.isArray(plan.changes) ? plan.changes : [];
  const changes = rawChanges.map((change) => ({
    entity: String(change?.entity ?? ""),
    entityId: String(change?.entity_id ?? ""),
    field: String(change?.field ?? ""),
    before: change?.before ?? null,
    after: change?.after ?? null,
    amountMinor: finiteOrNull(change?.amount_minor),
    quantity: finiteOrNull(change?.quantity),
    label: null,
  }));
  const rawExceptions = Array.isArray(plan.exceptions) ? plan.exceptions : [];

  return {
    planId: String(planId),
    taskId: raw.task_id ?? null,
    taskStatus: taskStatusRaw ? TASK_STATUS_MAP[taskStatusRaw] : null,
    status,
    reviewed: state === "reviewed" || Boolean(raw.reviewed_at),
    capability,
    summary: String(plan.summary ?? ""),
    changesHash: String(changesHash),
    expiresAt: String(expiresAt),
    createdAt: raw.prepared_at ?? raw.created_at ?? plan.created_at ?? null,
    // Checked only when the verdict is a real boolean; an
    // inconsistent payload (checked without a verdict) reads as
    // unchecked, never as clean.
    drifted: raw.drift_checked === true && raw.drift_detected === true,
    driftChecked:
      raw.drift_checked === true &&
      (raw.drift_detected === true || raw.drift_detected === false),
    driftCheckedAt:
      raw.drift_checked === true && raw.drift_checked_at ? String(raw.drift_checked_at) : null,
    driftedScopeIds: Array.isArray(raw.drifted_scope_ids)
      ? raw.drifted_scope_ids.map((id) => String(id)).slice(0, 50)
      : [],
    driftCheckReason:
      raw.drift_checked === true
        ? null
        : raw.drift_check_reason
          ? String(raw.drift_check_reason)
          : null,
    dismissedAt: raw.dismissed_at ?? null,
    currency: raw.currency ? String(raw.currency).toUpperCase() : null,
    dismissable: status === "pending-review" && raw.reviewable === true,
    isExpired: raw.is_expired === true,
    executed: false,
    // Server totals (change sums); the card prefers these over its
    // own recomputation so screen and backend cannot drift apart.
    amountMinorTotal: finiteOrNull(raw.amount_minor_total),
    quantityTotal: finiteOrNull(raw.quantity_total),
    scope,
    branchId: scope.branch_id ?? scope.location_id ?? null,
    exceptions: rawExceptions
      .map((item) => String(item ?? "").trim())
      .filter(Boolean),
    changes,
  };
}

/** Dismiss/list error -> stable kind the card maps to plain Arabic. */
export function classifyDraftReviewError(error) {
  const status = error?.status ?? 0;
  const code = error?.code ?? "";
  if (status === 404 || code === "not_found") return "not_found";
  if (status === 403 || code === "permission_denied") return "permission";
  if (code === "draft_hash_mismatch") return "hash_mismatch";
  if (status === 409 || code === "draft_not_reviewable") return "conflict";
  if (status === 400 || status === 422 || code === "validation_error") return "validation";
  return "generic";
}

export async function fetchDraftReviews(limit = 50, { signal } = {}) {
  const raw = await api(`/ai/v2/draft-reviews?limit=${limit}`, { signal });
  if (!raw || raw.executed !== false || !Array.isArray(raw.items)) {
    throw new Error("draft_review_payload_invalid");
  }
  const items = raw.items.map(normalizeDraftReview).filter(Boolean);
  // Exact-count honesty: a dropped (invalid) item, a count that
  // disagrees with the page, or a truncated page must be visible in
  // the queue, never a silent short list.
  const countMismatch =
    typeof raw.count === "number" && raw.count !== raw.items.length
      ? Math.abs(raw.count - raw.items.length)
      : 0;
  return {
    items,
    count: typeof raw.count === "number" ? raw.count : items.length,
    truncated: raw.truncated === true,
    dropped: raw.items.length - items.length + countMismatch,
    executed: false,
  };
}

export async function fetchDraftReview(planId, { signal } = {}) {
  const raw = await api(`/ai/v2/draft-reviews/${encodeURIComponent(planId)}`, { signal });
  const data = normalizeDraftReview(raw);
  if (!data) throw new Error("draft_review_payload_invalid");
  return data;
}

async function postDraftReviewAction(data, verb) {
  if (!data?.planId || !data?.changesHash) throw new Error("draft_review_payload_invalid");
  const raw = await api(`/ai/v2/draft-reviews/${encodeURIComponent(data.planId)}/${verb}`, {
    method: "POST",
    body: { expected_changes_hash: data.changesHash },
  });
  const result = normalizeDraftReview(raw);
  if (!result) throw new Error("draft_review_payload_invalid");
  return result;
}

/**
 * Mark reviewed from the SCREEN only. The draft stays pending-review
 * (and dismissible); nothing is approved or queued.
 */
export async function reviewDraftReview(data) {
  return postDraftReviewAction(data, "review");
}

/**
 * Dismiss from the SCREEN only. Returns the normalized server card
 * (status dismissed, or expired when the window already closed),
 * never an optimistic local guess. There is no approve counterpart
 * by design.
 */
export async function dismissDraftReview(data) {
  return postDraftReviewAction(data, "dismiss");
}
