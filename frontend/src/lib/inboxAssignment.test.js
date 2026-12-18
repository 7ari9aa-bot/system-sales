import { describe, expect, test, vi } from "vitest";
import {
  adjustAssignmentCounts,
  applyAssignmentToMap,
  applyOpenRowToMap,
  assigneeLabel,
  assignmentVersionsChanged,
  createAssigneeLoader,
  preserveNewerAssignments,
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

describe("createAssigneeLoader", () => {
  test("a slow answer for the channel just left never overwrites the new roster", async () => {
    const pending = new Map();
    const load = vi.fn((channel) => new Promise((resolve, reject) => {
      pending.set(channel, { resolve, reject });
    }));
    const onRows = vi.fn();
    const onError = vi.fn();
    const loader = createAssigneeLoader(load, { onRows, onError });

    const whatsapp = loader("whatsapp");
    const messenger = loader("messenger");
    pending.get("messenger").resolve([{ id: MONA, name: "منى سامي" }]);
    await messenger;
    expect(onRows).toHaveBeenCalledTimes(1);
    expect(onRows).toHaveBeenCalledWith([{ id: MONA, name: "منى سامي" }]);

    // The previous channel's answer lands last — and is dropped.
    pending.get("whatsapp").resolve([{ id: ME, name: "حامد" }]);
    await whatsapp;
    expect(onRows).toHaveBeenCalledTimes(1);
    expect(onError).not.toHaveBeenCalled();
  });

  test("a stale failure does not paint an error over a loaded roster", async () => {
    const pending = new Map();
    const load = vi.fn((channel) => new Promise((resolve, reject) => {
      pending.set(channel, { resolve, reject });
    }));
    const onRows = vi.fn();
    const onError = vi.fn();
    const loader = createAssigneeLoader(load, { onRows, onError });

    const stale = loader("whatsapp");
    const fresh = loader("messenger");
    pending.get("messenger").resolve([{ id: ME, name: "حامد" }]);
    await fresh;
    pending.get("whatsapp").reject(new Error("boom"));
    await stale;
    expect(onRows).toHaveBeenCalledTimes(1);
    expect(onError).not.toHaveBeenCalled();

    // The latest request's own failure still reports.
    const failing = loader("telegram");
    pending.get("telegram").reject(new Error("boom"));
    await failing;
    expect(onError).toHaveBeenCalledTimes(1);
  });
});

describe("preserveNewerAssignments", () => {
  const existing = [
    { id: "c1", assigneeUserId: MONA },
    { id: "c2", assigneeUserId: null },
  ];
  test("a poll answer that left before the assignment keeps the confirmed assignee", () => {
    const atStart = new Map();
    const current = new Map([["c1", 1]]);
    const fresh = [
      { id: "c1", assigneeUserId: null, preview: "جديد" },
      { id: "c2", assigneeUserId: MONA, preview: "جديد" },
    ];
    const merged = preserveNewerAssignments(fresh, existing, atStart, current);
    // c1 was assigned here while the poll was in flight: the stale null
    // does not overwrite it, but the rest of the fresh row still lands.
    expect(merged[0]).toEqual({ id: "c1", assigneeUserId: MONA, preview: "جديد" });
    // c2 moved only on the server (a colleague): the poll delivers it.
    expect(merged[1].assigneeUserId).toBe(MONA);
    expect(assignmentVersionsChanged(atStart, current)).toBe(true);
  });

  test("no assignment meanwhile: the fresh rows pass through untouched", () => {
    const versions = new Map([["c1", 2]]);
    const fresh = [{ id: "c1", assigneeUserId: null }];
    expect(preserveNewerAssignments(fresh, existing, versions, new Map(versions))).toBe(fresh);
    expect(assignmentVersionsChanged(versions, new Map(versions))).toBe(false);
  });
});

describe("applyOpenRowToMap", () => {
  const convMap = {
    whatsapp: [
      { id: "c1", assigneeUserId: MONA, preview: "قديم", messages: [{ id: "m1" }] },
      { id: "c2", assigneeUserId: null, preview: "آخر", messages: [] },
    ],
  };
  test("refreshes the preserved open row without touching its messages or neighbours", () => {
    const fresh = { id: "c1", assigneeUserId: null, preview: "جديد", messages: [] };
    const next = applyOpenRowToMap(convMap, "whatsapp", fresh, new Map(), new Map());
    expect(next.whatsapp[0].assigneeUserId).toBeNull();
    expect(next.whatsapp[0].preview).toBe("جديد");
    expect(next.whatsapp[0].messages).toEqual([{ id: "m1" }]);
    expect(next.whatsapp[1]).toBe(convMap.whatsapp[1]);
  });

  test("an assignment confirmed here while the read was in flight wins", () => {
    const fresh = { id: "c1", assigneeUserId: null, preview: "جديد", messages: [] };
    const next = applyOpenRowToMap(
      convMap, "whatsapp", fresh, new Map(), new Map([["c1", 1]]),
    );
    expect(next.whatsapp[0].assigneeUserId).toBe(MONA);
    expect(next.whatsapp[0].preview).toBe("جديد");
  });

  test("a row the map no longer holds is not resurrected", () => {
    const fresh = { id: "gone", assigneeUserId: MONA, messages: [] };
    expect(applyOpenRowToMap(convMap, "whatsapp", fresh, new Map(), new Map())).toBe(convMap);
    expect(applyOpenRowToMap(convMap, "messenger", { id: "c1" }, new Map(), new Map())).toBe(convMap);
  });
});
