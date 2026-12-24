import React, { useEffect, useState } from "react";
import { CloseIcon, SendIcon } from "./icons";

const WORDS = {
  ar: {
    locationTitle: "إرسال الموقع", contactTitle: "إرسال جهة اتصال", close: "إغلاق", send: "إرسال", sending: "جارٍ الإرسال",
    placeName: "اسم المكان (مثلًا: المحل)", address: "العنوان", latitude: "خط العرض", longitude: "خط الطول",
    useMine: "استخدم موقعي الحالي", locating: "جارٍ تحديد الموقع…",
    locationHint: "العميل يضغط على البطاقة فيفتح المكان على الخريطة.",
    coordsRequired: "اكتب خط العرض وخط الطول، أو استخدم موقعك الحالي.",
    coordsBad: "الإحداثيات غير صحيحة: خط العرض بين -90 و90 وخط الطول بين -180 و180.",
    geoFailed: "تعذّر تحديد موقعك من المتصفح. اكتب الإحداثيات يدويًا.",
    contactName: "الاسم", phone: "رقم الهاتف", email: "البريد الإلكتروني (اختياري)", org: "الجهة أو المحل (اختياري)",
    contactHint: "بطاقة جهة اتصال كما في واتساب: الاسم والرقم، والعميل يقدر يحفظها.",
    nameRequired: "الاسم مطلوب.", phoneRequired: "رقم الهاتف مطلوب.",
    outside: "خارج نافذة الـ24 ساعة: أرسل قالبًا معتمدًا بدلًا من ذلك.",
  },
  en: {
    locationTitle: "Send location", contactTitle: "Send contact", close: "Close", send: "Send", sending: "Sending",
    placeName: "Place name (e.g. the shop)", address: "Address", latitude: "Latitude", longitude: "Longitude",
    useMine: "Use my current location", locating: "Locating…",
    locationHint: "The customer taps the card and the place opens on a map.",
    coordsRequired: "Type the latitude and longitude, or use your current location.",
    coordsBad: "Those coordinates are not valid: latitude is -90 to 90, longitude -180 to 180.",
    geoFailed: "The browser could not locate you. Type the coordinates instead.",
    contactName: "Name", phone: "Phone number", email: "Email (optional)", org: "Organisation or shop (optional)",
    contactHint: "A contact card as in WhatsApp: name and number, ready for the customer to save.",
    nameRequired: "A name is required.", phoneRequired: "A phone number is required.",
    outside: "Outside the 24-hour window: send an approved template instead.",
  },
};

const field = "w-full rounded-lg bg-[var(--wa-bg-input)] px-3 py-2 text-[14px] text-[color:var(--wa-text-primary)] outline-none ring-1 ring-[var(--wa-divider)] focus:ring-[var(--wa-green-link)]";

function Shell({ open, title, lang, fontFamily, windowOpen, sendError, busy, onClose, onSubmit, children, testId }) {
  const w = WORDS[lang] || WORDS.en;
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape" && !busy) onClose?.(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, busy, onClose]);
  if (!open) return null;
  return (
    <div role="dialog" aria-modal="true" aria-label={title} data-testid={testId} dir={lang === "ar" ? "rtl" : "ltr"} style={{ fontFamily }}
      className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-3" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose?.(); }}>
      <div className="flex max-h-[90vh] w-full max-w-[440px] flex-col overflow-hidden rounded-2xl bg-[var(--wa-bg-panel)] text-[color:var(--wa-text-primary)] shadow-xl">
        <div className="flex items-center gap-3 px-6 py-4">
          <h2 className="flex-1 text-[19px] font-normal">{title}</h2>
          <button type="button" data-testid="share-close" aria-label={w.close} title={w.close} disabled={busy} onClick={() => onClose?.()} className="grid h-9 w-9 place-items-center rounded-full hover:bg-[var(--wa-bg-hover)]"><CloseIcon size={20} /></button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-4">
          {!windowOpen && <div role="alert" data-testid="share-outside" className="mb-2 rounded-lg bg-[var(--wa-bg-hover)] px-3 py-2 text-[13px]">{w.outside}</div>}
          {children}
          {sendError && <div role="alert" data-testid="share-send-error" className="mt-2 text-[13px] text-[color:var(--wa-danger)]">{sendError}</div>}
        </div>
        <div className="flex justify-end gap-3 px-6 py-4">
          <button type="button" data-testid="share-send" disabled={busy || !windowOpen} onClick={() => void onSubmit()}
            className="flex items-center gap-3 rounded-full bg-[var(--wa-green-link)] px-5 py-2 text-[14px] font-medium text-white disabled:opacity-50">
            <SendIcon size={16} />{busy ? w.sending : w.send}
          </button>
        </div>
      </div>
    </div>
  );
}

const label = (text) => <div className="mb-1 mt-3 text-[12.5px] text-[color:var(--wa-text-secondary)]">{text}</div>;

/** Share a place: the shop's location, as a WhatsApp location card. */
export function ShareLocationDialog({ open, onClose, onSend, lang = "ar", fontFamily, windowOpen = true, sendError = "" }) {
  const w = WORDS[lang] || WORDS.en;
  const [form, setForm] = useState({ name: "", address: "", latitude: "", longitude: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [locating, setLocating] = useState(false);
  useEffect(() => { if (open) { setError(""); setBusy(false); } }, [open ]);
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));

  const useMine = () => {
    if (!navigator.geolocation) { setError(w.geoFailed); return; }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        set({ latitude: String(pos.coords.latitude), longitude: String(pos.coords.longitude) });
        setError("");
      },
      () => { setLocating(false); setError(w.geoFailed); },
      { timeout: 10000 },
    );
  };

  const submit = async () => {
    const latitude = Number(form.latitude);
    const longitude = Number(form.longitude);
    if (!form.latitude.trim() || !form.longitude.trim()) { setError(w.coordsRequired); return; }
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) {
      setError(w.coordsBad);
      return;
    }
    setError("");
    setBusy(true);
    let ok = false;
    try {
      ok = await onSend({
        latitude,
        longitude,
        ...(form.name.trim() ? { name: form.name.trim() } : {}),
        ...(form.address.trim() ? { address: form.address.trim() } : {}),
      });
    } finally {
      setBusy(false);
    }
    if (ok) onClose?.();
  };

  return (
    <Shell open={open} title={w.locationTitle} lang={lang} fontFamily={fontFamily} windowOpen={windowOpen} sendError={sendError} busy={busy} onClose={onClose} onSubmit={submit} testId="share-location">
      <p className="text-[12.5px] text-[color:var(--wa-text-secondary)]">{w.locationHint}</p>
      {label(w.placeName)}
      <input data-testid="loc-name" value={form.name} onChange={(e) => set({ name: e.target.value })} className={field} dir="auto" />
      {label(w.address)}
      <input data-testid="loc-address" value={form.address} onChange={(e) => set({ address: e.target.value })} className={field} dir="auto" />
      <div className="grid grid-cols-2 gap-3">
        <div>
          {label(w.latitude)}
          <input data-testid="loc-lat" inputMode="decimal" value={form.latitude} onChange={(e) => set({ latitude: e.target.value })} className={field} dir="ltr" placeholder="30.0444" />
        </div>
        <div>
          {label(w.longitude)}
          <input data-testid="loc-lng" inputMode="decimal" value={form.longitude} onChange={(e) => set({ longitude: e.target.value })} className={field} dir="ltr" placeholder="31.2357" />
        </div>
      </div>
      <button type="button" data-testid="loc-use-mine" disabled={locating} onClick={useMine} className="mt-3 rounded-full bg-[var(--wa-bg-hover)] px-3 py-1.5 text-[13px] disabled:opacity-50">
        {locating ? w.locating : w.useMine}
      </button>
      {error && <div role="alert" data-testid="loc-error" className="mt-2 text-[13px] text-[color:var(--wa-danger)]">{error}</div>}
    </Shell>
  );
}

/** Share a contact card: a name and number the customer can save. */
export function ShareContactDialog({ open, onClose, onSend, lang = "ar", fontFamily, windowOpen = true, sendError = "" }) {
  const w = WORDS[lang] || WORDS.en;
  const [form, setForm] = useState({ name: "", phone: "", email: "", org: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setError(""); setBusy(false); } }, [open]);
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));

  const submit = async () => {
    if (!form.name.trim()) { setError(w.nameRequired); return; }
    if (!form.phone.trim()) { setError(w.phoneRequired); return; }
    setError("");
    setBusy(true);
    let ok = false;
    try {
      ok = await onSend([{
        name: form.name.trim(),
        phones: [form.phone.trim()],
        ...(form.email.trim() ? { email: form.email.trim() } : {}),
        ...(form.org.trim() ? { org: form.org.trim() } : {}),
      }]);
    } finally {
      setBusy(false);
    }
    if (ok) onClose?.();
  };

  return (
    <Shell open={open} title={w.contactTitle} lang={lang} fontFamily={fontFamily} windowOpen={windowOpen} sendError={sendError} busy={busy} onClose={onClose} onSubmit={submit} testId="share-contact">
      <p className="text-[12.5px] text-[color:var(--wa-text-secondary)]">{w.contactHint}</p>
      {label(w.contactName)}
      <input data-testid="contact-name" value={form.name} onChange={(e) => set({ name: e.target.value })} className={field} dir="auto" />
      {label(w.phone)}
      <input data-testid="contact-phone" inputMode="tel" value={form.phone} onChange={(e) => set({ phone: e.target.value })} className={field} dir="ltr" placeholder="+20 100 234 5678" />
      {label(w.email)}
      <input data-testid="contact-email" inputMode="email" value={form.email} onChange={(e) => set({ email: e.target.value })} className={field} dir="ltr" />
      {label(w.org)}
      <input data-testid="contact-org" value={form.org} onChange={(e) => set({ org: e.target.value })} className={field} dir="auto" />
      {error && <div role="alert" data-testid="contact-error" className="mt-2 text-[13px] text-[color:var(--wa-danger)]">{error}</div>}
    </Shell>
  );
}
