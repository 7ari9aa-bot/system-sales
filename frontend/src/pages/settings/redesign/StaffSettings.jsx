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
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { activeTenant, activeTenantId } from "@/lib/activeTenant";
import { managerPins } from "@/cashier/api/managerPins";
import { currencyLabel, useBulkSettings } from "./redesignSettings";
import { STAFF_POLICY, clusterDefaults, clusterKeys } from "./registryClusters";
import { RegistryRows } from "./V2Sections";
import SettingsSubNav, { useLegacyHashRedirect } from "@/components/settings/redesign/SettingsSubNav";
import { EmptyState, SettingsButton } from "@/components/settings/ui";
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
  ...clusterKeys(STAFF_POLICY),
];

const ROLE_LABEL_KEYS = {
  owner: "rd.staff.roleOwner",
  manager: "rd.reg.team.default_role.option.manager",
  staff: "rd.reg.team.default_role.option.staff",
  cashier: "rd.reg.team.default_role.option.cashier",
  admin: "rd.staff.roleAdmin",
  billing_manager: "rd.staff.roleBillingManager",
};
const roleLabel = (t, code) => (ROLE_LABEL_KEYS[code] ? t(ROLE_LABEL_KEYS[code]) : code);
const INVITABLE_ROLES = ["cashier", "staff", "manager"];

const STAFF_DEFAULTS = {
  "pos.max_discount_pct": null,
  "pos.require_customer": false,
  "pos.allow_hold_cart": false,
  "pos.allow_record_only_sales": false,
  "pos.settle_payment_methods": false,
  "pos.variance_reason_required": false,
  "pos.variance_approval_threshold": 0,
  "pos.cash_movement_limit": 0,
  ...clusterDefaults(STAFF_POLICY),
};

function PinPad({ hasPin, onClose, onSaved }) {
  const t = useT();
  const [currentPin, setCurrentPin] = React.useState("");
  const [pin, setPin] = React.useState("");
  const [confirmPin, setConfirmPin] = React.useState("");
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);
  const dialogRef = React.useRef(null);
  React.useEffect(() => { dialogRef.current?.focus(); }, []);

  const press = (k) => {
    if (k === "c") setPin("");
    else if (k === "b") setPin((p) => p.slice(0, -1));
    else if (pin.length < 8) setPin((p) => p + k);
  };

  React.useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
      else if (/^[0-9]$/.test(e.key)) press(e.key);
      else if (e.key === "Backspace") press("b");
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  });

  async function save() {
    if (pin.length < 4 || saving) return;
    if (confirmPin !== pin) {
      setError(t("rd.staff.pinConfirmMismatch", "الرقم السري والتأكيد غير متطابقين — اكتبهما مرة أخرى."));
      return;
    }
    setSaving(true);
    setError("");
    try {
      await managerPins.setPin({ pin, currentPin: hasPin ? currentPin : undefined });
      onSaved();
    } catch (e) {
      setError(e?.message || t("rd.staff.pinSaveError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" role="dialog" aria-modal="true" aria-labelledby="pin-title" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="w-full max-w-[360px] rounded-2xl bg-background p-5 shadow-xl" tabIndex={-1} ref={dialogRef}>
        <h3 id="pin-title" className="text-[17px] font-semibold">
          {hasPin ? t("rd.staff.pinChange") : t("rd.staff.pinSet")}
        </h3>
        <p className="mt-1 text-[13px] text-muted-foreground">
          {hasPin ? t("rd.staff.pinIntroChange") : t("rd.staff.pinIntroNew")}
        </p>
        {hasPin ? (
          <label className="mt-3 block text-[13px] font-medium">
            {t("rd.staff.pinCurrent")}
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
        <div className="mt-3 flex justify-center gap-2" dir="ltr" aria-label={t("rd.staff.pinDotsLabel", { n: pin.length })}>
          {Array.from({ length: Math.max(4, pin.length) }).map((_, i) => (
            <span
              key={i}
              data-pin-dot={i < pin.length ? "filled" : "empty"}
              className={`h-3.5 w-3.5 rounded-full border-2 ${i < pin.length ? "border-primary bg-primary" : "border-muted-foreground/40"}`}
            />
          ))}
        </div>
        <p className="mt-1 text-center text-[12px] text-muted-foreground">
          {pin.length < 4 ? t("rd.staff.pinRemaining", { n: 4 - pin.length }) : t("rd.staff.pinReady")}
        </p>
        <div className="mt-4 grid grid-cols-3 gap-2" dir="ltr">
          {["1", "2", "3", "4", "5", "6", "7", "8", "9", "c", "0", "b"].map((k) => (
            <SettingsButton type="button"
              key={k}
              variant="secondary"
              onClick={() => press(k)}
              className="h-[52px] rounded-xl text-[19px] tabular-nums"
            >
              {k === "c" ? t("rd.staff.pinClear") : k === "b" ? t("rd.staff.pinDeleteDigit") : k}
            </SettingsButton>
          ))}
        </div>
        <label className="mt-3 block text-[13px] font-medium">
          {t("rd.staff.pinConfirm", "أكّد الرقم السري الجديد")}
          <input
            type="password"
            inputMode="numeric"
            autoComplete="off"
            value={confirmPin}
            onChange={(e) => setConfirmPin(e.target.value.replace(/\D/g, "").slice(0, 8))}
            maxLength={8}
            className="mt-1 h-10 w-full rounded-lg border border-border bg-background px-3 text-[14px]"
          />
        </label>
        {error ? (
          <p role="alert" className="mt-3 text-[13px] text-destructive">
            {error}
          </p>
        ) : null}
        <div className="mt-4 flex gap-2">
          <SettingsButton type="button" variant="secondary" onClick={onClose} className="h-10 flex-1 text-[14px]">
            {t("rd.staff.cancel")}
          </SettingsButton>
          <SettingsButton type="button"
            variant="primary"
            onClick={() => void save()}
            disabled={pin.length < 4 || confirmPin.length < 4 || saving || (hasPin && currentPin.length < 4)}
            aria-busy={saving || undefined}
            className="h-10 flex-1 text-[14px]"
          >
            {hasPin ? t("rd.staff.pinSaveNew") : t("rd.staff.pinSave")}
          </SettingsButton>
        </div>
      </div>
    </div>
  );
}

export const STAFF_PAGES = [
  { page: "members", to: "/settings/staff", labelKey: "rd.staff.titleShort" },
  { page: "pin", to: "/settings/staff/pin", labelKey: "rd.staff.pinSection" },
  { page: "permissions", to: "/settings/staff/permissions", labelKey: "rd.staff.permissions" },
  { page: "shift-cash", to: "/settings/staff/shift-cash", labelKey: "rd.staff.shiftCashTitle" },
  { page: "policy", to: "/settings/staff/policy", labelKey: "rd.staff.policy" },
];

const STAFF_LEGACY_HASHES = {
  "#staff-pin-section": "/settings/staff/pin",
  "#staff-permissions": "/settings/staff/permissions",
  "#staff-policy": "/settings/staff/policy",
};

export function StaffSettings({ page = "members" }) {
  useLegacyHashRedirect(page === "members" ? STAFF_LEGACY_HASHES : null);
  const t = useT();
  const { lang } = useI18n();
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  // Money units follow the shop's own currency — a Saudi shop must not
  // read its shift-variance limit in Egyptian pounds.
  const moneyUnit = currencyLabel(activeTenant(user)?.currency, lang);
  const s = useBulkSettings(STAFF_KEYS, STAFF_DEFAULTS);

  const [members, setMembers] = React.useState([]);
  const [membersLoading, setMembersLoading] = React.useState(true);
  const [membersError, setMembersError] = React.useState("");
  const [inviteEmail, setInviteEmail] = React.useState("");
  const [inviteRole, setInviteRole] = React.useState(null);
  const [invitations, setInvitations] = React.useState([]);
  const [createdInvite, setCreatedInvite] = React.useState(null);
  const [revoking, setRevoking] = React.useState("");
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
      const [rows, invites] = await Promise.allSettled([api("/users"), api("/invitations")]);
      if (rows.status === "fulfilled") setMembers(Array.isArray(rows.value) ? rows.value : []);
      if (invites.status === "fulfilled") setInvitations(Array.isArray(invites.value) ? invites.value : []);
      if (rows.status === "rejected") throw rows.reason;
      if (invites.status === "rejected") {
        setMembersError(invites.reason?.message || t("rd.staff.invitesLoadError", "تعذّر تحميل الدعوات المعلّقة."));
        return;
      }
      setMembersError("");
    } catch (e) {
      setMembersError(e?.message || t("rd.staff.membersLoadError"));
    } finally {
      setMembersLoading(false);
    }
  }, []);

  // Each function page loads only its own data: the PIN, permissions,
  // shift-cash and policy pages never fetch the member roster.
  React.useEffect(() => {
    if (page === "members") void loadMembers();
  }, [loadMembers, page]);

  React.useEffect(() => {
    if (page !== "pin") return undefined;
    let alive = true;
    managerPins
      .getMe()
      .then((res) => alive && setHasPin(Boolean(res?.has_pin)))
      .catch((e) => alive && setPinError(e?.message || t("rd.staff.pinStatusError")));
    return () => {
      alive = false;
    };
  }, [page]);

  // Full roster (audit): owner + managers included — hiding them made
  // "who has access" unanswerable from this page.
  const cashiers = members;
  const pendingInvitations = invitations.filter((i) => i.status === "pending");
  const effectiveInviteRole = inviteRole ?? s.values["team.default_role"] ?? "cashier";

  async function invite() {
    const email = inviteEmail.trim();
    if (!email || !tenantId || inviting) return;
    setInviting(true);
    setInviteNotice("");
    setMembersError("");
    try {
      const invitation = await api(`/tenants/${tenantId}/invitations`, {
        method: "POST",
        body: { email, role_code: effectiveInviteRole },
      });
      setInviteEmail("");
      if (invitation?.token) {
        setCreatedInvite({
          email: invitation.email || email,
          url: `${window.location.origin}/accept-invitation#token=${invitation.token}`,
        });
      }
      setInviteNotice(t("rd.staff.inviteSent", { email, role: roleLabel(t, effectiveInviteRole) }));
      await loadMembers();
    } catch (e) {
      setMembersError(e?.message || t("rd.staff.inviteError"));
    } finally {
      setInviting(false);
    }
  }

  async function removeMember(member) {
    if (!tenantId || busyMember) return;
    const who = member.full_name || member.email;
    if (!window.confirm(t("rd.staff.revokeConfirm", { who }))) return;
    setBusyMember(member.id);
    try {
      await api(`/tenants/${tenantId}/members/${member.id}`, { method: "DELETE" });
      await loadMembers();
      setInviteNotice(t("rd.staff.revokedDone", { _fallback: "حُذف {who} من المحل.", who }));
    } catch (e) {
      setMembersError(e?.message || t("rd.staff.revokeError"));
    } finally {
      setBusyMember("");
    }
  }

  async function changeRole(member, nextRole) {
    if (!tenantId || busyMember) return;
    setBusyMember(member.id);
    try {
      await api(`/tenants/${tenantId}/members/${member.id}`, { method: "PUT", body: { role_code: nextRole } });
      await loadMembers();
      setInviteNotice(t("rd.staff.roleChangedDone", { _fallback: "تغيّر دور {who} إلى {role}.", who: member.full_name || member.email, role: roleLabel(t, nextRole) }));
    } catch (e) {
      setMembersError(e?.message || t("rd.staff.roleChangeError"));
    } finally {
      setBusyMember("");
    }
  }

  async function revokeInvitation(invitation) {
    if (!window.confirm(t("rd.staff.inviteCancelConfirm", { email: invitation.email }))) return;
    setRevoking(invitation.id);
    try {
      await api(`/invitations/${invitation.id}`, { method: "DELETE" });
      await loadMembers();
    } catch (e) {
      setMembersError(e?.message || t("rd.staff.inviteCancelError"));
    } finally {
      setRevoking("");
    }
  }

  async function copyInviteLink() {
    try {
      await navigator.clipboard.writeText(createdInvite.url);
      setInviteNotice(t("rd.staff.inviteLinkCopied", { email: createdInvite.email }));
    } catch {
      setMembersError(t("rd.staff.copyLinkError"));
    }
  }

  const maxDiscount = s.values["pos.max_discount_pct"];
  const maxDiscountShown = maxDiscount === null || maxDiscount === undefined ? 0 : Number(maxDiscount);

  if (s.loading) {
    const loadingPage = STAFF_PAGES.find((item) => item.page === page) || STAFF_PAGES[0];
    return (
      <RedesignPage
        title={loadingPage.page === "members" ? t("rd.staff.title") : t(loadingPage.labelKey)}
        sub={t("rd.staff.descLoading")}
      >
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  const current = STAFF_PAGES.find((item) => item.page === page) || STAFF_PAGES[0];
  return (
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title={current.page === "members" ? t("rd.staff.title") : t(current.labelKey)}
      sub={t(
        {
          members: "rd.staff.membersDesc",
          pin: "rd.staff.pinDesc",
          permissions: "rd.staff.cashierCanDesc",
          "shift-cash": "rd.staff.shiftCashDesc",
          policy: "rd.staff.policyDesc",
        }[current.page],
      )}
    >
      <SettingsSubNav
        current={current.to}
        items={STAFF_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
      />
      <SavedLine saved={s.saved} error={s.error} />

      {current.page === "members" && (
      <DenseGroup title={t("rd.staff.titleShort")} desc={t("rd.staff.membersDesc")} id="staff-list">
        {membersLoading ? (
          <p role="status" className="px-4 py-2 text-[13px] text-muted-foreground">{t("rd.staff.membersLoading")}</p>
        ) : cashiers.length === 0 ? (
          <EmptyState desc={t("rd.staff.membersEmpty")} />
        ) : (
          cashiers.map((m) => (
            <div
              key={m.id}
              className="rs-row"
            >
              <div className="min-w-0 w-[min(420px,100%)]">
                <p className="truncate text-[14px] font-medium leading-5"><bdi>{m.full_name || m.email}</bdi></p>
                <p className="mt-0.5 truncate text-[12.5px] text-muted-foreground"><bdi>{m.email}</bdi></p>
              </div>
              {m.role_code === "owner" ? (
                <span className="shrink-0 rounded-full bg-[var(--st-accent-soft)] px-2.5 py-1 text-[12px] font-semibold text-[var(--st-accent)]">{t("rd.staff.roleOwner")}</span>
              ) : (
                <>
                  <select
                    aria-label={t("rd.staff.roleOf", { who: m.full_name || m.email })}
                    value={m.role_code}
                    disabled={busyMember === m.id}
                    onChange={(e) => void changeRole(m, e.target.value)}
                    className="h-9 shrink-0 rounded-lg border border-border bg-background px-2 text-[13px]"
                  >
                    {!INVITABLE_ROLES.includes(m.role_code) && (
                      <option value={m.role_code}>{roleLabel(t, m.role_code)}</option>
                    )}
                    {INVITABLE_ROLES.map((r) => (
                      <option key={r} value={r}>{roleLabel(t, r)}</option>
                    ))}
                  </select>
                  <SettingsButton type="button"
                    variant="secondary"
                    size="sm"
                    aria-label={t("rd.staff.revokeOf", { who: m.full_name || m.email })}
                    onClick={() => void removeMember(m)}
                    disabled={busyMember === m.id}
                    aria-busy={busyMember === m.id || undefined}
                    className="h-9 shrink-0 text-destructive"
                  >
                    {t("rd.staff.revoke")}
                  </SettingsButton>
                </>
              )}
            </div>
          ))
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2">
          <input
            type="email"
            autoComplete="email"
            aria-label={t("rd.staff.inviteEmailPlaceholder")}
            value={inviteEmail}
            onChange={(e) => setInviteEmail(e.target.value)}
            placeholder={t("rd.staff.inviteEmailPlaceholder")}
            inputMode="email"
            dir="ltr"
            className="h-[38px] w-[min(340px,100%)] min-w-[140px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <select
            aria-label={t("rd.staff.inviteRoleLabel")}
            value={effectiveInviteRole}
            onChange={(e) => setInviteRole(e.target.value)}
            className="rs-inline-input shrink-0"
          >
            {INVITABLE_ROLES.map((r) => (
              <option key={r} value={r}>{roleLabel(t, r)}</option>
            ))}
          </select>
          <SettingsButton type="button"
            variant="primary"
            id="staff-invite"
            onClick={() => void invite()}
            disabled={inviting || !inviteEmail.trim() || !tenantId}
            aria-busy={inviting || undefined}
          >
            {t("rd.staff.inviteSend")}
          </SettingsButton>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.staff.inviteNote")}
        </p>
        {inviteNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-success">
            {inviteNotice}
          </p>
        ) : null}
        {createdInvite ? (
          <div className="flex flex-wrap items-center gap-2 px-4 py-2">
            <span className="text-[13px]">{t("rd.staff.inviteLinkReady", { email: createdInvite.email })}</span>
            <SettingsButton type="button" variant="secondary" size="sm" onClick={() => void copyInviteLink()} className="h-9">
              {t("rd.staff.copyInviteLink")}
            </SettingsButton>
          </div>
        ) : null}
        {pendingInvitations.length ? (
          <div className="border-t border-border">
            <p className="px-4 pt-3 text-[13px] font-semibold text-muted-foreground">{t("rd.staff.pendingInvites")}</p>
            {pendingInvitations.map((inv) => (
              <div key={inv.id} className="rs-row">
                <div className="min-w-0 w-[min(420px,100%)]">
                  <p className="truncate text-[14px] font-medium leading-5"><bdi>{inv.email}</bdi></p>
                  <p className="mt-0.5 text-[12.5px] text-muted-foreground">{t("rd.staff.pendingInviteState", { role: roleLabel(t, inv.role_code) })}</p>
                </div>
                <SettingsButton type="button"
                  variant="secondary"
                  size="sm"
                  aria-label={t("rd.staff.inviteCancelOf", { email: inv.email })}
                  onClick={() => void revokeInvitation(inv)}
                  disabled={revoking === inv.id}
                  aria-busy={revoking === inv.id || undefined}
                  className="h-9 shrink-0 text-destructive"
                >
                  {t("rd.staff.inviteCancel")}
                </SettingsButton>
              </div>
            ))}
          </div>
        ) : null}
        {membersError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {membersError}
          </p>
        ) : null}
      </DenseGroup>
      )}

      {current.page === "pin" && (
      <>
      <DenseGroup title={t("rd.staff.pinOwner")} desc={t("rd.staff.pinDesc")} id="staff-pin-section">
        <DenseRow
          label={t("rd.staff.pinOwner")}
          helper={
            hasPin
              ? t("rd.staff.pinSetState")
              : t("rd.staff.pinUnsetState")
          }
        >
          <SettingsButton type="button"
            variant="secondary"
            size="sm"
            id="staff-pin"
            onClick={() => setPinOpen(true)}
            className="h-9 shrink-0"
          >
            {hasPin ? t("rd.staff.pinChange") : t("rd.staff.pinSet")}
          </SettingsButton>
        </DenseRow>
        {pinNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-success">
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
            setPinNotice(hasPin ? t("rd.staff.pinChanged") : t("rd.staff.pinSetDone"));
          }}
        />
      ) : null}
      </>
      )}

      {current.page === "permissions" && (
      <DenseGroup title={t("rd.staff.cashierCanTitle")} desc={t("rd.staff.cashierCanDesc")} id="staff-permissions">
        <p className="border-b border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.staff.cashierCanNote")}
        </p>
        <RowStepper
          label={t("rd.staff.maxDiscount")}
          helper={t("rd.staff.maxDiscountHint")}
          controlId="staff-max-discount"
          value={maxDiscountShown}
          unit="%"
          min={0}
          max={100}
          onChange={(v) => void s.saveKey("pos.max_discount_pct", v)}
        />
        <RowToggle
          label={t("rd.staff.requireCustomer")}
          controlId="staff-require-customer"
          checked={Boolean(s.values["pos.require_customer"])}
          onChange={(v) => void s.saveKey("pos.require_customer", v)}
        />
        <RowToggle
          label={t("rd.staff.holdCart")}
          controlId="staff-hold-cart"
          checked={Boolean(s.values["pos.allow_hold_cart"])}
          onChange={(v) => void s.saveKey("pos.allow_hold_cart", v)}
        />
        <RowToggle
          label={t("rd.staff.recordOnly")}
          helper={t("rd.staff.recordOnlyHint")}
          controlId="staff-record-only"
          checked={Boolean(s.values["pos.allow_record_only_sales"])}
          onChange={(v) => void s.saveKey("pos.allow_record_only_sales", v)}
        />
        <RowToggle
          label={t("rd.staff.settleMethods")}
          helper={t("rd.staff.settleMethodsHint")}
          controlId="staff-settle"
          checked={Boolean(s.values["pos.settle_payment_methods"])}
          onChange={(v) => void s.saveKey("pos.settle_payment_methods", v)}
        />
      </DenseGroup>
      )}

      {current.page === "shift-cash" && (
      <DenseGroup title={t("rd.staff.shiftCashTitle")} desc={t("rd.staff.shiftCashDesc")}>
        <RowToggle
          label={t("rd.staff.varianceReason")}
          controlId="staff-variance-reason"
          checked={Boolean(s.values["pos.variance_reason_required"])}
          onChange={(v) => void s.saveKey("pos.variance_reason_required", v)}
        />
        <RowStepper
          label={t("rd.staff.varianceThreshold")}
          controlId="staff-variance-threshold"
          value={Number(s.values["pos.variance_approval_threshold"]) || 0}
          unit={moneyUnit}
          min={0}
          max={100000}
          step={1}
          onChange={(v) => void s.saveKey("pos.variance_approval_threshold", v)}
        />
        <RowStepper
          label={t("rd.staff.cashMovementLimit")}
          helper={t("rd.staff.cashMovementLimitHint")}
          controlId="staff-cash-limit"
          value={Number(s.values["pos.cash_movement_limit"]) || 0}
          unit={moneyUnit}
          min={0}
          max={1000000}
          step={10}
          onChange={(v) => void s.saveKey("pos.cash_movement_limit", v)}
        />
      </DenseGroup>
      )}

      {current.page === "policy" && (
      <DenseGroup title={t("rd.staff.policyTitle")} desc={t("rd.staff.policyDesc")} id="staff-policy">
        <RegistryRows fields={STAFF_POLICY} store={s} />
      </DenseGroup>
      )}
    </RedesignPage>
    </div>
  );
}

export default StaffSettings;
