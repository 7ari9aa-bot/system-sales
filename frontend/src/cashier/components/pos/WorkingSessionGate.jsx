import { Link } from "react-router-dom";
import React, { useState } from "react";
import { TriangleAlert } from "lucide-react";
import { Button } from "@/cashier/components/ui/button";
import { useStartDay, useWorkingSession } from "@/cashier/api/useShifts";
import { parseOpeningBalance } from "@/cashier/api/shiftState";
import PageSkeleton from "@/cashier/components/ui-kit/PageSkeleton";

const PICK_KEY = "cashier:register";

// The till a person chose stays chosen across the sales, returns and exchange screens for this
// browser tab, so they are asked once, not on every screen.
export function readPickedRegister() {
  try {
    return globalThis.sessionStorage?.getItem(PICK_KEY) || null;
  } catch {
    return null;
  }
}
function rememberRegister(id) {
  try {
    globalThis.sessionStorage?.setItem(PICK_KEY, id);
  } catch {
    /* private mode: the pick just lasts for this screen */
  }
}

// The two names the shop's first till is created with. They are shown as plain Arabic; any name a
// person typed themselves is shown exactly as typed.
const FACTORY_TILL_NAMES = new Set(["main till", "main"]);

/** The till's name as the screen shows it. Pure, so it can be tested without a screen. */
export function tillLabel(register) {
  const name = String(register?.name ?? "").trim();
  if (!name) return "";
  return FACTORY_TILL_NAMES.has(name.toLowerCase()) ? "الدرج الرئيسي" : name;
}

/** The opening-cash instruction. The till name and the closing dot are one unbreakable piece. */
export function startDayParts(register) {
  const label = tillLabel(register);
  return {
    lead: "عُدّ النقدية الموجودة في الدرج الآن وسجّل المبلغ الفعلي",
    tail: label ? ` (${label}).` : ".",
  };
}

/** How the start button looks. While it waits for the number it must still read as a button. */
export function startButtonLook(waiting) {
  return waiting
    ? { className: "pos-start-day pos-start-day--waiting h-11 w-full border-2 border-orange-500 bg-orange-200 text-base font-bold text-orange-950 disabled:opacity-100", waiting: true }
    : { className: "pos-start-day w-full", waiting: false };
}

/** The message for a till that cannot be used. Pure, so it can be tested without a screen. */
export function gateMessage(state) {
  switch (state?.status) {
    case "needs_setup":
      return "لم يتم تجهيز الكاشير بعد. جهّزه وابدأ اليوم من صفحة الورديات.";
    case "forbidden":
      return "ليست لديك صلاحية استخدام الكاشير.";
    case "unauthorized":
      return "انتهت الجلسة. سجّل الدخول من جديد.";
    default:
      return state?.message || "تعذّر تحميل الكاشير.";
  }
}

/** The step that fixes a blocked till, or null when nothing the user can do here will. */
export function setupAction(state) {
  return state?.status === "needs_setup" ? { label: "تجهيز الكاشير وبدء اليوم", to: "/cashier/shifts" } : null;
}

const CARD = "animate-fade-up mx-auto mt-16 flex max-w-md flex-col items-center gap-3 rounded-2xl border border-border bg-card p-8 text-center";

export function GateMessage({ state }) {
  return (
    <div className={CARD}>
      <TriangleAlert className="h-7 w-7 text-amber-600" aria-hidden="true" />
      <p className="text-sm font-semibold" role="status">{gateMessage(state)}</p>
      {setupAction(state) ? (
        <Button asChild>
          <Link to={setupAction(state).to}>{setupAction(state).label}</Link>
        </Button>
      ) : null}
    </div>
  );
}

/** Several active tills and none picked yet: ask once, never guess the first one. */
export function ChooseRegister({ registers, onPick }) {
  return (
    <div className={CARD}>
      <p className="text-sm font-semibold" role="status">اختر جهاز الكاشير الذي ستعمل عليه</p>
      <div className="flex w-full flex-col gap-2">
        {registers.map((r) => (
          <Button key={r.id} variant="outline" onClick={() => onPick(r.id)}>{r.name || r.code}</Button>
        ))}
      </div>
    </div>
  );
}

/**
 * The day has not been started: the employee enters the drawer's real balance. Nothing can be
 * sold, returned or exchanged before this, and the figure cannot be skipped or left blank.
 */
export function StartDay({ register, onStart, pending, error }) {
  const [value, setValue] = useState("");
  const parsed = parseOpeningBalance(value);
  const showInvalid = value.trim() !== "" && parsed === null;
  return (
    <form
      className={CARD}
      onSubmit={(e) => {
        e.preventDefault();
        if (parsed !== null && !pending) onStart(parsed);
      }}
    >
      <p className="text-base font-bold">بداية اليوم</p>
      <p className="text-sm text-muted-foreground">
        {startDayParts(register).lead}
        <span className="whitespace-nowrap">{startDayParts(register).tail}</span>
      </p>
      <label className="w-full text-start text-sm font-semibold" htmlFor="opening-balance">رصيد الدرج في بداية اليوم</label>
      <input
        id="opening-balance"
        className="h-11 w-full rounded-lg border border-border bg-background px-3 text-center text-lg tabular-nums"
        inputMode="decimal"
        autoFocus
        autoComplete="off"
        placeholder="0.00"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        aria-invalid={showInvalid}
      />
      {showInvalid && <p className="text-xs text-destructive" role="alert">أدخل رقماً صحيحاً (مثال: 250 أو 250.50).</p>}
      {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      {value.trim() === "" && (
        <p className="text-xs text-muted-foreground">اكتب رصيد الدرج لتفعيل زر البدء (اكتب 0 لو الدرج فاضي).</p>
      )}
      <Button
        type="submit"
        className={startButtonLook(parsed === null || pending).className}
        disabled={parsed === null || pending}
      >
        {pending ? "جارٍ البدء…" : "ابدأ اليوم"}
      </Button>
      {/* Reading never needs an open drawer: past sales, returns and exchanges are all
          readable from their logs without starting the day (and without creating data). */}
      <p className="text-xs text-muted-foreground">
        مش عايز تبيع دلوقتي؟{" "}
        <Link className="font-semibold text-primary underline" to="/cashier/sales">سجل المبيعات</Link>
        {" • "}
        <Link className="font-semibold text-primary underline" to="/cashier/returns/log">سجل المرتجعات</Link>
        {" • "}
        <Link className="font-semibold text-primary underline" to="/cashier/exchanges/log">سجل الاستبدالات</Link>
      </p>
    </form>
  );
}

/**
 * Gives `children` today's working session of the till, so a screen needs no shift to be open.
 * `children` is a function: ({ session, register }) => element.
 *
 * `allowReadOnly`: when the day has not been started yet, the screen still renders with
 * `session: null` and a banner instead of the start-day form. Reading — looking up an old
 * invoice, viewing a pending card reversal — never moves money or stock, so it never needs
 * an open drawer (Square/Shopify POS show sales history and reports the same way, with no
 * register open); only the write actions on that screen stay closed until the day starts.
 */
/**
 * Which face the gate shows for a working-session query. Pure, so it can be
 * tested without a screen.
 *
 * A BLOCKING answer (needs_setup, needs_opening, choose, forbidden, error)
 * is an assertion about the till, so it is only shown once settled: with a
 * cached answer whose refetch is in flight, isLoading is already false, and
 * asserting the stale state flashed "لم يتم تجهيز الكاشير بعد" on a till
 * whose day had started (UX pass Part 2, finding 11). An OPEN till is the
 * opposite: it stays usable through a background refetch instead of
 * blanking mid-sale.
 */
export function gateView(till) {
  const status = till?.data?.status;
  if (till?.isLoading) return "loading";
  if (!status) return till?.isFetching ? "loading" : "error";
  if (status !== "open" && till?.isFetching) return "loading";
  return status;
}

export default function WorkingSessionGate({ children, allowReadOnly = false }) {
  const [registerId, setRegisterId] = useState(readPickedRegister);
  const till = useWorkingSession({ registerId });
  if (gateView(till) === "loading") {
    return <PageSkeleton label="جارٍ قراءة حالة الوردية…" rows={3} testId="working-session-gate-loading" />;
  }
  const state = till.data ?? { status: "error", message: till.error?.message };
  if (state.status === "choose") {
    return (
      <ChooseRegister
        registers={state.registers}
        onPick={(id) => {
          rememberRegister(id);
          setRegisterId(id);
        }}
      />
    );
  }
  if (state.status === "needs_opening") {
    if (allowReadOnly) {
      return (
        <>
          <ReadOnlyBanner register={state.register} />
          {children({ session: null, register: state.register })}
        </>
      );
    }
    return <StartDayGate register={state.register} />;
  }
  if (state.status !== "open") return <GateMessage state={state} />;
  return children({ session: state.session, register: state.register });
}

/**
 * No open drawer: the screen is read-only. The money-moving actions on it stay disabled
 * until the day starts, and the start-day screen is one tap away.
 */
export function ReadOnlyBanner({ register }) {
  return (
    <div
      className="mb-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[12px] text-amber-900"
      role="status"
      data-testid="read-only-banner"
    >
      <span className="font-semibold">
        عرض فقط — لا توجد وردية مفتوحة الآن. تقدر تدوّر على الفواتير القديمة وتتابع المبالغ المعلقة على البطاقات، لكن اعتماد مرتجع أو استبدال جديد — أو تأكيد رد معلّق — يحتاج فتح اليوم.
      </span>
      <Button asChild variant="outline" className="h-7 text-[12px]">
        <Link to="/cashier/shifts">ابدأ اليوم{register ? ` (${tillLabel(register)})` : ""}</Link>
      </Button>
    </div>
  );
}

function StartDayGate({ register }) {
  const start = useStartDay();
  return (
    <StartDay
      register={register}
      pending={start.isPending}
      error={start.error?.message}
      onStart={(balance) => start.mutate({ registerId: register.id, balance })}
    />
  );
}
