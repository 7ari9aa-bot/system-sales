/**
 * Advanced — e-invoicing (الفاتورة الإلكترونية).
 *
 * ONE home for e-invoicing: connection status + one-step connect
 * (einvoice.eta_enabled) + VAT-registered toggle (business_profiles
 * vat_status via PUT /taxation/profile) + the six invoice-default keys +
 * einvoice.warn_hours_before_deadline, moved here from the receipts queue.
 * The receipts queue itself stays at /settings/einvoice/receipts, unlisted
 * in the new nav, linked below as «قائمة الإيصالات» (an operations link,
 * not a setting). Tax treatment lives on W2's receipt page, not here.
 *
 * The enum option labels come from the authority's own code table
 * (einvoice/providers/eta/codes.py) — Cash/Visa/… and From-company/… —
 * not guessed.
 */
import React from "react";
import { Link } from "react-router-dom";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell, { SettingRow } from "@/components/settings/SettingsShell";
import { SettingsTextInput } from "@/components/settings/ui";
import { Notice } from "@/components/ds";
import "@/components/ds/ds.css";
import { Switch } from "@/components/ui/switch";
import { ToggleStateWord } from "@/components/settings/redesign/SettingsRow";
import EtaConnectionPanel from "@/components/settings/EtaConnectionPanel";
import EtaIdentityPanel from "@/components/settings/EtaIdentityPanel";
import EtaReceiptsPanel from "@/components/settings/EtaReceiptsPanel";
import { SectionRail } from "@/components/settings/redesign/SettingsPrimitives";
import SettingsSubNav from "@/components/settings/redesign/SettingsSubNav";
import { useRegistryAutosave } from "./useRegistryAutosave";

const EINVOICE_KEYS = [
  "einvoice.eta_enabled",
  "einvoice.prices_include_vat",
  "einvoice.vat_category",
  "einvoice.default_payment_method",
  "einvoice.split_payment_rule",
  "einvoice.unit_code",
  "einvoice.delivery_mode",
  "einvoice.warn_hours_before_deadline",
  "einvoice.settings_confirmed",
];

export const PAYMENT_METHOD_OPTIONS = Object.freeze([
  { value: "C", labelAr: "نقدًا", labelEn: "Cash" },
  { value: "V", labelAr: "فيزا / بطاقة", labelEn: "Visa / card" },
  { value: "CC", labelAr: "نقدًا مع مقاول", labelEn: "Cash with contractor" },
  { value: "VC", labelAr: "فيزا مع مقاول", labelEn: "Visa with contractor" },
  { value: "VO", labelAr: "قسيمة", labelEn: "Voucher" },
  { value: "PR", labelAr: "عرض ترويجي", labelEn: "Promotion" },
  { value: "GC", labelAr: "بطاقة هدية", labelEn: "Gift card" },
  { value: "P", labelAr: "نقاط", labelEn: "Points" },
  { value: "O", labelAr: "أخرى", labelEn: "Other" },
]);

export const DELIVERY_MODE_OPTIONS = Object.freeze([
  { value: "FC", labelAr: "من المتجر", labelEn: "From the shop" },
  { value: "TO", labelAr: "توصيل من طرف آخر", labelEn: "Transport by others" },
  { value: "TC", labelAr: "توصيل من المتجر", labelEn: "Transport by the shop" },
]);

export const VAT_CATEGORY_OPTIONS = Object.freeze([
  { value: "taxable", labelAr: "خاضعة للضريبة", labelEn: "Taxable" },
  { value: "exempt", labelAr: "معفاة", labelEn: "Exempt" },
  { value: "non_taxable", labelAr: "غير خاضعة", labelEn: "Non-taxable" },
]);

/** Owner words for the authority unit codes; the code itself never shows. */
export const UNIT_CODE_OPTIONS = Object.freeze([
  { value: "EA", labelKey: "rd.einvoice.unitCode.each" },
  { value: "KGM", labelKey: "rd.einvoice.unitCode.kg" },
  { value: "LTR", labelKey: "rd.einvoice.unitCode.litre" },
  { value: "BX", labelKey: "rd.einvoice.unitCode.box" },
]);

export const SPLIT_PAYMENT_OPTIONS = Object.freeze([
  { value: "largest", labelAr: "الأكبر", labelEn: "Largest" },
  { value: "cash_first", labelAr: "النقد أولًا", labelEn: "Cash first" },
]);

/** VAT registration is a fact on the business profile, not a registry key:
 * registered / not_registered, via PUT /taxation/profile. */
export async function saveVatStatus(apiFn, status) {
  if (status !== "registered" && status !== "not_registered") {
    throw new Error("vat_status must be registered or not_registered");
  }
  await apiFn("/taxation/profile", { method: "PUT", body: { vat_status: status } });
}

export const EINVOICE_PAGES = [
  { page: "connection", to: "/settings/advanced/einvoice", labelKey: "rd.einvoice.connection.title", fallback: "الربط والحالة" },
  { page: "identity", to: "/settings/advanced/einvoice/identity", labelKey: "rd.adv.einvoiceIdentityTitle", fallback: "بيانات المنشأة عند المصلحة" },
  { page: "defaults", to: "/settings/advanced/einvoice/defaults", labelKey: "rd.einvoice.defaults.title", fallback: "الإعدادات الافتراضية للإيصالات" },
  { page: "receipts", to: "/settings/advanced/einvoice/receipts", labelKey: "rd.adv.einvoiceReceiptsTitle", fallback: "قائمة الإيصالات" },
];

export function AdvancedEinvoiceSettings({ page = "connection" }) {
  const t = useT();
  const { lang } = useI18n();
  const store = useRegistryAutosave(EINVOICE_KEYS);
  const [vatStatus, setVatStatus] = React.useState(null);
  const [vatBusy, setVatBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [warnDraft, setWarnDraft] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    api("/taxation/profile")
      .then((profile) => {
        if (alive) setVatStatus(profile?.vat_status || "not_registered");
      })
      .catch(() => {
        // Unknown, not "not registered": showing off + letting a toggle
        // write would overwrite the real VAT status.
        if (alive) { setVatStatus("unknown"); setError(t("rd.einvoice.vatLoadError", "تعذّر تحميل حالة التسجيل الضريبي.")); }
      });
    return () => {
      alive = false;
    };
  }, []);

  const warnValue = Number(store.values["einvoice.warn_hours_before_deadline"] ?? 24);
  React.useEffect(() => {
    setWarnDraft(String(warnValue));
  }, [warnValue]);

  const unitValue = String(store.values["einvoice.unit_code"] || "EA");

  async function saveKey(key, value) {
    setError("");
    try {
      await store.saveKey(key, value);
      setNotice(t("notif.saved"));
    } catch (failure) {
      setError(failure?.message || t("notif.saveFailed"));
    }
  }

  async function toggleVat(value) {
    const next = value ? "registered" : "not_registered";
    setVatBusy(true);
    setError("");
    try {
      await saveVatStatus(api, next);
      setVatStatus(next);
      setNotice(t("notif.saved"));
    } catch (failure) {
      setError(failure?.message || "");
    } finally {
      setVatBusy(false);
    }
  }

  function saveWarnHours() {
    const parsed = Number.parseInt(warnDraft, 10);
    if (!Number.isFinite(parsed) || parsed < 1 || parsed > 96) {
      setError(t("rd.einvoice.warnHoursRange", "يجب أن تكون ساعات التنبيه من 1 إلى 96."));
      setWarnDraft(String(warnValue));
      return;
    }
    if (parsed !== warnValue) void saveKey("einvoice.warn_hours_before_deadline", parsed);
  }

  const selectClass = "ds-input max-w-56";

  const current = EINVOICE_PAGES.find((item) => item.page === page) || EINVOICE_PAGES[0];
  return (
    <SettingsShell
      title={current.page === "connection" ? t("rd.einvoice.title") : t(current.labelKey, current.fallback)}
      subtitle={t(
        {
          connection: "rd.adv.einvoiceConnectionDesc",
          identity: "rd.adv.einvoiceIdentityDesc",
          defaults: "rd.adv.einvoiceDefaultsDesc",
          receipts: "rd.adv.einvoiceReceiptsDesc",
        }[current.page],
      )}
    >
      <SettingsSubNav
        current={current.to}
        items={EINVOICE_PAGES.map((item) => ({ to: item.to, label: t(item.labelKey, item.fallback) }))}
      />
      {current.page === "connection" && (
      <SectionRail title={t("rd.einvoice.connection.title")} desc={t("rd.adv.einvoiceConnectionDesc")}>
      <div data-testid="rd-einvoice-status" className="px-4 pt-2">
        <EtaConnectionPanel plain />
      </div>
      <div>
        <SettingRow
          label={t("rd.einvoice.connect")}
          desc={t("rd.einvoice.connect.desc")}
        >
          <ToggleStateWord on={Boolean(store.values["einvoice.eta_enabled"] ?? false)} />
          <Switch
            aria-label={t("rd.einvoice.connect")}
            data-testid="rd-einvoice-connect"
            checked={Boolean(store.values["einvoice.eta_enabled"] ?? false)}
            disabled={store.loading || !store.loaded || Boolean(store.savingKey)}
            onCheckedChange={(value) => void saveKey("einvoice.eta_enabled", value)}
          />
        </SettingRow>
        <SettingRow
          label={t("rd.einvoice.vat")}
          desc={t("rd.einvoice.vat.desc")}
          last
        >
          <ToggleStateWord on={vatStatus === "registered"} />
          <Switch
            aria-label={t("rd.einvoice.vat")}
            data-testid="rd-einvoice-vat"
            checked={vatStatus === "registered"}
            disabled={vatStatus === null || vatStatus === "unknown" || vatBusy}
            onCheckedChange={(value) => void toggleVat(value)}
          />
        </SettingRow>
      </div>
      <p className="mx-4 mb-3 rounded-[var(--ds-radius-md)] bg-[var(--ds-warning-soft)] px-3 py-2 text-[12.5px] leading-relaxed text-[var(--ds-ink)]">
        {t("rd.einvoice.help")}
      </p>
      </SectionRail>
      )}

      {current.page === "identity" && (
      <SectionRail title={t("rd.adv.einvoiceIdentityTitle")} desc={t("rd.adv.einvoiceIdentityDesc")}>
        <div data-testid="rd-einvoice-identity" className="px-4 py-2">
          <EtaIdentityPanel plain />
        </div>
      </SectionRail>
      )}

      {current.page === "defaults" && (
      <SectionRail title={t("rd.einvoice.defaults.title")} desc={t("rd.adv.einvoiceDefaultsDesc")}>
      {!store.values["einvoice.eta_enabled"] && store.loaded ? (
        <p className="px-4 pt-2 text-[12.5px] text-muted-foreground">{t("rd.einvoice.defaultsOffNote", "تعمل هذه الافتراضيات عندما تفعّل الفاتورة الإلكترونية أعلاه.")}</p>
      ) : null}
      <fieldset disabled={store.loaded && !store.values["einvoice.eta_enabled"]} className="min-w-0 border-0 p-0 m-0">
      <div>
        <SettingRow label={t("rd.einvoice.pricesIncludeVat")} desc={t("rd.einvoice.pricesIncludeVat.desc")}>
          <ToggleStateWord on={Boolean(store.values["einvoice.prices_include_vat"] ?? true)} />
          <Switch
            aria-label={t("rd.einvoice.pricesIncludeVat")}
            data-testid="rd-einvoice-prices_include_vat"
            checked={Boolean(store.values["einvoice.prices_include_vat"] ?? true)}
            disabled={store.loading || !store.loaded}
            onCheckedChange={(value) => void saveKey("einvoice.prices_include_vat", value)}
          />
        </SettingRow>
        <SettingRow label={t("rd.einvoice.vatCategory")} desc={t("rd.einvoice.vatCategory.desc")}>
          <select
            aria-label={t("rd.einvoice.vatCategory")}
            data-testid="rd-einvoice-vat_category"
            value={store.values["einvoice.vat_category"] || "taxable"}
            disabled={store.loading || !store.loaded}
            onChange={(event) => void saveKey("einvoice.vat_category", event.target.value)}
            className={selectClass}
          >
            {VAT_CATEGORY_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{lang === "ar" ? opt.labelAr : opt.labelEn}</option>
            ))}
          </select>
        </SettingRow>
        <SettingRow label={t("rd.einvoice.defaultPayment")} desc={t("rd.einvoice.defaultPayment.desc")}>
          <select
            aria-label={t("rd.einvoice.defaultPayment")}
            data-testid="rd-einvoice-default_payment_method"
            value={store.values["einvoice.default_payment_method"] || "C"}
            disabled={store.loading || !store.loaded}
            onChange={(event) => void saveKey("einvoice.default_payment_method", event.target.value)}
            className={selectClass}
          >
            {PAYMENT_METHOD_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{lang === "ar" ? opt.labelAr : opt.labelEn}</option>
            ))}
          </select>
        </SettingRow>
        <SettingRow label={t("rd.einvoice.splitPayment")} desc={t("rd.einvoice.splitPayment.desc")}>
          <select
            aria-label={t("rd.einvoice.splitPayment")}
            data-testid="rd-einvoice-split_payment_rule"
            value={store.values["einvoice.split_payment_rule"] || "largest"}
            disabled={store.loading || !store.loaded}
            onChange={(event) => void saveKey("einvoice.split_payment_rule", event.target.value)}
            className={selectClass}
          >
            {SPLIT_PAYMENT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{lang === "ar" ? opt.labelAr : opt.labelEn}</option>
            ))}
          </select>
        </SettingRow>
        <SettingRow label={t("rd.einvoice.unitCode")} desc={t("rd.einvoice.unitCode.desc")}>
          <select
            aria-label={t("rd.einvoice.unitCode")}
            data-testid="rd-einvoice-unit_code"
            value={unitValue}
            disabled={store.loading || !store.loaded}
            onChange={(event) => void saveKey("einvoice.unit_code", event.target.value)}
            className={selectClass}
          >
            {UNIT_CODE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{t(opt.labelKey)}</option>
            ))}
            {!UNIT_CODE_OPTIONS.some((opt) => opt.value === unitValue) && (
              <option value={unitValue}>{unitValue}</option>
            )}
          </select>
        </SettingRow>
        <SettingRow label={t("rd.einvoice.deliveryMode")} desc={t("rd.einvoice.deliveryMode.desc")}>
          <select
            aria-label={t("rd.einvoice.deliveryMode")}
            data-testid="rd-einvoice-delivery_mode"
            value={store.values["einvoice.delivery_mode"] || "FC"}
            disabled={store.loading || !store.loaded}
            onChange={(event) => void saveKey("einvoice.delivery_mode", event.target.value)}
            className={selectClass}
          >
            {DELIVERY_MODE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>{lang === "ar" ? opt.labelAr : opt.labelEn}</option>
            ))}
          </select>
        </SettingRow>
        <SettingRow label={t("rd.adv.einvoiceConfirmLabel")} desc={t("rd.adv.einvoiceConfirmDesc")}>
          <ToggleStateWord on={Boolean(store.values["einvoice.settings_confirmed"] ?? false)} />
          <Switch
            aria-label={t("rd.adv.einvoiceConfirmLabel")}
            data-testid="rd-einvoice-settings_confirmed"
            checked={Boolean(store.values["einvoice.settings_confirmed"] ?? false)}
            disabled={store.loading || !store.loaded}
            onCheckedChange={(value) => void saveKey("einvoice.settings_confirmed", value)}
          />
        </SettingRow>
        <SettingRow label={t("rd.einvoice.warnHours")} desc={t("rd.einvoice.warnHours.desc")} last>
          <span className="flex items-center gap-2">
            <SettingsTextInput
              type="number"
              min={1}
              max={96}
              aria-label={t("rd.einvoice.warnHours")}
              data-testid="rd-einvoice-warn_hours"
              value={warnDraft}
              disabled={store.loading || !store.loaded}
              onChange={(event) => setWarnDraft(event.target.value)}
              onBlur={saveWarnHours}
              dir="ltr"
              width="sm"
            />
            <span className="text-[12px] text-muted-foreground">{t("rd.einvoice.warnHours.unit")}</span>
          </span>
        </SettingRow>
      </div>
      </fieldset>
      </SectionRail>
      )}

      {current.page === "receipts" && (
      <SectionRail title={t("rd.adv.einvoiceReceiptsTitle")} desc={t("rd.adv.einvoiceReceiptsDesc")}>
        <div className="px-4 py-2" data-testid="rd-einvoice-receipts">
          <EtaReceiptsPanel plain />
          <p className="mt-2 text-[12.5px] text-muted-foreground">
            {t("rd.einvoice.receiptsLink.desc")}{" "}
            <Link to="/settings/einvoice/receipts" className="font-medium text-primary hover:underline">
              {t("rd.einvoice.receiptsLink")}
            </Link>
          </p>
        </div>
      </SectionRail>
      )}

      <div className="space-y-2">
        {(current.page === "connection" || current.page === "defaults") && store.error && !store.loaded && <Notice tone="danger">{t("rd.common.loadSettingsError", "تعذّر تحميل الإعدادات، والحفظ مقفل حتى تكتمل عملية التحميل.")}</Notice>}
        {error && <Notice tone="danger">{error}</Notice>}
        {notice && !error && <Notice tone="success">{notice}</Notice>}
      </div>
    </SettingsShell>
  );
}

export default AdvancedEinvoiceSettings;
