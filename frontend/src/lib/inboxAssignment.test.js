import { describe, expect, test, vi } from "vitest";
import {
  adjustAssignmentCounts,
  applyAssignmentToMap,
  assigneeLabel,
  requestAssignment,
} from "./inboxAssignment";

const ME = "user-me";
const MONA = "user-mona";
const roster = [
  { id: ME, name: "حامد" },
  { id: MONA, name: "منى سامي" },
];

describe("assigneeLabel", () => {
  test("names nobody, me, and a colleague in فصحى", () => {
    expect(assigneeLabel(roster, null, ME, "ar")).toBe("غير مسندة");
    expect(assigneeLabel(roster, ME, ME, "ar")).toBe("مسندة إليّ");
    expect(assigneeLabel(roster, MONA, ME, "ar")).toBe("مسندة إلى منى سامي");
  });
  test("an assignee the roster does not know is still honestly assigned", () => {
    expect(assigneeLabel([], MONA, ME, "ar")).toBe("مسندة لموظف");
    expect(assigneeLabel(roster, MONA, ME, "en")).toBe("Assigned to منى سامي");
  });
});

describe("requestAssignment", () => {
  test("calls the backend assign route and returns the server's assignee", async () => {
    const apiFn = vi.fn(async () => ({ id: "a1", conversation_id: "c1", assignee_user_id: MONA }));
    await expect(requestAssignment(apiFn, "c1", MONA)).resolves.toBe(MONA);
    expect(apiFn).toHaveBeenCalledWith("/conversations/c1/assign", {
      method: "POST",
      body: { user_id: MONA },
    });
  });
  test("unassigning sends user_id null", async () => {
    const apiFn = vi.fn(async () => ({ id: "a2", assignee_user_id: null }));
    await expect(requestAssignment(apiFn, "c1", null)).resolves.toBeNull();
    expect(apiFn).toHaveBeenCalledWith("/conversations/c1/assign", {
      method: "POST",
      body: { user_id: null },
    });
  });
  test("a refusal rejects, so the caller keeps the old assignee", async () => {
    const apiFn = vi.fn(async () => { throw new Error("تعذر إسناد المحادثة."); });
    await expect(requestAssignment(apiFn, "c1", MONA)).rejects.toThrow("تعذر إسناد المحادثة.");
  });
});

describe("applyAssignmentToMap", () => {
  const convMap = {
    whatsapp: [{ id: "c1", assigneeUserId: null }, { id: "c2", assigneeUserId: MONA }],
    messenger: [{ id: "c3", assigneeUserId: null }],
  };
  test("updates only the assigned conversation, in its own channel", () => {
    const next = applyAssignmentToMap(convMap, "c1", ME);
    expect(next.whatsapp[0].assigneeUserId).toBe(ME);
    expect(next.whatsapp[1]).toBe(convMap.whatsapp[1]);
    expect(next.messenger[0]).toBe(convMap.messenger[0]);
    expect(convMap.whatsapp[0].assigneeUserId).toBeNull();
  });
  test("unassigning clears the assignee; a no-op returns the same map", () => {
    expect(applyAssignmentToMap(convMap, "c2", null).whatsapp[1].assigneeUserId).toBeNull();
    expect(applyAssignmentToMap(convMap, "c2", MONA)).toBe(convMap);
    expect(applyAssignmentToMap(convMap, "missing", ME)).toBe(convMap);
  });
});

describe("adjustAssignmentCounts", () => {
  const counts = { whatsapp: { total: 3, mine: 1, unassigned: 1 } };
  test("assigning an unassigned chat to me moves both counts", () => {
    const next = adjustAssignmentCounts(counts, "whatsapp", null, ME, ME);
    expect(next.whatsapp).toMatchObject({ mine: 2, unassigned: 0, total: 3 });
  });
  test("handing my chat to a colleague, then unassigning, moves them back", () => {
    const handed = adjustAssignmentCounts(counts, "whatsapp", ME, MONA, ME);
    expect(handed.whatsapp).toMatchObject({ mine: 0, unassigned: 1 });
    const cleared = adjustAssignmentCounts(handed, "whatsapp", MONA, null, ME);
    expect(cleared.whatsapp).toMatchObject({ mine: 0, unassigned: 2 });
  });
  test("counts the server has not sent stay absent, and never go negative", () => {
    expect(adjustAssignmentCounts({}, "whatsapp", null, ME, ME)).toEqual({});
    const zero = { whatsapp: { mine: 0, unassigned: 0 } };
    expect(adjustAssignmentCounts(zero, "whatsapp", ME, null, ME).whatsapp.mine).toBe(0);
    expect(adjustAssignmentCounts(counts, "whatsapp", ME, ME, ME)).toBe(counts);
  });
});
