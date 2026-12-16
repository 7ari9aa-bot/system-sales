/**
 * Account (حسابي) — independent function pages under /settings/account.
 *
 * HAMED (2026-12-16): every function gets its own page, no crowding.
 * The old single page stacked profile + security + owner policies +
 * privacy + devices + email change + sign-out + closure. Now:
 * - profile           /settings/account                    بياناتي واللغة والخروج
 * - security          /settings/account/security           كلمة المرور والتحقق وقفل الشاشة
 * - devices           /settings/account/devices            الأجهزة المسجلة
 * - email             /settings/account/email              تغيير البريد الإلكتروني
 * - security-policies /settings/account/security-policies  سياسات أمان المحل (owner)
 * - privacy           /settings/account/privacy            خصوصية العملاء (owner)
 * - closure           /settings/account/closure            إغلاق الحساب
 * Each page loads only its own data (devices/closure/screen-lock fetches
 * are gated to their page).
 *
 * Honesty notes:
 * - Two-step verification is what the backend has: a TOTP authenticator
 *   app + backup codes (/auth/mfa/*). There is NO Pro/plan gate in code and
 *   NO SMS provider wired, so no gate is invented and no phone-code flow is
 *   faked (the prototype's "code on your phone" wording assumes an SMS
 *   provider that does not exist; the divergence is in the build log).
 * - Screen lock is the real `team.session_timeout_minutes` key
 *   (0 = no limit). Language is the real app-language switch
 *   (localStorage salesos.lang), NOT the dead `organization.default_language`
 *   key (it has no reader).
 */
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  BadgeCheck,
  Camera,
  CheckCircle2,
  KeyRound,
  Loader2,
  LogOut,
  Mail,
  ShieldCheck,
  ShieldQuestion,
  Trash2,
} from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import { activeTenant } from "@/lib/activeTenant";
import { accountPrimaryName } from "@/lib/accountDisplay";
import useAvatarUpload from "@/hooks/useAvatarUpload";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import AccountClosureCard from "@/components/settings/AccountClosureCard";
import AccountAvatar from "@/components/dashboard/AccountAvatar";
import SignedInDevicesCard from "@/components/settings/SignedInDevicesCard";
import { Badge } from "@/components/dashboard/ui";
import { SettingsButton, SettingsTextInput, SettingsNotice, Field } from "@/components/settings/ui";
import { useRegistryAutosave } from "./useRegistryAutosave";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import { SettingsFunctionNav } from "./SettingsFunctionNav";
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

/** PATCH one account field. */
export async function saveAccountField(apiFn, body) {
  return apiFn("/users/me", { method: "PATCH", body });
}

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

/** The account function pages, in nav order. Owner-only pages are marked. */
export const ACCOUNT_FUNCTION_PAGES = [
  { id: "profile", to: "/settings/account", labelKey: "rd.account.profile.title" },
  { id: "security", to: "/settings/account/security", labelKey: "rd.account.security.title" },
  { id: "devices", to: "/settings/account/devices", labelKey: "rd.account.devices.title" },
  { id: "email", to: "/settings/account/email", labelKey: "rd.account.emailChange.title" },
  { id: "security-policies", to: "/settings/account/security-policies", labelKey: "rd.account.securityPolicies.title", ownerOnly: true },
  { id: "privacy", to: "/settings/account/privacy", labelKey: "rd.account.privacy.title", ownerOnly: true },
  { id: "closure", to: "/settings/account/closure", labelKey: "rd.account.closure.title" },
];

export function AccountSettings({ page = "profile" }) {
  const t = useT();
  const { lang, setLang } = useI18n();
  const { user, refreshUser, logout } = useAuth();
  const navigate = useNavigate();
  const tenant = activeTenant(user);
  const avatar = useAvatarUpload();
  const lock = useRegistryAutosave(page === "security" ? ["team.session_timeout_minutes"] : []);
  const { access } = useSettingsAccess();
  const isOwner = access?.roleCode === "owner";

  const [name, setName] = React.useState(user?.full_name || "");
  const [savingName, setSavingName] = React.useState(false);
  const [nameError, setNameError] = React.useState("");
  const [nameNotice, setNameNotice] = React.useState("");

  const [phone, setPhone] = React.useState(user?.phone || "");
  const [savingField, setSavingField] = React.useState("");
  const [fieldError, setFieldError] = React.useState("");
  const [fieldNotice, setFieldNotice] = React.useState("");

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

  // Email change.
  const [newEmail, setNewEmail] = React.useState("");
  const [emailPassword, setEmailPassword] = React.useState("");
  const [emailLoading, setEmailLoading] = React.useState(false);
  const [emailSentTo, setEmailSentTo] = React.useState("");
  const [emailFormOpen, setEmailFormOpen] = React.useState(false);
  const [emailError, setEmailError] = React.useState("");

  // Account closure.
  const [closure, setClosure] = React.useState(null);
  const [closureBusy, setClosureBusy] = React.useState(false);
  const [closureError, setClosureError] = React.useState("");
  const [closureNotice, setClosureNotice] = React.useState("");

  React.useEffect(() => { setMfaOn(Boolean(user?.mfa_enabled)); }, [user?.mfa_enabled]);
  React.useEffect(() => { setName((c) => (c === "" ? user?.full_name || "" : c)); }, [user?.full_name]);
  React.useEffect(() => { setPhone((c) => (c === "" ? user?.phone || "" : c)); }, [user?.phone]);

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

  React.useEffect(() => { if (page === "devices") void loadDevices(); }, [loadDevices, page]);

  const loadClosure = React.useCallback(async () => {
    try {
      setClosure(await api("/users/me/closure-request"));
    } catch {
      setClosureError(t("account.closure.failed"));
    }
  }, [t]);

  React.useEffect(() => { if (page === "closure") void loadClosure(); }, [loadClosure, page]);

  const storedName = user?.full_name || "";
  const nameChanged = name.trim() !== "" && name.trim() !== storedName.trim();

  async function saveName(event) {
    event.preventDefault();
    if (!nameChanged || savingName) return;
    setSavingName(true);
    setNameError("");
    setNameNotice("");
    try {
      const updated = await saveAccountField(api, { full_name: name });
      setName(updated?.full_name || name.trim());
      await refreshUser();
      setNameNotice(t("profile.name.saved"));
    } catch (failure) {
      setNameError(failure?.message || t("profile.name.failed"));
    } finally {
      setSavingName(false);
    }
  }

  async function saveContact(field) {
    if (savingField) return;
    if (field === "phone" && phone.trim() && !/^[+0-9][0-9\s-]{6,19}$/.test(phone.trim())) {
      setFieldError(t("rd.account.phone.invalid", "اكتب رقم هاتف صحيحًا."));
      return;
    }
    const body = field === "phone" ? { phone: phone.trim() } : {};
    setSavingField(field);
    setFieldError("");
    setFieldNotice("");
    try {
      await saveAccountField(api, body);
      await refreshUser();
      setFieldNotice(t("profile.contact.saved"));
    } catch (failure) {
      setFieldError(failure?.message || t("profile.contact.failed"));
    } finally {
      setSavingField("");
    }
  }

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
    if (!window.confirm(t("rd.account.devices.revokeOthersConfirm", "ستسجّل خروج جميع الأجهزة الأخرى. هل تريد المتابعة؟"))) return;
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
    if (!window.confirm(t("rd.account.devices.revokeAllConfirm", "ستسجّل خروج جميع الأجهزة بما فيها هذا الجهاز. هل تريد المتابعة؟"))) return;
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

  const [signingOut, setSigningOut] = React.useState(false);
  const [signOutError, setSignOutError] = React.useState("");
  async function signOut() {
    if (signingOut) return;
    setSigningOut(true);
    setSignOutError("");
    try {
      await logout();
      navigate("/login", { replace: true });
    } catch {
      setSignOutError(t("settings.layout.signOutFailed", "تعذّر تسجيل الخروج — حاول مرة أخرى."));
      setSigningOut(false);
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

  async function openClosure(mode, reason, password) {
    setClosureBusy(true);
    setClosureError("");
    setClosureNotice("");
    try {
      setClosure(await api("/users/me/closure-request", { method: "POST", body: { mode, reason, password } }));
      setClosureNotice(t("account.closure.submitted"));
    } catch (failure) {
      setClosureError(failure?.message || t("account.closure.failed"));
    } finally {
      setClosureBusy(false);
    }
  }

  async function cancelClosure() {
    setClosureBusy(true);
    setClosureError("");
    setClosureNotice("");
    try {
      await api("/users/me/closure-request", { method: "DELETE" });
      await loadClosure();
      setClosureNotice(t("account.closure.cancelled"));
    } catch (failure) {
      setClosureError(failure?.message || t("account.closure.failed"));
    } finally {
      setClosureBusy(false);
    }
  }

  const roleLabel = tenant?.role_code ? t(`workspace.role.${tenant.role_code}`, tenant.role_code) : "—";
  const lockValue = Number(lock.values["team.session_timeout_minutes"] ?? 0);

  const pageTitles = {
    profile: [t("rd.account.profile.title"), t("rd.account.profile.desc")],
    security: [t("rd.account.security.title"), t("rd.account.security.desc")],
    devices: [t("rd.account.devices.title"), t("rd.account.devices.desc")],
    email: [t("rd.account.emailChange.title"), t("rd.account.emailChange.desc")],
    "security-policies": [t("rd.account.securityPolicies.title"), t("rd.account.securityPolicies.desc")],
    privacy: [t("rd.account.privacy.title"), t("rd.account.privacy.desc")],
    closure: [t("rd.account.closure.title"), t("rd.account.closure.desc")],
  };
  const [pageTitle, pageDesc] = pageTitles[page] || pageTitles.profile;
  const navItems = ACCOUNT_FUNCTION_PAGES.filter((item) => !item.ownerOnly || isOwner);

  return (
    <SettingsShell title={pageTitle} subtitle={pageDesc}>
      <SettingsFunctionNav
        items={navItems}
        current={page}
        labelKey="rd.account.nav.label"
      />
      <div className="rs-section-stack">
        {page === "profile" && (
          <>
        <SectionRail title={t("rd.account.profile.title")} desc={t("rd.account.profile.desc")}>
        <div className="flex flex-col gap-3 px-4 pb-3 pt-3 sm:flex-row sm:items-center">
          <AccountAvatar user={user} size="lg" />
          <div className="min-w-0 w-[min(420px,100%)]">
            {/* Identity leads with the brand (accountPrimaryName, PR #174) —
                the same name as the sidebar pill. The person's own name is
                the secondary line (and stays editable in the field below);
                a legacy transliterated full_name must not headline the page
                while the sidebar shows the brand. */}
            <div className="truncate text-[17px] font-semibold leading-6">{accountPrimaryName(user) || "—"}</div>
            <div className="truncate text-[13px] text-muted-foreground">{(user?.full_name && user.full_name.trim() !== accountPrimaryName(user) ? user.full_name : tenant?.name) || "—"}</div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <SettingsButton type="button" variant="secondary" size="sm" disabled={avatar.busy} onClick={avatar.pick}>
              {avatar.busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Camera className="h-4 w-4" />}
              {t(user?.avatar_url ? "account.avatar.change" : "account.avatar.add")}
            </SettingsButton>
            {user?.avatar_url && (
              <SettingsButton
                type="button"
                variant="ghost"
                size="sm"
                className="text-destructive hover:text-destructive"
                disabled={avatar.busy}
                onClick={() => { if (window.confirm(t("rd.account.avatar.removeConfirm", "هل تريد إزالة صورة الحساب؟"))) void avatar.remove(); }}
              >
                <Trash2 className="h-4 w-4" />
                {t("account.avatar.remove")}
              </SettingsButton>
            )}
            <input ref={avatar.inputRef} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" aria-label={t("account.avatar.pick")} onChange={avatar.upload} />
          </div>
        </div>
        {(avatar.error || avatar.notice) && (
          <SettingsNotice tone={avatar.error ? "error" : "success"} className="mb-3">
            {avatar.error || avatar.notice}
          </SettingsNotice>
        )}

        <form onSubmit={saveName} className="border-t border-border">
          <SettingRow label={t("profile.fullName")} stretch>
            <div className="flex w-full flex-wrap items-center gap-2">
              <SettingsTextInput
                value={name}
                onChange={(event) => setName(event.target.value)}
                maxLength={255}
                autoComplete="name"
                aria-label={t("profile.fullName")}
                className="min-w-[180px] flex-1"
                data-testid="rd-account-name"
              />
              <SettingsButton type="submit" size="sm" disabled={!nameChanged || savingName} title={!nameChanged ? t("rd.account.saveUnchanged") : undefined} data-testid="rd-account-name-save">
                {savingName ? <Loader2 className="h-4 w-4 animate-spin" /> : <SaveIcon />}
                {savingName ? "" : t("businessProfile.save")}
              </SettingsButton>
            </div>
          </SettingRow>
          {(nameError || nameNotice) && (
            <SettingsNotice tone={nameError ? "error" : "success"} testId="profile-name-message" className="my-2">
              {nameError || nameNotice}
            </SettingsNotice>
          )}
        </form>
        <SettingRow label={t("profile.email")} desc={t("profile.email.locked")}>
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-medium" dir="ltr">{user?.email || "—"}</span>
            <span data-testid="profile-email-verified">
              {user?.email_verified ? (
                <span className="inline-flex items-center gap-1 text-[12px] text-success">
                  <BadgeCheck className="h-3.5 w-3.5" />
                  {t("profile.email.verified")}
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-[12px] text-muted-foreground">
                  <ShieldQuestion className="h-3.5 w-3.5" />
                  {t("profile.email.unverified")}
                </span>
              )}
            </span>
            {!user?.email_verified && user?.email && (
              <Link to={`/verify-email?email=${encodeURIComponent(user.email)}`} className="text-[12.5px] font-medium text-primary hover:underline">
                {t("profile.email.verify")}
              </Link>
            )}
          </div>
        </SettingRow>
        <SettingRow label={t("profile.phone")} desc={t("profile.phone.desc")} stretch>
          <div className="flex w-full flex-wrap items-center gap-2">
            <SettingsTextInput
              value={phone}
              onChange={(event) => setPhone(event.target.value)}
              maxLength={32}
              autoComplete="tel"
              inputMode="tel"
              dir="ltr"
              aria-label={t("profile.phone")}
              placeholder={t("rd.account.phone.example")}
              width="sm"
              className="min-w-[180px] flex-1"
              data-testid="rd-account-phone"
            />
            <SettingsButton
              type="button"
              size="sm"
              disabled={savingField === "phone" || phone === (user?.phone || "")}
              onClick={() => void saveContact("phone")}
              title={phone === (user?.phone || "") ? t("rd.account.saveUnchanged") : t("profile.phone.save")}
              data-testid="rd-account-phone-save"
            >
              {savingField === "phone" ? <Loader2 className="h-4 w-4 animate-spin" /> : <SaveIcon />}
              {t("businessProfile.save")}
            </SettingsButton>
          </div>
        </SettingRow>
        {(fieldError || fieldNotice) && (
          <SettingsNotice tone={fieldError ? "error" : "success"} testId="profile-contact-message" className="my-2">
            {fieldError || fieldNotice}
          </SettingsNotice>
        )}
        <SettingRow label={t("rd.account.language")} desc={t("rd.account.language.desc")}>
          <select
            aria-label={t("rd.account.language")}
            data-testid="rd-account-language"
            value={lang}
            onChange={(event) => setLang(event.target.value)}
            className="rs-inline-input"
          >
            <option value="ar">{t("appearance.language.ar")}</option>
            <option value="en">{t("appearance.language.en")}</option>
          </select>
        </SettingRow>
        <SettingRow label={t("workspace.role")} desc={tenant?.name || undefined}>
          <span className="text-[13px] font-medium">{roleLabel}</span>
        </SettingRow>

        </SectionRail>
        <SectionRail title={t("rd.account.signOut.title", "تسجيل الخروج")} desc={t("rd.account.signOut.desc", "الخروج من حسابك على هذا الجهاز فقط.")}>
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3" data-testid="rd-sign-out">
          <p className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-muted-foreground">
            {t("rd.account.signOut.body", "ستعود إلى شاشة الدخول، وبيانات المحل والجلسات الأخرى كما هي.")}
          </p>
          <SettingsButton type="button" variant="secondary" size="sm" disabled={signingOut} onClick={() => void signOut()}>
            {signingOut ? <Loader2 className="h-4 w-4 animate-spin" /> : <LogOut className="h-4 w-4" />}
            {t(signingOut ? "settings.layout.signingOut" : "settings.layout.signOut", "تسجيل الخروج")}
          </SettingsButton>
          {signOutError ? <SettingsNotice tone="error">{signOutError}</SettingsNotice> : null}
        </div>
        </SectionRail>
          </>
        )}
        {page === "security" && (
        <SectionRail title={t("rd.account.security.title")} desc={t("rd.account.security.desc")}>
        <div>
          <form onSubmit={submitPassword} data-testid="rd-password-form">
            <SettingRow label={t("login.password.title")} desc={t("login.password.desc")}>
              <div className="flex w-full flex-col gap-2 sm:w-[min(420px,46vw)]">
                <SettingsTextInput type="password" autoComplete="current-password" required value={current} onChange={(event) => setCurrent(event.target.value)} data-testid="rd-password-current" aria-label={t("login.password.current")} width="full" placeholder={t("login.password.current")} />
                <SettingsTextInput type="password" autoComplete="new-password" required minLength={8} value={next} onChange={(event) => setNext(event.target.value)} data-testid="rd-password-new" aria-label={t("login.password.new")} width="full" placeholder={t("login.password.new")} />
                <SettingsTextInput type="password" autoComplete="new-password" required value={confirm} onChange={(event) => setConfirm(event.target.value)} data-testid="rd-password-confirm" aria-label={t("login.password.confirm")} width="full" placeholder={t("login.password.confirm")} />
                {pwMismatch && (
                  <span className="text-[11.5px] text-destructive" data-testid="password-mismatch">{t("login.password.mismatch")}</span>
                )}
                {pwTooShort && (
                  <span className="text-[11.5px] text-destructive">{t("login.password.rule")}</span>
                )}
                {pwError && <SettingsNotice tone="error">{pwError}</SettingsNotice>}
                {pwNotice && <SettingsNotice tone="success" testId="password-changed">{pwNotice}</SettingsNotice>}
                <div className="flex items-center gap-2">
                  <SettingsButton type="submit" size="sm" disabled={!pwCanSubmit} data-testid="rd-password-submit">
                    {pwBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <KeyRound className="h-4 w-4" />}
                    {t("login.password.submit")}
                  </SettingsButton>
                  <span className="text-[11.5px] text-muted-foreground">{t("login.password.signsOut")}</span>
                </div>
              </div>
            </SettingRow>
          </form>

          <SettingRow
            label={t("security.twoStep")}
            desc={t("rd.account.mfa.desc")}
          >
            <span data-testid="rd-mfa-status">
              <Badge tone={mfaOn ? "success" : "muted"}>{mfaOn ? t("security.on") : t("security.off")}</Badge>
            </span>
          </SettingRow>
          {mfaError && <SettingsNotice tone="error" className="my-2">{mfaError}</SettingsNotice>}
          {mfaNotice && <SettingsNotice tone="success" className="my-2">{mfaNotice}</SettingsNotice>}
          {!mfaOn && mode === "" && (
            <form onSubmit={startEnrollment} className="space-y-3 border-b border-border py-2" data-testid="rd-mfa-enroll">
              <div className="flex items-start gap-3">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[var(--st-accent-soft)] text-[var(--st-accent)]"><ShieldCheck className="h-5 w-5" /></span>
                <p className="text-[12px] leading-relaxed text-muted-foreground">{t("security.twoStep.how")}</p>
              </div>
              <Field label={t("security.twoStep.startPassword")}>
                <SettingsTextInput type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} width="full" />
              </Field>
              <SettingsButton type="submit" size="sm" disabled={mfaBusy}>{mfaBusy ? "…" : t("security.twoStep.enable")}</SettingsButton>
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
                <Field label={t("security.twoStep.code")}>
                  <SettingsTextInput inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))} width="full" />
                </Field>
                <div className="flex gap-2">
                  <SettingsButton type="submit" size="sm" disabled={mfaBusy || code.length !== 6}>{mfaBusy ? "…" : t("security.twoStep.confirmEnable")}</SettingsButton>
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
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-[var(--st-success-soft)] text-[var(--st-success)]"><CheckCircle2 className="h-5 w-5" /></span>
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
              <Field label={useBackupCode ? t("security.twoStep.recoveryCode") : t("security.twoStep.currentCode")}>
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
                <SettingsButton type="submit" variant="danger" size="sm" disabled={mfaBusy || code.length !== (useBackupCode ? 16 : 6)}>{mfaBusy ? "…" : t("security.twoStep.confirmDisable")}</SettingsButton>
                <SettingsButton type="button" variant="ghost" size="sm" onClick={() => { setUseBackupCode((v) => !v); setCode(""); }}>{useBackupCode ? t("security.twoStep.useCode") : t("security.twoStep.useRecoveryCode")}</SettingsButton>
                <SettingsButton type="button" variant="secondary" size="sm" onClick={() => { setMode(""); setCode(""); }}>{t("ls.cancel")}</SettingsButton>
              </div>
            </form>
          )}

          <SettingRow
            label={t("rd.account.screenLock")}
            desc={t("rd.account.screenLock.desc")}
            last
          >
            <select
              aria-label={t("rd.account.screenLock")}
              data-testid="rd-screen-lock"
              value={String(lockValue)}
              disabled={lock.loading || !lock.loaded || Boolean(lock.savingKey)}
              onChange={(event) => void lock.saveKey("team.session_timeout_minutes", Number(event.target.value)).catch(() => {})}
              // The failure is rendered below from lock.error — the catch only
              // keeps the rejected promise from going unhandled.
              className="rs-inline-input"
            >
              {SCREEN_LOCK_OPTIONS.some((o) => o.minutes === lockValue) ? null : (
                <option value={String(lockValue)}>{t("rd.account.screenLock.minutes", { n: lockValue })}</option>
              )}
              {SCREEN_LOCK_OPTIONS.map((opt) => (
                <option key={opt.minutes} value={String(opt.minutes)}>
                  {opt.minutes === 0 ? t("rd.account.screenLock.never") : t("rd.account.screenLock.minutes", { n: opt.minutes })}
                </option>
              ))}
            </select>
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
        {page === "security-policies" && isOwner && (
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
        {page === "privacy" && isOwner && (
          <SectionRail title={t("rd.account.privacy.title")} desc={t("rd.account.privacy.desc")}>
            <CustomerPrivacySummary />
          </SectionRail>
        )}
        {page === "devices" && (
        <SectionRail title={t("rd.account.devices.title")} desc={t("rd.account.devices.desc")} bare>
        <div data-testid="rd-devices">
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
        </SectionRail>
        )}
        {page === "email" && (
        <SectionRail title={t("rd.account.emailChange.title")} desc={t("rd.account.emailChange.desc")}>
        <div className="px-4 py-3" data-testid="rd-email-change">
          {emailSentTo ? (
            <div className="rounded-lg border border-[var(--st-border)] bg-[var(--st-surface-muted)] p-4 text-[13px] leading-7">
              {t("rd.account.emailChange.sent", { email: emailSentTo })}{" "}
              <Link to={`/confirm-email-change?email=${encodeURIComponent(emailSentTo)}`} className="font-medium text-primary hover:underline">
                {t("rd.account.emailChange.confirm")}
              </Link>
              <div className="mt-2 flex flex-wrap gap-3">
                <button type="button" className="font-medium text-primary hover:underline"
                  onClick={() => { setNewEmail(emailSentTo); setEmailSentTo(""); setEmailFormOpen(true); }}>
                  {t("rd.account.emailChange.resend", "أعد إرسال الرمز")}
                </button>
                <button type="button" className="text-muted-foreground hover:underline"
                  onClick={() => { setEmailSentTo(""); setNewEmail(""); setEmailFormOpen(false); }}>
                  {t("rd.account.emailChange.cancel", "إلغاء تغيير البريد الإلكتروني")}
                </button>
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
              <Field label={t("rd.account.emailChange.new")}>
                <SettingsTextInput type="email" name="new-email" autoComplete="off" required value={newEmail} onChange={(e) => setNewEmail(e.target.value)} placeholder="name@example.com" width="full" />
              </Field>
              <Field label={t("rd.account.emailChange.password")} hint={t("rd.account.emailChange.password.hint")}>
                <SettingsTextInput type="password" autoComplete="current-password" required value={emailPassword} onChange={(e) => setEmailPassword(e.target.value)} width="full" />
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
        {page === "closure" && (
        <SectionRail title={t("rd.account.closure.title")} desc={t("rd.account.closure.desc")}>
        <div data-testid="rd-account-closure">
          <AccountClosureCard
            embedded
            state={closure}
            busy={closureBusy}
            error={closureError}
            notice={closureNotice}
            onOpen={openClosure}
            onCancel={cancelClosure}
          />
        </div>
        </SectionRail>
        )}
      </div>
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
    return <p className="px-4 py-3 text-[13px] text-muted-foreground">{t("rd.account.privacy.unavailable")}</p>;
  }
  return (
    <div data-testid="rd-customer-privacy">
      <div className="rs-dense-row">
        <span className="text-[14px] font-medium">{t("rd.account.privacy.consents")}</span>
        <span className="text-[13px] text-muted-foreground">{state.consents ?? "—"}</span>
      </div>
      <div className="rs-dense-row border-b-0">
        <span className="text-[14px] font-medium">{t("rd.account.privacy.pendingRequests")}</span>
        <span className="text-[13px] text-muted-foreground">{state.pending ?? "—"}</span>
      </div>
      <p className="px-4 pb-3 text-[12.5px] leading-relaxed text-muted-foreground">
        {t("rd.account.privacy.note")}
      </p>
    </div>
  );
}

function SaveIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4">
      <path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2Z" />
      <path d="M17 21v-8H7v8M7 3v5h8" />
    </svg>
  );
}

export default AccountSettings;
