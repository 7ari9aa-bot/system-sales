/** Section 15's Approvals page.
 *
 * The page is the only place a workflow gate can be answered, so what is worth pinning is the
 * reading of a gate (its step, its state, whether it is still answerable) and the endpoint it
 * talks to. The approvals live under their own prefix because `/workflows/{id}` would swallow
 * `/workflows/approvals` and answer a 404 that looks like a real one.
 */
import { describe, expect, test } from "vitest";
import { APPROVALS_ENDPOINT, describeApproval } from "./ApprovalsPanel";

describe("describeApproval", () => {
  test("a pending gate keeps its step, its name and the moment it was asked", () => {
    const info = describeApproval({
      id: "a1",
      workflow_id: "11111111-2222-3333-4444-555555555555",
      step_index: 2,
      step_name: "Manager sign-off",
      status: "pending",
      requested_at: "2026-12-01T09:00:00+00:00",
    });
    expect(info.id).toBe("a1");
    expect(info.stepName).toBe("Manager sign-off");
    expect(info.stepIndex).toBe(2);
    expect(info.status).toBe("pending");
    expect(info.requestedAt).toBe("2026-12-01T09:00:00+00:00");
    expect(info.decidedAt).toBe("");
  });

  test("a decided gate carries who decided and when, not just a new status", () => {
    const info = describeApproval({
      id: "a2",
      status: "approved",
      step_index: 0,
      step_name: "Owner review",
      note: "checked the totals",
      decided_at: "2026-12-01T10:00:00+00:00",
      decided_by_user_id: "u1",
    });
    expect(info.status).toBe("approved");
    expect(info.note).toBe("checked the totals");
    expect(info.decidedBy).toBe("u1");
    expect(info.decidedAt).toBe("2026-12-01T10:00:00+00:00");
  });

  test("an empty row does not throw and does not claim a decision", () => {
    const info = describeApproval(null);
    expect(info.status).toBe("pending");
    expect(info.stepName).toBe("");
    expect(info.note).toBe("");
  });

  test("the endpoint is its own prefix, never the workflow parameter route", () => {
    expect(APPROVALS_ENDPOINT).toBe("/workflow-approvals");
    expect(APPROVALS_ENDPOINT.startsWith("/workflows/")).toBe(false);
  });
});
