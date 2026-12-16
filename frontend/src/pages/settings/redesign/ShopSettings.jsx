/**
 * ShopSettings — the shop function pages under /settings/shop.
 *
 * HAMED (2026-12-16): every function gets its own independent page, with
 * no crowding. The old single page carried profile + hours + branches +
 * inventory + purchasing + catalog + policies + approvals + history +
 * the full registry editor as folds. Now each is its own route and each
 * page loads only its own data:
 * - general    /settings/shop              بيانات المحل والعملة
 * - hours      /settings/shop/hours        ساعات العمل
 * - branches   /settings/shop/branches     الفروع (detail: branches/:id)
 * - inventory  /settings/shop/inventory    المخزون والطلبات
 * - purchasing /settings/shop/purchasing   المشتريات
 * - catalog    /settings/shop/catalog      المنتجات
 * - policies   /settings/shop/policies     سياسات المحل
 * - approvals  /settings/approvals    طلبات الاعتماد (owner)
 * - history    /settings/activity      سجل النشاط (owner)
 * - advanced   /settings/registry     جميع مفاتيح الإعدادات (owner)
 *
 * Every control writes through an endpoint that already exists:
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
 * / address fields.
 */
import { SettingsContentSkeleton } from "@/components/settings/redesign/SettingsPageSkeleton";
import React from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api } from "@/lib/api";
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { activeTenant, activeTenantId } from "@/lib/activeTenant";
import { useSettingsAccess } from "@/components/settings/SettingsAccessContext";
import { loadShopBranches, useBulkSettings } from "./redesignSettings";
import { WeekHoursEditor } from "./WeekHoursEditor";
import { defaultWeek, formatHoursText, parseHoursText, validateWeek } from "./workingHours";
import { CATALOG_POLICY, INVENTORY_ORDERS, PURCHASING, clusterDefaults, clusterKeys } from "./registryClusters";
import { PolicyTextRow, RegistryRows } from "./V2Sections";
import { LabeledField, PairedFields } from "@/components/settings/redesign/SettingsPrimitives";
import { SettingsFunctionNav } from "./SettingsFunctionNav";
import { SetupChecklistLink, ShopAdvancedPage, ShopApprovalsPage, ShopHistoryPage } from "./SettingsHomeSections";
import BackupTab from "@/cashier/components/settings/BackupTab";
import {
  DenseGroup,
  RedesignPage,
  RowToggle,
  SavedLine,
} from "./RedesignRows";

/** The shop function pages, in nav order. Owner-only pages are marked. */
export const SHOP_FUNCTION_PAGES = [
  { id: "general", to: "/settings/shop", labelKey: "rd.shop.nav.general" },
  { id: "hours", to: "/settings/shop/hours", labelKey: "rd.shop.hours" },
  { id: "branches", to: "/settings/shop/branches", labelKey: "rd.shop.branches" },
  { id: "inventory", to: "/settings/shop/inventory", labelKey: "rd.shop.inventoryOrders" },
  { id: "purchasing", to: "/settings/shop/purchasing", labelKey: "rd.shop.purchasing" },
  { id: "catalog", to: "/settings/shop/catalog", labelKey: "rd.shop.catalog" },
  { id: "policies", to: "/settings/shop/policies", labelKey: "rd.shop.policies" },
  { id: "approvals", to: "/settings/approvals", labelKey: "rd.shop.approvals", ownerOnly: true },
  { id: "history", to: "/settings/activity", labelKey: "rd.shop.history", ownerOnly: true },
  { id: "advanced", to: "/settings/registry", labelKey: "rd.shop.advanced", ownerOnly: true },
  { id: "backup", to: "/settings/shop/backup", labelKey: "rd.shop.backup", ownerOnly: true },
];

const PROFILE_KEYS = [
  "business.trade_name",
  "business.phone",
  "business.email",
  "business.website",
  "business.address.line1",
  "business.address.city",
  "business.address.postal_code",
];
const PROFILE_DEFAULTS = Object.fromEntries(PROFILE_KEYS.map((k) => [k, ""]));

const CURRENCY_TIMEZONES = { EGP: "Africa/Cairo", SAR: "Asia/Riyadh" };

function ShopPageShell({ page, title, sub, children }) {
  const { access } = useSettingsAccess();
  // Unknown access is not a refusal (server 403s decide): hiding the
  // owner doors then would strand the owner on a failed /roles/me read.
  const isOwner = !access || access.roleCode === "owner";
  const items = SHOP_FUNCTION_PAGES.filter((item) => !item.ownerOnly || isOwner);
  return (
    <div className="v2-page">
      <RedesignPage columns={false} title={title} sub={sub}>
        <SettingsFunctionNav
          items={items}
          current={page}
          labelKey="rd.shop.nav.label"
        />
        {children}
      </RedesignPage>
    </div>
  );
}

// عام — بيانات المحل والعملة فقط.
function ShopGeneralPage() {
  const t = useT();
  const { user } = useAuth();
  const tenantId = activeTenantId(user);
  const tenant = activeTenant(user);
  const s = useBulkSettings(PROFILE_KEYS, PROFILE_DEFAULTS);

  const [tenantNameDraft, setTenantNameDraft] = React.useState(null);
  const [tenantNameNotice, setTenantNameNotice] = React.useState("");
  const [currency, setCurrency] = React.useState("EGP");
  const [currencyBusy, setCurrencyBusy] = React.useState(false);
  const [currencyError, setCurrencyError] = React.useState("");
  const [currencySaved, setCurrencySaved] = React.useState("");
  const seededName = React.useRef(false);

  React.useEffect(() => {
    if (!tenantId) return undefined;
    let alive = true;
    Promise.all([api(`/tenants/${tenantId}/currency`), api(`/tenants/${tenantId}/timezone`)])
      .then(([cur]) => {
        if (!alive) return;
        if (cur?.currency) setCurrency(cur.currency);
      })
      .catch((e) => alive && setCurrencyError(e?.message || t("rd.shop.currencyLoadError")));
    return () => {
      alive = false;
    };
  }, [tenantId]);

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
    [t("rd.shop.name"), s.values["business.trade_name"] || tenantName],
    [t("rd.shop.phone"), s.values["business.phone"]],
    [t("rd.shop.address"), s.values["business.address.line1"]],
    [t("rd.shop.city"), s.values["business.address.city"]],
    [t("rd.shop.email"), s.values["business.email"]],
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
      setTenantNameNotice(t("rd.shop.tenantNameSaved"));
    } catch (e) {
      setTenantNameNotice(e?.message || t("rd.shop.tenantNameSaveError"));
    }
  }

  async function saveCurrency(next) {
    if (!tenantId || currencyBusy || next === currency) return;
    // Changing the currency relabels every price; it does NOT convert
    // amounts (a 500 EGP dress stays "500", now in riyals) and it also
    // moves the shop timezone. That must be said before, not discovered.
    const name = next === "SAR" ? t("rd.shop.currencySar") : t("rd.shop.currencyEgp");
    if (!window.confirm(t("rd.shop.currencyConfirm", { name }))) return;
    setCurrencyBusy(true);
    setCurrencyError("");
    setCurrencySaved("");
    try {
      await api(`/tenants/${tenantId}/currency`, { method: "PUT", body: { currency: next } });
      // Currency landed: reflect it even if the timezone write then fails,
      // so the select never shows the old currency over new prices.
      setCurrency(next);
      await api(`/tenants/${tenantId}/timezone`, {
        method: "PUT",
        body: { timezone: CURRENCY_TIMEZONES[next] || "Africa/Cairo" },
      });
      setCurrencySaved(t("rd.shop.savedCheck"));
    } catch (e) {
      setCurrencyError(e?.message || t("rd.shop.currencySaveError"));
    } finally {
      setCurrencyBusy(false);
    }
  }

  return (
    <ShopPageShell page="general" title={t("rd.shop.title")} sub={t("rd.shop.generalDesc", "بيانات المحل الأساسية والعملة. تُحفظ التعديلات فورًا وتظهر في الفواتير والمحادثات.")}>
      {s.loading ? <SettingsContentSkeleton /> : (
        <>
          <SavedLine saved={s.saved} error={s.error} />
          {missingProfile.length ? (
            <div role="status" className="rounded-xl border border-[color-mix(in_srgb,var(--st-warning)_45%,var(--st-surface))] bg-[var(--st-warning-soft)] px-4 py-3 text-[13px] leading-relaxed text-[var(--st-warning)]">
              <p className="font-semibold">{t("rd.shop.missingProfileTitle", { fields: missingProfile.join(t("rd.common.listSep")) })}</p>
              <p>{t("rd.shop.missingProfileBody")}</p>
            </div>
          ) : null}
          <DenseGroup title={t("rd.shop.profile")} desc={t("rd.shop.profileDesc")} id="shop-profile">
            <fieldset disabled={!s.loaded} className="min-w-0 border-0 p-0 m-0"><PairedFields>
              <LabeledField label={t("rd.shop.name")} htmlFor="shop-name">
                <input id="shop-name" value={s.values["business.trade_name"] ?? ""} placeholder={s.values["business.trade_name"] ? undefined : tenant?.name || undefined} onChange={(e) => s.setValue("business.trade_name", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.trade_name")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.tenantName")} htmlFor="shop-tenant-name" hint={t("rd.shop.tenantNameHint")}>
                <input id="shop-tenant-name" value={tenantNameDraft ?? tenantName} onChange={(e) => setTenantNameDraft(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => void saveTenantName()} />
              </LabeledField>
              {tenantNameNotice ? <p role="status" className="text-[13px] font-semibold text-[var(--st-success)] sm:col-span-2">{tenantNameNotice}</p> : null}
              <LabeledField label={t("rd.shop.phone")} htmlFor="shop-phone" hint={t("rd.shop.phoneHint")}>
                <input id="shop-phone" placeholder={t("rd.shop.phonePlaceholder")} type="tel" autoComplete="tel" inputMode="tel" dir="ltr" value={s.values["business.phone"] ?? ""} onChange={(e) => s.setValue("business.phone", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.phone")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.email")} htmlFor="shop-email">
                <input id="shop-email" placeholder={t("rd.shop.emailPlaceholder")} type="email" autoComplete="email" inputMode="email" dir="ltr" value={s.values["business.email"] ?? ""} onChange={(e) => s.setValue("business.email", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.email")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.address")} htmlFor="shop-address">
                <input id="shop-address" placeholder={t("rd.shop.addressPlaceholder")} autoComplete="street-address" value={s.values["business.address.line1"] ?? ""} onChange={(e) => s.setValue("business.address.line1", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.address.line1")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.city")} htmlFor="shop-city">
                <input id="shop-city" placeholder={t("rd.shop.cityPlaceholder")} autoComplete="address-level2" value={s.values["business.address.city"] ?? ""} onChange={(e) => s.setValue("business.address.city", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.address.city")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.postal")} htmlFor="shop-postal">
                <input id="shop-postal" placeholder={t("rd.shop.postalPlaceholder")} autoComplete="postal-code" inputMode="numeric" dir="ltr" value={s.values["business.address.postal_code"] ?? ""} onChange={(e) => s.setValue("business.address.postal_code", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.address.postal_code")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.website")} htmlFor="shop-website">
                <input id="shop-website" placeholder={t("rd.shop.websitePlaceholder")} type="url" autoComplete="url" inputMode="url" dir="ltr" value={s.values["business.website"] ?? ""} onChange={(e) => s.setValue("business.website", e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={() => saveIfChanged("business.website")} />
              </LabeledField>
              <LabeledField label={t("rd.shop.currency")} htmlFor="shop-currency">
                <select id="shop-currency" value={currency} onChange={(e) => void saveCurrency(e.target.value)}>
                  <option value="EGP">{t("rd.shop.currencyEgpOption")}</option>
                  <option value="SAR">{t("rd.shop.currencySarOption")}</option>
                </select>
              </LabeledField>
              <p role="note" className="rounded-lg border border-[color-mix(in_srgb,var(--st-warning)_45%,var(--st-surface))] bg-[var(--st-warning-soft)] px-3 py-2 text-[12.5px] leading-relaxed text-[var(--st-warning)] sm:col-span-2">{t("rd.shop.currencyHint")}</p>
              {currencyBusy ? <p className="text-[12.5px] text-muted-foreground sm:col-span-2">{t("rd.shop.currencySaving")}</p> : null}
              {currencySaved ? <p role="status" className="text-[13px] font-semibold text-[var(--st-success)] sm:col-span-2">{currencySaved}</p> : null}
              {currencyError ? <p role="alert" className="text-[13px] text-destructive sm:col-span-2">{currencyError}</p> : null}
            </PairedFields></fieldset>
          </DenseGroup>
          <SetupChecklistLink />
        </>
      )}
    </ShopPageShell>
  );
}

// ساعات العمل — صفحة مستقلة.
function ShopHoursPage() {
  const t = useT();
  const { lang } = useI18n();
  const [hoursWeek, setHoursWeek] = React.useState(defaultWeek);
  const [legacyHours, setLegacyHours] = React.useState("");
  const [hoursSaved, setHoursSaved] = React.useState("");
  const [hoursSaving, setHoursSaving] = React.useState(false);
  const [hoursError, setHoursError] = React.useState("");
  const [hoursLoaded, setHoursLoaded] = React.useState(false);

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
      .catch((e) => alive && setHoursError(e?.message || t("rd.shop.hoursLoadError", "تعذّر تحميل ساعات العمل — لن نحفظ فوقها. حدّث الصفحة وحاول مرة أخرى.")));
    return () => {
      alive = false;
    };
  }, []);

  async function saveHours() {
    if (Object.values(hoursWeek).every((d) => d.closed) &&
        !window.confirm(t("rd.shop.hoursAllClosedConfirm", "كل الأيام مغلقة — سيظهر المتجر مغلقًا طوال الأسبوع. هل تحفظ هكذا؟"))) return;
    const errors = validateWeek(hoursWeek, lang);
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
      setHoursSaved(t("rd.shop.savedCheck"));
    } catch {
      // Never the raw provider/API message (it once showed an embedding
      // provider's HTTP 404 to the merchant): one plain formal sentence.
      setHoursError(t("rd.shop.hoursSaveError", "تعذّر حفظ ساعات العمل — حاول مرة أخرى."));
    } finally {
      setHoursSaving(false);
    }
  }

  return (
    <ShopPageShell page="hours" title={t("rd.shop.hours")} sub={t("rd.shop.hoursDesc")}>
      <DenseGroup title={t("rd.shop.hours")} desc={t("rd.shop.hoursDesc")} id="shop-hours">
        <p className="border-b border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {t("rd.shop.hoursUse")}
        </p>
        {legacyHours ? (
          <div className="border-b border-border px-4 py-3 text-[13px] leading-relaxed">
            <p className="font-semibold">{t("rd.shop.legacyHoursTitle")}</p>
            <p className="mt-1 whitespace-pre-wrap text-muted-foreground">{legacyHours}</p>
            <p className="mt-1 text-muted-foreground">
              {t("rd.shop.legacyHoursBody")}
            </p>
          </div>
        ) : null}
        {hoursLoaded ? <WeekHoursEditor week={hoursWeek} onChange={setHoursWeek} idPrefix="shop-hours" /> : <SettingsContentSkeleton rows={3} />}
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <button
            type="button"
            onClick={() => void saveHours()}
            disabled={hoursSaving || !hoursLoaded}
            className="h-9 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100"
          >
            {hoursSaving ? t("rd.shop.saving") : t("rd.shop.hoursSave")}
          </button>
          {hoursSaved ? (
            <span role="status" className="text-[13px] font-semibold text-success">{hoursSaved}</span>
          ) : null}
          {hoursError ? (
            <span role="alert" className="text-[13px] text-destructive">{hoursError}</span>
          ) : null}
        </div>
      </DenseGroup>
    </ShopPageShell>
  );
}

// الفروع — القائمة والإضافة وتفعيل الفروع المتعددة في صفحة واحدة.
function ShopBranchesPage() {
  const t = useT();
  const { lang } = useI18n();
  const s = useBulkSettings(["organization.multi_branch"], { "organization.multi_branch": false });
  const [branches, setBranches] = React.useState([]);
  const [branchesLoading, setBranchesLoading] = React.useState(true);
  const [branchesError, setBranchesError] = React.useState("");
  const [newBranchName, setNewBranchName] = React.useState("");
  const [newBranchCode, setNewBranchCode] = React.useState("");
  const [addingBranch, setAddingBranch] = React.useState(false);
  const [branchNotice, setBranchNotice] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    loadShopBranches()
      .then((rows) => alive && setBranches(rows))
      .catch((e) => alive && setBranchesError(e?.message || t("rd.shop.branchesLoadError")))
      .finally(() => alive && setBranchesLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  async function addBranch() {
    const name = newBranchName.trim();
    if (!name || addingBranch) return;
    setAddingBranch(true);
    setBranchNotice("");
    try {
      if (s.values["organization.multi_branch"] !== true) {
        const saved = await s.saveKey("organization.multi_branch", true);
        if (!saved) throw new Error(t("rd.shop.branchAddError"));
      }
      let workspaceId = branches[0]?.workspaceId || null;
      if (!workspaceId) {
        const res = await api("/hierarchy/workspaces");
        workspaceId = Array.isArray(res?.items) && res.items[0] ? res.items[0].id : null;
      }
      if (!workspaceId) throw new Error(t("rd.shop.noWorkspaceForBranch"));
      await api(`/hierarchy/workspaces/${workspaceId}/locations`, {
        method: "POST",
        body: { name, code: newBranchCode.trim() || null },
      });
      setNewBranchName("");
      setNewBranchCode("");
      setBranches(await loadShopBranches());
      setBranchNotice(t("rd.shop.branchAdded", { name }));
    } catch (e) {
      setBranchesError(e?.message || t("rd.shop.branchAddError"));
    } finally {
      setAddingBranch(false);
    }
  }

  return (
    <ShopPageShell page="branches" title={t("rd.shop.branches")} sub={t("rd.shop.branchesDesc")}>
      <SavedLine saved={s.saved} error={s.error} />
      <DenseGroup title={t("rd.shop.branches")} desc={t("rd.shop.branchesDesc")} id="shop-branches">
        {branchesLoading ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">{t("rd.shop.branchesLoading")}</p>
        ) : branches.length === 0 ? (
          <p className="px-4 py-2 text-[13px] text-muted-foreground">{t("rd.shop.branchesEmpty")}</p>
        ) : (
          branches.map((b) => (
            <Link
              key={b.id}
              to={`/settings/shop/branches/${b.id}`}
              className="rs-dense-row"
            >
              <span className="min-w-0">
                <span className="block text-[14px] font-medium leading-5">{b.name}</span>
                <span className="mt-0.5 block text-[12.5px] text-muted-foreground">
                  {b.code ? `${b.code} — ` : ""}
                  {b.is_active ? t("rd.shop.branchActive") : t("rd.shop.branchInactive")}
                </span>
              </span>
              <span aria-hidden="true" className="shrink-0 text-[16px] text-muted-foreground">
                {lang === "ar" ? "‹" : "›"}
              </span>
            </Link>
          ))
        )}
        <div className="flex flex-wrap items-center gap-2 px-4 py-2">
          <input
            value={newBranchName}
            onChange={(e) => setNewBranchName(e.target.value)}
            aria-label={t("rd.shop.newBranchPlaceholder")}
            placeholder={t("rd.shop.newBranchPlaceholder")}
            className="h-[38px] w-[min(320px,100%)] min-w-[140px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <input
            value={newBranchCode}
            onChange={(e) => setNewBranchCode(e.target.value.toUpperCase())}
            aria-label={t("rd.shop.branchCodePlaceholder")}
            placeholder={t("rd.shop.branchCodePlaceholder")}
            dir="ltr"
            className="h-[38px] w-[130px] rounded-lg border border-border bg-background px-3 text-[14px]"
          />
          <button
            type="button"
            id="shop-add-branch"
            onClick={() => void addBranch()}
            disabled={addingBranch || !newBranchName.trim() || !s.loaded}
            className="h-10 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100"
          >
            {t("rd.shop.branchAdd")}
          </button>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {branches.length > 1
            ? t("rd.shop.multiBranchOnNote", "الفروع المتعددة مفعّلة لأن لديك أكثر من فرع — عطّلها بعد حذف الفروع الزائدة.")
            : t("rd.shop.branchAddNote")}
        </p>
        {branchNotice ? (
          <p role="status" className="px-4 py-2 text-[13px] font-semibold text-success">
            {branchNotice}
          </p>
        ) : null}
        {branchesError ? (
          <p role="alert" className="px-4 py-2 text-[13px] text-destructive">
            {branchesError}
          </p>
        ) : null}
      </DenseGroup>

      <DenseGroup title={t("rd.shop.multiBranch")} desc={t("rd.shop.multiBranchDesc")}>
        <RowToggle
          label={t("rd.shop.multiBranchToggle")}
          helper={t("rd.shop.multiBranchHint")}
          controlId="shop-multi-branch"
          checked={Boolean(s.values["organization.multi_branch"]) || branches.length > 1}
          disabled={!s.loaded}
          onChange={(v) => { if (!v && branches.length > 1) return; void s.saveKey("organization.multi_branch", v); }}
        />
      </DenseGroup>
    </ShopPageShell>
  );
}

/** One registry cluster, alone on its own page (inventory/purchasing/catalog). */
function ShopClusterPage({ page, fields, titleKey, subKey, groupId }) {
  const t = useT();
  const s = useBulkSettings(clusterKeys(fields), clusterDefaults(fields));
  return (
    <ShopPageShell page={page} title={t(titleKey)} sub={t(subKey)}>
      {s.loading ? <SettingsContentSkeleton /> : (
        <>
          <SavedLine saved={s.saved} error={s.error} />
          <DenseGroup title={t(titleKey)} desc={t(subKey)} id={groupId}>
            <RegistryRows fields={fields} store={s} />
          </DenseGroup>
        </>
      )}
    </ShopPageShell>
  );
}

// سياسات المحل — النصوص التي يجيب بها المساعد، في صفحة مستقلة.
function ShopPoliciesPage() {
  const t = useT();
  return (
    <ShopPageShell page="policies" title={t("rd.shop.policies")} sub={t("rd.shop.policiesSub")}>
      <DenseGroup title={t("rd.shop.policies")} desc={t("rd.shop.policiesSub")} id="shop-policies">
        <PolicyTextRow policyKey="warranty" label={t("rd.shop.policyWarranty")} helper={t("rd.shop.policyWarrantyHint")} saveLabel={t("rd.shop.policyWarrantySave")} />
        <PolicyTextRow policyKey="cancellation" label={t("rd.shop.policyCancellation")} helper={t("rd.shop.policyCancellationHint")} saveLabel={t("rd.shop.policyCancellationSave")} />
        <PolicyTextRow policyKey="shipping" label={t("rd.shop.policyShipping")} helper={t("rd.shop.policyShippingHint")} saveLabel={t("rd.shop.policyShippingSave")} />
        <PolicyTextRow policyKey="ordering" label={t("rd.shop.policyOrdering")} helper={t("rd.shop.policyOrderingHint")} saveLabel={t("rd.shop.policyOrderingSave")} />
        <p className="v2-note">
          {t("rd.shop.shippingLogoNote")}
        </p>
      </DenseGroup>
    </ShopPageShell>
  );
}

function ShopApprovalsShellPage() {
  const t = useT();
  return (
    <ShopPageShell page="approvals" title={t("rd.shop.approvals", "طلبات الاعتماد")} sub={t("rd.shop.approvalsDesc", "تغييرات حساسة لا تُنفَّذ إلا بعد اعتمادك.")}>
      <ShopApprovalsPage />
    </ShopPageShell>
  );
}

function ShopHistoryShellPage() {
  const t = useT();
  return (
    <ShopPageShell page="history" title={t("rd.shop.history", "سجل النشاط")} sub={t("rd.shop.historySub", "من غيّر ماذا في الإعدادات، ومتى.")}>
      <ShopHistoryPage />
    </ShopPageShell>
  );
}

function ShopBackupShellPage() {
  const t = useT();
  return (
    <ShopPageShell page="backup" title={t("rd.shop.backup", "تصدير بيانات المحل")} sub={t("rd.shop.backupSub", "ملف واحد ببيانات المحل الحالية للاحتفاظ بنسخة من سجلاتك.")}>
      <BackupTab />
    </ShopPageShell>
  );
}

function ShopAdvancedShellPage() {
  const t = useT();
  return (
    <ShopPageShell page="advanced" title={t("rd.shop.advanced", "جميع مفاتيح الإعدادات")} sub={t("rd.shop.advancedSub", "كل مفاتيح الإعدادات بنطاقها: للمحل أو لفرع أو لمخزن.")}>
      <ShopAdvancedPage />
    </ShopPageShell>
  );
}

const SHOP_PAGES = {
  general: ShopGeneralPage,
  hours: ShopHoursPage,
  branches: ShopBranchesPage,
  inventory: () => (
    <ShopClusterPage page="inventory" fields={INVENTORY_ORDERS} titleKey="rd.shop.inventoryOrders" subKey="rd.shop.inventoryOrdersSub" groupId="shop-inventory" />
  ),
  purchasing: () => (
    <ShopClusterPage page="purchasing" fields={PURCHASING} titleKey="rd.shop.purchasing" subKey="rd.shop.purchasingSub" groupId="shop-purchasing" />
  ),
  catalog: () => (
    <ShopClusterPage page="catalog" fields={CATALOG_POLICY} titleKey="rd.shop.catalog" subKey="rd.shop.catalogSub" groupId="shop-catalog" />
  ),
  policies: ShopPoliciesPage,
  approvals: ShopApprovalsShellPage,
  history: ShopHistoryShellPage,
  advanced: ShopAdvancedShellPage,
  backup: ShopBackupShellPage,
};

/** Old folded-section anchors (/settings/shop#shop-history) land on the
 * function page that owns the section now. */
const SHOP_HASH_PAGES = {
  "#shop-hours": "hours",
  "#shop-branches": "branches",
  "#shop-inventory": "inventory",
  "#shop-purchasing": "purchasing",
  "#shop-catalog": "catalog",
  "#shop-policies": "policies",
  "#shop-approvals": "approvals",
  "#shop-history": "history",
  "#shop-advanced": "advanced",
};

export function ShopSettings({ page = "general" }) {
  const { hash } = useLocation();
  const navigate = useNavigate();
  const hashPage = SHOP_HASH_PAGES[hash];
  React.useEffect(() => {
    if (hashPage && hashPage !== page) {
      const target = SHOP_FUNCTION_PAGES.find((item) => item.id === hashPage);
      if (target) navigate(target.to, { replace: true });
    }
  }, [hashPage, page, navigate]);
  const Page = SHOP_PAGES[page] || ShopGeneralPage;
  return <Page />;
}

export default ShopSettings;
