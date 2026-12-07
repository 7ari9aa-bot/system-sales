import React from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  BadgeCheck,
  CheckCircle2,
  KeyRound,
  Loader2,
  Mail,
  ShieldCheck,
  ShieldQuestion,
} from "lucide-react";
import { useT, useI18n } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import { authErrorText } from "@/lib/errorMessages";
import SettingsShell, { SettingCard, SettingRow } from "@/components/settings/SettingsShell";
import SignedInDevicesCard from "@/components/settings/SignedInDevicesCard";
import { Badge } from "@/components/dashboard/ui";
import { SettingsButton, SettingsTextInput, SettingsNotice, Field } from "@/components/settings/ui";

// Security & sign-in, one page (Phase 2, map §4.1 section 4): the password,
// the address it belongs to, two-step verification, and the devices already
// inside the account. These used to be three pages — /settings/login,
// /settings/security and /settings/email — answering one question ("how do I
// get in, and who else is in?") from three addresses; the old addresses now
// forward here. Nothing below changed behaviour in the merge: same endpoints,
// same copy, same testids — only the address moved.
const c = (ar, en) => ({ ar, en });
const tx = (copy, locale) => copy[locale];

export default function SecuritySettings() {
  const t = useT();
  // The locale comes from the APP i18n provider, not the marketing one: the
  // dashboard tree never mounts marketing's LanguageProvider (App.jsx mounts
  // it only around the marketing and auth routes), so the marketing hook
  // threw "useI18n must be used within LanguageProvider" and crashed this
  // whole page on production (2026-12-07). The app hook's lang is the same
  // "ar"/"en" the tx() copy table indexes, and it is what the rest of this
  // page — and SignedInDevicesCard below — already read.
  const { lang: locale } = useI18n();
  const { user, refreshUser, logout } = useAuth();
  const navigate = useNavigate();
  const [mfaOn, setMfaOn] = React.useState(Boolean(user?.mfa_enabled));
  const [mode, setMode] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [code, setCode] = React.useState("");
  const [useBackupCode, setUseBackupCode] = React.useState(false);
  const [secret, setSecret] = React.useState(null);
  const [backupCodes, setBackupCodes] = React.useState([]);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  const [devices, setDevices] = React.useState(null);
  const [devicesBusy, setDevicesBusy] = React.useState(false);
  const [devicesError, setDevicesError] = React.useState("");
  const [devicesNotice, setDevicesNotice] = React.useState("");

  // The password change (was /settings/login).
  const [current, setCurrent] = React.useState("");
  const [next, setNext] = React.useState("");
  const [confirm, setConfirm] = React.useState("");
  const [pwBusy, setPwBusy] = React.useState(false);
  const [pwError, setPwError] = React.useState("");
  const [pwNotice, setPwNotice] = React.useState("");

  const [resetBusy, setResetBusy] = React.useState(false);
  const [resetError, setResetError] = React.useState("");
  const [resetNotice, setResetNotice] = React.useState("");

  // The email change (was /settings/email).
  const [newEmail, setNewEmail] = React.useState("");
  const [emailPassword, setEmailPassword] = React.useState("");
  const [emailLoading, setEmailLoading] = React.useState(false);
  const [emailSentTo, setEmailSentTo] = React.useState("");
  const [emailError, setEmailError] = React.useState("");

  const pwMismatch = confirm.length > 0 && next !== confirm;
  const pwTooShort = next.length > 0 && next.length < 8;
  const pwCanSubmit =
    current.length > 0 && next.length >= 8 && next === confirm && next !== current && !pwBusy;

  // the account is the source of truth: after a save the screen reloads it rather than trusting a
  // local guess about a security setting
  React.useEffect(() => { setMfaOn(Boolean(user?.mfa_enabled)); }, [user?.mfa_enabled]);

  const loadDevices = React.useCallback(async () => {
    try {
      const list = await api("/auth/sessions");
      setDevices(Array.isArray(list) ? list : []);
      setDevicesError("");
    } catch {
      // an unreadable list is said out loud: the card must never imply "no other devices"
      setDevices([]);
      setDevicesError(t("security.devices.failed"));
    }
  }, [t]);

  React.useEffect(() => { void loadDevices(); }, [loadDevices]);

  async function startEnrollment(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api("/auth/mfa/enroll", { method: "POST", body: { password } });
      setSecret(result);
      setPassword("");
      setCode("");
      setMode("confirm");
    } catch (err) {
      setError(err?.message || t("security.twoStep.startFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function confirmEnrollment(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await api("/auth/mfa/confirm", { method: "POST", body: { code: code.trim() } });
      setBackupCodes(Array.isArray(result?.backup_codes) ? result.backup_codes : []);
      setMode("enabled");
      setCode("");
      setMfaOn(true);
      setNotice(t("security.twoStep.enabledNotice"));
      await refreshUser();
    } catch (err) {
      setError(err?.message || t("security.twoStep.codeRejected"));
    } finally {
      setBusy(false);
    }
  }

  async function disableMfa(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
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
      setNotice(t("security.twoStep.disabledNotice"));
      await refreshUser();
    } catch (err) {
      setError(err?.message || t("security.twoStep.disableFailed"));
    } finally {
      setBusy(false);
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
    setDevicesBusy(true);
    setDevicesError("");
    setDevicesNotice("");
    try {
      await api("/auth/sessions/revoke-all", { method: "POST", body: {} });
      // every chain is closed, this one included: the only honest next screen is the login page
      await logout();
      navigate("/login", { replace: true });
    } catch (failure) {
      setDevicesError(failure?.message || t("security.devices.failed"));
      setDevicesBusy(false);
    }
  }

  async function changePassword(event) {
    event.preventDefault();
    if (!pwCanSubmit) return;
    setPwBusy(true);
    setPwError("");
    setPwNotice("");
    try {
      await api("/auth/password/change", {
        method: "POST",
        body: { current_password: current, new_password: next },
      });
      setCurrent("");
      setNext("");
      setConfirm("");
      // the change signed every other device out; the account itself is unchanged
      await refreshUser();
      setPwNotice(t("login.password.changed"));
    } catch (failure) {
      setPwError(failure?.message || t("login.password.failed"));
    } finally {
      setPwBusy(false);
    }
  }

  async function sendResetLink() {
    if (!user?.email || resetBusy) return;
    setResetBusy(true);
    setResetError("");
    setResetNotice("");
    try {
      await api("/auth/password-reset/request", { method: "POST", body: { email: user.email } });
      // the endpoint answers identically for every address, so the screen repeats that promise
      // and never claims an email was delivered
      setResetNotice(t("login.recovery.sent", { email: user.email }));
    } catch (failure) {
      setResetError(failure?.message || t("login.recovery.failed"));
    } finally {
      setResetBusy(false);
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
      setEmailError(
        authErrorText(
          err,
          c("تعذّر بدء تغيير البريد الآن. حاول مرة أخرى بعد قليل.", "We couldn't start the change now."),
          locale,
        ),
      );
    } finally {
      setEmailLoading(false);
    }
  }

  return (
    <SettingsShell title={t("settings.security")} subtitle={t("settings.security.desc")}>
      <div className="grid grid-cols-1 items-start gap-x-10 gap-y-6 xl:grid-cols-2">
        <SettingCard title={t("login.password.title")} desc={t("login.password.desc")}>
          <form onSubmit={changePassword} className="space-y-3 pt-2" data-testid="password-change-form">
            <Field label={t("login.password.current")}>
              <SettingsTextInput
                type="password"
                autoComplete="current-password"
                required
                value={current}
                onChange={(event) => setCurrent(event.target.value)}
                data-testid="password-current"
                width="full"
              />
            </Field>
            <Field label={t("login.password.new")}>
              <SettingsTextInput
                type="password"
                autoComplete="new-password"
                required
                minLength={8}
                value={next}
                onChange={(event) => setNext(event.target.value)}
                data-testid="password-new"
                width="full"
              />
              <span className={`mt-1.5 block text-[11.5px] ${pwTooShort ? "text-destructive" : "text-muted-foreground"}`}>
                {t("login.password.rule")}
              </span>
            </Field>
            <Field label={t("login.password.confirm")}>
              <SettingsTextInput
                type="password"
                autoComplete="new-password"
                required
                value={confirm}
                onChange={(event) => setConfirm(event.target.value)}
                data-testid="password-confirm"
                width="full"
              />
              {pwMismatch && (
                <span className="mt-1.5 block text-[11.5px] text-destructive" data-testid="password-mismatch">
                  {t("login.password.mismatch")}
                </span>
              )}
            </Field>

            {pwError && <SettingsNotice tone="error">{pwError}</SettingsNotice>}
            {pwNotice && (
              <SettingsNotice tone="success" testId="password-changed">
                {pwNotice}
              </SettingsNotice>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <SettingsButton type="submit" size="sm" disabled={!pwCanSubmit} data-testid="password-submit">
                {pwBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
                {t("login.password.submit")}
              </SettingsButton>
              <span className="text-[11.5px] text-muted-foreground">{t("login.password.signsOut")}</span>
            </div>
          </form>
        </SettingCard>

        <SettingCard title={t("security.twoStep")} desc={t("security.twoStep.desc")}>
          <SettingRow label={t("security.status")} last>
            <span data-testid="mfa-status">
              <Badge tone={mfaOn ? "success" : "muted"}>{mfaOn ? t("security.on") : t("security.off")}</Badge>
            </span>
          </SettingRow>

          {error && <SettingsNotice tone="error" className="mt-3">{error}</SettingsNotice>}
          {notice && <SettingsNotice tone="success" className="mt-3">{notice}</SettingsNotice>}

          {!mfaOn && mode === "" && (
            <form onSubmit={startEnrollment} className="mt-4 space-y-3 border-t border-border pt-4">
              <div className="flex items-start gap-3">
                <span className="h-10 w-10 shrink-0 rounded-lg bg-[var(--st-accent-soft)] text-[var(--st-accent)] grid place-items-center"><ShieldCheck className="h-5 w-5" /></span>
                <p className="text-[12px] leading-relaxed text-muted-foreground">{t("security.twoStep.how")}</p>
              </div>
              <Field label={t("security.twoStep.startPassword")}>
                <SettingsTextInput type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} width="full" />
              </Field>
              <SettingsButton type="submit" size="sm" disabled={busy}>{busy ? "…" : t("security.twoStep.enable")}</SettingsButton>
            </form>
          )}

          {mode === "confirm" && secret && (
            <div className="mt-4 space-y-3 border-t border-border pt-4">
              <div className="text-[12px]">
                <div className="font-medium">{t("security.twoStep.addKey")}</div>
                <div className="mt-2 break-all font-mono text-[12px]" dir="ltr">{secret.secret}</div>
                <a className="mt-2 inline-block break-all text-primary underline" href={secret.otpauth_url}>{t("security.twoStep.openLink")}</a>
              </div>
              <form onSubmit={confirmEnrollment} className="space-y-3">
                <Field label={t("security.twoStep.code")}>
                  <SettingsTextInput inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))} width="full" />
                </Field>
                <div className="flex gap-2">
                  <SettingsButton type="submit" size="sm" disabled={busy || code.length !== 6}>{busy ? "…" : t("security.twoStep.confirmEnable")}</SettingsButton>
                  <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode(""); setSecret(null); setPassword(""); setCode(""); }}>{t("ls.cancel")}</SettingsButton>
                </div>
              </form>
            </div>
          )}

          {mode === "enabled" && (
            <div className="mt-4 border-t border-border pt-4">
              {backupCodes.length > 0 ? (
                <>
                  <div className="mb-2 text-[12px] font-medium">{t("security.twoStep.recoveryCodes")}</div>
                  <div className="grid grid-cols-2 gap-2 font-mono text-[12px]" dir="ltr">
                    {backupCodes.map((backupCode) => <span key={backupCode}>{backupCode}</span>)}
                  </div>
                </>
              ) : <p className="text-[12px] text-muted-foreground">{t("security.twoStep.noRecoveryCodes")}</p>}
              <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode("disable"); setUseBackupCode(false); setError(""); }} className="mt-3">
                {t("security.twoStep.disable")}
              </SettingsButton>
            </div>
          )}

          {mfaOn && mode === "" && (
            <div className="mt-4 flex items-start gap-3 border-t border-border pt-4">
              <span className="h-10 w-10 shrink-0 rounded-lg bg-[var(--st-success-soft)] text-[var(--st-success)] grid place-items-center"><CheckCircle2 className="h-5 w-5" /></span>
              <div className="min-w-0 flex-1">
                <p className="text-[12px] leading-relaxed text-muted-foreground">{t("security.twoStep.on.desc")}</p>
                <SettingsButton type="button" variant="secondary" size="sm" className="mt-2" onClick={() => { setMode("disable"); setUseBackupCode(false); setError(""); }}>
                  {t("security.twoStep.disable")}
                </SettingsButton>
              </div>
            </div>
          )}

          {mode === "disable" && (
            <form onSubmit={disableMfa} className="mt-4 space-y-3 border-t border-border pt-4">
              <Field
                label={
                  useBackupCode
                    ? t("security.twoStep.recoveryCode")
                    : t("security.twoStep.currentCode")
                }
              >
                <SettingsTextInput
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
                <SettingsButton type="submit" variant="danger" size="sm" disabled={busy || code.length !== (useBackupCode ? 16 : 6)}>{busy ? "…" : t("security.twoStep.confirmDisable")}</SettingsButton>
                <SettingsButton type="button" variant="ghost" size="sm" onClick={() => { setUseBackupCode((value) => !value); setCode(""); }}>{useBackupCode ? t("security.twoStep.useCode") : t("security.twoStep.useRecoveryCode")}</SettingsButton>
                <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode(""); setCode(""); }}>{t("ls.cancel")}</SettingsButton>
              </div>
            </form>
          )}
        </SettingCard>

        <SettingCard
          title={tx(c("تغيير بريد الحساب", "Change the account email"), locale)}
          desc={tx(
            c(
              "نرسل رابطين: واحد إلى بريدك الحالي وواحد إلى البريد الجديد. لا يتغيّر شيء قبل تأكيد الاثنين، وبعد التغيير نُسجّل خروجك من كل الأجهزة.",
              "We send two links: one to the current address and one to the new one. Nothing changes until both are confirmed, and the change signs every device out.",
            ),
            locale,
          )}
        >
          {emailSentTo ? (
            <div className="rounded-lg border border-[var(--st-border)] bg-[var(--st-surface-muted)] p-4 text-[13px] leading-7">
              {tx(
                c(
                  `أرسلنا رابطين: إلى بريدك الحالي وإلى ${emailSentTo}. افتح الرسالتين وأكّد العنوانين ليُطبَّق التغيير.`,
                  `We sent two links: to your current address and to ${emailSentTo}. Confirm both to apply the change.`,
                ),
                locale,
              )}
            </div>
          ) : (
            <form onSubmit={submitEmailChange} className="space-y-4 pt-2">
              <Field label={tx(c("البريد الإلكتروني الجديد", "New email address"), locale)} htmlFor="new-email">
                <SettingsTextInput
                  id="new-email"
                  type="email"
                  autoComplete="email"
                  required
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="name@example.com"
                  width="full"
                />
              </Field>
              <Field
                label={tx(c("كلمة المرور الحالية", "Current password"), locale)}
                htmlFor="current-password"
                hint={tx(
                  c(
                    "نطلب كلمة المرور لأن تغيير البريد يغيّر هوية الحساب.",
                    "We ask for the password because the address is the account's identity.",
                  ),
                  locale,
                )}
              >
                <SettingsTextInput
                  id="current-password"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={emailPassword}
                  onChange={(e) => setEmailPassword(e.target.value)}
                  width="full"
                />
              </Field>
              {emailError && (
                <SettingsNotice tone="error">{emailError}</SettingsNotice>
              )}
              <SettingsButton type="submit" disabled={emailLoading} className="w-full">
                {emailLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
                <span className="ms-2">{tx(c("أرسل رابطي التأكيد", "Send both links"), locale)}</span>
              </SettingsButton>
            </form>
          )}
        </SettingCard>

        <div className="space-y-6">
          <SettingCard title={t("login.methods.title")} desc={t("login.methods.desc")}>
            <SettingRow label={t("login.methods.email")} desc={user?.email || "—"}>
              <span data-testid="login-method-email">
                <Badge tone="muted">{t("login.methods.active")}</Badge>
              </span>
            </SettingRow>
            <SettingRow label={t("login.methods.address")} last>
              <span className="inline-flex items-center gap-1.5 text-[12.5px]">
                {user?.email_verified ? (
                  <>
                    <BadgeCheck className="h-4 w-4 text-success" />
                    <span className="text-success">{t("profile.email.verified")}</span>
                  </>
                ) : (
                  <>
                    <ShieldQuestion className="h-4 w-4 text-muted-foreground" />
                    <Link to="/verify-email" className="font-medium text-primary hover:underline">
                      {t("profile.email.verify")}
                    </Link>
                  </>
                )}
              </span>
            </SettingRow>
            <p className="pt-2 text-[11.5px] leading-relaxed text-muted-foreground">{t("login.methods.only")}</p>
          </SettingCard>

          <SettingCard title={t("login.recovery.title")} desc={t("login.recovery.desc")}>
            <SettingRow label={t("login.recovery.link")} desc={user?.email || ""} last>
              <SettingsButton
                type="button"
                variant="secondary"
                size="sm"
                onClick={sendResetLink}
                disabled={!user?.email || resetBusy}
                data-testid="login-reset-link"
              >
                <Mail className="h-3.5 w-3.5" />
                {resetBusy ? "…" : t("login.recovery.send")}
              </SettingsButton>
            </SettingRow>
            {resetError && (
              <SettingsNotice tone="error" className="mt-3">{resetError}</SettingsNotice>
            )}
            {resetNotice && (
              <SettingsNotice tone="success" testId="login-reset-notice" className="mt-3">
                {resetNotice}
              </SettingsNotice>
            )}
          </SettingCard>
        </div>

        <SignedInDevicesCard
          devices={devices}
          busy={devicesBusy}
          error={devicesError}
          notice={devicesNotice}
          onRevoke={revokeDevice}
          onRevokeOthers={revokeOtherDevices}
          onRevokeAll={revokeEveryDevice}
        />
      </div>
    </SettingsShell>
  );
}
