/**
 * Website-chat widget settings: branding, prechat identity, proactive
 * teaser, domain allowlist and CSAT — the controls behind GET/PUT
 * /webchat/settings. Every switch here is wired to the real widget; there
 * is no decorative control.
 */
import React, { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { SettingsButton, SettingsNotice, SettingsTextInput, Field } from "@/components/settings/ui";
import { Switch } from "@/components/ui/switch";

export const DEFAULT_WIDGET = {
  color: "#0f766e",
  welcome_text: "",
  position: "end",
  prechat_enabled: true,
  prechat_required: false,
  proactive_enabled: false,
  proactive_text: "",
  proactive_delay_seconds: 20,
  allowed_domains: [],
  csat_enabled: true,
};

export function widgetPayload(form) {
  return {
    ...form,
    proactive_delay_seconds: Number(form.proactive_delay_seconds) || 20,
    allowed_domains: String(form.allowed_domains_text ?? (form.allowed_domains || []).join("\n"))
      .split(/[\n,]/)
      .map((d) => d.trim())
      .filter(Boolean),
  };
}

function ToggleRow({ label, desc, checked, onChange, testId }) {
  return (
    <div className="flex items-start justify-between gap-3 py-1.5">
      <div className="min-w-0">
        <p className="text-[13px] font-bold">{label}</p>
        {desc && <p className="text-[12px] leading-5 text-muted-foreground">{desc}</p>}
      </div>
      <Switch checked={checked} onCheckedChange={onChange} data-testid={testId} aria-label={label} />
    </div>
  );
}

export default function WebchatSettings({ isAr = true, apiFn = api }) {
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    apiFn("/webchat/settings")
      .then((data) => {
        if (!alive) return;
        const widget = { ...DEFAULT_WIDGET, ...(data?.widget || {}) };
        setForm({ ...widget, allowed_domains_text: (widget.allowed_domains || []).join("\n") });
      })
      .catch(() => { if (alive) setError(isAr ? "تعذّر تحميل إعدادات الويدجت" : "Could not load widget settings"); });
    return () => { alive = false; };
  }, []);

  if (!form) {
    return (
      <div data-testid="webchat-settings" className="flex items-center gap-2 py-3 text-[13px] text-muted-foreground">
        {error || <><Loader2 className="h-4 w-4 animate-spin" />{isAr ? "جارٍ تحميل إعدادات الويدجت…" : "Loading widget settings…"}</>}
      </div>
    );
  }

  const set = (patch) => setForm((current) => ({ ...current, ...patch }));

  async function save() {
    setSaving(true); setNotice(""); setError("");
    try {
      const payload = widgetPayload(form);
      delete payload.allowed_domains_text;
      const data = await apiFn("/webchat/settings", { method: "PUT", body: { widget: payload } });
      const widget = { ...DEFAULT_WIDGET, ...(data?.widget || {}) };
      setForm({ ...widget, allowed_domains_text: (widget.allowed_domains || []).join("\n") });
      setNotice(isAr ? "اتحفظت إعدادات الويدجت" : "Widget settings saved");
    } catch (err) {
      setError(err?.message || (isAr ? "تعذّر الحفظ" : "Could not save"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div data-testid="webchat-settings" className="mb-3 rounded-2xl border border-border bg-card p-3">
      <p className="text-[13px] font-bold">{isAr ? "إعدادات ويدجت المحادثة" : "Chat widget settings"}</p>
      <p className="mt-0.5 text-[12px] leading-5 text-muted-foreground">
        {isAr
          ? "شكل الويدجت وسلوكها على موقعك. رسالة الغياب وساعات العمل من إعدادات الإنبوكس."
          : "How the widget looks and behaves on your site. Away message and hours live in inbox settings."}
      </p>

      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        <Field label={isAr ? "لون الويدجت" : "Widget color"} htmlFor="wc-color">
          <div className="flex items-center gap-2">
            <input
              id="wc-color" type="color" value={form.color} data-testid="wc-color"
              onChange={(e) => set({ color: e.target.value })}
              className="h-9 w-12 cursor-pointer rounded-lg border border-border bg-transparent"
            />
            <span dir="ltr" className="font-mono text-[12px]">{form.color}</span>
            <span
              aria-hidden="true"
              className="grid h-9 w-9 place-items-center rounded-full text-white transition-transform hover:scale-110"
              style={{ background: form.color }}
            >💬</span>
          </div>
        </Field>
        <Field label={isAr ? "مكان الزر" : "Button position"} htmlFor="wc-position">
          <select
            id="wc-position" value={form.position} data-testid="wc-position"
            onChange={(e) => set({ position: e.target.value })}
            className="h-9 w-full rounded-lg border border-border bg-card px-2 text-[13px]"
          >
            <option value="end">{isAr ? "نهاية السطر (شمال في العربي)" : "Inline end"}</option>
            <option value="start">{isAr ? "بداية السطر (يمين في العربي)" : "Inline start"}</option>
          </select>
        </Field>
      </div>

      <Field label={isAr ? "رسالة الترحيب" : "Welcome message"} htmlFor="wc-welcome">
        <SettingsTextInput
          id="wc-welcome" value={form.welcome_text} maxLength={300} data-testid="wc-welcome"
          placeholder={isAr ? "أهلًا بيك في محلنا 👋 اسأل عن أي منتج" : "Welcome 👋 Ask about any product"}
          onChange={(e) => set({ welcome_text: e.target.value })}
        />
      </Field>

      <ToggleRow
        label={isAr ? "نموذج تعريف قبل المحادثة" : "Prechat form"}
        desc={isAr ? "الاسم والتليفون/الإيميل يتحفظوا على العميل عشان تقدر ترجعله." : "Name and phone/email are saved on the customer."}
        checked={form.prechat_enabled} testId="wc-prechat"
        onChange={(v) => set({ prechat_enabled: v, prechat_required: v && form.prechat_required })}
      />
      {form.prechat_enabled && (
        <ToggleRow
          label={isAr ? "الاسم إجباري قبل أول رسالة" : "Name required before first message"}
          checked={form.prechat_required} testId="wc-prechat-required"
          onChange={(v) => set({ prechat_required: v })}
        />
      )}

      <ToggleRow
        label={isAr ? "رسالة استباقية" : "Proactive message"}
        desc={isAr ? "فقاعة صغيرة تظهر للزائر بعد وقت من فتح الصفحة، مرة واحدة." : "A small teaser shown once, after a delay on the page."}
        checked={form.proactive_enabled} testId="wc-proactive"
        onChange={(v) => set({ proactive_enabled: v })}
      />
      {form.proactive_enabled && (
        <div className="grid gap-3 sm:grid-cols-[1fr_130px]">
          <Field label={isAr ? "نص الرسالة الاستباقية" : "Proactive text"} htmlFor="wc-proactive-text">
            <SettingsTextInput
              id="wc-proactive-text" value={form.proactive_text} maxLength={200} data-testid="wc-proactive-text"
              placeholder={isAr ? "محتاج مساعدة في المقاس؟ 👋" : "Need help with sizing? 👋"}
              onChange={(e) => set({ proactive_text: e.target.value })}
            />
          </Field>
          <Field label={isAr ? "بعد (ثانية)" : "After (seconds)"} htmlFor="wc-proactive-delay">
            <SettingsTextInput
              id="wc-proactive-delay" type="number" min={3} max={300} value={form.proactive_delay_seconds}
              data-testid="wc-proactive-delay"
              onChange={(e) => set({ proactive_delay_seconds: e.target.value })}
            />
          </Field>
        </div>
      )}

      <ToggleRow
        label={isAr ? "تقييم الزائر للمحادثة" : "Visitor rating (CSAT)"}
        desc={isAr ? "الزائر يقيّم ١–٥ عند إنهاء المحادثة أو لما تطلب التقييم من الإنبوكس." : "Visitors rate 1–5 at the end, or when you ask from the inbox."}
        checked={form.csat_enabled} testId="wc-csat"
        onChange={(v) => set({ csat_enabled: v })}
      />

      <Field
        label={isAr ? "الدومينات المسموحة (سطر لكل دومين، فاضي = أي موقع)" : "Allowed domains (one per line, empty = anywhere)"}
        htmlFor="wc-domains"
      >
        <textarea
          id="wc-domains" rows={2} dir="ltr" data-testid="wc-domains"
          value={form.allowed_domains_text}
          placeholder={"shop.example.com\n*.example.com"}
          onChange={(e) => set({ allowed_domains_text: e.target.value })}
          className="w-full rounded-lg border border-border bg-card px-2.5 py-2 text-start font-mono text-[12px] leading-5"
        />
        <p className="mt-1 text-[12px] leading-5 text-muted-foreground">
          {isAr
            ? "تمنع ظهور الويدجت على مواقع تانية. الحماية الأساسية هي جلسة الزائر الموقعة وحدود الإرسال وحظر الزائر."
            : "Stops the widget appearing on other sites. Core protection is the signed visitor session, send limits and visitor blocking."}
        </p>
      </Field>

      {notice && <SettingsNotice tone="success">{notice}</SettingsNotice>}
      {error && <SettingsNotice tone="error">{error}</SettingsNotice>}
      <SettingsButton type="button" variant="primary" size="sm" className="mt-2" onClick={save} disabled={saving} data-testid="wc-save">
        {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
        {isAr ? "حفظ إعدادات الويدجت" : "Save widget settings"}
      </SettingsButton>
    </div>
  );
}
