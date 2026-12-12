/**
 * FIHRIST v2 Phase 7 (integrated) — typed client contract for the plan
 * approval card. FLAG OFF BY DEFAULT: nothing here renders or fetches
 * unless VITE_FIHRIST_V2_PLAN_APPROVAL_CARD=1. Phase 10 wired the
 * flag-gated inbox into the assistant page only; with the flag OFF it
 * renders nothing and fetches nothing, so production is unchanged, and
 * renders the Phase-9 prepare capabilities (product.plan_update,
 * product.plan_variant_add, purchase.plan_draft,
 * stock.adjustment_prepare, import.session.start) in plain Arabic.
 * The backend surface is
 * likewise OFF unless AI_V2_DECIDE_SURFACE=shadow AND
 * AI_V2_APPROVAL_RUNTIME=shadow (otherwise every route 404s).
 *
 * REAL Team A API (reconciled at integration; all under /api/v1, auth
 * tenant context, ai:approve + capability permission server-side):
 *
 *   GET  /ai/v2/plan-approvals?limit=50
 *     -> { items: [card], truncated, executed: false }
 *   GET  /ai/v2/plan-approvals/{request_id} -> card
 *   POST /ai/v2/plan-approvals/{request_id}/decide
 *     body { decision: "approve"|"reject", expected_changes_hash,
 *            screen_confirmed: true }
 *     -> card + { decision, approval, task_status, idempotent_replay,
 *                 executed: false }
 *
 * Card (flat): { request_id, status, tenant_id, workspace_id, task_id,
 *   plan_id, changes_hash, capability, risk (int 2|3|4), approval_kind,
 *   requested_by_user_id, channel, created_at, expires_at, is_expired,
 *   decidable, approval_id, decided_by_user_id, decided_at, currency,
 *   executed: false, plan: { plan_id, status, summary, changes[]
 *   {entity, entity_id, field, before, after, amount_minor, quantity},
 *   changes_hash, snapshot_hash, scope, exceptions, risk, reversibility,
 *   capability, workflow, step_id, expires_at, ... } | null }
 *
 * Errors (unified envelope, ApiError status/code): 404 not_found (also
 * flag-off / cross-tenant / no permission — no oracle), 403
 * permission_denied (capability permission / L4 without screen
 * confirm), 409 approval_hash_mismatch (re-open card), 409
 * approval_conflict (already decided differently), 410
 * approval_expired (re-prepare), 400 validation_error, 422 framework
 * validation (closed schema: extra fields refused).
 *
 * Screen-only: this client hard-codes screen_confirmed:true because it
 * exists only behind a rendered card button; there is no channel field
 * (server-derived) and no voice entry point. The runtime also refuses
 * L4 approve from a voice channel even if the bool is asserted.
 *
 * Normalization is fail-closed: missing id/hash/expiry, unknown
 * status/risk, request/plan hash disagreement, a missing plan, or
 * executed !== false all normalize to null (error state, no approve
 * button) — never a guess. decidable/is_expired are the server's
 * honest flags; absent decidable reads as false.
 */
import { api } from "@/lib/api";

/** @typedef {"pending"|"approved"|"rejected"|"expired"|"superseded"|"reapproval_required"} ApprovalStatus */
/** @typedef {"L2"|"L3"|"L4"} ApprovalRisk */
/** @typedef {"reversible"|"compensatable"|"irreversible"|"not_applicable"} Reversibility */
/**
 * @typedef {Object} PlanChange
 * @property {string} entity
 * @property {string} entityId
 * @property {string} field
 * @property {*} before
 * @property {*} after
 * @property {number|null} amountMinor
 * @property {number|null} quantity
 */
/**
 * @typedef {Object} PlanApprovalCardData
 * @property {string} requestId
 * @property {string|null} planId
 * @property {string|null} taskId
 * @property {string|null} taskStatus  from decide response only
 * @property {ApprovalStatus} status
 * @property {string} capability
 * @property {ApprovalRisk} risk
 * @property {Reversibility} reversibility
 * @property {string} summary          decoration; operands are changes[]
 * @property {string} changesHash
 * @property {string} expiresAt
 * @property {string|null} createdAt
 * @property {string|null} decidedAt
 * @property {string|null} channel     where the request came from
 * @property {string|null} currency    server-injected tenant currency
 * @property {boolean} decidable       server flag; buttons need it true
 * @property {boolean} isExpired       server flag
 * @property {boolean} executed        always false in shadow
 * @property {boolean} executionQueued decide response only (Phase 8 gate)
 * @property {string|null} approvalKind
 * @property {Object} scope            stored plan scope (branch etc.)
 * @property {string|null} branchId    scope.branch_id/location_id
 * @property {string[]} exceptions
 * @property {PlanChange[]} changes
 */

export const PLAN_APPROVAL_CARD_FLAG = "VITE_FIHRIST_V2_PLAN_APPROVAL_CARD";

/** Pure so the OFF default is testable without stubbing import.meta. */
export function planApprovalCardEnabled(env) {
  return env?.[PLAN_APPROVAL_CARD_FLAG] === "1";
}

export function isPlanApprovalCardEnabled() {
  return planApprovalCardEnabled(import.meta.env);
}

const STATUSES = new Set([
  "pending",
  "approved",
  "rejected",
  "expired",
  "superseded",
  "reapproval_required",
]);

function normalizeStatus(raw) {
  const value = String(raw ?? "").trim().toLowerCase();
  return STATUSES.has(value) ? value : null;
}

function normalizeRisk(raw) {
  if (raw === 2 || raw === 3 || raw === 4) return `L${raw}`;
  const value = String(raw ?? "").trim().toUpperCase();
  const match = value.match(/^L([234])(?:_|$)/) || value.match(/^L([234])$/);
  return match ? `L${match[1]}` : null;
}

function normalizeReversibility(raw) {
  const value = String(raw ?? "").trim().toLowerCase();
  return ["reversible", "compensatable", "irreversible", "not_applicable"].includes(value)
    ? value
    : "irreversible"; // unknown reversibility is shown as the strictest case
}

function finiteOrNull(value) {
  const n = typeof value === "number" ? value : Number(value);
  return value === null || value === undefined || value === "" || !Number.isFinite(n)
    ? null
    : n;
}

/** Raw Team A card -> PlanApprovalCardData | null (fail-closed). */
export function normalizePlanApproval(raw) {
  if (!raw || typeof raw !== "object") return null;
  const plan = raw.plan && typeof raw.plan === "object" ? raw.plan : null;
  if (!plan) return null; // no stored operands = nothing safe to approve
  if (raw.executed !== false) return null; // shadow contract; anything else is not this surface

  const requestId = raw.request_id ?? null;
  const changesHash = raw.changes_hash ?? null;
  const expiresAt = raw.expires_at ?? plan.expires_at ?? null;
  const status = normalizeStatus(raw.status);
  const risk = normalizeRisk(raw.risk ?? plan.risk);
  if (!requestId || !changesHash || !status || !risk) return null;
  if (!expiresAt || Number.isNaN(Date.parse(expiresAt))) return null;
  // Hash binding is the whole point of the card: if request and plan
  // disagree about what would be approved, refuse to render a decision.
  if (plan.changes_hash && plan.changes_hash !== changesHash) return null;

  const scope = plan.scope && typeof plan.scope === "object" ? plan.scope : {};
  const changes = (Array.isArray(plan.changes) ? plan.changes : []).map((change) => ({
    entity: String(change?.entity ?? ""),
    entityId: String(change?.entity_id ?? ""),
    field: String(change?.field ?? ""),
    before: change?.before ?? null,
    after: change?.after ?? null,
    amountMinor: finiteOrNull(change?.amount_minor),
    quantity: finiteOrNull(change?.quantity),
    label: null, // Team A sends no label; entity/field + entity_id render verbatim
  }));

  return {
    requestId: String(requestId),
    planId: raw.plan_id ?? plan.plan_id ?? null,
    taskId: raw.task_id ?? null,
    taskStatus: raw.task_status ?? null,
    status,
    capability: String(raw.capability ?? plan.capability ?? ""),
    risk,
    reversibility: normalizeReversibility(plan.reversibility),
    summary: String(plan.summary ?? ""),
    changesHash: String(changesHash),
    expiresAt: String(expiresAt),
    createdAt: raw.created_at ?? null,
    decidedAt: raw.decided_at ?? null,
    channel: raw.channel ?? null,
    currency: raw.currency ? String(raw.currency).toUpperCase() : null,
    decidable: raw.decidable === true,
    executionQueued: raw.execution_queued === true,
    isExpired: raw.is_expired === true,
    executed: false,
    approvalKind: raw.approval_kind ?? null,
    scope,
    branchId: scope.branch_id ?? scope.location_id ?? null,
    exceptions: (Array.isArray(plan.exceptions) ? plan.exceptions : [])
      .map((item) => String(item ?? "").trim())
      .filter(Boolean),
    changes,
  };
}

/** Decide/list error -> stable kind the card maps to plain Arabic. */
export function classifyPlanApprovalError(error) {
  const status = error?.status ?? 0;
  const code = error?.code ?? "";
  if (status === 404 || code === "not_found") return "not_found";
  if (status === 403 || code === "permission_denied") return "permission";
  if (status === 410 || code === "approval_expired") return "expired";
  if (code === "approval_hash_mismatch") return "hash_mismatch";
  if (status === 409 || code === "approval_conflict") return "conflict";
  if (status === 400 || status === 422 || code === "validation_error") return "validation";
  return "generic";
}

export async function fetchPlanApprovals(limit = 50, { signal } = {}) {
  const raw = await api(`/ai/v2/plan-approvals?limit=${limit}`, { signal });
  const items = (Array.isArray(raw?.items) ? raw.items : [])
    .map(normalizePlanApproval)
    .filter(Boolean);
  return { items, truncated: raw?.truncated === true, executed: false };
}

export async function fetchPlanApproval(requestId, { signal } = {}) {
  const raw = await api(`/ai/v2/plan-approvals/${encodeURIComponent(requestId)}`, { signal });
  const data = normalizePlanApproval(raw);
  if (!data) throw new Error("plan_approval_payload_invalid");
  return data;
}

/**
 * Approve/reject from the SCREEN only. Returns the normalized decided
 * card (server truth: status/task_status/idempotent_replay), never an
 * optimistic local guess.
 */
export async function decidePlanApproval(data, approve) {
  if (!data?.requestId || !data?.changesHash) throw new Error("plan_approval_payload_invalid");
  const raw = await api(`/ai/v2/plan-approvals/${encodeURIComponent(data.requestId)}/decide`, {
    method: "POST",
    body: {
      decision: approve ? "approve" : "reject",
      expected_changes_hash: data.changesHash,
      screen_confirmed: true,
    },
  });
  const decided = normalizePlanApproval(raw);
  if (!decided) throw new Error("plan_approval_payload_invalid");
  return {
    ...decided,
    decision: raw.decision ?? null,
    approval: raw.approval ?? null,
    taskStatus: raw.task_status ?? decided.taskStatus,
    idempotentReplay: raw.idempotent_replay === true,
    executionQueued: raw.execution_queued === true,
  };
}
