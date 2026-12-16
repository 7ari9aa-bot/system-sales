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
import { useI18n, useT } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { activeTenant, activeTenantId } from "@/lib/activeTenant";
import { loadShopBranches, useBulkSettings } from "./redesignSettings";
import { WeekHoursEditor } from "./WeekHoursEditor";
import { defaultWeek, formatHoursText, parseHoursText, validateWeek } from "./workingHours";
import { CATALOG_POLICY, INVENTORY_ORDERS, PURCHASING, clusterDefaults, clusterKeys } from "./registryClusters";
import { FoldedSection, PolicyTextRow, RegistryRows, V2Layout } from "./V2Sections";
import { LabeledField, PairedFields } from "@/components/settings/redesign/SettingsPrimitives";
import { PendingApprovalsSection, SettingsHomeFolds, SetupChecklistLink } from "./SettingsHomeSections";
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
  ...clusterDefaults([...INVENTORY_ORDERS, ...PURCHASING, ...CATALOG_POLICY]),
};

const CURRENCY_TIMEZONES = { EGP: "Africa/Cairo", SAR: "Asia/Riyadh" };

export function ShopSettings() {
  const t = useT();
  const { lang } = useI18n();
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

  const [hoursWeek, setHoursWeek] = React.useState(defaultWeek);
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
      .catch((e) => alive && setBranchesError(e?.message || t("rd.shop.branchesLoadError")))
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
      .catch((e) => alive && setCurrencyError(e?.message || t("rd.shop.currencyLoadError")));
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
      .catch((e) => alive && setHoursError(e?.message || t("rd.shop.hoursLoadError", "تعذّر تحميل مواعيد العمل — لن نحفظ فوقها. حدّث الصفحة وحاول مرة أخرى.")));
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
      // provider's HTTP 404 to the merchant): one plain Arabic sentence.
      setHoursError(t("rd.shop.hoursSaveError", "تعذّر حفظ ساعات العمل — جرّب تاني."));
    } finally {
      setHoursSaving(false);
    }
  }

  if (s.loading) {
    return (
      <RedesignPage title={t("rd.shop.title")} sub={t("rd.shop.desc")}>
        <SettingsContentSkeleton />
      </RedesignPage>
    );
  }

  return (
    <div className="v2-page">
    <RedesignPage
      columns={false}
      title={t("rd.shop.title")}
      sub={t("rd.shop.desc")}
    >
      <V2Layout sections={[
        { id: "shop-profile", label: t("rd.shop.profile") },
        { id: "shop-hours", label: t("rd.shop.hours") },
        { id: "shop-branches", label: t("rd.shop.branches") },
        { id: "shop-inventory", label: t("rd.shop.inventoryOrders") },
        { id: "shop-purchasing", label: t("rd.shop.purchasing") },
        { id: "shop-catalog", label: t("rd.shop.catalog") },
        { id: "shop-policies", label: t("rd.shop.policies") },
        { id: "shop-history", label: t("rd.shop.history", "السجل") },
        { id: "shop-advanced", label: t("rd.shop.advanced", "متقدم") },
      ]}>
      <PendingApprovalsSection />
      <SetupChecklistLink />
      <SavedLine saved={s.saved} error={s.error} />
      {missingProfile.length ? (
        <div role="status" className="rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-[13px] leading-relaxed text-foreground">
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
          {tenantNameNotice ? <p role="status" className="text-[13px] font-semibold text-success sm:col-span-2">{tenantNameNotice}</p> : null}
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
          <LabeledField label={t("rd.shop.currency")} htmlFor="shop-currency" hint={t("rd.shop.currencyHint")}>
            <select id="shop-currency" value={currency} onChange={(e) => void saveCurrency(e.target.value)}>
              <option value="EGP">{t("rd.shop.currencyEgpOption")}</option>
              <option value="SAR">{t("rd.shop.currencySarOption")}</option>
            </select>
          </LabeledField>
          <p role="note" className="rounded-lg border border-warning/40 bg-warning/10 px-3 py-2 text-[12.5px] leading-relaxed text-foreground sm:col-span-2">{t("rd.shop.currencyHint")}</p>
          {currencyBusy ? <p className="text-[12.5px] text-muted-foreground sm:col-span-2">{t("rd.shop.currencySaving")}</p> : null}
          {currencySaved ? <p role="status" className="text-[13px] font-semibold text-success sm:col-span-2">{currencySaved}</p> : null}
          {currencyError ? <p role="alert" className="text-[13px] text-destructive sm:col-span-2">{currencyError}</p> : null}
        </PairedFields></fieldset>
      </DenseGroup>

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
            disabled={addingBranch || !newBranchName.trim()}
            className="h-10 rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100"
          >
            {t("rd.shop.branchAdd")}
          </button>
        </div>
        <p className="border-t border-border px-4 py-2 text-[12.5px] text-muted-foreground">
          {branches.length > 1
            ? t("rd.shop.multiBranchOnNote", "الفروع المتعددة يعملة لأن عندك أكتر من فرع — اقفلها بعد حذف الفروع الزيادة.")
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
          onChange={(v) => { if (!v && branches.length > 1) return; void s.saveKey("organization.multi_branch", v); }}
        />
      </DenseGroup>

      <FoldedSection id="shop-inventory" title={t("rd.shop.inventoryOrders")} sub={t("rd.shop.inventoryOrdersSub")}>
        <RegistryRows fields={INVENTORY_ORDERS} store={s} />
      </FoldedSection>
      <FoldedSection id="shop-purchasing" title={t("rd.shop.purchasing")} sub={t("rd.shop.purchasingSub")}>
        <RegistryRows fields={PURCHASING} store={s} />
      </FoldedSection>
      <FoldedSection id="shop-catalog" title={t("rd.shop.catalog")} sub={t("rd.shop.catalogSub")}>
        <RegistryRows fields={CATALOG_POLICY} store={s} />
      </FoldedSection>
      <FoldedSection id="shop-policies" title={t("rd.shop.policies")} sub={t("rd.shop.policiesSub")}>
        <PolicyTextRow policyKey="warranty" label={t("rd.shop.policyWarranty")} helper={t("rd.shop.policyWarrantyHint")} saveLabel={t("rd.shop.policyWarrantySave")} />
        <PolicyTextRow policyKey="cancellation" label={t("rd.shop.policyCancellation")} helper={t("rd.shop.policyCancellationHint")} saveLabel={t("rd.shop.policyCancellationSave")} />
        <PolicyTextRow policyKey="shipping" label={t("rd.shop.policyShipping")} helper={t("rd.shop.policyShippingHint")} saveLabel={t("rd.shop.policyShippingSave")} />
        <PolicyTextRow policyKey="ordering" label={t("rd.shop.policyOrdering")} helper={t("rd.shop.policyOrderingHint")} saveLabel={t("rd.shop.policyOrderingSave")} />
        <p className="v2-note">
          {t("rd.shop.shippingLogoNote")}
        </p>
      </FoldedSection>
      <SettingsHomeFolds />
      </V2Layout>
    </RedesignPage>
    </div>
  );
}

export default ShopSettings;
