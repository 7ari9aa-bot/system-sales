/**
 * FIHRIST v2 Phase 11 (Team B) — L2 DRAFT REVIEW client contract.
 *
 * Review/dismiss ONLY. This surface is deliberately NOT an approval:
 * Phase 10 proved L2 drafts take no approval record (policy/runtime/DB
 * all refuse), so this card never offers an approve action and never
 * queues anything. The only write is dismissing the draft from the
 * review queue. Wording on the card must never promise otherwise.
 *
 * FLAG OFF BY DEFAULT: nothing renders or fetches unless
 * VITE_FIHRIST_V2_DRAFT_REVIEW_CARD=1. The backend surface is expected
 * to 404 while its own shadow flags are off; a 404 here is silent.
 *
 * === EXPECTED BACKEND CONTRACT (Team A, building in parallel) ===
 * This file is the ONLY place that knows the wire shape, so an
 * integration mismatch is a one-file fix. Expected, mirroring the real
 * plan-approvals shapes (planApprovalContract.js), all under /api/v1
 * with tenant auth context:
 *
 *   GET  /ai/v2/draft-reviews?limit=50
 *     -> { items: [draft], truncated: bool, executed: false }
 *   GET  /ai/v2/draft-reviews/{review_id} -> draft
 *   POST /ai/v2/draft-reviews/{review_id}/dismiss
 *     body { expected_changes_hash, screen_confirmed: true }
 *     -> draft (status "dismissed") + { executed: false }
 *
 *   draft = { review_id, status, capability, risk ("l2_draft"|2),
 *     changes_hash, created_at, expires_at, is_expired, currency,
 *     channel, task_id, task_status, executed: false,
 *     plan: { plan_id, status, summary, changes[] {entity, entity_id,
 *       field, before, after, amount_minor, quantity}, changes_hash,
 *       scope, exceptions[], risk, capability, expires_at, ... } }
 *
 *   status: "pending_review" | "dismissed" | "expired" | "superseded"
 *   capability: one of the four L2 prepare capabilities below.
 *   task_status (optional, assistant task row): "queued" | "running" |
 *     "waiting" | "completed" | "failed" | "cancelled".
 *
 * Defensive aliases accepted so a naming drift degrades gracefully
 * instead of blanking the queue: id from review_id|draft_review_id|
 * request_id|id; status pending|prepared -> pending_review,
 * review_dismissed -> dismissed; flat changes/exceptions/scope when
 * there is no nested plan; dismissable from dismissable|can_dismiss|
 * reviewable (absent = dismissable while pending_review); task from
 * task_id/task_status or a nested task {id, status}.
 *
 * Fail-closed normalization: unknown capability (anything but the four
 * L2 caps — import staging and L3/L4 plans do NOT belong here), risk
 * other than L2 when present, executed === true, execution_queued ===
 * true (review is not approval; nothing is ever queued from here),
 * a shadow-era draft (mode/era/prepare_mode === "shadow" — shadow's
 * contract is merchant-visible answer unchanged, so shadow-prepared
 * drafts must never surface here even if listed), missing id/hash/
 * expiry, unknown status, or request/plan hash disagreement all
 * normalize to null (error state, no dismiss button) — never a guess.
 * Dismissed is its own terminal vocabulary, never "rejected": no
 * approval was requested, so none was refused. The task row is a
 * review-queue row only — its status never implies claimable work.
 * Operands render from the stored plan only, never model prose (the
 * summary is carried but not rendered); created_at is the as-prepared
 * timestamp and a drift flag (drifted|operands_drifted|
 * snapshot_drift, or prepared vs current data_version mismatch) marks
 * operands that may no longer match the store.
 *
 * Errors (unified envelope, ApiError status/code): 404 not_found (also
 * flag-off / cross-tenant / no permission — silent in the queue), 403
 * permission_denied, 409 draft_hash_mismatch / draft_conflict, 410
 * draft_expired, 400/422 validation. Codes from the plan-approvals
 * surface (approval_*) are accepted as aliases for the same kinds.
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

const STATUS_ALIASES = {
  pending_review: "pending-review",
  pending: "pending-review",
  prepared: "pending-review",
  dismissed: "dismissed",
  review_dismissed: "dismissed",
  expired: "expired",
  superseded: "superseded",
};

const TASK_STATUSES = new Set([
  "queued",
  "waiting_review",
  "running",
  "waiting",
  "completed",
  "failed",
  "cancelled",
]);

function finiteOrNull(value) {
  const n = typeof value === "number" ? value : Number(value);
  return value === null || value === undefined || value === "" || !Number.isFinite(n)
    ? null
    : n;
}

function isL2Risk(raw) {
  if (raw === undefined || raw === null || raw === "") return true; // absent: capability gate decides
  if (raw === 2) return true;
  return /^l2(?:_|$)/i.test(String(raw).trim());
}

/** Raw draft -> DraftReviewData | null (fail-closed). */
export function normalizeDraftReview(raw) {
  if (!raw || typeof raw !== "object") return null;
  if (raw.executed === true) return null; // a draft that ran is not this surface
  if (raw.execution_queued === true) return null; // review never queues anything
  const era = String(raw.mode ?? raw.era ?? raw.prepare_mode ?? "").trim().toLowerCase();
  if (era === "shadow") return null; // shadow drafts stay invisible (S1-8)
  const plan = raw.plan && typeof raw.plan === "object" ? raw.plan : null;

  const capability = String(raw.capability ?? plan?.capability ?? "");
  if (!DRAFT_REVIEW_CAPABILITIES.has(capability)) return null;
  if (!isL2Risk(raw.risk ?? plan?.risk)) return null;

  const reviewId = raw.review_id ?? raw.draft_review_id ?? raw.request_id ?? raw.id ?? null;
  const changesHash = raw.changes_hash ?? plan?.changes_hash ?? null;
  const expiresAt = raw.expires_at ?? plan?.expires_at ?? null;
  const status = STATUS_ALIASES[String(raw.status ?? "").trim().toLowerCase()] ?? null;
  if (!reviewId || !changesHash || !status) return null;
  if (!expiresAt || Number.isNaN(Date.parse(expiresAt))) return null;
  if (plan?.changes_hash && raw.changes_hash && plan.changes_hash !== raw.changes_hash) {
    return null; // disagreeing fingerprints: refuse to render a dismiss
  }

  const scope =
    plan?.scope && typeof plan.scope === "object"
      ? plan.scope
      : raw.scope && typeof raw.scope === "object"
        ? raw.scope
        : {};
  const rawChanges = Array.isArray(plan?.changes)
    ? plan.changes
    : Array.isArray(raw.changes)
      ? raw.changes
      : [];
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
  const rawExceptions = Array.isArray(plan?.exceptions)
    ? plan.exceptions
    : Array.isArray(raw.exceptions)
      ? raw.exceptions
      : [];

  const dismissableFlag = raw.dismissable ?? raw.can_dismiss ?? raw.reviewable;
  const task = raw.task && typeof raw.task === "object" ? raw.task : null;
  const taskStatusRaw = String(raw.task_status ?? task?.status ?? "").trim().toLowerCase();

  return {
    reviewId: String(reviewId),
    planId: raw.plan_id ?? plan?.plan_id ?? null,
    taskId: raw.task_id ?? task?.id ?? null,
    taskStatus: TASK_STATUSES.has(taskStatusRaw) ? taskStatusRaw : null,
    status,
    capability,
    summary: String(plan?.summary ?? raw.summary ?? ""),
    changesHash: String(changesHash),
    expiresAt: String(expiresAt),
    createdAt: raw.created_at ?? plan?.created_at ?? null,
    drifted:
      raw.drifted === true ||
      raw.operands_drifted === true ||
      raw.snapshot_drift === true ||
      (raw.prepared_data_version != null &&
        raw.current_data_version != null &&
        String(raw.prepared_data_version) !== String(raw.current_data_version)),
    dismissedAt: raw.dismissed_at ?? null,
    channel: raw.channel ?? null,
    currency: raw.currency ? String(raw.currency).toUpperCase() : null,
    dismissable:
      status === "pending-review" && dismissableFlag !== false,
    isExpired: raw.is_expired === true,
    executed: false,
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
  if (status === 410 || code === "draft_expired" || code === "approval_expired") return "expired";
  if (code === "draft_hash_mismatch" || code === "approval_hash_mismatch") return "hash_mismatch";
  if (status === 409 || code === "draft_conflict" || code === "approval_conflict") return "conflict";
  if (status === 400 || status === 422 || code === "validation_error") return "validation";
  return "generic";
}

export async function fetchDraftReviews(limit = 50, { signal } = {}) {
  const raw = await api(`/ai/v2/draft-reviews?limit=${limit}`, { signal });
  const rawItems = Array.isArray(raw?.items) ? raw.items : [];
  const items = rawItems.map(normalizeDraftReview).filter(Boolean);
  // Exact-count honesty: a dropped (invalid/shadow) item or a truncated
  // page must be visible in the queue, never a silent short list.
  return {
    items,
    truncated: raw?.truncated === true,
    dropped: rawItems.length - items.length,
    executed: false,
  };
}

export async function fetchDraftReview(reviewId, { signal } = {}) {
  const raw = await api(`/ai/v2/draft-reviews/${encodeURIComponent(reviewId)}`, { signal });
  const data = normalizeDraftReview(raw);
  if (!data) throw new Error("draft_review_payload_invalid");
  return data;
}

/**
 * Dismiss from the SCREEN only. Returns the normalized server card
 * (status dismissed), never an optimistic local guess. There is no
 * approve counterpart by design.
 */
export async function dismissDraftReview(data) {
  if (!data?.reviewId || !data?.changesHash) throw new Error("draft_review_payload_invalid");
  const raw = await api(`/ai/v2/draft-reviews/${encodeURIComponent(data.reviewId)}/dismiss`, {
    method: "POST",
    body: {
      expected_changes_hash: data.changesHash,
      screen_confirmed: true,
    },
  });
  const dismissed = normalizeDraftReview(raw);
  if (!dismissed) throw new Error("draft_review_payload_invalid");
  return dismissed;
}
