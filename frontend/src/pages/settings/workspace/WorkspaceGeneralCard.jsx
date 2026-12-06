import React from "react";
import { Loader2, Save } from "lucide-react";
import { useT, useI18n } from "@/lib/i18n";
import { useAuth } from "@/lib/AuthContext";
import { api } from "@/lib/api";
import { activeTenantId } from "@/lib/activeTenant";
import { SettingCard, SettingRow } from "@/components/settings/SettingsShell";
import { SettingsButton, SettingsNotice, SettingsSelect, SettingsTextInput } from "@/components/settings/ui";

/** The workspace's general settings: the defaults every store in the workspace inherits.
 *
 * This is the ONE editor for these keys (map §4.1 section 5 "عام"). It reads and writes
 * the workspace settings object (`GET/PUT /settings/workspace`): a value set here flows
 * down to every store, and a store's own override still wins for that store alone.
 * The old tenant-scoped `BrandColorCard` was the duplicate editor for
 * `organization.brand_color`; it was removed when this card landed.
 *
 * Labels come from the registry definitions the endpoint returns, so no new i18n keys
 * were needed. The currency is NOT edited here: it lives in the regional card on this
 * same page (the Phase-2 unified currency/timezone control), so the row below only
 * shows the current value and links down to it.
 *
 * `WorkspaceGeneralForm` is the pure form (exported for the tests); the default export
 * is the loader that fetches the resolved values and the tenant currency.
 */
export const KEYS = [
  "organization.default_language",
  "organization.brand_color",
  "organization.fiscal_year_start_month",
  "business.vertical",
];

const VERTICAL_LABELS = {
  general: { ar: "عام", en: "General" },
  apparel: { ar: "ملابس", en: "Apparel" },
  pharmacy: { ar: "صيدلية", en: "Pharmacy" },
  restaurant: { ar: "مطعم", en: "Restaurant" },
};

const HEX_RE = /^#[0-9a-fA-F]{6}$/;

/** The twelve fiscal-year months, as the select offers them. Exported so the test
 * can pin that the list is complete without opening the picker (a closed Radix
 * select renders no options into static markup). */
export function fiscalMonthOptions(isAr) {
  return Array.from({ length: 12 }, (_, i) => {
    const month = i + 1;
    let label;
    try {
      label = new Intl.DateTimeFormat(isAr ? "ar-EG" : "en", { month: "long" }).format(
        new Date(2024, i, 1),
      );
    } catch {
      label = String(month);
    }
    return { value: String(month), label };
  });
}

export function WorkspaceGeneralForm({ resolved, currency, onSaved }) {
  const t = useT();
  const { lang } = useI18n();
  const isAr = lang === "ar";

  const [draft, setDraft] = React.useState(() => {
    const values = {};
    for (const key of KEYS) values[key] = resolved?.[key]?.value ?? "";
    return values;
  });
  const [saving, setSaving] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  const changedKeys = KEYS.filter(
    (key) => String(draft[key] ?? "") !== String(resolved?.[key]?.value ?? ""),
  );

  function labelFor(key) {
    const defn = resolved?.[key]?.definition;
    return (isAr ? defn?.label_ar : defn?.label_en) || key;
  }

  function descFor(key) {
    const defn = resolved?.[key]?.definition;
    const desc = isAr ? defn?.description_ar : defn?.description_en;
    const entry = resolved?.[key];
    const origin = !entry
      ? ""
      : entry.is_default
        ? t("settings.valueOrigin.default")
        : entry.scope === "workspace"
          ? t("settings.valueOrigin.workspace")
          : t("settings.valueOrigin.store");
    return [desc, origin].filter(Boolean).join(" — ");
  }

  const fiscalMonths = fiscalMonthOptions(isAr);
  const fiscalValue = Number(draft["organization.fiscal_year_start_month"] || 1);

  async function save() {
    if (changedKeys.length === 0 || saving) return;
    const color = String(draft["organization.brand_color"] ?? "").trim();
    if (color !== "" && !HEX_RE.test(color)) {
      setError(t("settings.brandColor.invalid"));
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const next = { ...resolved };
      for (const key of changedKeys) {
        next[key] = await api(`/settings/workspace/${key}`, {
          method: "PUT",
          body: {
            value:
              key === "organization.fiscal_year_start_month"
                ? Number(draft[key])
                : draft[key],
          },
        });
      }
      onSaved?.(next);
      setNotice(t("workspace.defaults.saved"));
    } catch (failure) {
      setError(failure?.message || t("workspace.defaults.saveFailed"));
    } finally {
      setSaving(false);
    }
  }

  const languageOptions =
    resolved["organization.default_language"]?.definition?.allowed_values || ["ar", "en"];
  const verticalOptions = resolved["business.vertical"]?.definition?.allowed_values || [];

  return (
    <SettingCard title={t("workspace.defaults.title")} desc={t("workspace.defaults.desc")}>
      <div className="pt-2">
        <SettingRow label={labelFor("organization.default_language")} desc={descFor("organization.default_language")}>
          <SettingsSelect
            value={String(draft["organization.default_language"] ?? "")}
            onValueChange={(value) => setDraft((d) => ({ ...d, "organization.default_language": value }))}
            options={languageOptions.map((code) => ({ value: code, label: code === "ar" ? "العربية" : "English" }))}
            testId="workspace-default-language"
            ariaLabel={labelFor("organization.default_language")}
          />
        </SettingRow>

        <SettingRow label={labelFor("organization.brand_color")} desc={descFor("organization.brand_color")}>
          <div className="flex items-center gap-2">
            <input
              type="color"
              aria-label={labelFor("organization.brand_color")}
              value={
                HEX_RE.test(String(draft["organization.brand_color"] || ""))
                  ? draft["organization.brand_color"]
                  : "#4F46E5"
              }
              onChange={(event) => setDraft((d) => ({ ...d, "organization.brand_color": event.target.value }))}
              data-testid="workspace-brand-color-picker"
              className="h-9 w-10 cursor-pointer rounded border border-[var(--st-border-strong)] bg-transparent p-0.5"
            />
            <SettingsTextInput
              value={String(draft["organization.brand_color"] ?? "")}
              onChange={(event) => setDraft((d) => ({ ...d, "organization.brand_color": event.target.value }))}
              maxLength={7}
              placeholder="#2563EB"
              dir="ltr"
              data-testid="workspace-brand-color"
              width="sm"
              className="font-mono text-[13px]"
            />
          </div>
        </SettingRow>

        <SettingRow
          label={labelFor("organization.fiscal_year_start_month")}
          desc={descFor("organization.fiscal_year_start_month")}
        >
          <SettingsSelect
            value={String(fiscalValue)}
            onValueChange={(value) =>
              setDraft((d) => ({ ...d, "organization.fiscal_year_start_month": Number(value) }))
            }
            options={fiscalMonths}
            testId="workspace-fiscal-year"
            ariaLabel={labelFor("organization.fiscal_year_start_month")}
          />
        </SettingRow>

        <SettingRow label={labelFor("business.vertical")} desc={descFor("business.vertical")}>
          <SettingsSelect
            value={String(draft["business.vertical"] ?? "")}
            onValueChange={(value) => setDraft((d) => ({ ...d, "business.vertical": value }))}
            options={verticalOptions.map((code) => ({
              value: code,
              label: (VERTICAL_LABELS[code] || {})[lang] || code,
            }))}
            testId="workspace-vertical"
            ariaLabel={labelFor("business.vertical")}
          />
        </SettingRow>

        <SettingRow label={t("regional.currency")} desc={t("workspace.defaults.currency.desc")} last>
          <span className="flex items-center gap-2 text-[13px] font-medium tabular-nums">
            <span className="bdi" dir="ltr">
              {currency || "—"}
            </span>
            <a
              href="#workspace-regional"
              className="font-normal text-[12px] text-primary underline underline-offset-2"
            >
              {t("workspace.defaults.currency.edit")}
            </a>
          </span>
        </SettingRow>
      </div>

      {(error || notice) && (
        <SettingsNotice tone={error ? "error" : "success"} testId="workspace-general-message" className="mt-3">
          {error || notice}
        </SettingsNotice>
      )}
      <div className="mt-4 flex justify-end">
        <SettingsButton
          type="button"
          size="sm"
          onClick={save}
          disabled={changedKeys.length === 0 || saving}
          data-testid="workspace-general-save"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          {saving ? "…" : t("businessProfile.save")}
        </SettingsButton>
      </div>
    </SettingCard>
  );
}

export default function WorkspaceGeneralCard() {
  const { user } = useAuth();
  const tenantId = activeTenantId(user);

  const [resolved, setResolved] = React.useState(null);
  const [currency, setCurrency] = React.useState("");
  const [loading, setLoading] = React.useState(true);
  const [loadError, setLoadError] = React.useState("");
  const t = useT();

  React.useEffect(() => {
    let alive = true;
    setLoading(true);
    Promise.all([
      api("/settings/workspace"),
      tenantId ? api(`/tenants/${tenantId}/currency`) : Promise.resolve(null),
    ])
      .then(([settings, currencyRow]) => {
        if (!alive) return;
        setResolved(settings);
        if (currencyRow?.currency) setCurrency(currencyRow.currency);
      })
      .catch((failure) => {
        if (alive) {
          setLoadError(failure?.message || t("workspace.defaults.loadFailed"));
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [tenantId, t]);

  if (loading) {
    return (
      <SettingCard title={t("workspace.defaults.title")} desc={t("workspace.defaults.desc")}>
        <div className="flex items-center gap-2 py-6 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          {t("workspace.loading")}
        </div>
      </SettingCard>
    );
  }

  if (loadError || !resolved) {
    return (
      <SettingCard title={t("workspace.defaults.title")} desc={t("workspace.defaults.desc")}>
        <SettingsNotice tone="error" className="my-4">
          {loadError || t("workspace.defaults.loadFailed")}
        </SettingsNotice>
      </SettingCard>
    );
  }

  return <WorkspaceGeneralForm resolved={resolved} currency={currency} onSaved={setResolved} />;
}
