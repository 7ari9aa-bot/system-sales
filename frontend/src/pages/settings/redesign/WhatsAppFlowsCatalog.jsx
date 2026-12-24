/**
 * WhatsApp Flows + Meta catalog, managed from FIHRIST.
 *
 * Flows: create (with Flow JSON), edit while draft, publish, deprecate — Meta answers
 * first, and its refusals are shown, not smoothed over. An endpoint Flow additionally
 * needs the signed encryption key on the number; the key card says whether it exists
 * and creates it (private half stays encrypted on the server).
 *
 * Catalog: FIHRIST variants sync into the owner's Meta catalog under their SKU, then
 * the cart/storefront toggles decide what customers see. Blockers (the missing
 * catalog_management permission, a missing Catalog ID, WhatsApp Payments being
 * unavailable to Egyptian numbers) are stated up front instead of discovered as errors.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useI18n } from "@/lib/i18n";
import { api } from "@/lib/api";
import { friendlyChannelError } from "@/pages/settings/channels/channelHelpers";
import { SettingsNotice } from "@/components/settings/ui";
import "@/components/inbox/whatsapp/whatsapp-theme.css";

/**
 * Real-WhatsApp controls, measured from the app/Web clone this repo already ships
 * (whatsapp-theme.css tokens + InteractiveComposer/Composer geometry): pill buttons
 * (primary #00a884, secondary #f0f2f5), 14px medium labels, Segoe UI via .wa-scope,
 * list rows on --wa-bg-hover, hairlines --wa-divider. No FIHRIST-blue anywhere here:
 * HAMED's rule is the real WhatsApp is the sole design reference for this capability.
 */
function WaButton({ primary, className = "", ...props }) {
  return (
    <button
      type="button"
      {...props}
      className={`inline-flex items-center gap-1.5 rounded-full px-4 py-[7px] text-[14px] font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:var(--wa-green)] disabled:opacity-50 ${
        primary
          ? "bg-[var(--wa-green)] text-white hover:bg-[#008069]"
          : "bg-[#f0f2f5] text-[color:var(--wa-text)] hover:bg-[var(--wa-bg-hover)]"
      } ${className}`}
    />
  );
}

function WaField({ label, htmlFor, children }) {
  return (
    <label htmlFor={htmlFor} className="grid gap-1">
      <span className="text-[13px] text-[color:var(--wa-text-secondary)]">{label}</span>
      {children}
    </label>
  );
}
import { Switch } from "@/components/ui/switch";

const WORDS = {
  ar: {
    flows: "نماذج Flows", flowsDesc: "نماذج تفاعلية داخل واتساب: إنشاء وتعديل ونشر من هنا. النشر والإرسال عند ميتا يحتاجان توثيق النشاط التجاري وجودة رسائل عالية.",
    key: "مفتاح تشفير الـendpoint", keyReady: "المفتاح مرفوع وموقّع على الرقم", keyMissing: "لا يوجد مفتاح بعد — نماذج الـendpoint لا تُنشر بدونه",
    keyCreate: "إنشاء ورفع المفتاح", keyReplace: "استبدال المفتاح", endpoint: "رابط الـendpoint",
    create: "نموذج جديد", name: "اسم النموذج", category: "التصنيف", starter: "نقطة بداية",
    starterBooking: "حجز (endpoint)", starterLead: "طلب تواصل (بدون endpoint)", starterBlank: "JSON فارغ",
    flowJson: "Flow JSON", useEndpoint: "يرسل البيانات إلى خادمنا (data_exchange)", publishNow: "نشر فورًا بعد الإنشاء",
    createBtn: "إنشاء النموذج", publish: "نشر", deprecate: "إيقاف نهائي", edit: "تعديل JSON", save: "حفظ",
    cancel: "إلغاء", refresh: "تحديث", empty: "لا توجد نماذج Flows على حسابك بعد.",
    endpointBadge: "endpoint", draftOnly: "تعديل JSON متاح للمسودة فقط — المنشور عند ميتا ثابت، والتعديل يكون بإيقافه وإنشاء بديل.",
    catalog: "كتالوج ميتا", catalogDesc: "مزامنة منتجات FIHRIST (كل مقاس/لون صنف) إلى كتالوج ميتا بسعرها ومخزونها، فيطلب العميل من الكتالوج وتصل السلة بأسماء وأسعار محلك.",
    catalogId: "معرّف الكتالوج (Catalog ID)", shopUrl: "رابط المتجر (https)", saveConfig: "حفظ",
    sync: "مزامنة المنتجات الآن", syncing: "جارٍ المزامنة…", submitted: "أُرسل {n} صنفًا إلى ميتا",
    skipped: "تُخطي {n} صنفًا", lastSync: "آخر مزامنة",
    cart: "سلة التسوق", cartDesc: "أزرار الإضافة إلى السلة عند العميل",
    visible: "إظهار الكتالوج", visibleDesc: "أيقونة المتجر في المحادثة والبروفايل (مخفية افتراضيًا عند ميتا)",
    needs: "وصّل واتساب أولًا من صفحة القنوات.", loading: "جارٍ التحميل…",
    jsonInvalid: "الـFlow JSON غير صالح — راجع الأقواس والفواصل.",
    categories: { APPOINTMENT_BOOKING: "حجز موعد", LEAD_GENERATION: "جمع بيانات عملاء", CONTACT_US: "تواصل معنا", CUSTOMER_SUPPORT: "دعم العملاء", SURVEY: "استبيان", SIGN_UP: "تسجيل", SIGN_IN: "دخول", OTHER: "أخرى" },
    status: { DRAFT: "مسودة", PUBLISHED: "منشور", DEPRECATED: "موقوف", BLOCKED: "محظور من ميتا", THROTTLED: "مقيّد من ميتا" },
  },
  en: {
    flows: "Flows", flowsDesc: "Interactive forms inside WhatsApp: create, edit and publish here. Publishing/sending at Meta needs a verified business and high message quality.",
    key: "Endpoint encryption key", keyReady: "Key uploaded and signed on the number", keyMissing: "No key yet — endpoint Flows cannot publish without it",
    keyCreate: "Create and upload key", keyReplace: "Replace key", endpoint: "Endpoint URL",
    create: "New Flow", name: "Flow name", category: "Category", starter: "Starter",
    starterBooking: "Booking (endpoint)", starterLead: "Contact request (no endpoint)", starterBlank: "Blank JSON",
    flowJson: "Flow JSON", useEndpoint: "Sends data to our server (data_exchange)", publishNow: "Publish right after creating",
    createBtn: "Create Flow", publish: "Publish", deprecate: "Deprecate", edit: "Edit JSON", save: "Save",
    cancel: "Cancel", refresh: "Refresh", empty: "No Flows on your account yet.",
    endpointBadge: "endpoint", draftOnly: "JSON editing is draft-only — a published Flow is frozen at Meta; change it by deprecating and creating a replacement.",
    catalog: "Meta catalog", catalogDesc: "Sync FIHRIST products (each size/colour is an item) into your Meta catalog with price and stock, so customers order from the catalog and the cart arrives with your names and prices.",
    catalogId: "Catalog ID", shopUrl: "Shop URL (https)", saveConfig: "Save",
    sync: "Sync products now", syncing: "Syncing…", submitted: "Submitted {n} items to Meta",
    skipped: "Skipped {n} items", lastSync: "Last sync",
    cart: "Shopping cart", cartDesc: "Add-to-cart buttons for the customer",
    visible: "Show catalog", visibleDesc: "Storefront icon in chat and profile (hidden by default at Meta)",
    needs: "Connect WhatsApp first from the channels page.", loading: "Loading…",
    jsonInvalid: "The Flow JSON is invalid — check brackets and commas.",
    categories: { APPOINTMENT_BOOKING: "Appointment booking", LEAD_GENERATION: "Lead generation", CONTACT_US: "Contact us", CUSTOMER_SUPPORT: "Customer support", SURVEY: "Survey", SIGN_UP: "Sign up", SIGN_IN: "Sign in", OTHER: "Other" },
    status: { DRAFT: "Draft", PUBLISHED: "Published", DEPRECATED: "Deprecated", BLOCKED: "Blocked by Meta", THROTTLED: "Throttled by Meta" },
  },
};

export const FLOW_CATEGORIES = Object.keys(WORDS.en.categories);

/** Starter Flow JSON the owner edits. Endpoint starter declares data_api_version. */
export function starterFlowJson(kind, isAr) {
  if (kind === "booking") {
    return {
      version: "7.0",
      data_api_version: "3.0",
      routing_model: { BOOKING: ["DETAILS"], DETAILS: [] },
      screens: [
        {
          id: "BOOKING",
          title: isAr ? "حجز موعد" : "Book an appointment",
          data: {},
          layout: {
            type: "SingleColumnLayout",
            children: [
              { type: "TextHeading", text: isAr ? "اختار اليوم" : "Pick a day" },
              { type: "TextInput", name: "day", label: isAr ? "اليوم" : "Day", required: true },
              {
                type: "Footer",
                label: isAr ? "التالي" : "Next",
                "on-click-action": { name: "data_exchange", payload: { day: "${form.day}" } },
              },
            ],
          },
        },
        {
          id: "DETAILS",
          title: isAr ? "بياناتك" : "Your details",
          data: {},
          terminal: true,
          layout: {
            type: "SingleColumnLayout",
            children: [
              { type: "TextInput", name: "name", label: isAr ? "الاسم" : "Name", required: true },
              {
                type: "Footer",
                label: isAr ? "تأكيد الحجز" : "Confirm booking",
                "on-click-action": { name: "data_exchange", payload: { name: "${form.name}" } },
              },
            ],
          },
        },
      ],
    };
  }
  if (kind === "lead") {
    return {
      version: "7.0",
      routing_model: { CONTACT: [] },
      screens: [
        {
          id: "CONTACT",
          title: isAr ? "تواصل معنا" : "Contact us",
          data: {},
          terminal: true,
          layout: {
            type: "SingleColumnLayout",
            children: [
              { type: "TextInput", name: "name", label: isAr ? "الاسم" : "Name", required: true },
              { type: "TextInput", name: "message", label: isAr ? "رسالتك" : "Your message", required: true },
              {
                type: "Footer",
                label: isAr ? "إرسال" : "Send",
                "on-click-action": {
                  name: "complete",
                  payload: { name: "${form.name}", message: "${form.message}" },
                },
              },
            ],
          },
        },
      ],
    };
  }
  return { version: "7.0", routing_model: {}, screens: [] };
}

/** Which actions a Flow offers, by Meta status. Pure, for tests. */
export function flowActions(flow) {
  const status = String(flow?.status || "").toUpperCase();
  const actions = [];
  if (status === "DRAFT") actions.push("edit", "publish");
  if (status === "PUBLISHED") actions.push("deprecate");
  return actions;
}

const STATUS_CLASS = {
  DRAFT: "bg-amber-100 text-amber-800",
  PUBLISHED: "bg-[#d9fdd3] text-[#025144]",
  DEPRECATED: "bg-neutral-200 text-neutral-600",
  BLOCKED: "bg-red-100 text-red-700",
  THROTTLED: "bg-red-100 text-red-700",
};

export default function WhatsAppFlowsCatalog({ whatsappConnected }) {
  const { lang } = useI18n();
  const isAr = lang !== "en";
  const w = isAr ? WORDS.ar : WORDS.en;
  const [flows, setFlows] = React.useState(null);
  const [flowState, setFlowState] = React.useState(null);
  const [commerce, setCommerce] = React.useState(null);
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState("");
  const [form, setForm] = React.useState(null);
  const [editing, setEditing] = React.useState(null);
  const [catalogId, setCatalogId] = React.useState("");
  const [shopUrl, setShopUrl] = React.useState("");
  const [syncResult, setSyncResult] = React.useState(null);

  const load = React.useCallback(async () => {
    if (!whatsappConnected) return;
    setError("");
    try {
      const [list, state, commerceState] = await Promise.all([
        api("/whatsapp/flows"),
        api("/whatsapp/flows/state"),
        api("/whatsapp/commerce/state"),
      ]);
      setFlows(list?.items || []);
      setFlowState(state);
      setCommerce(commerceState);
      setCatalogId(commerceState?.catalog_id || "");
      setShopUrl(commerceState?.shop_url || "");
    } catch (err) {
      setError(friendlyChannelError(err?.message, isAr) || String(err?.message || err));
    }
  }, [whatsappConnected, isAr]);

  React.useEffect(() => {
    void load();
  }, [load]);

  async function run(key, fn) {
    if (busy) return;
    setBusy(key);
    setError("");
    try {
      await fn();
      await load();
    } catch (err) {
      setError(friendlyChannelError(err?.message, isAr) || String(err?.message || err));
    } finally {
      setBusy("");
    }
  }

  function openCreate() {
    setForm({
      name: "",
      category: "APPOINTMENT_BOOKING",
      starter: "booking",
      json: JSON.stringify(starterFlowJson("booking", isAr), null, 2),
      endpoint: true,
      publish: false,
    });
  }

  async function submitCreate() {
    let flowJson;
    try {
      flowJson = JSON.parse(form.json);
    } catch {
      setError(w.jsonInvalid);
      return;
    }
    await run("create", async () => {
      await api("/whatsapp/flows", {
        method: "POST",
        body: {
          name: form.name.trim(),
          categories: [{ name: form.category }],
          flow_json: flowJson,
          endpoint: form.endpoint,
          publish: form.publish,
        },
      });
      setForm(null);
    });
  }

  if (!whatsappConnected) {
    return <p className="text-[12.5px] text-[color:var(--wa-text-secondary)]">{w.needs}</p>;
  }

  const inputClass =
    "w-full rounded-lg border border-transparent bg-[var(--wa-bg-input)] px-3 py-2 text-[15px] text-[color:var(--wa-text)] outline-none focus:border-[color:var(--wa-green)]";

  return (
    <div data-testid="rd-wa-flows-catalog" className="wa-scope grid gap-5 text-[15px] leading-[1.35] text-[color:var(--wa-text)]">
      {error && <SettingsNotice tone="error">{error}</SettingsNotice>}

      {/* ---------- Flows ---------- */}
      <section aria-label={w.flows}>
        <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-[17px] font-semibold">{w.flows}</h3>
          <div className="flex gap-2">
            <WaButton onClick={() => void load()} disabled={Boolean(busy)}>
              {w.refresh}
            </WaButton>
            <WaButton primary onClick={openCreate} disabled={Boolean(busy)}>
              {w.create}
            </WaButton>
          </div>
        </div>
        <p className="mb-3 text-[14px] text-[color:var(--wa-text-secondary)]">{w.flowsDesc}</p>

        <div className="mb-3 rounded-lg border border-[color:var(--wa-divider)] bg-[#f0f2f5] p-3 text-[12.5px]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-medium">{w.key}</span>
            <WaButton
              disabled={Boolean(busy)}
              onClick={() => void run("key", () => api("/whatsapp/flows/key", { method: "POST" }))}
            >
              {busy === "key" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {flowState?.key_uploaded_at ? w.keyReplace : w.keyCreate}
            </WaButton>
          </div>
          <p className="mt-1 text-[color:var(--wa-text-secondary)]">
            {flowState?.key_uploaded_at ? w.keyReady : w.keyMissing}
          </p>
          {flowState?.endpoint_uri && (
            <p className="mt-1 break-all text-[11.5px] text-[color:var(--wa-text-secondary)]" dir="ltr">
              {w.endpoint}: {flowState.endpoint_uri}
            </p>
          )}
          {(flowState?.endpoint_blockers || []).map((blocker) => (
            <p key={blocker} className="mt-1 text-[12px] text-amber-700">{blocker}</p>
          ))}
        </div>

        {form && (
          <div className="mb-3 grid gap-3 rounded-lg border border-[color:var(--wa-divider)] p-3">
            <div className="grid gap-3 sm:grid-cols-3">
              <WaField label={w.name} htmlFor="wa-flow-name">
                <input id="wa-flow-name" className={inputClass} value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })} />
              </WaField>
              <WaField label={w.category} htmlFor="wa-flow-category">
                <select id="wa-flow-category" className={inputClass} value={form.category}
                  onChange={(e) => setForm({ ...form, category: e.target.value })}>
                  {FLOW_CATEGORIES.map((c) => (
                    <option key={c} value={c}>{w.categories[c]}</option>
                  ))}
                </select>
              </WaField>
              <WaField label={w.starter} htmlFor="wa-flow-starter">
                <select id="wa-flow-starter" className={inputClass} value={form.starter}
                  onChange={(e) => {
                    const starter = e.target.value;
                    setForm({
                      ...form,
                      starter,
                      endpoint: starter === "booking",
                      json: JSON.stringify(starterFlowJson(starter, isAr), null, 2),
                    });
                  }}>
                  <option value="booking">{w.starterBooking}</option>
                  <option value="lead">{w.starterLead}</option>
                  <option value="blank">{w.starterBlank}</option>
                </select>
              </WaField>
            </div>
            <WaField label={w.flowJson} htmlFor="wa-flow-json">
              <textarea id="wa-flow-json" dir="ltr" rows={12} spellCheck={false}
                className={`${inputClass} font-mono text-[12px]`} value={form.json}
                onChange={(e) => setForm({ ...form, json: e.target.value })} />
            </WaField>
            <label className="flex items-center gap-2 text-[12.5px]">
              <Switch className="data-[state=checked]:border-[#00a884] data-[state=checked]:bg-[#00a884]" checked={form.endpoint} onCheckedChange={(v) => setForm({ ...form, endpoint: Boolean(v) })} />
              {w.useEndpoint}
            </label>
            <label className="flex items-center gap-2 text-[12.5px]">
              <Switch className="data-[state=checked]:border-[#00a884] data-[state=checked]:bg-[#00a884]" checked={form.publish} onCheckedChange={(v) => setForm({ ...form, publish: Boolean(v) })} />
              {w.publishNow}
            </label>
            <div className="flex gap-2">
              <WaButton primary disabled={!form.name.trim() || Boolean(busy)}
                onClick={() => void submitCreate()}>
                {busy === "create" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {w.createBtn}
              </WaButton>
              <WaButton onClick={() => setForm(null)}>
                {w.cancel}
              </WaButton>
            </div>
          </div>
        )}

        {flows === null ? (
          <p className="text-[12.5px] text-[color:var(--wa-text-secondary)]">{w.loading}</p>
        ) : flows.length === 0 ? (
          <p className="text-[12.5px] text-[color:var(--wa-text-secondary)]">{w.empty}</p>
        ) : (
          <ul className="divide-y divide-[color:var(--wa-divider)]">
            {flows.map((flow) => {
              const status = String(flow.status || "").toUpperCase();
              const recorded = flowState?.recorded_flows?.[String(flow.id)];
              return (
                <li key={flow.id || flow.name} className="-mx-2 rounded-lg px-2 py-2.5 hover:bg-[var(--wa-bg-hover)]">
                  <div className="flex flex-wrap items-center gap-2 text-[13px]">
                    <span className="text-[17px]" dir="auto">{flow.name}</span>
                    <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${STATUS_CLASS[status] || "bg-neutral-100 text-neutral-600"}`}>
                      {w.status[status] || flow.status}
                    </span>
                    {(recorded?.endpoint || flow.endpoint_uri) && (
                      <span className="rounded-full bg-[#e7f6f0] px-2 py-0.5 text-[11px] font-medium text-[#025144]">
                        {w.endpointBadge}
                      </span>
                    )}
                    <span className="ms-auto flex gap-2">
                      {flowActions(flow).includes("edit") && (
                        <WaButton disabled={Boolean(busy)}
                          onClick={() => setEditing({ id: flow.id, json: "" })}>
                          {w.edit}
                        </WaButton>
                      )}
                      {flowActions(flow).includes("publish") && (
                        <WaButton primary disabled={Boolean(busy)}
                          onClick={() => void run(`pub-${flow.id}`, () => api(`/whatsapp/flows/${flow.id}/publish`, { method: "POST" }))}>
                          {w.publish}
                        </WaButton>
                      )}
                      {flowActions(flow).includes("deprecate") && (
                        <WaButton disabled={Boolean(busy)}
                          onClick={() => void run(`dep-${flow.id}`, () => api(`/whatsapp/flows/${flow.id}/deprecate`, { method: "POST" }))}>
                          {w.deprecate}
                        </WaButton>
                      )}
                    </span>
                  </div>
                  {editing?.id === flow.id && (
                    <div className="mt-2 grid gap-2">
                      <p className="text-[12px] text-[color:var(--wa-text-secondary)]">{w.draftOnly}</p>
                      <textarea dir="ltr" rows={10} spellCheck={false} aria-label={w.flowJson}
                        className={`${inputClass} font-mono text-[12px]`} value={editing.json}
                        onChange={(e) => setEditing({ ...editing, json: e.target.value })} />
                      <div className="flex gap-2">
                        <WaButton primary disabled={Boolean(busy)}
                          onClick={() => {
                            let flowJson;
                            try {
                              flowJson = JSON.parse(editing.json);
                            } catch {
                              setError(w.jsonInvalid);
                              return;
                            }
                            void run(`edit-${flow.id}`, async () => {
                              await api(`/whatsapp/flows/${flow.id}`, {
                                method: "PATCH",
                                body: { flow_json: flowJson },
                              });
                              setEditing(null);
                            });
                          }}>
                          {w.save}
                        </WaButton>
                        <WaButton onClick={() => setEditing(null)}>
                          {w.cancel}
                        </WaButton>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* ---------- Catalog ---------- */}
      <section aria-label={w.catalog} className="border-t border-[color:var(--wa-divider)] pt-4">
        <h3 className="mb-1 text-[13px] font-semibold">{w.catalog}</h3>
        <p className="mb-3 text-[14px] text-[color:var(--wa-text-secondary)]">{w.catalogDesc}</p>
        {(commerce?.blockers || []).map((blocker) => (
          <SettingsNotice key={blocker} tone="info" className="mb-2">{blocker}</SettingsNotice>
        ))}
        <div className="grid gap-3 sm:grid-cols-2">
          <WaField label={w.catalogId} htmlFor="wa-catalog-id">
            <input id="wa-catalog-id" dir="ltr" inputMode="numeric" className={inputClass}
              value={catalogId} onChange={(e) => setCatalogId(e.target.value)} />
          </WaField>
          <WaField label={w.shopUrl} htmlFor="wa-shop-url">
            <input id="wa-shop-url" dir="ltr" className={inputClass}
              value={shopUrl} onChange={(e) => setShopUrl(e.target.value)} />
          </WaField>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <WaButton disabled={Boolean(busy)}
            onClick={() => void run("config", () => api("/whatsapp/commerce/config", {
              method: "PUT",
              body: { catalog_id: catalogId.trim(), shop_url: shopUrl.trim() },
            }))}>
            {w.saveConfig}
          </WaButton>
          <WaButton primary disabled={Boolean(busy) || (commerce?.blockers || []).length > 0}
            onClick={() => void run("sync", async () => {
              setSyncResult(await api("/whatsapp/commerce/sync", { method: "POST" }));
            })}>
            {busy === "sync" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            {busy === "sync" ? w.syncing : w.sync}
          </WaButton>
          {commerce?.last_sync?.at && (
            <span className="text-[12px] text-[color:var(--wa-text-secondary)]">
              {w.lastSync}: {new Date(commerce.last_sync.at).toLocaleString(isAr ? "ar-EG" : "en-GB")}
            </span>
          )}
        </div>
        {syncResult && (
          <div className="mt-2 text-[12.5px]">
            <p>{w.submitted.replace("{n}", syncResult.submitted)} · {w.skipped.replace("{n}", syncResult.skipped)}</p>
            {(syncResult.skipped_items || []).slice(0, 10).map((item, i) => (
              <p key={i} className="text-[color:var(--wa-text-secondary)]" dir="auto">
                {item.name}{item.variant ? ` — ${item.variant}` : ""}: {item.reason}
              </p>
            ))}
          </div>
        )}
        <div className="mt-4 grid gap-3">
          {[
            ["is_cart_enabled", w.cart, w.cartDesc],
            ["is_catalog_visible", w.visible, w.visibleDesc],
          ].map(([key, label, desc]) => (
            <label key={key} className="flex items-center justify-between gap-3 text-[13px]">
              <span>
                <span className="font-medium">{label}</span>
                <span className="block text-[12px] text-[color:var(--wa-text-secondary)]">{desc}</span>
              </span>
              <Switch
                className="data-[state=checked]:border-[#00a884] data-[state=checked]:bg-[#00a884]"
                aria-label={label}
                checked={Boolean(commerce?.settings?.[key])}
                disabled={Boolean(busy) || !commerce?.settings}
                onCheckedChange={(v) => void run(`set-${key}`, () => api("/whatsapp/commerce/settings", {
                  method: "PUT",
                  body: { [key]: Boolean(v) },
                }))}
              />
            </label>
          ))}
        </div>
        {commerce?.payments_blocker && (
          <SettingsNotice tone="info" className="mt-3">{commerce.payments_blocker}</SettingsNotice>
        )}
      </section>
    </div>
  );
}
