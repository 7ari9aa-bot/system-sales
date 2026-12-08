/**
 * ShopSettings — /settings/shop: the shop and its branches.
 *
 * Dense rows, no cards. Every control writes through an endpoint that
 * already exists (see the build log's mapping table):
 * - Store name/phone/email/website/address/city/postal: registry keys via
 *   POST /settings/bulk (autosave on blur, quiet "✓ تم الحفظ").
 * - Currency: PUT /tenants/{id}/currency + PUT /tenants/{id}/timezone
 *   (EGP -> Africa/Cairo, SAR -> Asia/Riyadh).
 * - Working hours: the hours policy text, PUT /ai/store-policies/hours.
 * - Branches: list from the hierarchy; add via
 *   POST /hierarchy/workspaces/{id}/locations (name + code — a Location has
 *   no phone field, so the form does not ask for one).
 * - Multi-branch: organization.multi_branch; adding the first branch while
 *   it is off turns it on first, so the create cannot fail on the gate.
 *
 * NOT here on purpose (no backend): a shared-inventory toggle, branch phone
 * / address fields. Those gaps are in the build log.
 */
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { activeTenant, activeTenantId } from "@/lib/activeTenant";
import { loadShopBranches, useBulkSettings } from "./redesignSettings";
import { WeekHoursEditor } from "./WeekHoursEditor";
import { blankWeek, formatHoursText, parseHoursText, validateWeek } from "./workingHours";
import { CATALOG_POLICY, INVENTORY_ORDERS, PURCHASING, clusterDefaults, clusterKeys } from "./registryClusters";
import { FoldedSection, PolicyTextRow, RegistryRows, V2Layout } from "./V2Sections";
import { LabeledField, PairedFields } from "@/components/settings/redesign/SettingsPrimitives";
import {
  DenseGroup,
  RedesignPage,
  RowToggle,
  SavedLine,
} from "./RedesignRows";

const SHOP_KEYS = [
  "business.trade_name",
  "business.phone",
  "business.email",
  "business.website",
  "business.address.line1",
  "business.address.city",
  "business.address.postal_code",
  "organization.multi_branch",
  "organization.brand_color",
  ...clusterKeys(INVENTORY_ORDERS),
  ...clusterKeys(PURCHASING),
  ...clusterKeys(CATALOG_POLICY),
];

const SHOP_DEFAULTS = {
  "business.trade_name": "",
  "business.phone": "",
  "business.email": "",
  "business.website": "",
  "business.address.line1": "",
  "business.address.city": "",
  "business.address.postal_code": "",
  "organization.multi_branch": false,
  "organization.brand_color": "",
  ...clusterDefaults([...INVENTORY_ORDERS, ...PURCHASING, ...CATALOG_POLICY]),
};

const CURRENCY_TIMEZONES = { EGP: "Africa/Cairo", SAR: "Asia/Riyadh" };

export function ShopSettings() {
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  const tenant = activeTenant(user);
  const s = useBulkSettings(SHOP_KEYS, SHOP_DEFAULTS);

  const [tenantNameDraft, setTenantNameDraft] = React.useState(null);
  const [tenantNameNotice, setTenantNameNotice] = React.useState("");
  const [currency, setCurrency] = React.useState("EGP");
  const [currencyBusy, setCurrencyBusy] = React.useState(false);
  const [currencyError, setCurrencyError] = React.useState("");
  const [currencySaved, setCurrencySaved] = React.useState("");

  const [branches, setBranches] = React.useState([]);
  const [branchesLoading, setBranchesLoading] = React.useState(true);
  const [branchesError, setBranchesError] = React.useState("");
  const [newBranchName, setNewBranchName] = React.useState("");
  const [newBranchCode, setNewBranchCode] = React.useState("");
  const [addingBranch, setAddingBranch] = React.useState(false);
  const [branchNotice, setBranchNotice] = React.useState("");

  const [hoursWeek, setHoursWeek] = React.useState(blankWeek);
  const [legacyHours, setLegacyHours] = React.useState("");
  const [hoursSaved, setHoursSaved] = React.useState("");
  const [hoursSaving, setHoursSaving] = React.useState(false);
  const [hoursError, setHoursError] = React.useState("");
  const [hoursLoaded, setHoursLoaded] = React.useState(false);
  const seededName = React.useRef(false);

  React.useEffect(() => {
    let alive = true;
    loadShopBranches()
      .then((rows) => alive && setBranches(rows))
      .catch((e) => alive && setBranchesError(e?.message || "تعذّر تحميل الفروع."))
      .finally(() => alive && setBranchesLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  React.useEffect(() => {
    if (!tenantId) return undefined;
    let alive = true;
    Promise.all([api(`/tenants/${tenantId}/currency`), api(`/tenants/${tenantId}/timezone`)])
      .then(([cur]) => {
        if (!alive) return;
        if (cur?.currency) setCurrency(cur.currency);
      })
      .catch((e) => alive && setCurrencyError(e?.message || "تعذّر تحميل العملة."));
    return () => {
      alive = false;
    };
  }, [tenantId]);

  React.useEffect(() => {
    let alive = true;
    api("/ai/store-policies")
      .then((res) => {
        if (!alive) return;
        const row = (Array.isArray(res?.items) ? res.items : []).find((p) => p.key === "hours");
        const { week, parsed } = parseHoursText(row?.content || "");
        setHoursWeek(week);
        // Unreadable legacy text is preserved verbatim until the owner
        // replaces it with structured hours — never silently dropped.
        if (!parsed) setLegacyHours(row.content);
        setHoursLoaded(true);
      })
      .catch(() => alive && setHoursLoaded(true));
    return () => {
      alive = false;
    };
  }, []);

  // Hydration: shops created before signup seeded business.trade_name open
  // with an empty name though the tenant (brand) name exists. Fill it once
  // from that known name — the owner can still edit it like any field.
  const tenantName = activeTenant(user)?.name || "";
  React.useEffect(() => {
    if (s.loading || seededName.current) return;
    if (!s.values["business.trade_name"] && tenantName) {
      seededName.current = true;
      void s.saveKey("business.trade_name", tenantName);
    }
  }, [s.loading, s.values, tenantName]);

  const missingProfile = [
    ["اسم المحل", s.values["business.trade_name"] || tenantName],
    ["رقم تليفون المحل", s.values["business.phone"]],
    ["عنوان المحل", s.values["business.address.line1"]],
    ["المدينة", s.values["business.address.city"]],
    ["البريد الإلكتروني", s.values["business.email"]],
  ].filter(([, v]) => !String(v || "").trim()).map(([label]) => label);

  const saveIfChanged = (key) => {
    if (s.values[key] !== s.original[key]) void s.saveKey(key, s.values[key]);
  };

  // Tenant (brand) name — PUT /tenants/{id}/name. DISTINCT from
  // business.trade_name above: this is the name in the system/account
  // switcher; the trade name is what customers read on the receipt.
  async function saveTenantName() {
    const name = (tenantNameDraft ?? "").trim();
    if (!tenantId || !name || name === tenantName) return;
    setTenantNameNotice("");
    try {
      await api(`/tenants/${tenantId}/name`, { method: "PUT", body: { name } });
      setTenantNameNotice("✓ تم الحفظ — هيظهر الاسم الجديد بعد تحديث الصفحة.");
    } catch (e) {
      setTenantNameNotice(e?.message || "تعذّر حفظ اسم النشاط — جرّب تاني.");
    }
  }

  async function saveCurrency(next) {
    if (!tenantId || currencyBusy || next === currency) return;
    // Changing the currency relabels every price; it does NOT convert
    // amounts (a 500 EGP dress stays "500", now in riyals) and it also
    // moves the shop timezone. That must be said before, not discovered.
    const name = next === "SAR" ? "ريال سعودي" : "جنيه مصري";
    if (!window.confirm(`هتغيّر عملة المحل إلى ${name}؟ الأسعار والمبالغ المسجّلة مش هتتحوّل — الرقم نفسه هيتقرأ بالعملة الجديدة، وتوقيت المحل هيتظبط على بلد العملة. اعمل ده بس لو العملة كانت غلط من الأول.`)) return;
    setCurrencyBusy(true);
    setCurrencyError("");
    setCurrencySaved("");
    try {
      await api(`/tenants/${tenantId}/currency`, { method: "PUT", body: { currency: next } });
      await api(`/tenants/${tenantId}/timezone`, {
        method: "PUT",
        body: { timezone: CURRENCY_TIMEZONES[next] || "Africa/Cairo" },
      });
      setCurrency(next);
      setCurrencySaved("✓ تم الحفظ");
    } catch (e) {
      setCurrencyError(e?.message || "تعذّر حفظ العملة — جرّب تاني.");
    } finally {
      setCurrencyBusy(false);
    }
  }

  async function addBranch() {
    const name = newBranchName.trim();
    if (!name || addingBranch) return;
    setAddingBranch(true);
    setBranchNotice("");
    try {
      if (s.values["organization.multi_branch"] !== true) {
        await s.saveKey("organization.multi_branch", true);
      }
      let workspaceId = branches[0]?.workspaceId || null;
      if (!workspaceId) {
        const res = await api("/hierarchy/workspaces");
        workspaceId = Array.isArray(res?.items) && res.items[0] ? res.items[0].id : null;
      }
      if (!workspaceId) throw new Error("لا توجد مساحة عمل لإضافة الفرع إليها.");
      await api(`/hierarchy/workspaces/${workspaceId}/locations`, {
        method: "POST",
        body: { name, code: newBranchCode.trim() || null },
      });
      setNewBranchName("");
      setNewBranchCode("");
      setBranches(await loadShopBranches());
      setBranchNotice(`اتضاف «${name}» — افتحه من القائمة عشان تظبط ساعات عمله`);
    } catch (e) {
      setBranchesError(e?.message || "تعذّر إضافة الفرع.");
    } finally {
      setAddingBranch(false);
    }
  }

  async function saveHours() {
    const errors = validateWeek(hoursWeek);
    if (errors.length) {
      setHoursError(errors.join(" "));
      setHoursSaved("");
      return;
    }
    setHoursSaving(true);
    setHoursError("");
    setHoursSaved("");
    try {
      await api("/ai/store-policies/hours", {
        method: "PUT",
        body: { content: formatHoursText(hoursWeek) },
      });
      setLegacyHours("");
      setHoursSaved("✓ تم الحفظ");
    } catch (e) {
      setHoursError(e?.message || "تعذّر حفظ ساعات العمل.");
    } finally {
      setHoursSaving(false);
    }
  }

  if (s.loading) {
    return (
      <RedesignPage title="المحل والفروع" sub="بيانات محلك وفروعك. أي تعديل هنا بيتحفظ فوراً وبيظهر في الفواتير والمحادثات.">
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  return (
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title="المحل والفروع"
      sub="بيانات محلك وفروعك. أي تعديل هنا بيتحفظ فوراً وبيظهر في الفواتير والمحادثات."
    >
      <V2Layout sections={[
        { id: "shop-profile", label: "بيانات المحل" },
        { id: "shop-hours", label: "ساعات العمل" },
        { id: "shop-branches", label: "الفروع" },
        { id: "shop-inventory", label: "المخزون والطلبات" },
        { id: "shop-purchasing", label: "المشتريات" },
        { id: "shop-catalog", label: "المنتجات" },
        { id: "shop-policies", label: "سياسات المحل" },
      ]}>
      <SavedLine saved={s.saved} error={s.error} />
      {missingProfile.length ? (
        <div role="status" className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-[13px] leading-relaxed text-amber-900">
          <p className="font-semibold">بيانات محلك لسه ناقصة: {missingProfile.join("، ")}.</p>
          <p>البيانات دي بتظهر للعملاء في الفاتورة والمحادثات — كمّلها من تحت عشان العميل يعرف يوصلك.</p>
        </div>
      ) : null}

      <DenseGroup title="بيانات المحل" desc="الاسم وبيانات التواصل والعملة ولون العلامة." id="shop-profile">
        <PairedFields>
          <LabeledField label="اسم المحل" htmlFor="shop-name">
            <input id="shop-name" value={s.values["business.trade_name"] ?? ""} placeholder={s.values["business.trade_name"] ? undefined : tenant?.name || undefined} onChange={(e) => s.setValue("business.trade_name", e.target.value)} onBlur={() => saveIfChanged("business.trade_name")} />
          </LabeledField>
          <LabeledField label="اسم النشاط في النظام" htmlFor="shop-tenant-name" hint="الاسم اللي بيظهر في حسابك ومبدّل المحلات — مختلف عن اسم المحل اللي العميل بيقراه في الفاتورة.">
            <input id="shop-tenant-name" value={tenantNameDraft ?? tenantName} onChange={(e) => setTenantNameDraft(e.target.value)} onBlur={() => void saveTenantName()} />
          </LabeledField>
          {tenantNameNotice ? <p role="status" className="text-[13px] font-semibold text-emerald-700 sm:col-span-2">{tenantNameNotice}</p> : null}
          <LabeledField label="رقم تليفون المحل" htmlFor="shop-phone" hint="بيظهر للعملاء في الفاتورة وواتساب.">
            <input id="shop-phone" inputMode="tel" dir="ltr" value={s.values["business.phone"] ?? ""} onChange={(e) => s.setValue("business.phone", e.target.value)} onBlur={() => saveIfChanged("business.phone")} />
          </LabeledField>
          <LabeledField label="البريد الإلكتروني" htmlFor="shop-email">
            <input id="shop-email" inputMode="email" dir="ltr" value={s.values["business.email"] ?? ""} onChange={(e) => s.setValue("business.email", e.target.value)} onBlur={() => saveIfChanged("business.email")} />
          </LabeledField>
          <LabeledField label="عنوان المحل" htmlFor="shop-address">
            <input id="shop-address" value={s.values["business.address.line1"] ?? ""} onChange={(e) => s.setValue("business.address.line1", e.target.value)} onBlur={() => saveIfChanged("business.address.line1")} />
          </LabeledField>
          <LabeledField label="المدينة" htmlFor="shop-city">
            <input id="shop-city" value={s.values["business.address.city"] ?? ""} onChange={(e) => s.setValue("business.address.city", e.target.value)} onBlur={() => saveIfChanged("business.address.city")} />
          </LabeledField>
          <LabeledField label="الرمز البريدي" htmlFor="shop-postal">
            <input id="shop-postal" inputMode="numeric" dir="ltr" value={s.values["business.address.postal_code"] ?? ""} onChange={(e) => s.setValue("business.address.postal_code", e.target.value)} onBlur={() => saveIfChanged("business.address.postal_code")} />
          </LabeledField>
          <LabeledField label="الموقع الإلكتروني" htmlFor="shop-website">
            <input id="shop-website" inputMode="url" dir="ltr" value={s.values["business.website"] ?? ""} onChange={(e) => s.setValue("business.website", e.target.value)} onBlur={() => saveIfChanged("business.website")} />
          </LabeledField>
          <LabeledField label="العملة: جنيه مصري / ريال سعودي" htmlFor="shop-currency" hint="اتحددت من بلد المحل اللي اخترته في البداية. تغييرها بيغيّر اسم العملة بس، مش بيحوّل الأسعار.">
            <select id="shop-currency" value={currency} onChange={(e) => void saveCurrency(e.target.value)}>
              <option value="EGP">جنيه مصري (ج.م)</option>
              <option value="SAR">ريال سعودي (ر.س)</option>
            </select>
          </LabeledField>
          <LabeledField label="لون العلامة التجارية" htmlFor="shop-brand-color" hint="لون محلك الأساسي — بيتلوّن بيه حسابك.">
            <span className="flex items-center gap-2">
              <input
                id="shop-brand-color"
                type="color"
                aria-label="لون العلامة التجارية"
                value={/^#[0-9a-fA-F]{6}$/.test(s.values["organization.brand_color"] || "") ? s.values["organization.brand_color"] : "#0b7a68"}
                onChange={(e) => s.setValue("organization.brand_color", e.target.value)}
                onBlur={() => saveIfChanged("organization.brand_color")}
                className="h-[38px] w-[54px] shrink-0 cursor-pointer rounded-lg border border-border bg-background p-1"
              />
              <input
                aria-label="لون العلامة التجارية (HEX)"
                dir="ltr"
                placeholder="#0b7a68"
                value={s.values["organization.brand_color"] ?? ""}
                onChange={(e) => s.setValue("organization.brand_color", e.target.value)}
                onBlur={() => saveIfChanged("organization.brand_color")}
                className="max-w-[130px]"
              />
            </span>
          </LabeledField>
          {currencyBusy ? <p className="text-[12.5px] text-muted-foreground sm:col-span-2">جارٍ حفظ العملة…</p> : null}
          {currencySaved ? <p role="status" className="text-[13px] font-semibold text-emerald-700 sm:col-span-2">{currencySaved}</p> : null}
          {currencyError ? <p role="alert" className="text-[13px] text-destructive sm:col-span-2">{currencyError}</p> : null}
        </PairedFields>
      </DenseGroup>

      <DenseGroup title="ساعات العمل" desc="مواعيد فتح وقفل المحل كل يوم." id="shop-hours">
        <p className="border-b border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          بتتستخدم في رسالة «خارج أوقات العمل» وملخص نهاية اليوم.
        </p>
        {legacyHours ? (
          <div className="border-b border-border px-4 py-3 text-[13px] leading-relaxed">
            <p className="font-semibold">ساعاتك المكتوبة قبل كده:</p>
            <p className="mt-1 whitespace-pre-wrap text-muted-foreground">{legacyHours}</p>
            <p className="mt-1 text-muted-foreground">
              حدّد المواعيد من تحت واضغط حفظ عشان تتحول لمواعيد منظمة — النص القديم هيفضل شغال لحد ما تحفظ.
            </p>
          </div>
        ) : null}
        <WeekHoursEditor week={hoursWeek} onChange={setHoursWeek} idPrefix="shop-hours" />
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <button
            type="button"
            onClick={() => void saveHours()}
            disabled={hoursSaving || !hoursLoaded}
            className="h-9 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
          >
            {hoursSaving ? "جارٍ الحفظ…" : "حفظ ساعات العمل"}
          </button>
          {hoursSaved ? (
            <span role="status" className="text-[13px] font-semibold text-emerald-700">{hoursSaved}</span>
          ) : null}
          {hoursError ? (
            <span role="alert" className="text-[13px] text-destructive">{hoursError}</span>
          ) : null}
        </div>
      </DenseGroup>

      <DenseGroup title="الفروع" desc="فروع المحل وحالة كل فرع." id="shop-branches">
        {branchesLoading ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">جارٍ تحميل الفروع…</p>
        ) : branches.length === 0 ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">لسه مفيش فروع — أضف أول فرع من تحت.</p>
        ) : (
          branches.map((b) => (
            <Link
              key={b.id}
              to={`/settings/shop/branches/${b.id}`}
              className="grid items-center gap-x-6 border-b border-border px-4 py-2 last:border-b-0 min-h-[48px] hover:bg-muted/40 sm:grid-cols-[minmax(180px,420px)_auto] sm:justify-start"
            >
              <span className="min-w-0">
                <span className="block text-[14px] font-medium leading-5">{b.name}</span>
                <span className="mt-0.5 block text-[12.5px] text-muted-foreground">
                  {b.code ? `${b.code} — ` : ""}
                  {b.is_active ? "شغال وبيبيع دلوقتي" : "متوقف"}
                </span>
              </span>
              <span aria-hidden="true" className="shrink-0 text-[16px] text-muted-foreground">
                ‹
              </span>
            </Link>
          ))
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2">
          <input
            value={newBranchName}
            onChange={(e) => setNewBranchName(e.target.value)}
            placeholder="اسم الفرع الجديد — مثلاً: فرع المعادي"
            className="h-[38px] w-[min(320px,100%)] min-w-[140px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <input
            value={newBranchCode}
            onChange={(e) => setNewBranchCode(e.target.value.toUpperCase())}
            placeholder="الكود (اختياري)"
            dir="ltr"
            className="h-[38px] w-[130px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <button
            type="button"
            id="shop-add-branch"
            onClick={() => void addBranch()}
            disabled={addingBranch || !newBranchName.trim()}
            className="h-10 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:opacity-40"
          >
            إضافة فرع
          </button>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          إضافة فرع = اسم وكود بس. باقي البيانات (الساعات) بتكملها من صفحة الفرع نفسه.
        </p>
        {branchNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-emerald-700">
            {branchNotice}
          </p>
        ) : null}
        {branchesError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {branchesError}
          </p>
        ) : null}
      </DenseGroup>

      <DenseGroup title="الفروع المتعددة" desc="تشغيل أكتر من فرع من نفس الحساب.">
        <RowToggle
          label="تشغيل الفروع المتعددة"
          helper="إضافة فرع تفعّلها تلقائياً لو كانت مقفولة."
          controlId="shop-multi-branch"
          checked={Boolean(s.values["organization.multi_branch"])}
          onChange={(v) => void s.saveKey("organization.multi_branch", v)}
        />
      </DenseGroup>

      <FoldedSection id="shop-inventory" title="المخزون والطلبات" sub="الحجز والراكد ومواعيد الخصم">
        <RegistryRows fields={INVENTORY_ORDERS} store={s} />
      </FoldedSection>
      <FoldedSection id="shop-purchasing" title="المشتريات" sub="الاعتماد والاستلام">
        <RegistryRows fields={PURCHASING} store={s} />
      </FoldedSection>
      <FoldedSection id="shop-catalog" title="المنتجات" sub="الرمز والمقاسات والمتغيرات">
        <RegistryRows fields={CATALOG_POLICY} store={s} />
      </FoldedSection>
      <FoldedSection id="shop-policies" title="سياسات المحل" sub="الضمان والإلغاء والشحن والطلب">
        <PolicyTextRow policyKey="warranty" label="ماذا نقول عن الضمان؟" helper="النص اللي بيجاوب بيه المساعد لما عميل يسأل عن الضمان." saveLabel="حفظ سياسة الضمان" />
        <PolicyTextRow policyKey="cancellation" label="ماذا نقول عن الإلغاء؟" helper="النص اللي بيجاوب بيه المساعد لما عميل يسأل عن إلغاء طلب." saveLabel="حفظ سياسة الإلغاء" />
        <PolicyTextRow policyKey="shipping" label="ماذا نقول عن الشحن والتوصيل؟" helper="النص اللي بيجاوب بيه المساعد لما عميل يسأل عن الشحن." saveLabel="حفظ سياسة الشحن" />
        <PolicyTextRow policyKey="ordering" label="ماذا نقول عن طريقة الطلب؟" helper="النص اللي بيجاوب بيه المساعد لما عميل يسأل إزاي يطلب." saveLabel="حفظ سياسة الطلب" />
        <p className="v2-note">
          مناطق الشحن وأسعاره لسه مش متاحة كإعدادات — الشحن بيتكتب في كل طلب لوحده دلوقتي،
          والنص اللي فوق هو اللي العميل بيقراه. ورفع الشعار لسه مش متاح، فمفيش شعار بيظهر في الفاتورة لحد ما يتوفر.
        </p>
      </FoldedSection>
      </V2Layout>
    </RedesignPage>
    </div>
  );
}

export default ShopSettings;
