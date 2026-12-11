import { describe, expect, it } from "vitest";
import {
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

const rawPayload = (overrides = {}) => ({
  request: {
    request_id: "req-1",
    plan_id: "plan-1",
    task_id: "task-1",
    changes_hash: HASH,
    capability: "catalog.price_update",
    risk: "L4_EXTERNAL_OR_MONEY",
    channel: "voice",
    status: "pending",
    created_at: "2026-12-11T23:50:00Z",
    expires_at: "2026-12-12T00:10:00Z",
    ...overrides.request,
  },
  plan: {
    plan_id: "plan-1",
    task_id: "task-1",
    capability: "catalog.price_update",
    summary: "تعديل أسعار 3 منتجات",
    changes_hash: HASH,
    risk: "L4_EXTERNAL_OR_MONEY",
    reversibility: "irreversible",
    exceptions: ["منتج من غير مخزون هيتخطى"],
    currency: "EGP",
    expires_at: "2026-12-12T00:10:00Z",
    changes: [
      { entity: "product_variant", entity_id: "v1", field: "price", before: 450, after: 500, amount_minor: 50000, quantity: null },
      { entity: "product_variant", entity_id: "v2", field: "price", before: 300, after: 320, amount_minor: 32000, quantity: null },
      { entity: "product_variant", entity_id: "v3", field: "stock", before: 10, after: 8, amount_minor: null, quantity: -2 },
    ],
    ...overrides.plan,
  },
  task: { task_id: "task-1", status: "waiting_approval" },
});

describe("plan approval contract (Phase 6 types, flag OFF)", () => {
  it("flag is OFF unless explicitly set to 1", () => {
    expect(planApprovalCardEnabled({})).toBe(false);
    expect(planApprovalCardEnabled({ VITE_FIHRIST_V2_PLAN_APPROVAL_CARD: "0" })).toBe(false);
    expect(planApprovalCardEnabled({ VITE_FIHRIST_V2_PLAN_APPROVAL_CARD: "true" })).toBe(false);
    expect(planApprovalCardEnabled({ VITE_FIHRIST_V2_PLAN_APPROVAL_CARD: "1" })).toBe(true);
  });

  it("normalizes the Phase 6 request+plan+task payload", () => {
    const data = normalizePlanApproval(rawPayload());
    expect(data.requestId).toBe("req-1");
    expect(data.risk).toBe("L4");
    expect(data.reversibility).toBe("irreversible");
    expect(data.taskStatus).toBe("waiting_approval");
    expect(data.changes).toHaveLength(3);
    expect(data.changes[0].amountMinor).toBe(50000);
  });

  it("fails closed on missing hash, bad expiry, unknown status, hash mismatch", () => {
    expect(normalizePlanApproval(null)).toBeNull();
    expect(normalizePlanApproval(rawPayload({ request: { changes_hash: "" }, plan: { changes_hash: "" } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ request: { expires_at: "soon" } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ request: { status: "whatever" } }))).toBeNull();
    expect(normalizePlanApproval(rawPayload({ plan: { changes_hash: "b".repeat(64) } }))).toBeNull();
  });

  it("unknown reversibility is shown as irreversible, never softened", () => {
    const data = normalizePlanApproval(rawPayload({ plan: { reversibility: "maybe" } }));
    expect(data.reversibility).toBe("irreversible");
  });
});

describe("plan approval view logic", () => {
  const data = normalizePlanApproval(rawPayload());

  it("pending past expiry reads expired on screen", () => {
    expect(deriveCardState(data, NOW)).toBe("pending");
    expect(deriveCardState(data, Date.parse("2026-12-12T00:10:00Z"))).toBe("expired");
    expect(deriveCardState({ ...data, status: "approved" }, NOW + 999_999)).toBe("approved");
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
