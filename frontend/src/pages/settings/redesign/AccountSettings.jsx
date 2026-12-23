/**
 * Account (حسابي) — independent function pages under /settings/account.
 *
 * HAMED (2026-12-16): every function gets its own page, no crowding.
 * Security is its OWN area (/settings/security, one function per page —
 * password, two-factor, screen lock, devices, email, owner policies and
 * privacy live there, not here; unified with PR 378 so there is exactly
 * one security home). Account keeps only:
 * - profile  /settings/account          بياناتي واللغة والخروج
 * - closure  /settings/account/closure  إغلاق الحساب
 * with a plain nav door to Security between them. The old
 * /settings/account/security|devices|email|security-policies|privacy
 * addresses redirect to their /settings/security pages. Language is the
 * real app-language switch (localStorage salesos.lang), NOT the dead
 * `organization.default_language` key (it has no reader).
 */
import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { Camera, Loader2, LogOut, Save, Trash2 } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import { activeTenant } from "@/lib/activeTenant";
import { accountPrimaryName } from "@/lib/accountDisplay";
import useAvatarUpload from "@/hooks/useAvatarUpload";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import AccountClosureCard from "@/components/settings/AccountClosureCard";
import AccountAvatar from "@/components/dashboard/AccountAvatar";
import { SettingsButton, SettingsTextInput, SettingsNotice } from "@/components/settings/ui";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import { DsSelect, ProductDialog, StatusBadge } from "@/components/ds";
import "@/components/ds/ds.css";
import { SettingsFunctionNav } from "./SettingsFunctionNav";
/** PATCH one account field. */
export async function saveAccountField(apiFn, body) {
  return apiFn("/users/me", { method: "PATCH", body });
}

/** The account doors, in nav order. Security is its own area (378). */
export const ACCOUNT_FUNCTION_PAGES = [
  { id: "profile", to: "/settings/account", labelKey: "rd.account.profile.title" },
  { id: "security", to: "/settings/security", labelKey: "rd.account.security.title" },
  { id: "closure", to: "/settings/account/closure", labelKey: "rd.account.closure.title" },
];

export function AccountSettings({ page: pageProp = "profile" }) {
  const page = pageProp === "closure" ? "closure" : "profile";
  const t = useT();
  const { lang, setLang } = useI18n();
  const { user, refreshUser, logout } = useAuth();
  const navigate = useNavigate();
  const tenant = activeTenant(user);
  const avatar = useAvatarUpload();

  const [name, setName] = React.useState(user?.full_name || "");
  const [savingName, setSavingName] = React.useState(false);
  const [nameError, setNameError] = React.useState("");
  const [nameNotice, setNameNotice] = React.useState("");

  const [phone, setPhone] = React.useState(user?.phone || "");
  const [savingField, setSavingField] = React.useState("");
  const [fieldError, setFieldError] = React.useState("");
  const [fieldNotice, setFieldNotice] = React.useState("");

  // Account closure.
  const [closure, setClosure] = React.useState(null);
  const [closureBusy, setClosureBusy] = React.useState(false);
  const [closureError, setClosureError] = React.useState("");
  const [closureNotice, setClosureNotice] = React.useState("");

  React.useEffect(() => { setName((c) => (c === "" ? user?.full_name || "" : c)); }, [user?.full_name]);
  React.useEffect(() => { setPhone((c) => (c === "" ? user?.phone || "" : c)); }, [user?.phone]);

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

  const [confirmRemoveAvatar, setConfirmRemoveAvatar] = React.useState(false);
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

  return (
    <SettingsShell
      title={page === "closure" ? t("rd.account.closure.title") : t("rd.account.profile.title")}
      subtitle={page === "closure" ? t("rd.account.closure.desc") : t("rd.account.profile.desc")}
    >
      <SettingsFunctionNav items={ACCOUNT_FUNCTION_PAGES} current={page} labelKey="rd.account.nav.label" />
      <div className="rs-section-stack">
        {page === "profile" && (
          <>
        <SectionRail title={t("rd.account.profile.title")} desc={t("rd.account.profile.desc")}>
        <div className="flex flex-col gap-3 px-4 pb-3 pt-3 sm:flex-row sm:items-center">
          <AccountAvatar user={user} size="lg" />
          <div className="min-w-0 w-[min(420px,100%)]">
            {/* Identity leads with the brand (accountPrimaryName, PR 174) —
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
                onClick={() => setConfirmRemoveAvatar(true)}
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
              <SettingsButton type="submit" size="sm" aria-busy={savingName || undefined} disabled={!nameChanged || savingName} title={!nameChanged ? t("rd.account.saveUnchanged") : undefined} data-testid="rd-account-name-save">
                {savingName ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" aria-hidden="true" />}
                {t("businessProfile.save")}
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
                <StatusBadge tone="success">{t("profile.email.verified")}</StatusBadge>
              ) : (
                <StatusBadge tone="warning">{t("profile.email.unverified")}</StatusBadge>
              )}
            </span>
            {!user?.email_verified && user?.email && (
              <Link to={`/verify-email?email=${encodeURIComponent(user.email)}`} className="inline-flex min-h-11 items-center text-[13px] font-medium text-[var(--ds-action-soft-ink)] underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ds-action)] sm:min-h-0">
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
              {savingField === "phone" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" aria-hidden="true" />}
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
          <DsSelect
            aria-label={t("rd.account.language")}
            data-testid="rd-account-language"
            value={lang}
            onChange={(event) => setLang(event.target.value)}
            className="w-[180px] max-w-full"
          >
            <option value="ar">{t("appearance.language.ar")}</option>
            <option value="en">{t("appearance.language.en")}</option>
          </DsSelect>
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
      <ProductDialog
        open={confirmRemoveAvatar}
        title={t("account.avatar.remove")}
        body={t("rd.account.avatar.removeConfirm", "هل تريد إزالة صورة الحساب؟")}
        confirmLabel={t("account.avatar.remove")}
        cancelLabel={t("ls.cancel")}
        danger
        busy={avatar.busy}
        onCancel={() => setConfirmRemoveAvatar(false)}
        onConfirm={() => { setConfirmRemoveAvatar(false); void avatar.remove(); }}
      />
    </SettingsShell>
  );
}

export default AccountSettings;
