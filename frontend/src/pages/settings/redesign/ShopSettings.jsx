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
import React from "react";
import { Link } from "react-router-dom";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/AuthContext";
import { activeTenant, activeTenantId } from "@/lib/activeTenant";
import { loadShopBranches, useBulkSettings } from "./redesignSettings";
import { WeekHoursEditor } from "./WeekHoursEditor";
import { blankWeek, formatHoursText, parseHoursText, validateWeek } from "./workingHours";
import {
  DenseGroup,
  RedesignPage,
  RowSelect,
  RowText,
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
};

const CURRENCY_TIMEZONES = { EGP: "Africa/Cairo", SAR: "Asia/Riyadh" };

export function ShopSettings() {
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  const tenant = activeTenant(user);
  const s = useBulkSettings(SHOP_KEYS, SHOP_DEFAULTS);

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
        <p className="py-6 text-[13px] text-muted-foreground">جارٍ التحميل…</p>
      </RedesignPage>
    );
  }

  return (
    <RedesignPage
      title="المحل والفروع"
      sub="بيانات محلك وفروعك. أي تعديل هنا بيتحفظ فوراً وبيظهر في الفواتير والمحادثات."
    >
      <SavedLine saved={s.saved} error={s.error} />
      {missingProfile.length ? (
        <div role="status" className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-[13px] leading-relaxed text-amber-900">
          <p className="font-semibold">بيانات محلك لسه ناقصة: {missingProfile.join("، ")}.</p>
          <p>البيانات دي بتظهر للعملاء في الفاتورة والمحادثات — كمّلها من تحت عشان العميل يعرف يوصلك.</p>
        </div>
      ) : null}

      <DenseGroup title="بيانات المحل">
        <RowText
          label="اسم المحل"
          controlId="shop-name"
          value={s.values["business.trade_name"]}
          placeholder={s.values["business.trade_name"] ? undefined : tenant?.name || undefined}
          onChange={(v) => s.setValue("business.trade_name", v)}
          onBlur={() => saveIfChanged("business.trade_name")}
        />
        <RowText
          label="رقم تليفون المحل"
          helper="بيظهر للعملاء في الفاتورة وواتساب."
          controlId="shop-phone"
          inputMode="tel"
          dir="ltr"
          value={s.values["business.phone"]}
          onChange={(v) => s.setValue("business.phone", v)}
          onBlur={() => saveIfChanged("business.phone")}
        />
        <RowText
          label="عنوان المحل"
          controlId="shop-address"
          value={s.values["business.address.line1"]}
          onChange={(v) => s.setValue("business.address.line1", v)}
          onBlur={() => saveIfChanged("business.address.line1")}
        />
        <RowText
          label="المدينة"
          controlId="shop-city"
          value={s.values["business.address.city"]}
          onChange={(v) => s.setValue("business.address.city", v)}
          onBlur={() => saveIfChanged("business.address.city")}
        />
        <RowText
          label="الرمز البريدي"
          controlId="shop-postal"
          inputMode="numeric"
          dir="ltr"
          value={s.values["business.address.postal_code"]}
          onChange={(v) => s.setValue("business.address.postal_code", v)}
          onBlur={() => saveIfChanged("business.address.postal_code")}
        />
        <RowText
          label="البريد الإلكتروني"
          controlId="shop-email"
          inputMode="email"
          dir="ltr"
          value={s.values["business.email"]}
          onChange={(v) => s.setValue("business.email", v)}
          onBlur={() => saveIfChanged("business.email")}
        />
        <RowText
          label="الموقع الإلكتروني"
          controlId="shop-website"
          inputMode="url"
          dir="ltr"
          value={s.values["business.website"]}
          onChange={(v) => s.setValue("business.website", v)}
          onBlur={() => saveIfChanged("business.website")}
        />
        <RowSelect
          label="العملة: جنيه مصري / ريال سعودي"
          helper="اتحددت من بلد المحل اللي اخترته في البداية. تغييرها بيغيّر اسم العملة بس، مش بيحوّل الأسعار."
          controlId="shop-currency"
          value={currency}
          onChange={(v) => void saveCurrency(v)}
          options={[
            { value: "EGP", label: "جنيه مصري (ج.م)" },
            { value: "SAR", label: "ريال سعودي (ر.س)" },
          ]}
        />
        {currencyBusy ? <p className="px-4 py-2 text-[12.5px] text-muted-foreground">جارٍ حفظ العملة…</p> : null}
        {currencySaved ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-emerald-700">
            {currencySaved}
          </p>
        ) : null}
        {currencyError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {currencyError}
          </p>
        ) : null}
      </DenseGroup>

      <DenseGroup title="ساعات العمل" id="shop-hours">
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

      <DenseGroup title="الفروع" id="shop-branches">
        {branchesLoading ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">جارٍ تحميل الفروع…</p>
        ) : branches.length === 0 ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">لسه مفيش فروع — أضف أول فرع من تحت.</p>
        ) : (
          branches.map((b) => (
            <Link
              key={b.id}
              to={`/settings/shop/branches/${b.id}`}
              className="flex items-center gap-x-4 border-b border-border px-4 py-2 last:border-b-0 min-h-[48px] hover:bg-muted/40"
            >
              <span className="min-w-0 flex-1">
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
            className="h-10 min-w-[140px] flex-1 rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <input
            value={newBranchCode}
            onChange={(e) => setNewBranchCode(e.target.value.toUpperCase())}
            placeholder="الكود (اختياري)"
            dir="ltr"
            className="h-10 w-[130px] rounded-lg border border-border bg-background px-3 text-[14px]"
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

      <DenseGroup title="الفروع المتعددة">
        <RowToggle
          label="تشغيل الفروع المتعددة"
          helper="إضافة فرع تفعّلها تلقائياً لو كانت مقفولة."
          controlId="shop-multi-branch"
          checked={Boolean(s.values["organization.multi_branch"])}
          onChange={(v) => void s.saveKey("organization.multi_branch", v)}
        />
      </DenseGroup>
    </RedesignPage>
  );
}

export default ShopSettings;
