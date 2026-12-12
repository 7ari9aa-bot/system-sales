import { describe, expect, it } from "vitest";
import {
  classifyPlanApprovalError,
  normalizePlanApproval,
  planApprovalCardEnabled,
} from "./planApprovalContract";
import {
  approveNeedsConfirm,
  deriveCardState,
  expiryRemaining,
  groupChanges,
  highImpactReasons,
  planTotals,
  shortHash,
} from "./planApprovalView";

const NOW = Date.parse("2026-12-12T00:00:00Z");
const HASH = "a".repeat(64);

// Team A card shape (flat request + nested plan), risk as int.
const rawPayload = (overrides = {}) => ({
  request_id: "req-1",
  plan_id: "plan-1",
  task_id: "task-1",
  tenant_id: "tenant-1",
  workspace_id: "ws-1",
  changes_hash: HASH,
  capability: "catalog.price_update",
  risk: 4,
  approval_kind: "explicit",
  requested_by_user_id: "user-1",
  channel: "voice",
  status: "pending",
  created_at: "2026-12-11T23:50:00Z",
  expires_at: "2026-12-12T00:10:00Z",
  is_expired: false,
  decidable: true,
  approval_id: null,
  decided_by_user_id: null,
  decided_at: null,
  currency: "EGP",
  executed: false,
  plan: {
    plan_id: "plan-1",
    status: "prepared",
    summary: "تعديل أسعار 3 منتجات",
    changes_hash: HASH,
    snapshot_hash: "b".repeat(64),
    data_version: "v1",
    scope: { branch_id: "branch-1" },
    exceptions: ["منتج من غير مخزون هيتخطى"],
    risk: 4,
    reversibility: "irreversible",
    capability: "catalog.price_update",
    capability_version: "1",
    workflow: "assistant_write",
    workflow_version: "1",
    step_id: "step-1",
    created_at: "2026-12-11T23:50:00Z",
    expires_at: "2026-12-12T00:10:00Z",
    supersedes_plan_id: null,
    changes: [
      { entity: "product_variant", entity_id: "v1", field: "price", before: 450, after: 500, amount_minor: 50000, quantity: null },
      { entity: "product_variant", entity_id: "v2", field: "price", before: 300, after: 320, amount_minor: 32000, quantity: null },
      { entity: "product_variant", entity_id: "v3", field: "stock", before: 10, after: 8, amount_minor: null, quantity: -2 },
    ],
    ...overrides.plan,
  },
  ...overrides.card,
});

describe("plan approval contract (Team A API, flag OFF)", () => {
  it("flag is OFF unless explicitly set to 1", () => {
    expect(planApprovalCardEnabled({})).toBe(false);
    expect(planApprovalCardEnabled({ VITE_FIHRIST_V2_PLAN_APPROVAL_CARD: "0" })).toBe(false);
    expect(planApprovalCardEnabled({ VITE_FIHRIST_V2_PLAN_APPROVAL_CARD: "true" })).toBe(false);
    expect(planApprovalCardEnabled({ VITE_FIHRIST_V2_PLAN_APPROVAL_CARD: "1" })).toBe(true);
  });

  it("normalizes the Team A flat card payload", () => {
    const data = normalizePlanApproval(rawPayload());
    expect(data.requestId).toBe("req-1");
    expect(data.risk).toBe("L4");
    expect(data.reversibility).toBe("irreversible");
    expect(data.decidable).toBe(true);
    expect(data.isExpired).toBe(false);
    expect(data.executed).toBe(false);
    expect(data.currency).toBe("EGP");
    expect(data.branchId).toBe("branch-1");
    expect(data.changes).toHaveLength(3);
    expect(data.changes[0].amountMinor).toBe(50000);
    expect(data.changes[0].entityId).toBe("v1");
  });

  it("fails closed on missing hash, bad expiry, unknown status, hash mismatch", () => {
    expect(normalizePlanApproval(null)).toBeNull();
    expect(normalizePlanApproval(rawPayload({ card: { changes_hash: "" }, plan: { changes_hash: "" } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ card: { expires_at: "soon" } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ card: { status: "whatever" } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ card: { plan: null } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ card: { executed: true } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ plan: { changes_hash: "b".repeat(64) } }))).toBeNull();
  });

  it("unknown reversibility is shown as irreversible, never softened", () => {
    const data = normalizePlanApproval(rawPayload({ plan: { reversibility: "maybe" } }));
    expect(data.reversibility).toBe("irreversible");
  });

  it("classifies Team A error codes/statuses for plain-Arabic rendering", () => {
    expect(classifyPlanApprovalError({ status: 404, code: "not_found" })).toBe("not_found");
    expect(classifyPlanApprovalError({ status: 403, code: "permission_denied" })).toBe("permission");
    expect(classifyPlanApprovalError({ status: 409, code: "approval_hash_mismatch" })).toBe("hash_mismatch");
    expect(classifyPlanApprovalError({ status: 409, code: "approval_conflict" })).toBe("conflict");
    expect(classifyPlanApprovalError({ status: 410, code: "approval_expired" })).toBe("expired");
    expect(classifyPlanApprovalError({ status: 400, code: "validation_error" })).toBe("validation");
    expect(classifyPlanApprovalError({ status: 422 })).toBe("validation");
    expect(classifyPlanApprovalError(new Error("net"))).toBe("generic");
  });
});

describe("plan approval view logic", () => {
  const data = normalizePlanApproval(rawPayload());

  it("pending past expiry reads expired on screen", () => {
    expect(deriveCardState(data, NOW)).toBe("pending");
    expect(deriveCardState(data, Date.parse("2026-12-12T00:10:00Z"))).toBe("expired");
    expect(deriveCardState({ ...data, status: "approved" }, NOW + 999_999)).toBe("approved");
    expect(deriveCardState({ ...data, isExpired: true }, NOW)).toBe("expired");
    expect(deriveCardState({ ...data, decidable: false }, NOW)).toBe("not_decidable");
    expect(deriveCardState(null, NOW)).toBe("invalid");
  });

  it("groups by entity+field with summed operands, server order kept", () => {
    const groups = groupChanges(data.changes);
    expect(groups).toHaveLength(2);
    expect(groups[0]).toMatchObject({ field: "price", count: 2, amountMinorTotal: 82000 });
    expect(groups[1]).toMatchObject({ field: "stock", count: 1, quantityTotal: -2 });
    expect(planTotals(data)).toEqual({ changeCount: 3, amountMinorTotal: 82000, quantityTotal: -2 });
  });

  it("high-impact reasons and confirm rule cover L4 / irreversible / money / exceptions", () => {
    expect(highImpactReasons(data)).toEqual(["money", "exceptions"]);
    expect(approveNeedsConfirm(data)).toBe(true);
    const calm = { ...data, risk: "L3", reversibility: "reversible" };
    expect(approveNeedsConfirm(calm)).toBe(false);
  });

  it("expiry remaining and short hash", () => {
    expect(expiryRemaining(data.expiresAt, NOW)).toEqual({ kind: "minutes", value: 10 });
    expect(expiryRemaining(data.expiresAt, NOW + 11 * 60_000)).toBeNull();
    expect(shortHash(HASH)).toBe("aaaaaaaa…aaaa");
  });
});
