/**
 * Security (الأمان) — its own settings area, split out of the account
 * page (HAMED, 2026-12-16: one function, one page). `section` picks the
 * single function this route renders: password, two-step verification,
 * screen lock, signed-in devices, email change, shop security policies
 * (owner), or customer privacy (owner). The home page is links only.
 *
 * Honesty notes (unchanged from the account page):
 * - Two-step verification is what the backend has: a TOTP authenticator
 *   app + backup codes (/auth/mfa/*). There is NO Pro/plan gate in code
 *   and NO SMS provider wired, so no gate is invented and no phone-code
 *   flow is faked.
 * - Screen lock is the real `team.session_timeout_minutes` key
 *   (0 = no limit).
 */
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { CheckCircle2, KeyRound, Loader2, Mail, ShieldCheck } from "lucide-react";
import { useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import SignedInDevicesCard from "@/components/settings/SignedInDevicesCard";
import { DsButton, DsSelect, Notice, ProductDialog, StatusBadge } from "@/components/ds";
import "@/components/ds/ds.css";
import { SettingsButton, SettingsTextInput, SettingsNotice, Field } from "@/components/settings/ui";
import { useRegistryAutosave } from "./useRegistryAutosave";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import {
  SettingsFunctionBack,
  SettingsFunctionIndex,
} from "@/components/settings/redesign/SettingsFunctionIndex";
import ApprovalPolicySection from "@/components/settings/redesign/ApprovalPolicySection";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";


/** Screen-lock choices: minutes of idleness before re-login is required.
 * 0 is the key's own "never" (no limit). */
export const SCREEN_LOCK_OPTIONS = Object.freeze([
  { minutes: 5, label: "5" },
  { minutes: 10, label: "10" },
  { minutes: 15, label: "15" },
  { minutes: 0, label: "never" },
]);

/** Change the account password. The 8-character minimum is the server's
 * rule, checked here so a short password never leaves the screen. */
export async function changeAccountPassword(apiFn, { current, next, tooShortMessage }) {
  if (!next || next.length < 8) {
    throw new Error(tooShortMessage || "يجب أن تتكون كلمة المرور من 8 أحرف أو أرقام على الأقل");
  }
  await apiFn("/auth/password/change", {
    method: "POST",
    body: { current_password: current, new_password: next },
  });
}

export const SECURITY_SECTIONS = [
  "index",
  "password",
  "two-factor",
  "screen-lock",
  "devices",
  "email",
  "policies",
  "privacy",
];

export function SecuritySettings({ section: sectionProp = "index" } = {}) {
  const section = SECURITY_SECTIONS.includes(sectionProp) ? sectionProp : "index";
  const t = useT();
  const { user, refreshUser, logout } = useAuth();
  const navigate = useNavigate();
  const lock = useRegistryAutosave(section === "screen-lock" ? ["team.session_timeout_minutes"] : []);
  const { access } = useSettingsAccess();
  const isOwner = access?.roleCode === "owner";

  // Password change.
  const [current, setCurrent] = React.useState("");
  const [next, setNext] = React.useState("");
  const [confirm, setConfirm] = React.useState("");
  const [pwBusy, setPwBusy] = React.useState(false);
  const [pwError, setPwError] = React.useState("");
  const [pwNotice, setPwNotice] = React.useState("");

  // Two-step verification (TOTP authenticator app, as the backend has it).
  const [mfaOn, setMfaOn] = React.useState(Boolean(user?.mfa_enabled));
  const [mode, setMode] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [code, setCode] = React.useState("");
  const [useBackupCode, setUseBackupCode] = React.useState(false);
  const [secret, setSecret] = React.useState(null);
  const [backupCodes, setBackupCodes] = React.useState([]);
  const [mfaBusy, setMfaBusy] = React.useState(false);
  const [mfaError, setMfaError] = React.useState("");
  const [mfaNotice, setMfaNotice] = React.useState("");

  // Signed-in devices.
  const [devices, setDevices] = React.useState(null);
  const [devicesBusy, setDevicesBusy] = React.useState(false);
  const [devicesError, setDevicesError] = React.useState("");
  const [devicesNotice, setDevicesNotice] = React.useState("");
  const [confirmRevoke, setConfirmRevoke] = React.useState("");

  // Email change.
  const [newEmail, setNewEmail] = React.useState("");
  const [emailPassword, setEmailPassword] = React.useState("");
  const [emailLoading, setEmailLoading] = React.useState(false);
  const [emailSentTo, setEmailSentTo] = React.useState("");
  const [emailFormOpen, setEmailFormOpen] = React.useState(false);
  const [emailError, setEmailError] = React.useState("");

  React.useEffect(() => { setMfaOn(Boolean(user?.mfa_enabled)); }, [user?.mfa_enabled]);

  const loadDevices = React.useCallback(async () => {
    try {
      const list = await api("/auth/sessions");
      setDevices(Array.isArray(list) ? list : []);
      setDevicesError("");
    } catch {
      setDevices([]);
      setDevicesError(t("security.devices.failed"));
    }
  }, [t]);

  React.useEffect(() => {
    if (section === "devices") void loadDevices();
  }, [loadDevices, section]);

  const pwMismatch = confirm.length > 0 && next !== confirm;
  const pwTooShort = next.length > 0 && next.length < 8;
  const pwCanSubmit =
    current.length > 0 && next.length >= 8 && next === confirm && next !== current && !pwBusy;

  async function submitPassword(event) {
    event.preventDefault();
    if (!pwCanSubmit) return;
    setPwBusy(true);
    setPwError("");
    setPwNotice("");
    try {
      await changeAccountPassword(api, { current, next, tooShortMessage: t("rd.account.password.tooShort") });
      setCurrent("");
      setNext("");
      setConfirm("");
      await refreshUser();
      setPwNotice(t("login.password.changed"));
    } catch (failure) {
      setPwError(failure?.message || t("login.password.failed"));
    } finally {
      setPwBusy(false);
    }
  }

  async function startEnrollment(event) {
    event.preventDefault();
    setMfaBusy(true);
    setMfaError("");
    setMfaNotice("");
    try {
      const result = await api("/auth/mfa/enroll", { method: "POST", body: { password } });
      setSecret(result);
      setPassword("");
      setCode("");
      setMode("confirm");
    } catch (err) {
      setMfaError(err?.message || t("security.twoStep.startFailed"));
    } finally {
      setMfaBusy(false);
    }
  }

  async function confirmEnrollment(event) {
    event.preventDefault();
    setMfaBusy(true);
    setMfaError("");
    try {
      const result = await api("/auth/mfa/confirm", { method: "POST", body: { code: code.trim() } });
      setBackupCodes(Array.isArray(result?.backup_codes) ? result.backup_codes : []);
      setMode("enabled");
      setCode("");
      setMfaOn(true);
      setMfaNotice(t("security.twoStep.enabledNotice"));
      await refreshUser();
    } catch (err) {
      setMfaError(err?.message || t("security.twoStep.codeRejected"));
    } finally {
      setMfaBusy(false);
    }
  }

  async function disableMfa(event) {
    event.preventDefault();
    setMfaBusy(true);
    setMfaError("");
    setMfaNotice("");
    try {
      await api("/auth/mfa/disable", {
        method: "POST",
        body: useBackupCode ? { backup_code: code.trim() } : { code: code.trim() },
      });
      setMode("");
      setCode("");
      setSecret(null);
      setBackupCodes([]);
      setMfaOn(false);
      setMfaNotice(t("security.twoStep.disabledNotice"));
      await refreshUser();
    } catch (err) {
      setMfaError(err?.message || t("security.twoStep.disableFailed"));
    } finally {
      setMfaBusy(false);
    }
  }

  async function revokeDevice(device) {
    if (devicesBusy) return;
    setDevicesBusy(true);
    setDevicesError("");
    setDevicesNotice("");
    try {
      await api(`/auth/sessions/${device.id}/revoke`, { method: "POST", body: {} });
      await loadDevices();
      setDevicesNotice(t("security.devices.revoked", { device: device.device }));
    } catch (failure) {
      setDevicesError(failure?.message || t("security.devices.failed"));
    } finally {
      setDevicesBusy(false);
    }
  }

  async function revokeOtherDevices() {
    if (devicesBusy) return;
    setConfirmRevoke("");
    setDevicesBusy(true);
    setDevicesError("");
    setDevicesNotice("");
    try {
      const result = await api("/auth/sessions/revoke-others", { method: "POST", body: {} });
      await loadDevices();
      setDevicesNotice(t("security.devices.othersRevoked", { count: result?.revoked ?? 0 }));
    } catch (failure) {
      setDevicesError(failure?.message || t("security.devices.failed"));
    } finally {
      setDevicesBusy(false);
    }
  }

  async function revokeEveryDevice() {
    if (devicesBusy) return;
    setConfirmRevoke("");
    setDevicesBusy(true);
    setDevicesError("");
    setDevicesNotice("");
    try {
      await api("/auth/sessions/revoke-all", { method: "POST", body: {} });
      await logout();
      navigate("/login", { replace: true });
    } catch (failure) {
      setDevicesError(failure?.message || t("security.devices.failed"));
      setDevicesBusy(false);
    }
  }

  async function submitEmailChange(event) {
    event.preventDefault();
    setEmailError("");
    setEmailLoading(true);
    try {
      await api("/auth/email-change/request", {
        method: "POST",
        body: { email: newEmail.trim(), password: emailPassword },
      });
      setEmailSentTo(newEmail.trim());
      setEmailPassword("");
    } catch (err) {
      setEmailError(err?.message || t("security.twoStep.startFailed"));
    } finally {
      setEmailLoading(false);
    }
  }

  const lockValue = Number(lock.values["team.session_timeout_minutes"] ?? 0);
  return (
    <SettingsShell title={t("rd.security.title")} subtitle={t("rd.security.desc")}>
      <div className="rs-section-stack">
        {section !== "index" && (
          <SettingsFunctionBack
            to="/settings/security"
            testId="rd-security-back"
            label={t("rd.split.back", { title: t("rd.security.title") })}
          />
        )}
        {section === "index" && (
          <SettingsFunctionIndex
            title={t("rd.security.functions.title")}
            testId="rd-security-functions"
            items={[
              { to: "/settings/security/password", testId: "rd-security-link-password", label: t("login.password.title"), desc: t("rd.security.password.desc") },
              { to: "/settings/security/two-factor", testId: "rd-security-link-two-factor", label: t("rd.security.twoFactor.title"), desc: t("rd.account.mfa.desc") },
              { to: "/settings/security/devices", testId: "rd-security-link-devices", label: t("rd.account.devices.title"), desc: t("rd.account.devices.desc") },
              { to: "/settings/security/email", testId: "rd-security-link-email", label: t("rd.account.emailChange.title"), desc: t("rd.account.emailChange.desc") },
              ...(isOwner
                ? [
                    { to: "/settings/security/screen-lock", testId: "rd-security-link-screen-lock", label: t("rd.account.screenLock"), desc: t("rd.account.screenLock.desc") },
                    { to: "/settings/security/policies", testId: "rd-security-link-policies", label: t("rd.account.securityPolicies.title"), desc: t("rd.account.securityPolicies.desc") },
                    { to: "/settings/security/privacy", testId: "rd-security-link-privacy", label: t("rd.account.privacy.title"), desc: t("rd.account.privacy.desc") },
                  ]
                : []),
            ]}
          />
        )}
        {section === "password" && (
          <SectionRail title={t("login.password.title")} desc={t("login.password.desc")}>
        <div>
          <form onSubmit={submitPassword} data-testid="rd-password-form">
            <SettingRow label={t("login.password.title")} desc={t("login.password.desc")}>
              <div className="flex w-full flex-col gap-2 sm:w-[min(420px,46vw)]">
                <SettingsTextInput type="password" autoComplete="current-password" required value={current} onChange={(event) => setCurrent(event.target.value)} data-testid="rd-password-current" aria-label={t("login.password.current")} width="full" placeholder={t("login.password.current")} />
                <SettingsTextInput type="password" autoComplete="new-password" required minLength={8} value={next} onChange={(event) => setNext(event.target.value)} data-testid="rd-password-new" aria-label={t("login.password.new")} width="full" placeholder={t("login.password.new")} />
                <SettingsTextInput type="password" autoComplete="new-password" required value={confirm} onChange={(event) => setConfirm(event.target.value)} data-testid="rd-password-confirm" aria-label={t("login.password.confirm")} width="full" placeholder={t("login.password.confirm")} />
                {pwMismatch && (
                  <span className="text-xs leading-relaxed text-[var(--ds-danger)]" role="alert" data-testid="password-mismatch">{t("login.password.mismatch")}</span>
                )}
                {pwTooShort && (
                  <span className="text-xs leading-relaxed text-[var(--ds-danger)]" role="alert">{t("login.password.rule")}</span>
                )}
                {pwError && <SettingsNotice tone="error">{pwError}</SettingsNotice>}
                {pwNotice && <SettingsNotice tone="success" testId="password-changed">{pwNotice}</SettingsNotice>}
                <div className="flex items-center gap-2">
                  <SettingsButton type="submit" size="sm" disabled={!pwCanSubmit} data-testid="rd-password-submit">
                    {pwBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
                    {t("login.password.submit")}
                  </SettingsButton>
                  <span className="text-xs leading-relaxed text-muted-foreground">{t("login.password.signsOut")}</span>
                </div>
              </div>
            </SettingRow>
          </form>
        </div>
          </SectionRail>
        )}
        {section === "two-factor" && (
          <SectionRail title={t("rd.security.twoFactor.title")} desc={t("rd.account.mfa.desc")}>
        <div>
          <SettingRow
            label={t("security.twoStep")}
            desc={t("rd.account.mfa.desc")}
          >
            <span data-testid="rd-mfa-status">
              <StatusBadge tone={mfaOn ? "success" : "neutral"}>{mfaOn ? t("security.on") : t("security.off")}</StatusBadge>
            </span>
          </SettingRow>
          {mfaError && <SettingsNotice tone="error" className="my-2">{mfaError}</SettingsNotice>}
          {mfaNotice && <SettingsNotice tone="success" className="my-2">{mfaNotice}</SettingsNotice>}
          {!mfaOn && mode === "" && (
            <form onSubmit={startEnrollment} className="space-y-3 border-b border-border py-2" data-testid="rd-mfa-enroll">
              <div className="flex items-start gap-3">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[var(--ds-action-soft)] text-[var(--ds-action-soft-ink)]"><ShieldCheck className="h-5 w-5" /></span>
                <p className="text-[12px] leading-relaxed text-muted-foreground">{t("security.twoStep.how")}</p>
              </div>
              <Field label={t("security.twoStep.startPassword")} htmlFor="rd-mfa-password">
                <SettingsTextInput id="rd-mfa-password" type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} width="full" />
              </Field>
              <SettingsButton type="submit" size="sm" aria-busy={mfaBusy || undefined} disabled={mfaBusy}>{mfaBusy && <Loader2 className="h-4 w-4 animate-spin" />}{t("security.twoStep.enable")}</SettingsButton>
            </form>
          )}
          {mode === "confirm" && secret && (
            <div className="space-y-3 border-b border-border py-2">
              <div className="text-[12px]">
                <div className="font-medium">{t("security.twoStep.addKey")}</div>
                <div className="mt-2 break-all font-mono text-[12px]" dir="ltr">{secret.secret}</div>
                <SettingsButton type="button" variant="secondary" size="sm" className="mt-2" onClick={() => void navigator.clipboard?.writeText(secret.secret)}>
                  {t("rd.account.mfa.copySecret", "نسخ المفتاح")}
                </SettingsButton>
                <a className="mt-2 inline-block break-all text-primary underline" href={secret.otpauth_url}>{t("security.twoStep.openLink")}</a>
              </div>
              <form onSubmit={confirmEnrollment} className="space-y-3">
                <Field label={t("security.twoStep.code")} htmlFor="rd-mfa-code">
                  <SettingsTextInput id="rd-mfa-code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))} width="full" />
                </Field>
                <div className="flex gap-2">
                  <SettingsButton type="submit" size="sm" aria-busy={mfaBusy || undefined} disabled={mfaBusy || code.length !== 6}>{mfaBusy && <Loader2 className="h-4 w-4 animate-spin" />}{t("security.twoStep.confirmEnable")}</SettingsButton>
                  <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode(""); setSecret(null); setPassword(""); setCode(""); }}>{t("ls.cancel")}</SettingsButton>
                </div>
              </form>
            </div>
          )}
          {mode === "enabled" && (
            <div className="border-b border-border py-2">
              {backupCodes.length > 0 ? (
                <>
                  <div className="mb-2 text-[12px] font-medium">{t("security.twoStep.recoveryCodes")}</div>
                  <div className="grid grid-cols-2 gap-2 font-mono text-[12px]" dir="ltr">
                    {backupCodes.map((c) => <span key={c}>{c}</span>)}
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <SettingsButton type="button" variant="secondary" size="sm" onClick={() => void navigator.clipboard?.writeText(backupCodes.join("\n"))}>
                      {t("rd.account.mfa.copyCodes", "نسخ الرموز")}
                    </SettingsButton>
                    <SettingsButton type="button" variant="secondary" size="sm" onClick={() => {
                      const url = URL.createObjectURL(new Blob([backupCodes.join("\n")], { type: "text/plain" }));
                      const a = document.createElement("a"); a.href = url; a.download = "fihrist-backup-codes.txt"; a.click();
                      URL.revokeObjectURL(url);
                    }}>
                      {t("rd.account.mfa.downloadCodes", "تنزيل الرموز")}
                    </SettingsButton>
                  </div>
                  <p className="mt-2 text-[12px] text-muted-foreground">{t("rd.account.mfa.saveCodesNote", "احفظ هذه الرموز في مكان آمن — لن تظهر مرة أخرى.")}</p>
                </>
              ) : <p className="text-[12px] text-muted-foreground">{t("security.twoStep.noRecoveryCodes")}</p>}
              <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode("disable"); setUseBackupCode(false); setMfaError(""); }} className="mt-3">
                {t("security.twoStep.disable")}
              </SettingsButton>
            </div>
          )}
          {mfaOn && mode === "" && (
            <div className="flex items-start gap-3 border-b border-border py-2">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[var(--ds-success-soft)] text-[var(--ds-success)]"><CheckCircle2 className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1">
                <p className="text-[12px] leading-relaxed text-muted-foreground">{t("security.twoStep.on.desc")}</p>
                <SettingsButton type="button" variant="secondary" size="sm" className="mt-2" onClick={() => { setMode("disable"); setUseBackupCode(false); setMfaError(""); }}>
                  {t("security.twoStep.disable")}
                </SettingsButton>
              </div>
            </div>
          )}
          {mode === "disable" && (
            <form onSubmit={disableMfa} className="space-y-3 border-b border-border py-2">
              <Field label={useBackupCode ? t("security.twoStep.recoveryCode") : t("security.twoStep.currentCode")} htmlFor="rd-mfa-disable-code">
                <SettingsTextInput
                  id="rd-mfa-disable-code"
                  inputMode={useBackupCode ? "text" : "numeric"}
                  autoComplete={useBackupCode ? "off" : "one-time-code"}
                  pattern={useBackupCode ? "[a-fA-F0-9]{16}" : "[0-9]{6}"}
                  maxLength={useBackupCode ? 16 : 6}
                  required
                  value={code}
                  onChange={(event) => setCode(useBackupCode ? event.target.value.replace(/[^a-fA-F0-9]/g, "").slice(0, 16) : event.target.value.replace(/\D/g, ""))}
                  width="full"
                />
              </Field>
              <div className="flex flex-wrap gap-2">
                <SettingsButton type="submit" variant="danger" size="sm" aria-busy={mfaBusy || undefined} disabled={mfaBusy || code.length !== (useBackupCode ? 16 : 6)}>{mfaBusy && <Loader2 className="h-4 w-4 animate-spin" />}{t("security.twoStep.confirmDisable")}</SettingsButton>
                <SettingsButton type="button" variant="ghost" size="sm" onClick={() => { setUseBackupCode((v) => !v); setCode(""); }}>{useBackupCode ? t("security.twoStep.useCode") : t("security.twoStep.useRecoveryCode")}</SettingsButton>
                <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode(""); setCode(""); }}>{t("ls.cancel")}</SettingsButton>
              </div>
            </form>
          )}
        </div>
          </SectionRail>
        )}
        {section === "screen-lock" && isOwner && (
          <SectionRail title={t("rd.account.screenLock")} desc={t("rd.account.screenLock.desc")}>
        <div>
          <SettingRow
            label={t("rd.account.screenLock")}
            desc={t("rd.account.screenLock.desc")}
            last
          >
            <DsSelect
              aria-label={t("rd.account.screenLock")}
              data-testid="rd-screen-lock"
              value={String(lockValue)}
              disabled={lock.loading || !lock.loaded || Boolean(lock.savingKey)}
              aria-busy={Boolean(lock.savingKey) || undefined}
              onChange={(event) => void lock.saveKey("team.session_timeout_minutes", Number(event.target.value)).catch(() => {})}
              // The failure is rendered below from lock.error — the catch only
              // keeps the rejected promise from going unhandled.
              className="w-[180px] max-w-full"
            >
              {SCREEN_LOCK_OPTIONS.some((o) => o.minutes === lockValue) ? null : (
                <option value={String(lockValue)}>{t("rd.account.screenLock.minutes", { n: lockValue })}</option>
              )}
              {SCREEN_LOCK_OPTIONS.map((opt) => (
                <option key={opt.minutes} value={String(opt.minutes)}>
                  {opt.minutes === 0 ? t("rd.account.screenLock.never") : t("rd.account.screenLock.minutes", { n: opt.minutes })}
                </option>
              ))}
            </DsSelect>
          </SettingRow>
          {lock.error && (
            <SettingsNotice tone="error" testId="rd-screen-lock-error" className="my-2">
              {lock.error}
            </SettingsNotice>
          )}
          {!lock.error && lock.savedKey === "team.session_timeout_minutes" && (
            <SettingsNotice tone="success" className="my-2">{t("notif.saved")}</SettingsNotice>
          )}
        </div>
          </SectionRail>
        )}
        {section === "devices" && (
        <SectionRail title={t("rd.account.devices.title")} desc={t("rd.account.devices.desc")} bare>
        <div data-testid="rd-devices">
          <SignedInDevicesCard
            devices={devices}
            busy={devicesBusy}
            error={devicesError}
            notice={devicesNotice}
            onRevoke={revokeDevice}
            onRevokeOthers={() => setConfirmRevoke("others")}
            onRevokeAll={() => setConfirmRevoke("all")}
          />
        </div>
        </SectionRail>
        )}
        {section === "email" && (
        <SectionRail title={t("rd.account.emailChange.title")} desc={t("rd.account.emailChange.desc")}>
        <div className="px-4 py-3" data-testid="rd-email-change">
          {emailSentTo ? (
            <div className="rounded-lg border border-[var(--ds-line)] bg-[var(--ds-surface-subtle)] p-4 text-[13px] leading-7">
              {t("rd.account.emailChange.sent", { email: emailSentTo })}{" "}
              <Link to={`/confirm-email-change?email=${encodeURIComponent(emailSentTo)}`} className="font-medium text-primary hover:underline">
                {t("rd.account.emailChange.confirm")}
              </Link>
              <div className="mt-2 flex flex-wrap gap-2">
                <DsButton type="button" variant="ghost" size="sm"
                  onClick={() => { setNewEmail(emailSentTo); setEmailSentTo(""); setEmailFormOpen(true); }}>
                  {t("rd.account.emailChange.resend", "إعادة إرسال الرمز")}
                </DsButton>
                <DsButton type="button" variant="secondary" size="sm"
                  onClick={() => { setEmailSentTo(""); setNewEmail(""); setEmailFormOpen(false); }}>
                  {t("rd.account.emailChange.cancel", "إلغاء تغيير البريد الإلكتروني")}
                </DsButton>
              </div>
            </div>
          ) : !emailFormOpen ? (
            // Collapsed until asked: an always-visible email+password form
            // gets browser-autofilled with the current credentials and
            // reads as alarming. One clear story, opened on intent.
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-muted-foreground">{t("rd.account.emailChange.body")}</p>
            <SettingsButton type="button" variant="secondary" size="sm" data-testid="rd-email-change-open" onClick={() => setEmailFormOpen(true)}>
              <Mail className="h-4 w-4" />
              {t("rd.account.emailChange.open")}
            </SettingsButton>
            </div>
          ) : (
            <form onSubmit={submitEmailChange} className="w-full space-y-3">
              <Field label={t("rd.account.emailChange.new")} htmlFor="rd-email-change-new">
                <SettingsTextInput id="rd-email-change-new" type="email" name="new-email" autoComplete="off" required value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="name@example.com" width="full" />
              </Field>
              <Field label={t("rd.account.emailChange.password")} hint={t("rd.account.emailChange.password.hint")} htmlFor="rd-email-change-password">
                <SettingsTextInput id="rd-email-change-password" type="password" autoComplete="current-password" required value={emailPassword} onChange={(e) => setEmailPassword(e.target.value)} width="full" />
              </Field>
              {emailError && <SettingsNotice tone="error">{emailError}</SettingsNotice>}
              <SettingsButton type="submit" disabled={emailLoading}>
                {emailLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
                <span className="ms-2">{t("rd.account.emailChange.send")}</span>
              </SettingsButton>
            </form>
          )}
        </div>
        </SectionRail>
        )}
        {section === "policies" && isOwner && (
          <SectionRail title={t("rd.account.securityPolicies.title")} desc={t("rd.account.securityPolicies.desc")}>
            <ApprovalPolicySection
              testId="rd-security-policies"
              fields={[
                { key: "security.require_strong_passwords", type: "bool", default: true, label: t("rd.account.policy.strongPasswords"), desc: t("rd.account.policy.strongPasswords.desc") },
                { key: "security.audit_retention_days", type: "number", default: 365, min: 0, max: 2555, unit: t("rd.account.unit.days"), label: t("rd.account.policy.auditRetention"), desc: t("rd.account.policy.auditRetention.desc") },
                { key: "security.ip_allowlist", type: "list", default: [], label: t("rd.account.policy.ipAllowlist"), desc: t("rd.account.policy.ipAllowlist.desc") },
              ]}
            />
          </SectionRail>
        )}
        {(section === "screen-lock" || section === "policies" || section === "privacy") && access && !isOwner && (
          <SettingsNotice tone="error" testId="rd-security-owner-only">
            {t("settings.access.denied.body")}
          </SettingsNotice>
        )}
        {section === "privacy" && isOwner && (
          <SectionRail title={t("rd.account.privacy.title")} desc={t("rd.account.privacy.desc")}>
            <CustomerPrivacySummary />
          </SectionRail>
        )}
      </div>
      <ProductDialog
        open={Boolean(confirmRevoke)}
        title={confirmRevoke === "all" ? t("security.devices.revokeAll") : t("security.devices.revokeOthers")}
        body={confirmRevoke === "all"
          ? t("rd.account.devices.revokeAllConfirm", "سيتم تسجيل الخروج من جميع الأجهزة، بما فيها هذا الجهاز. هل تريد المتابعة؟")
          : t("rd.account.devices.revokeOthersConfirm", "سيتم تسجيل الخروج من جميع الأجهزة الأخرى. هل تريد المتابعة؟")}
        confirmLabel={confirmRevoke === "all" ? t("security.devices.revokeAll") : t("security.devices.revokeOthers")}
        cancelLabel={t("ls.cancel")}
        danger
        busy={devicesBusy}
        onCancel={() => setConfirmRevoke("")}
        onConfirm={() => void (confirmRevoke === "all" ? revokeEveryDevice() : revokeOtherDevices())}
      />
    </SettingsShell>
  );
}

/**
 * Customer privacy, honestly: the backend ledger is CUSTOMER-scoped
 * (consents + data-subject requests, /privacy/*) — there is no personal
 * privacy toggle to fake here. Read-only counts; opening/executing a
 * request needs a customer context and stays out of account settings.
 */
export function CustomerPrivacySummary() {
  const t = useT();
  const [state, setState] = React.useState(null);
  React.useEffect(() => {
    let alive = true;
    Promise.all([
      api("/privacy/consents").catch(() => null),
      api("/privacy/data-requests").catch(() => null),
    ]).then(([consents, requests]) => {
      if (!alive) return;
      if (consents === null && requests === null) setState({ error: true });
      else setState({
        consents: Array.isArray(consents) ? consents.length : null,
        pending: Array.isArray(requests)
          ? requests.filter((r) => r.status === "pending" || r.status === "in_progress").length
          : null,
      });
    });
    return () => { alive = false; };
  }, []);
  if (!state) return <div className="px-4 py-3"><SettingsContentSkeleton rows={2} /></div>;
  if (state.error) {
    return <div className="px-4 py-3"><Notice tone="warning">{t("rd.account.privacy.unavailable")}</Notice></div>;
  }
  return (
    <div data-testid="rd-customer-privacy">
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-2">
        <span className="text-sm font-medium">{t("rd.account.privacy.consents")}</span>
        <span className="text-[13px] tabular-nums text-muted-foreground">{state.consents ?? "—"}</span>
      </div>
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-3 px-4 py-2">
        <span className="text-sm font-medium">{t("rd.account.privacy.pendingRequests")}</span>
        <span className="text-[13px] tabular-nums text-muted-foreground">{state.pending ?? "—"}</span>
      </div>
      <p className="px-4 pb-3 text-[12.5px] leading-relaxed text-muted-foreground">
        {t("rd.account.privacy.note")}
      </p>
    </div>
  );
}

export default SecuritySettings;
