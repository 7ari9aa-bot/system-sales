import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import { posApi } from "./posApi";
import { bootstrapPos, chooseRegister, resolveShiftState, resolveWorkingSession, startDay } from "./shiftState";
import { nameEmployees, shiftsFromApi } from "./shiftAdapter";
import { REPORT_DAYS, loadAllSessions } from "./shiftHistory";

export const SHIFTS_KEY = ["cashier", "shifts"];
export const SHIFT_STATE_KEY = ["cashier", "shift-state"];
const OPEN_CHOICE_KEY = ["cashier", "open-choice"];

/** Ledger of shifts (newest first) with per-method figures from each shift's report. */
export function useShifts({ employees = {}, enabled = true } = {}) {
  // Names are applied AFTER the rows load (not inside the query), so a member list that arrives
  // later still names them without a refetch.
  const query = useShiftRows(enabled);
  // Keyed by the names themselves: callers build `employees` fresh on every render.
  const namesKey = JSON.stringify(employees);
  const names = useMemo(() => JSON.parse(namesKey), [namesKey]);
  const data = useMemo(() => (query.data ? nameEmployees(query.data, names) : query.data), [query.data, names]);
  return { ...query, data };
}

/**
 * The shift list WITHOUT the per-day reports: id/number/date/status only.
 * Screens that merely name or pick a shift (the sales log) used useShifts,
 * so they waited on up to REPORT_DAYS report requests before their own
 * data could even start. Report figures stay null here (unknown, not zero).
 */
export function useShiftList() {
  return useQuery({
    queryKey: ["cashier", "shift-list"],
    staleTime: 10_000,
    queryFn: async () => shiftsFromApi(await loadAllSessions((q) => posApi.listSessions(q)), {}),
  });
}

function useShiftRows(enabled = true) {
  return useQuery({
    queryKey: SHIFTS_KEY,
    enabled,
    queryFn: async () => {
      const [sessions, registers] = await Promise.all([
        loadAllSessions((q) => posApi.listSessions(q)),
        posApi.listRegisters().catch(() => []),
      ]);
      // Only the newest days fetch their report; an older day keeps what its session stores.
      const recent = [...sessions].sort((a, b) => String(b.opened_at).localeCompare(String(a.opened_at))).slice(0, REPORT_DAYS);
      const entries = await Promise.all(recent.map(async (s) => [s.id, await posApi.report(s.id).catch(() => null)]));
      return shiftsFromApi(sessions, Object.fromEntries(entries), {
        registers: Object.fromEntries((registers ?? []).map((r) => [r.id, r.name])),
      });
    },
  });
}

/** needs_setup / no_open_shift / open / forbidden / error (see shiftState.js). */
export function useShiftState({ canConfigure = false } = {}) {
  const { user } = useAuth();
  const userId = user?.id ?? null; // so a cashier lands on THEIR drawer, not the shop's first one
  return useQuery({ queryKey: [...SHIFT_STATE_KEY, canConfigure, userId], queryFn: () => resolveShiftState({ canConfigure, userId }) });
}

export const WORKING_SESSION_KEY = ["cashier", "working-session"];

/** The sales screen's till: today's session from the server, no shift to open. See resolveWorkingSession. */
export function useWorkingSession({ registerId = null } = {}) {
  return useQuery({
    queryKey: [...WORKING_SESSION_KEY, registerId],
    queryFn: () => resolveWorkingSession({ registerId }),
    staleTime: 60_000,
  });
}

/** Enter the opening balance: the day starts, and every till screen re-reads its session. */
export function useStartDay() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ registerId, balance }) => startDay(registerId, balance),
    onSuccess: () => qc.invalidateQueries({ queryKey: WORKING_SESSION_KEY }),
  });
}

/** Live figures for the close dialog, computed by the backend from the ledger. */
export function useClosePreview(sessionId, enabled) {
  return useQuery({
    queryKey: ["cashier", "close-preview", sessionId],
    queryFn: () => posApi.closePreview(sessionId),
    enabled: Boolean(sessionId) && enabled,
    staleTime: 0,
    gcTime: 0,
  });
}

/** What the drawer should hold now, from the drawer ledger. Only a till that counts a drawer asks. */
export function useDrawerExpected(sessionId, enabled) {
  return useQuery({
    queryKey: ["cashier", "drawer", sessionId],
    queryFn: () => posApi.drawer(sessionId),
    enabled: Boolean(sessionId) && enabled,
    staleTime: 0,
    gcTime: 0,
  });
}

/**
 * The owner's two close rules. Reading them needs settings:read, which a cashier may not have: then the answer is
 * simply unknown and the screen assumes the strict side (a reason is asked, the limit is unknown) while the server
 * stays the one that decides and says why it refuses.
 */
export function useCloseRules(enabled) {
  return useQuery({
    queryKey: ["cashier", "close-rules"],
    queryFn: async () => {
      const got = await api("/settings/effective?keys=pos.variance_reason_required,pos.variance_approval_threshold");
      return {
        reasonRequired: got?.["pos.variance_reason_required"]?.value !== false,
        threshold: Number(got?.["pos.variance_approval_threshold"]?.value ?? 0) || 0,
      };
    },
    enabled,
    retry: false,
    staleTime: 60 * 1000,
  });
}

/** Number of carts still parked on a shift. They cannot be restored once the shift is closed. */
export function useHeldCount(sessionId, enabled) {
  return useQuery({
    queryKey: ["cashier", "held-count", sessionId],
    queryFn: async () => ((await posApi.heldCarts(sessionId)) ?? []).length,
    enabled: Boolean(sessionId) && enabled,
    staleTime: 0,
    gcTime: 0,
  });
}

/** The queries a shift open or close must refresh: the shifts ledger, the shift state,
 * the open choice — and the cashier's working session. That query caches for 60s, so
 * without this the cashier kept showing "لم يتم تجهيز الكاشير بعد" after the day was
 * started on the shifts page, until a full reload. */
export function refreshShiftQueries(qc) {
  return Promise.all([
    qc.invalidateQueries({ queryKey: SHIFTS_KEY }),
    qc.invalidateQueries({ queryKey: SHIFT_STATE_KEY }),
    qc.invalidateQueries({ queryKey: OPEN_CHOICE_KEY }), // the Start Day button follows the free registers
    qc.invalidateQueries({ queryKey: WORKING_SESSION_KEY }), // the cashier gate reads this, not the shifts list
  ]);
}

function useRefresh() {
  const qc = useQueryClient();
  return () => refreshShiftQueries(qc);
}

const NONE_TEXT = {
  all_busy: "كل أجهزة الكاشير بدأ عليها يوم مفتوح. أغلق اليوم أو أضف جهازًا جديدًا.",
  picked_unavailable: "الجهاز الذي اخترته لم يعد متاحًا. اختر جهازًا آخر.",
  no_register: "لا يوجد جهاز كاشير نشط.",
};

/** What the Start Day button needs to know before it can ask the server: which registers have no day running right now. */
export async function loadOpenChoice() {
  const [registers, open] = await Promise.all([posApi.listRegisters(), posApi.listSessions("status=OPEN")]);
  return chooseRegister(registers ?? [], open ?? []);
}

/**
 * The Start Day button, as a plain function so it can be tested without React. `registerId` is the
 * cashier's explicit pick. The day belongs to the register: one open day per register, entered with
 * the drawer's real balance (required, checked in `startDay` before any request is made).
 */
export async function openShiftFlow({ openingCash, registerId = null }) {
  let registers;
  let open;
  try {
    [registers, open] = await Promise.all([posApi.listRegisters(), posApi.listSessions("status=OPEN")]);
  } catch (err) {
    throw new Error(err?.status === 403 ? "ليست لديك صلاحية بدء اليوم." : err?.message || "تعذّر قراءة أجهزة الكاشير");
  }
  if (!(registers ?? []).some((r) => r?.is_active !== false)) {
    const first = await bootstrapPos(); // first use: warehouse -> profile -> register
    return startDay(first.id, openingCash);
  }
  // Read the shop's real situation instead of assuming "the first drawer is mine".
  const choice = chooseRegister(registers ?? [], open ?? [], registerId);
  if (choice.status === "choose") throw Object.assign(new Error("اختر جهاز الكاشير الذي ستعمل عليه"), { code: "register_required" });
  if (choice.status === "none") throw new Error(NONE_TEXT[choice.reason] ?? "تعذّر اختيار جهاز الكاشير");
  return startDay(choice.register.id, openingCash);
}

export function useOpenShift() {
  const refresh = useRefresh();
  return useMutation({ mutationFn: (args) => openShiftFlow(args), onSuccess: refresh });
}

/** The drawers a cashier could open a shift on right now. Read only while the open-shift dialog is up. */
export function useOpenChoice(enabled) {
  return useQuery({ queryKey: OPEN_CHOICE_KEY, queryFn: loadOpenChoice, enabled, staleTime: 0, gcTime: 0 });
}

export function useCloseShift() {
  const qc = useQueryClient();
  const refresh = useRefresh();
  return useMutation({
    mutationFn: ({ sessionId, body }) => posApi.closeSession(sessionId, body),
    // The server clears the shift's parked carts in the close; drop the cached lists so none shows stale.
    onSuccess: (_closed, { sessionId }) => {
      qc.removeQueries({ queryKey: ["cashier", "held", sessionId] });
      return refresh();
    },
  });
}
