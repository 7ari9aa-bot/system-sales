/**
 * The WhatsApp business profile: what a customer sees on the shop number.
 *
 * Read from Meta and written back to Meta (`/whatsapp/business-profile`);
 * nothing is stored in FIHRIST, and the form shows Meta's read-back after a
 * save, so a refused or partial edit is visible instead of claimed. The
 * danger zone is honest about the platform: the two-step PIN can be changed
 * through the API but never turned off there, and deregistering stops the
 * number on the API until it is registered again — both behind typed
 * confirmations, and deregister is unavailable on coexistence numbers.
 */
import React, { useState } from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingsButton, SettingsNotice, Field } from "@/components/settings/ui";

const K = "rd.channels.whatsapp.profile.";
export const VERTICALS = ["APPAREL", "RETAIL", "BEAUTY_SPA_SALON", "EDU", "ENTERTAIN", "EVENT_PLAN", "FINANCE", "GROCERY", "GOVT", "HOTEL", "HEALTH", "NONPROFIT", "PROF_SERVICES", "RESTAURANT", "TRAVEL", "OTHER"];
export const PROFILE_LIMITS = { about: 139, address: 256, description: 512, email: 128 };

function formOf(profile) {
  return {
    about: profile?.about || "",
    address: profile?.address || "",
    description: profile?.description || "",
    email: profile?.email || "",
    websites: (profile?.websites || []).join("\n"),
    vertical: profile?.vertical || "",
  };
}

export default function WhatsAppBusinessProfile({ whatsappConnected }) {
  const t = useT();
  const [profile, setProfile] = useState(null);
  const [form, setForm] = useState(null);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState(null); // {tone, text}
  const [saving, setSaving] = useState(false);
  const [pin, setPin] = useState("");
  const [pinConfirm, setPinConfirm] = useState("");
  const [deregisterConfirm, setDeregisterConfirm] = useState("");
  const [dangerBusy, setDangerBusy] = useState("");

  if (!whatsappConnected) {
    return <SettingsNotice tone="info">{t(`${K}needs`)}</SettingsNotice>;
  }

  const load = async () => {
    setLoading(true);
    setNotice(null);
    try {
      const row = await api("/whatsapp/business-profile");
      setProfile(row);
      setForm(formOf(row));
    } catch (e) {
      setNotice({ tone: "error", text: e?.message || t(`${K}loadError`) });
    } finally {
      setLoading(false);
    }
  };

  const save = async () => {
    setSaving(true);
    setNotice(null);
    try {
      const body = {
        about: form.about,
        address: form.address,
        description: form.description,
        email: form.email,
        websites: form.websites.split("\n").map((v) => v.trim()).filter(Boolean),
        ...(form.vertical ? { vertical: form.vertical } : {}),
      };
      const row = await api("/whatsapp/business-profile", { method: "PUT", body });
      setProfile(row);
      setForm(formOf(row));
      setNotice({ tone: "success", text: t(`${K}saved`) });
    } catch (e) {
      setNotice({ tone: "error", text: e?.message || t(`${K}saveError`) });
    } finally {
      setSaving(false);
    }
  };

  const changePin = async () => {
    setDangerBusy("pin");
    setNotice(null);
    try {
      await api("/whatsapp/pin", { method: "POST", body: { pin, confirmation: pinConfirm } });
      setNotice({ tone: "success", text: t(`${K}pinSaved`) });
    } catch (e) {
      setNotice({ tone: "error", text: e?.message || t(`${K}pinError`) });
    } finally {
      setPin("");
      setPinConfirm("");
      setDangerBusy("");
    }
  };

  const deregister = async () => {
    setDangerBusy("deregister");
    setNotice(null);
    try {
      await api("/whatsapp/deregister", { method: "POST", body: { confirmation: deregisterConfirm } });
      setNotice({ tone: "success", text: t(`${K}deregisterDone`) });
      setProfile(null);
      setForm(null);
    } catch (e) {
      setNotice({ tone: "error", text: e?.message || t(`${K}deregisterError`) });
    } finally {
      setDeregisterConfirm("");
      setDangerBusy("");
    }
  };

  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const inputClass = "w-full rounded-xl border border-border bg-card px-3 py-2 text-sm";

  return (
    <div className="space-y-4" data-testid="whatsapp-profile">
      <p className="text-sm text-muted-foreground">{t(`${K}desc`)}</p>
      {notice && <SettingsNotice tone={notice.tone}>{notice.text}</SettingsNotice>}
      {!profile && (
        <SettingsButton type="button" data-testid="profile-load" disabled={loading} onClick={load}>
          {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          {loading ? t(`${K}loading`) : t(`${K}load`)}
        </SettingsButton>
      )}
      {profile && form && (
        <>
          {profile.coexistence && <SettingsNotice tone="info">{t(`${K}coexistence`)}</SettingsNotice>}
          {profile.profile_picture_url && (
            <div className="flex items-center gap-3">
              <img src={profile.profile_picture_url} alt="" className="h-14 w-14 rounded-full object-cover" />
              <p className="text-xs text-muted-foreground">{t(`${K}photoNote`)}</p>
            </div>
          )}
          <Field label={t(`${K}about`)}>
            <input data-testid="profile-about" value={form.about} maxLength={PROFILE_LIMITS.about} onChange={(e) => set({ about: e.target.value })} className={inputClass} dir="auto" />
          </Field>
          <Field label={t(`${K}description`)}>
            <textarea data-testid="profile-description" value={form.description} maxLength={PROFILE_LIMITS.description} onChange={(e) => set({ description: e.target.value })} className={inputClass} rows={3} dir="auto" />
          </Field>
          <Field label={t(`${K}address`)}>
            <input data-testid="profile-address" value={form.address} maxLength={PROFILE_LIMITS.address} onChange={(e) => set({ address: e.target.value })} className={inputClass} dir="auto" />
          </Field>
          <Field label={t(`${K}email`)}>
            <input data-testid="profile-email" value={form.email} maxLength={PROFILE_LIMITS.email} onChange={(e) => set({ email: e.target.value })} className={inputClass} dir="ltr" />
          </Field>
          <Field label={t(`${K}websites`)}>
            <textarea data-testid="profile-websites" value={form.websites} onChange={(e) => set({ websites: e.target.value })} className={inputClass} rows={2} dir="ltr" />
          </Field>
          <Field label={t(`${K}vertical`)}>
            <select data-testid="profile-vertical" value={form.vertical} onChange={(e) => set({ vertical: e.target.value })} className={inputClass}>
              <option value="">—</option>
              {VERTICALS.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </Field>
          <SettingsButton type="button" data-testid="profile-save" disabled={saving} onClick={save}>
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
            {saving ? t(`${K}saving`) : t(`${K}save`)}
          </SettingsButton>

          <div className="space-y-3 border-t border-border pt-4">
            <h3 className="text-sm font-semibold">{t(`${K}danger`)}</h3>
            <p className="text-xs text-muted-foreground">{t(`${K}pinNote`)}</p>
            <div className="flex flex-wrap items-end gap-2">
              <Field label={t(`${K}pin`)}>
                <input data-testid="profile-pin" value={pin} inputMode="numeric" maxLength={6} autoComplete="off" onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} className={inputClass} dir="ltr" />
              </Field>
              <Field label={t(`${K}pinConfirm`)}>
                <input data-testid="profile-pin-confirm" value={pinConfirm} autoComplete="off" onChange={(e) => setPinConfirm(e.target.value)} className={inputClass} dir="ltr" />
              </Field>
              <SettingsButton type="button" variant="outline" data-testid="profile-pin-save" disabled={dangerBusy !== "" || pin.length !== 6 || pinConfirm !== "PIN"} onClick={changePin}>
                {t(`${K}pinSave`)}
              </SettingsButton>
            </div>
            <p className="text-xs text-muted-foreground">{t(`${K}deregisterNote`)}</p>
            <div className="flex flex-wrap items-end gap-2">
              <Field label={t(`${K}deregisterConfirm`)}>
                <input data-testid="profile-deregister-confirm" value={deregisterConfirm} autoComplete="off" disabled={Boolean(profile.coexistence)} onChange={(e) => setDeregisterConfirm(e.target.value)} className={inputClass} dir="ltr" />
              </Field>
              <SettingsButton type="button" variant="outline" data-testid="profile-deregister" disabled={dangerBusy !== "" || Boolean(profile.coexistence) || deregisterConfirm !== "DEREGISTER"} onClick={deregister}>
                {t(`${K}deregister`)}
              </SettingsButton>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
