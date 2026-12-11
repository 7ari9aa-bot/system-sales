/**
 * FIHRIST v2 Phase 7 (Team B) — typed client contract for the plan
 * approval card. FLAG OFF BY DEFAULT: nothing here renders or fetches
 * unless VITE_FIHRIST_V2_PLAN_APPROVAL_CARD=1, and the card is not wired
 * into any page yet, so production is unchanged.
 *
 * ASSUMED API CONTRACT (backend decide endpoint is being built in
 * parallel by Team A — reconcile before enabling the flag):
 *
 *   GET  /ai/v2/approval-requests/{request_id}
 *     -> { request: {...}, plan: {...}, task: { task_id, status } }
 *   POST /ai/v2/approval-requests/{request_id}/decide
 *     body { approve, expected_changes_hash, screen_confirmed: true,
 *            channel: "screen" }
 *     -> { request_id, plan_id, status, approval_id, decided_at,
 *          task_status }
 *
 * Field names below are the Phase 6 backend types, verbatim:
 *   Plan (kernel/plan.py): plan_id, task_id, capability, changes[]
 *     {entity, entity_id, field, before, after, amount_minor, quantity},
 *     summary, changes_hash, risk (RiskLevel), reversibility
 *     (Reversibility), exceptions[], created_at, expires_at, status.
 *   ApprovalRequest (kernel/approval_runtime.py): request_id, task_id,
 *     plan_id, changes_hash, capability, risk, channel, status
 *     (pending|approved|rejected|expired|superseded|
 *      reapproval_required), created_at, expires_at, decided_at.
 *   decide() semantics: expected_changes_hash must match the rendered
 *     card; L4 requires screen_confirmed on every channel — voice may
 *     prepare the card, never confirm it. This client therefore hard-
 *     codes channel:"screen" and exposes NO voice entry point.
 *
 * Normalization is fail-closed: a payload without a request id, a
 * changes_hash, or a parseable expiry normalizes to null and the card
 * shows an error state with no approve action — never a guess.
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
 * @property {number|null} amountMinor  money operand, minor units
 * @property {number|null} quantity     stock operand
 * @property {string|null} label        human row label if the server sends one
 */
/**
 * @typedef {Object} PlanApprovalCardData
 * @property {string} requestId
 * @property {string|null} planId
 * @property {string|null} taskId
 * @property {string|null} taskStatus   e.g. "waiting_approval"
 * @property {ApprovalStatus} status
 * @property {string} capability
 * @property {ApprovalRisk} risk
 * @property {Reversibility} reversibility
 * @property {string} summary
 * @property {string} changesHash
 * @property {string} expiresAt         ISO timestamp
 * @property {string|null} createdAt
 * @property {string|null} decidedAt
 * @property {string|null} channel      where the request came from
 * @property {string} currency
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
  if (value === "prepared") return "pending"; // PlanStatus.PREPARED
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

/**
 * Raw GET payload ({request, plan, task} or a flat merged object) ->
 * PlanApprovalCardData | null (fail-closed).
 */
export function normalizePlanApproval(raw) {
  if (!raw || typeof raw !== "object") return null;
  const request = raw.request && typeof raw.request === "object" ? raw.request : raw;
  const plan = raw.plan && typeof raw.plan === "object" ? raw.plan : raw;
  const task = raw.task && typeof raw.task === "object" ? raw.task : {};

  const requestId = request.request_id ?? request.requestId ?? null;
  const changesHash = request.changes_hash ?? plan.changes_hash ?? null;
  const expiresAt = request.expires_at ?? plan.expires_at ?? null;
  const status = normalizeStatus(request.status ?? plan.status);
  const risk = normalizeRisk(request.risk ?? plan.risk);
  if (!requestId || !changesHash || !status || !risk) return null;
  if (!expiresAt || Number.isNaN(Date.parse(expiresAt))) return null;
  // Hash binding is the whole point of the card: if request and plan
  // disagree about what would be approved, refuse to render a decision.
  if (request.changes_hash && plan.changes_hash && request.changes_hash !== plan.changes_hash) {
    return null;
  }

  const changes = (Array.isArray(plan.changes) ? plan.changes : []).map((change) => ({
    entity: String(change?.entity ?? ""),
    entityId: String(change?.entity_id ?? change?.entityId ?? ""),
    field: String(change?.field ?? ""),
    before: change?.before ?? null,
    after: change?.after ?? null,
    amountMinor: finiteOrNull(change?.amount_minor ?? change?.amountMinor),
    quantity: finiteOrNull(change?.quantity),
    label: typeof change?.label === "string" && change.label.trim() ? change.label : null,
  }));

  return {
    requestId: String(requestId),
    planId: plan.plan_id ?? request.plan_id ?? null,
    taskId: request.task_id ?? plan.task_id ?? task.task_id ?? null,
    taskStatus: task.status ?? raw.task_status ?? null,
    status,
    capability: String(request.capability ?? plan.capability ?? ""),
    risk,
    reversibility: normalizeReversibility(plan.reversibility),
    summary: String(plan.summary ?? request.summary ?? ""),
    changesHash: String(changesHash),
    expiresAt: String(expiresAt),
    createdAt: request.created_at ?? plan.created_at ?? null,
    decidedAt: request.decided_at ?? null,
    channel: request.channel ?? null,
    currency: String(plan.currency ?? request.currency ?? "EGP").toUpperCase(),
    exceptions: (Array.isArray(plan.exceptions) ? plan.exceptions : [])
      .map((item) => String(item ?? "").trim())
      .filter(Boolean),
    changes,
  };
}

/** Assumed Team A endpoint — see contract note at the top of this file. */
export async function fetchPlanApproval(requestId, { signal } = {}) {
  const raw = await api(`/ai/v2/approval-requests/${encodeURIComponent(requestId)}`, { signal });
  const data = normalizePlanApproval(raw);
  if (!data) throw new Error("plan_approval_payload_invalid");
  return data;
}

/**
 * Approve/reject from the SCREEN only. screen_confirmed is always true
 * because this code path exists only behind a rendered card button;
 * there is deliberately no parameter that could turn this into a voice
 * confirmation. expected_changes_hash binds the decision to exactly
 * what the card rendered (Phase 6 decide() rejects a mismatch).
 */
export async function decidePlanApproval(data, approve) {
  if (!data?.requestId || !data?.changesHash) throw new Error("plan_approval_payload_invalid");
  return api(`/ai/v2/approval-requests/${encodeURIComponent(data.requestId)}/decide`, {
    method: "POST",
    body: {
      approve: Boolean(approve),
      expected_changes_hash: data.changesHash,
      screen_confirmed: true,
      channel: "screen",
    },
  });
}
