/** The ETA identity page: the store's registered identity, edited in its one place.
 *
 * The identity is ONE row in `business_profiles` (HAMED, 2026-12-06) — the seller block of
 * every e-receipt — edited here through GET/PUT /taxation/profile. No other screen in the
 * app edits that row, so this form is its single editor, not a second one.
 *
 * The divergence strip is the honest part: the receipt builder still reads the branch and
 * activity codes from the old registry keys (pos/eta_adapter.py), not from this row, until
 * the registry↔profile mirror (W1) unifies them. While the two disagree the strip says so
 * and links to the unified editor (/settings/all), where the old values live now that
 * their sales/taxes-and-fees page is deleted, instead of letting the
 * owner believe the receipt carries what this form says. A branch code of "0" is the
 * profile's placeholder, not a registered branch: it counts as missing, here and in the
 * comparison.
 */
import React from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { SettingsSelect, SettingsTextInput } from "@/components/settings/ui";

const PROFILE_FIELDS = [
  "legal_name",
  "trade_name",
  "tax_registration_number",
  "commercial_register",
  "activity_code",
  "branch_code",
  "governorate",
  "city",
  "street",
  "building_number",
  "postal_code",
  "phone",
];

/** Registry key whose effective value the receipt builder reads for each profile field. */
const REGISTRY_MIRROR = {
  tax_registration_number: "business.tax_id",
  commercial_register: "business.commercial_register",
  legal_name: "business.legal_name",
  trade_name: "business.trade_name",
  branch_code: "einvoice.branch_code",
  activity_code: "einvoice.activity_code",
  governorate: "einvoice.branch_governate",
  city: "einvoice.branch_region_city",
  street: "einvoice.branch_street",
  building_number: "einvoice.branch_building_number",
};

const REGISTRY_KEYS = Object.values(REGISTRY_MIRROR);

/** i18n label key for each editable field. */
const FIELD_LABELS = {
  legal_name: "settings.einvoice.identity.legalName",
  trade_name: "settings.einvoice.identity.tradeName",
  tax_registration_number: "settings.einvoice.identity.taxNumber",
  commercial_register: "settings.einvoice.identity.commercialRegister",
  activity_code: "settings.einvoice.identity.activityCode",
  branch_code: "settings.einvoice.identity.branchCode",
  governorate: "settings.einvoice.identity.governorate",
  city: "settings.einvoice.identity.city",
  street: "settings.einvoice.identity.street",
  building_number: "settings.einvoice.identity.buildingNumber",
  postal_code: "settings.einvoice.identity.postalCode",
  phone: "settings.einvoice.identity.phone",
};

const clean = (v) => String(v ?? "").trim();
const isEmpty = (field, value) =>
  clean(value) === "" || (field === "branch_code" && clean(value) === "0");

/** Profile fields whose live receipt value disagrees with the profile. Pure, tested. */
export function profileDivergences(profile, registryValues) {
  if (!profile) return [];
  return Object.entries(REGISTRY_MIRROR)
    .filter(([field, key]) => {
      const mine = isEmpty(field, profile[field]) ? "" : clean(profile[field]);
      const theirs = isEmpty(field, registryValues?.[key]) ? "" : clean(registryValues[key]);
      return mine !== theirs;
    })
    .map(([field]) => field);
}

/** What is still missing before a lawful receipt can be issued, from the profile itself. */
export function identityMissing(profile, missingFromServer) {
  const missing = [...(missingFromServer ?? [])];
  if (profile && isEmpty("branch_code", profile.branch_code)) {
    missing.push("branch_code");
  }
  return missing;
}

function profileToDraft(profile) {
  const draft = { vat_status: "not_registered" };
  for (const field of PROFILE_FIELDS) draft[field] = clean(profile?.[field]);
  if (profile?.vat_status) draft.vat_status = profile.vat_status;
  return draft;
}

export default function EtaIdentityPanel({ plain = false } = {}) {
  const t = useT();
  const [loading, setLoading] = React.useState(true);
  const [loadError, setLoadError] = React.useState("");
  const [profile, setProfile] = React.useState(null);
  const [missing, setMissing] = React.useState([]);
  const [registryValues, setRegistryValues] = React.useState({});
  const [draft, setDraft] = React.useState(null);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const [saveError, setSaveError] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    (async () => {
      const [res, eff] = await Promise.all([
        api("/taxation/profile"),
        api(`/settings/effective?keys=${REGISTRY_KEYS.join(",")}`),
      ]);
      if (!alive) return;
      setProfile(res?.profile ?? null);
      setMissing(res?.missing_for_e_receipt ?? []);
      setDraft(profileToDraft(res?.profile));
      const flat = {};
      for (const key of REGISTRY_KEYS) flat[key] = eff?.[key]?.value;
      setRegistryValues(flat);
    })()
      .catch((e) => alive && setLoadError(e?.message || ""))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  const divergences = profileDivergences(profile, registryValues);
  const missingList = identityMissing(profile, missing);
  const dirty =
    draft &&
    profile &&
    (PROFILE_FIELDS.some((f) => clean(draft[f]) !== clean(profile[f])) ||
      draft.vat_status !== (profile.vat_status ?? "not_registered"));
  const dirtyNew = draft && !profile && PROFILE_FIELDS.some((f) => clean(draft[f]) !== "");

  async function save() {
    if (!draft || saving) return;
    setSaving(true);
    setNotice("");
    setSaveError("");
    try {
      const body = { ...draft, tax_registration_number: clean(draft.tax_registration_number) || null };
      const res = await api("/taxation/profile", { method: "PUT", body });
      setProfile(res?.profile ?? null);
      setMissing(res?.missing_for_e_receipt ?? []);
      setDraft(profileToDraft(res?.profile));
      setNotice(t("settings.einvoice.identity.saved"));
    } catch (e) {
      setSaveError(e?.message || t("settings.einvoice.identity.saveError"));
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-6 text-[13px] text-muted-foreground" role="status">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />{" "}
        {t("settings.einvoice.identity.loading")}
      </div>
    );
  }
  if (loadError) {
    return (
      <p role="alert" className="py-6 text-[13px] text-destructive">
        {t("settings.einvoice.identity.loadError")}
      </p>
    );
  }

  const set = (field) => (e) => setDraft((d) => ({ ...d, [field]: e.target.value }));

  return (
    <div className="space-y-3">
      <SettingCard plain={plain} title={t("settings.einvoice.identity.title")} desc={t("settings.einvoice.identity.desc")}>
        {missingList.length > 0 && (
          <div className="mb-3 flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <div>
              <p className="font-semibold">{t("settings.einvoice.identity.missingTitle")}</p>
              <ul className="mt-0.5 list-disc pe-4">
                {missingList.map((m) => (
                  <li key={m}>{FIELD_LABELS[m] ? t(FIELD_LABELS[m]) : m}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {PROFILE_FIELDS.map((field) => (
            <label key={field} className="block text-[13px] font-medium">
              <span className="mb-1 block">{t(FIELD_LABELS[field])}</span>
              <SettingsTextInput
                value={draft?.[field] ?? ""}
                onChange={set(field)}
                width={field === "tax_registration_number" || field === "activity_code" || field === "branch_code" ? "sm" : "md"}
                dir="auto"
                aria-label={t(FIELD_LABELS[field])}
              />
            </label>
          ))}
          <label className="block text-[13px] font-medium">
            <span className="mb-1 block">{t("settings.einvoice.identity.vatStatus")}</span>
            <SettingsSelect
              value={draft?.vat_status ?? "not_registered"}
              onValueChange={(v) => setDraft((d) => ({ ...d, vat_status: v }))}
              options={[
                { value: "registered", label: t("settings.einvoice.identity.vatRegistered") },
                { value: "not_registered", label: t("settings.einvoice.identity.vatNotRegistered") },
              ]}
              ariaLabel={t("settings.einvoice.identity.vatStatus")}
            />
          </label>
        </div>
        {notice && (
          <p role="status" className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[12.5px] text-emerald-800">
            {notice}
          </p>
        )}
        {saveError && (
          <p role="alert" className="mt-3 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-[12.5px] text-destructive">
            {saveError}
          </p>
        )}
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={save}
            disabled={!(dirty || dirtyNew) || saving}
            className="h-9 rounded-lg bg-primary px-6 text-[13px] font-semibold text-primary-foreground shadow disabled:opacity-40"
          >
            {saving ? t("settings.einvoice.identity.saving") : t("settings.einvoice.identity.save")}
          </button>
        </div>
      </SettingCard>

      {divergences.length === 0 ? (
        <p className="py-1 text-[13px] text-muted-foreground">
          {t("settings.einvoice.identity.divergenceMatch")}
        </p>
      ) : (
        <SettingCard
          plain={plain}
          title={t("settings.einvoice.identity.divergenceTitle")}
          desc={t("settings.einvoice.identity.divergenceBody")}
        >
          <ul className="list-disc space-y-0.5 pe-4 text-[13px]">
            {divergences.map((field) => (
              <li key={field}>{t(FIELD_LABELS[field])}</li>
            ))}
          </ul>
          <p className="mt-3 text-[13px]">
            <Link to="/settings/shop#shop-advanced" className="font-semibold text-primary underline">
              {t("settings.einvoice.identity.divergenceLink")}
            </Link>
          </p>
        </SettingCard>
      )}
    </div>
  );
}
