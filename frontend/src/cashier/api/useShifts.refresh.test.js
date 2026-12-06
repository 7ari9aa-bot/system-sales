import { describe, expect, it, vi, beforeEach } from "vitest";
import { QueryClient } from "@tanstack/query-core";

const { pos, boot } = vi.hoisted(() => ({
  pos: { openDay: vi.fn(), closeSession: vi.fn(), listRegisters: vi.fn(), listSessions: vi.fn() },
  boot: vi.fn(),
}));
vi.mock("./posApi", () => ({ posApi: pos }));
vi.mock("./shiftState", async (orig) => ({ ...(await orig()), bootstrapPos: boot, resolveShiftState: vi.fn() }));

import { WORKING_SESSION_KEY, SHIFTS_KEY, SHIFT_STATE_KEY, refreshShiftQueries } from "./useShifts";

beforeEach(() => {
  vi.clearAllMocks();
});

// Opening the day on the shifts page left the cashier showing
// "لم يتم تجهيز الكاشير بعد" until a full reload: the cashier reads the
// working session through useWorkingSession (60s staleTime), and the
// open/close refresh never invalidated that query, so the cached
// "needs_setup" answer stayed fresh after the day had started.
describe("refreshShiftQueries", () => {
  it("invalidates the cashier's working session, so the gate re-reads after a shift opens", async () => {
    const qc = new QueryClient();
    qc.setQueryData([...WORKING_SESSION_KEY, null], { status: "needs_setup" });
    await refreshShiftQueries(qc);
    expect(qc.getQueryState([...WORKING_SESSION_KEY, null]).isInvalidated).toBe(true);
  });

  it("still refreshes the shifts ledger, the shift state and the open choice", async () => {
    const qc = new QueryClient();
    qc.setQueryData(SHIFTS_KEY, []);
    qc.setQueryData([...SHIFT_STATE_KEY, false, null], { status: "open" });
    qc.setQueryData(["cashier", "open-choice"], null);
    await refreshShiftQueries(qc);
    expect(qc.getQueryState(SHIFTS_KEY).isInvalidated).toBe(true);
    expect(qc.getQueryState([...SHIFT_STATE_KEY, false, null]).isInvalidated).toBe(true);
    expect(qc.getQueryState(["cashier", "open-choice"]).isInvalidated).toBe(true);
  });
});
