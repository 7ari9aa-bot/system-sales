/**
 * StaffSettings — /settings/staff: cashiers, the owner PIN, and what a
 * cashier may do.
 *
 * Cashiers are members: list from GET /users, invite by email with role
 * cashier (POST /tenants/{id}/invitations), remove via DELETE
 * /tenants/{id}/members/{id}. There is NO per-cashier PIN in the backend —
 * the only PIN in the system is the MANAGER PIN (the owner types it at the
 * till to approve a cashier's override), so the number-pad modal below edits
 * that PIN and says so: "الرقم السري للمالك". Changing it needs the current
 * one; trivial PINs are refused server-side.
 *
 * Permissions map to real keys only (see the build log): max discount %,
 * require customer, hold cart, record-only sales, settle-every-method,
 * shift-variance reason/threshold, cash-movement limit.
 */
import React from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { activeTenant, activeTenantId } from "@/lib/activeTenant";
import { managerPins } from "@/cashier/api/managerPins";
import { currencyLabel, useBulkSettings } from "./redesignSettings";
import {
  DenseGroup,
  DenseRow,
  RedesignPage,
  RowStepper,
  RowToggle,
  SavedLine,
} from "./RedesignRows";

const STAFF_KEYS = [
  "pos.max_discount_pct",
  "pos.require_customer",
  "pos.allow_hold_cart",
  "pos.allow_record_only_sales",
  "pos.settle_payment_methods",
  "pos.variance_reason_required",
  "pos.variance_approval_threshold",
  "pos.cash_movement_limit",
];

const STAFF_DEFAULTS = {
  "pos.max_discount_pct": null,
  "pos.require_customer": false,
  "pos.allow_hold_cart": false,
  "pos.allow_record_only_sales": false,
  "pos.settle_payment_methods": false,
  "pos.variance_reason_required": false,
  "pos.variance_approval_threshold": 0,
  "pos.cash_movement_limit": 0,
};

function PinPad({ hasPin, onClose, onSaved }) {
  const [currentPin, setCurrentPin] = React.useState("");
  const [pin, setPin] = React.useState("");
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  const press = (k) => {
    if (k === "c") setPin("");
    else if (k === "b") setPin((p) => p.slice(0, -1));
    else if (pin.length < 8) setPin((p) => p + k);
  };

  async function save() {
    if (pin.length < 4 || saving) return;
    setSaving(true);
    setError("");
    try {
      await managerPins.setPin({ pin, currentPin: hasPin ? currentPin : undefined });
      onSaved();
    } catch (e) {
      setError(e?.message || "تعذّر حفظ الرقم السري — جرّب تاني.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="pin-title">
      <div className="w-full max-w-[360px] rounded-2xl bg-background p-5 shadow-xl">
        <h3 id="pin-title" className="text-[17px] font-semibold">
          {hasPin ? "تغيير الرقم السري للمالك" : "تعيين الرقم السري للمالك"}
        </h3>
        <p className="mt-1 text-[13px] text-muted-foreground">
          اكتب {hasPin ? "الرقم السري الجديد" : "رقماً سرياً"} (4–8 أرقام). الكاشير بيطلبه منك عند الخصم الكبير أو المرتجع الكبير — الرقم ده بتاعك أنت، ما تديهوش للكاشير.
        </p>
        {hasPin ? (
          <label className="mt-3 block text-[13px] font-medium">
            الرقم السري الحالي
            <input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              value={currentPin}
              onChange={(e) => setCurrentPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
              maxLength={8}
              className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3 text-[14px]"
            />
          </label>
        ) : null}
        <div className="mt-3 flex justify-center gap-2" dir="ltr" aria-label={`الرقم السري الجديد — اتكتب ${pin.length} من 4–8 أرقام`}>
          {Array.from({ length: Math.max(4, pin.length) }).map((_, i) => (
            <span
              key={i}
              data-pin-dot={i < pin.length ? "filled" : "empty"}
              className={`h-3.5 w-3.5 rounded-full border-2 ${i < pin.length ? "border-primary bg-primary" : "border-muted-foreground/40"}`}
            />
          ))}
        </div>
        <p className="mt-1 text-center text-[12px] text-muted-foreground">
          {pin.length < 4 ? `لسه ${4 - pin.length} أرقام على الأقل` : "جاهز للحفظ — تقدر تزود لحد 8 أرقام"}
        </p>
        <div className="mt-4 grid grid-cols-3 gap-2" dir="ltr">
          {["1", "2", "3", "4", "5", "6", "7", "8", "9", "c", "0", "b"].map((k) => (
            <button
              key={k}
              type="button"
              onClick={() => press(k)}
              className="h-[52px] rounded-xl border border-border bg-background text-[19px] font-semibold hover:bg-muted/60"
            >
              {k === "c" ? "مسح الكل" : k === "b" ? "حذف رقم" : k}
            </button>
          ))}
        </div>
        {error ? (
          <p role="alert" className="mt-3 text-[13px] text-destructive">
            {error}
          </p>
        ) : null}
        <div className="mt-4 flex gap-2">
          <button
            type="button"
            onClick={onClose}
            className="h-10 flex-1 rounded-lg border border-border bg-background text-[14px] font-semibold"
          >
            إلغاء
          </button>
          <button
            type="button"
            onClick={() => void save()}
            disabled={pin.length < 4 || saving || (hasPin && currentPin.length < 4)}
            className="h-10 flex-1 rounded-lg bg-primary text-[14px] font-semibold text-primary-foreground disabled:opacity-40"
          >
            {hasPin ? "حفظ الرقم الجديد" : "حفظ الرقم السري"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function StaffSettings() {
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  // Money units follow the shop's own currency — a Saudi shop must not
  // read its shift-variance limit in Egyptian pounds.
  const moneyUnit = currencyLabel(activeTenant(user)?.currency);
  const s = useBulkSettings(STAFF_KEYS, STAFF_DEFAULTS);

  const [members, setMembers] = React.useState([]);
  const [membersLoading, setMembersLoading] = React.useState(true);
  const [membersError, setMembersError] = React.useState("");
  const [inviteEmail, setInviteEmail] = React.useState("");
  const [inviting, setInviting] = React.useState(false);
  const [inviteNotice, setInviteNotice] = React.useState("");
  const [busyMember, setBusyMember] = React.useState("");

  const [hasPin, setHasPin] = React.useState(false);
  const [pinOpen, setPinOpen] = React.useState(false);
  const [pinNotice, setPinNotice] = React.useState("");
  const [pinError, setPinError] = React.useState("");

  const loadMembers = React.useCallback(async () => {
    setMembersLoading(true);
    try {
      const rows = await api("/users");
      setMembers(Array.isArray(rows) ? rows : []);
      setMembersError("");
    } catch (e) {
      setMembersError(e?.message || "تعذّر تحميل الموظفين.");
    } finally {
      setMembersLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  React.useEffect(() => {
    let alive = true;
    managerPins
      .getMe()
      .then((res) => alive && setHasPin(Boolean(res?.has_pin)))
      .catch((e) => alive && setPinError(e?.message || "تعذّر قراءة حالة الرقم السري."));
    return () => {
      alive = false;
    };
  }, []);

  const cashiers = members.filter((m) => m.role_code === "cashier" || m.role_code === "staff");

  async function invite() {
    const email = inviteEmail.trim();
    if (!email || !tenantId || inviting) return;
    setInviting(true);
    setInviteNotice("");
    setMembersError("");
    try {
      await api(`/tenants/${tenantId}/invitations`, {
        method: "POST",
        body: { email, role_code: "cashier" },
      });
      setInviteEmail("");
      setInviteNotice(`اتبعتت دعوة لـ${email} — هيبقى كاشير لما يقبلها.`);
      await loadMembers();
    } catch (e) {
      setMembersError(e?.message || "تعذّرت الدعوة — جرّب تاني.");
    } finally {
      setInviting(false);
    }
  }

  async function removeMember(member) {
    if (!tenantId || busyMember) return;
    const who = member.full_name || member.email;
    if (!window.confirm(`هتلغي دخول «${who}» للمحل؟ مش هيقدر يدخل ولا يبيع بعد كده، وتقدر تدعوه تاني لو احتجته.`)) return;
    setBusyMember(member.id);
    try {
      await api(`/tenants/${tenantId}/members/${member.id}`, { method: "DELETE" });
      await loadMembers();
    } catch (e) {
      setMembersError(e?.message || "تعذّر إلغاء دخول الموظف — جرّب تاني.");
    } finally {
      setBusyMember("");
    }
  }

  const maxDiscount = s.values["pos.max_discount_pct"];
  const maxDiscountShown = maxDiscount === null || maxDiscount === undefined ? 0 : Number(maxDiscount);

  if (s.loading) {
    return (
      <RedesignPage title="الموظفون" sub="موظفوك اللي بيبيعوا في المحل. من هنا تدعو كاشير جديد، وتسجّل رقمك السري كمالك، وتحدد إيه اللي يقدر الكاشير يعمله زيادة.">
        <p className="py-6 text-[13px] text-muted-foreground">جارٍ التحميل…</p>
      </RedesignPage>
    );
  }

  return (
    <RedesignPage
      title="الموظفون"
      sub="موظفوك اللي بيبيعوا في المحل. من هنا تدعو كاشير جديد، وتسجّل رقمك السري كمالك، وتحدد إيه اللي يقدر الكاشير يعمله زيادة."
    >
      <SavedLine saved={s.saved} error={s.error} />

      <DenseGroup title="الموظفون" id="staff-list">
        {membersLoading ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">جارٍ تحميل الموظفين…</p>
        ) : cashiers.length === 0 ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">لسه مفيش موظفين — ابعت أول دعوة لكاشير من تحت.</p>
        ) : (
          cashiers.map((m) => (
            <div
              key={m.id}
              className="flex items-center gap-x-4 border-b border-border px-4 py-2 last:border-b-0 min-h-[48px]"
            >
              <div className="min-w-0 flex-1">
                <p className="text-[14px] font-medium leading-5">{m.full_name || m.email}</p>
                <p className="mt-0.5 text-[12.5px] text-muted-foreground">{m.email}</p>
              </div>
              <button
                type="button"
                aria-label={`إلغاء دخول ${m.full_name || m.email}`}
                onClick={() => void removeMember(m)}
                disabled={busyMember === m.id}
                className="h-9 shrink-0 rounded-lg border border-border px-3 text-[13px] font-semibold text-destructive disabled:opacity-40"
              >
                إلغاء الدخول
              </button>
            </div>
          ))
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2">
          <input
            value={inviteEmail}
            onChange={(e) => setInviteEmail(e.target.value)}
            placeholder="بريد الموظف الجديد (كاشير)"
            inputMode="email"
            dir="ltr"
            className="h-10 min-w-[140px] flex-1 rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <button
            type="button"
            id="staff-invite"
            onClick={() => void invite()}
            disabled={inviting || !inviteEmail.trim() || !tenantId}
            className="h-10 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
          >
            إضافة كاشير
          </button>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          الدعوة بتتبعت على البريد. الكاشير بيقبلها وينشئ حسابه بكلمة سر خاصة بيه — وانت مش محتاج تديله أي رقم سري.
        </p>
        {inviteNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-emerald-700">
            {inviteNotice}
          </p>
        ) : null}
        {membersError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {membersError}
          </p>
        ) : null}
      </DenseGroup>

      <DenseGroup title="الرقم السري للمالك">
        <DenseRow
          label="الرقم السري للمالك"
          helper={
            hasPin
              ? "متسجّل — الكاشير بيطلبه منك عند الخصم الكبير أو المرتجع الكبير، وبيفضل صالح 10 دقائق."
              : "لسه متسجّلش — سجّل رقماً من 4–8 أرقام عشان توافق على تجاوزات الكاشير من غير ما تدخل."
          }
        >
          <button
            type="button"
            id="staff-pin"
            onClick={() => setPinOpen(true)}
            className="h-9 shrink-0 rounded-lg border border-border bg-background px-3 text-[13px] font-semibold"
          >
            {hasPin ? "تغيير الرقم السري للمالك" : "تعيين الرقم السري للمالك"}
          </button>
        </DenseRow>
        {pinNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-emerald-700">
            {pinNotice}
          </p>
        ) : null}
        {pinError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {pinError}
          </p>
        ) : null}
      </DenseGroup>
      {pinOpen ? (
        <PinPad
          hasPin={hasPin}
          onClose={() => setPinOpen(false)}
          onSaved={() => {
            setHasPin(true);
            setPinOpen(false);
            setPinNotice(hasPin ? "اتغيّر الرقم السري للمالك." : "اتعيّن الرقم السري للمالك.");
          }}
        />
      ) : null}

      <DenseGroup title="ماذا يستطيع الكاشير أن يفعل؟" id="staff-permissions">
        <p className="border-b border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          الكاشير يستطيع البيع وتحصيل الفلوس دائماً. اختر ما يستطيع فعله أيضاً.
        </p>
        <RowStepper
          label="أقصى خصم يقدر الكاشير يعمله (%)"
          helper="0 يعني الكاشير لا يعمل خصماً إلا برقمك السري. الخصم الأكبر من الحد يحتاج الرقم السري للمالك."
          controlId="staff-max-discount"
          value={maxDiscountShown}
          unit="%"
          min={0}
          max={100}
          onChange={(v) => void s.saveKey("pos.max_discount_pct", v)}
        />
        <RowToggle
          label="البيع يحتاج عميل مسجّل"
          controlId="staff-require-customer"
          checked={Boolean(s.values["pos.require_customer"])}
          onChange={(v) => void s.saveKey("pos.require_customer", v)}
        />
        <RowToggle
          label="يقدر يعلّق سلة ويرجع لها"
          controlId="staff-hold-cart"
          checked={Boolean(s.values["pos.allow_hold_cart"])}
          onChange={(v) => void s.saveKey("pos.allow_hold_cart", v)}
        />
        <RowToggle
          label="يقدر يسجّل بيع من غير تحصيل"
          helper="بيع مسجّل بس — الفلوس لسه ما اتحصّلتش."
          controlId="staff-record-only"
          checked={Boolean(s.values["pos.allow_record_only_sales"])}
          onChange={(v) => void s.saveKey("pos.allow_record_only_sales", v)}
        />
        <RowToggle
          label="تسوية كل وسائل الدفع عند إغلاق الوردية"
          helper="الكاشير بيعدّ الكاش والكارت والمحفظة فعلياً عند الإغلاق، مش الكاش بس."
          controlId="staff-settle"
          checked={Boolean(s.values["pos.settle_payment_methods"])}
          onChange={(v) => void s.saveKey("pos.settle_payment_methods", v)}
        />
      </DenseGroup>

      <DenseGroup title="إغلاق الوردية والنقدية">
        <RowToggle
          label="سبب الفرق مطلوب عند إغلاق الوردية"
          controlId="staff-variance-reason"
          checked={Boolean(s.values["pos.variance_reason_required"])}
          onChange={(v) => void s.saveKey("pos.variance_reason_required", v)}
        />
        <RowStepper
          label="فرق أكبر من المبلغ ده يحتاج موافقة"
          controlId="staff-variance-threshold"
          value={Number(s.values["pos.variance_approval_threshold"]) || 0}
          unit={moneyUnit}
          min={0}
          max={100000}
          step={1}
          onChange={(v) => void s.saveKey("pos.variance_approval_threshold", v)}
        />
        <RowStepper
          label="حد حركة النقدية"
          helper="أقصى مبلغ لحركة نقدية واحدة (إيداع أو سحب) من الصندوق."
          controlId="staff-cash-limit"
          value={Number(s.values["pos.cash_movement_limit"]) || 0}
          unit={moneyUnit}
          min={0}
          max={1000000}
          step={10}
          onChange={(v) => void s.saveKey("pos.cash_movement_limit", v)}
        />
      </DenseGroup>
    </RedesignPage>
  );
}

export default StaffSettings;
