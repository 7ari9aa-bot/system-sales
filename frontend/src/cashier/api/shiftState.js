/**
 * Where is the till right now? One explicit state instead of every screen guessing.
 *
 *   loading -> needs_setup (who: "manager" | "self") | forbidden | error
 *           -> no_open_shift (register) -> open (register, session)
 *
 * Permissions are split in the backend: creating a profile/register needs
 * settings:write (a manager), selling/opening a shift needs orders:write (a cashier).
 * So a cashier on a fresh shop gets "ask your manager", a manager gets a Set up button.
 */
import { api } from "@/lib/api";
import { posApi } from "./posApi";

export const MAIN_CODE = "MAIN";

const isActive = (r) => r && r.is_active !== false;

function failure(err) {
  const status = err?.status ?? 0;
  if (status === 401) return { status: "unauthorized" };
  if (status === 403) return { status: "forbidden" };
  return { status: "error", message: err?.message ?? "unknown error", retryable: status === 0 || status >= 500 };
}

/**
 * Of the open shifts, the one this person is working: their OWN drawer first. In a shop with a
 * drawer per cashier, "the first active register" is somebody else's till, and every money call
 * on it is (rightly) refused with "held by another cashier".
 */
export function pickMyShift(openSessions, userId) {
  const open = (openSessions ?? []).filter((s) => s?.status === "OPEN");
  return (userId && open.find((s) => s.cashier_user_id === userId)) || null;
}

/**
 * Which drawer may this person open a shift on? One that is active and has no open shift.
 * Nothing is guessed when there is a real choice: with one free drawer it is taken (a one-till shop is never
 * asked), with several the cashier must pick, and with none the answer says why.
 *
 * `registers` are the active ones, `openSessions` the OPEN shifts, `pickedId` the cashier's explicit pick.
 * Returns { status: "ok", register } | { status: "choose", free } | { status: "none", reason }.
 */
/** Whether a day can still be started anywhere. Unknown (not loaded yet) counts as yes: the server decides. */
export function canStartAnotherDay(choice) {
  return !(choice?.status === "none" && choice.reason === "all_busy");
}

export function chooseRegister(registers, openSessions, pickedId = null) {
  const active = (registers ?? []).filter(isActive);
  if (!active.length) return { status: "none", reason: "no_register" };
  const busy = new Set((openSessions ?? []).filter((s) => s?.status === "OPEN").map((s) => s.register_id));
  const free = active.filter((r) => !busy.has(r.id));
  if (!free.length) return { status: "none", reason: "all_busy" };
  if (pickedId) {
    const picked = free.find((r) => r.id === pickedId);
    return picked ? { status: "ok", register: picked } : { status: "none", reason: "picked_unavailable" };
  }
  return free.length === 1 ? { status: "ok", register: free[0] } : { status: "choose", free };
}

/** Resolve the state of the till for THIS person (`userId` picks their own open drawer first). */
export async function resolveShiftState({ canConfigure = false, userId = null } = {}) {
  let registers;
  try {
    registers = (await posApi.listRegisters()) ?? [];
  } catch (err) {
    return failure(err);
  }
  const active = registers.filter(isActive);
  if (!active.length) return { status: "needs_setup", who: canConfigure ? "self" : "manager" };

  try {
    if (userId) {
      const mineAnywhere = pickMyShift((await posApi.listSessions("status=OPEN")) ?? [], userId);
      const myRegister = mineAnywhere && active.find((r) => r.id === mineAnywhere.register_id);
      if (mineAnywhere && myRegister) {
        const session = await posApi.getSession(mineAnywhere.id);
        return { status: "open", register: myRegister, session };
      }
    }
    const register = active[0];
    const open = (await posApi.listSessions(`status=OPEN&register_id=${encodeURIComponent(register.id)}`)) ?? [];
    // Trust the server filter, but never trust it blindly with money screens.
    const mine = open.find((s) => s.status === "OPEN" && s.register_id === register.id);
    if (!mine) return { status: "no_open_shift", register };
    const session = await posApi.getSession(mine.id); // adds inflow/outflow/expected_now
    return { status: "open", register, session };
  } catch (err) {
    return failure(err);
  }
}

/** The day's session with the till's payment rules on it. A server that sends none means "not recording payments". */
const withTender = (day) => ({ ...day.session, tender: day.tender ?? null });

/**
 * The till WITHOUT a shift: which register, and its working session for today.
 *
 *   needs_setup | forbidden | unauthorized | error
 *   choose        (several active registers, none picked: `registers`)
 *   needs_opening (register): the day has not been started, the drawer's balance must be entered
 *   open          (register, session)
 *
 * Nothing is opened by looking. The day starts only when the employee enters the drawer's real
 * opening balance (`startDay`); until then no sale, return or exchange can be rung. With more than one active register nothing is guessed: the
 * old "first active register" meant every sale landed on whichever till happened to sort first.
 */
export async function resolveWorkingSession({ canConfigure = false, registerId = null } = {}) {
  let registers;
  try {
    registers = ((await posApi.listRegisters()) ?? []).filter(isActive);
  } catch (err) {
    return failure(err);
  }
  if (!registers.length) return { status: "needs_setup", who: canConfigure ? "self" : "manager" };
  const register = registers.length === 1 ? registers[0] : registers.find((r) => r.id === registerId);
  if (!register) return { status: "choose", registers };
  try {
    const day = await posApi.workingSession(register.id);
    return day?.started && day.session ? { status: "open", register, session: withTender(day) } : { status: "needs_opening", register };
  } catch (err) {
    return failure(err);
  }
}

/** The opening balance as a cash amount, or null when it is missing or not a non-negative number. */
export function parseOpeningBalance(raw) {
  const text = String(raw ?? "").trim().replace(/[\u0660-\u0669]/g, (d) => String(d.charCodeAt(0) - 0x0660)).replace("٫", ".").replace(",", ".");
  if (text === "" || !/^\d+(\.\d{1,2})?$/.test(text)) return null;
  return text;
}

/** Start the day. Refuses a missing or invalid balance here, before any request is made. */
export async function startDay(registerId, rawBalance, denominations = undefined) {
  const balance = parseOpeningBalance(rawBalance);
  if (balance === null) throw new Error("أدخل رصيد الدرج في بداية اليوم (رقم صحيح أو عشري).");
  const day = await posApi.openDay(registerId, balance, denominations);
  return withTender(day);
}

/**
 * Manager-only, idempotent first-use setup: default warehouse -> profile MAIN -> register MAIN.
 * Safe to call twice: returns the existing register without writing anything.
 * (Codes are unique per tenant in the DB, so even a race converges on one row.)
 */
export async function bootstrapPos() {
  const existing = ((await posApi.listRegisters()) ?? []).find(isActive);
  if (existing) return existing;

  // A brand-new shop has no warehouse and nothing else can create one; this endpoint is
  // manager-only and repeat-safe (returns the existing default, or bootstraps "Main").
  const warehouse = await api("/warehouses/ensure-default", { method: "POST" });
  if (!warehouse?.id) throw new Error("Could not prepare a warehouse for this shop.");

  const profiles = (await posApi.listProfiles()) ?? [];
  let profile = profiles.find((p) => p.code === MAIN_CODE && isActive(p));
  if (!profile) {
    profile = await api("/pos/profiles", {
      method: "POST",
      body: {
        name: "Main",
        code: MAIN_CODE,
        warehouse_id: warehouse.id,
        allowed_payment_methods: ["cash"],
        default_payment_method: "cash",
      },
    });
  }

  return api("/pos/registers", {
    method: "POST",
    body: { name: "Main till", code: MAIN_CODE, warehouse_id: warehouse.id, profile_id: profile.id },
  });
}
