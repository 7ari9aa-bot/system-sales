import React, { useEffect, useState } from "react";
import { Loader2, MapPin, Plus, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/**
 * Clienteling profile (birthday/sizes/preferences), addresses, and
 * per-channel consent — the parts of a clothing-shop customer record that
 * had models/APIs but no screen. Consent is append-only server-side:
 * toggling off revokes the latest grant, toggling on records a new one
 * with source "in_store".
 */
const CONSENT_ROWS = [
  { channel: "whatsapp", purpose: "service_messages", ar: "واتساب — تذكيرات ورسائل خدمة", en: "WhatsApp — service & reminders" },
  { channel: "whatsapp", purpose: "marketing", ar: "واتساب — عروض وتسويق", en: "WhatsApp — offers & marketing" },
  { channel: "email", purpose: "marketing", ar: "بريد — عروض وتسويق", en: "Email — offers & marketing" },
  { channel: "sms", purpose: "marketing", ar: "رسائل نصية — عروض", en: "SMS — offers" },
];

export default function CustomerProfileExtras({ customerId, profileExtra, addresses: initialAddresses, canWrite = true }) {
  const { lang } = useI18n();
  const isAr = lang === "ar";
  const saved = profileExtra?.profile || {};
  const [birthday, setBirthday] = useState(saved.birthday || "");
  const [sizes, setSizes] = useState((saved.sizes || []).join(", "));
  const [preferences, setPreferences] = useState(saved.preferences || "");
  const [addresses, setAddresses] = useState(initialAddresses || []);
  const [consents, setConsents] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [addr, setAddr] = useState({ label: "", line1: "", city: "", region: "" });

  useEffect(() => {
    let alive = true;
    api(`/privacy/consents?customer_id=${customerId}`)
      .then((rows) => alive && setConsents(Array.isArray(rows) ? rows : []))
      .catch(() => alive && setConsents([]));
    return () => { alive = false; };
  }, [customerId]);

  function latestConsent(channel, purpose) {
    return (consents || []).find((c) => c.channel === channel && c.purpose === purpose) || null;
  }

  async function toggleConsent(row) {
    if (busy) return;
    const current = latestConsent(row.channel, row.purpose);
    setBusy(true); setError(null);
    try {
      if (current?.status === "granted") {
        await api(`/privacy/consents/${current.id}/revoke`, { method: "POST" });
      } else {
        await api("/privacy/consents", {
          method: "POST",
          body: { customer_id: customerId, channel: row.channel, purpose: row.purpose, source: "in_store" },
        });
      }
      const rows = await api(`/privacy/consents?customer_id=${customerId}`);
      setConsents(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر حفظ الموافقة" : "Could not save consent"));
    } finally { setBusy(false); }
  }

  async function saveProfile(e) {
    e.preventDefault();
    if (busy) return;
    setBusy(true); setError(null); setNotice(null);
    try {
      await api(`/customers/${customerId}/profile`, {
        method: "PUT",
        body: {
          birthday: birthday || null,
          sizes: sizes.split(",").map((s) => s.trim()).filter(Boolean).slice(0, 12),
          preferences: preferences.trim() || null,
        },
      });
      setNotice(isAr ? "تم حفظ بيانات العميل" : "Profile saved");
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر الحفظ" : "Could not save"));
    } finally { setBusy(false); }
  }

  async function addAddress(e) {
    e.preventDefault();
    if (busy || !addr.line1.trim()) return;
    setBusy(true); setError(null);
    try {
      const created = await api(`/customers/${customerId}/addresses`, {
        method: "POST",
        body: {
          label: addr.label.trim() || null,
          line1: addr.line1.trim(),
          city: addr.city.trim() || null,
          region: addr.region.trim() || null,
          is_default: addresses.length === 0,
        },
      });
      setAddresses((prev) => [...prev, created]);
      setAddr({ label: "", line1: "", city: "", region: "" });
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر إضافة العنوان" : "Could not add the address"));
    } finally { setBusy(false); }
  }

  async function removeAddress(address) {
    if (busy) return;
    setBusy(true); setError(null);
    try {
      await api(`/customers/${customerId}/addresses/${address.id}`, { method: "DELETE" });
      setAddresses((prev) => prev.filter((a) => a.id !== address.id));
    } catch (err) {
      setError(err?.message || (isAr ? "تعذر حذف العنوان" : "Could not delete the address"));
    } finally { setBusy(false); }
  }

  const inputCls = "mt-1 h-9 w-full rounded-lg border border-border bg-card px-2.5 text-[14px] outline-none focus:ring-2 focus:ring-primary/40";
  return (
    <div className="space-y-4">
      {notice && <p role="status" className="text-[14px] text-success">{notice}</p>}
      {error && <p role="alert" className="text-[14px] text-destructive">{error}</p>}

      <section className="rounded-xl border border-border bg-card p-4">
        <h5 className="text-[14px] font-bold">{isAr ? "مقاسات وتفضيلات" : "Sizes & preferences"}</h5>
        <form onSubmit={saveProfile} className="mt-2 grid gap-2 sm:grid-cols-3">
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "عيد الميلاد" : "Birthday"}</span>
            <input type="date" dir="ltr" value={birthday} onChange={(e) => setBirthday(e.target.value)} className={inputCls} disabled={!canWrite} />
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "المقاسات (بفاصلة)" : "Sizes (comma separated)"}</span>
            <input value={sizes} onChange={(e) => setSizes(e.target.value)} placeholder="M, 42" className={inputCls} disabled={!canWrite} />
          </label>
          <label className="block">
            <span className="text-[12px] font-medium text-muted-foreground">{isAr ? "تفضيلات" : "Preferences"}</span>
            <input value={preferences} onChange={(e) => setPreferences(e.target.value)} maxLength={500} className={inputCls} disabled={!canWrite} />
          </label>
          <button type="submit" disabled={busy || !canWrite}
            className="inline-flex h-9 items-center justify-center gap-2 rounded-lg bg-primary px-4 text-[14px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-50 sm:col-span-3 sm:justify-self-end">
            {busy && <Loader2 className="h-3.5 w-3.5 motion-safe:animate-spin" />}
            {isAr ? "حفظ" : "Save"}
          </button>
        </form>
      </section>

      <section className="rounded-xl border border-border bg-card p-4">
        <h5 className="flex items-center gap-2 text-[14px] font-bold">
          <MapPin className="h-4 w-4" />{isAr ? "العناوين" : "Addresses"}
        </h5>
        {addresses.length === 0 && (
          <p className="mt-1 text-[14px] text-muted-foreground">{isAr ? "لا يوجد عنوان مسجل." : "No address on file."}</p>
        )}
        <ul className="mt-1 divide-y divide-border/60">
          {addresses.map((a) => (
            <li key={a.id} className="flex items-center gap-2 py-1.5 text-[14px]">
              <span className="min-w-0 flex-1 truncate">
                {[a.label, a.line1, a.city, a.region].filter(Boolean).join(" — ")}
                {a.is_default ? (isAr ? " (الأساسي)" : " (default)") : ""}
              </span>
              <button type="button" disabled={busy || !canWrite} onClick={() => removeAddress(a)}
                aria-label={isAr ? "حذف العنوان" : "Delete address"}
                className="grid h-8 w-8 place-items-center rounded-lg text-destructive hover:bg-destructive/10 disabled:opacity-50">
                <Trash2 className="h-3.5 w-3.5" />
              </button>
            </li>
          ))}
        </ul>
        <form onSubmit={addAddress} className="mt-2 grid gap-2 sm:grid-cols-4">
          <input value={addr.label} onChange={(e) => setAddr({ ...addr, label: e.target.value })}
            placeholder={isAr ? "البيت / الشغل" : "Home / Work"} className={inputCls} disabled={!canWrite} aria-label={isAr ? "اسم العنوان" : "Address label"} />
          <input value={addr.line1} onChange={(e) => setAddr({ ...addr, line1: e.target.value })} required
            placeholder={isAr ? "العنوان" : "Address line"} className={inputCls} disabled={!canWrite} aria-label={isAr ? "العنوان" : "Address line"} />
          <input value={addr.city} onChange={(e) => setAddr({ ...addr, city: e.target.value })}
            placeholder={isAr ? "المدينة" : "City"} className={inputCls} disabled={!canWrite} aria-label={isAr ? "المدينة" : "City"} />
          <button type="submit" disabled={busy || !canWrite || !addr.line1.trim()}
            className="mt-1 inline-flex h-9 items-center justify-center gap-1 rounded-lg border border-border px-3 text-[14px] font-semibold hover:bg-surface disabled:opacity-50">
            <Plus className="h-3.5 w-3.5" />{isAr ? "إضافة عنوان" : "Add address"}
          </button>
        </form>
      </section>

      <section className="rounded-xl border border-border bg-card p-4">
        <h5 className="text-[14px] font-bold">{isAr ? "موافقات التواصل" : "Contact consent"}</h5>
        <p className="mt-0.5 text-[12px] text-muted-foreground">
          {isAr
            ? "التذكيرات والعروض لا تُرسل إلا بموافقة مسجلة، والعميل يقدر يلغيها في أي وقت."
            : "Reminders and offers go out only with recorded consent; the customer can withdraw any time."}
        </p>
        <ul className="mt-2 space-y-1.5">
          {CONSENT_ROWS.map((row) => {
            const granted = latestConsent(row.channel, row.purpose)?.status === "granted";
            return (
              <li key={`${row.channel}-${row.purpose}`} className="flex items-center justify-between gap-3 text-[14px]">
                <span>{isAr ? row.ar : row.en}</span>
                <button type="button" role="switch" aria-checked={granted} disabled={busy || !canWrite || consents === null}
                  onClick={() => toggleConsent(row)}
                  className={`relative h-6 w-11 shrink-0 rounded-full transition-colors disabled:opacity-50 ${granted ? "bg-success" : "bg-muted"}`}>
                  <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${granted ? "start-[22px]" : "start-0.5"}`} />
                </button>
              </li>
            );
          })}
        </ul>
      </section>
    </div>
  );
}
