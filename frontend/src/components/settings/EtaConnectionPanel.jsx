/** The ETA connection page's own panels: is the e-receipt really going out, and which tills
 * are registered with the authority.
 *
 * The status is decided from the SAVED values, never the unsaved form (the two toggles above
 * this panel are the registry's own editor): a green "running" must mean the server is issuing.
 * The readiness rules are the authority's own validator mirrored in
 * `cashier/api/taxSettings.js` (`readiness`) — a 9-digit tax number, a name, a 4-digit activity
 * code, a branch code and a full branch address. If those rules change there, they change here
 * because this panel calls the same function, not a copy of it.
 *
 * The tills come from GET /einvoice/devices (read-only): name, serial, status, environment,
 * and whether credentials and a callback key are configured — never the secrets themselves.
 * A till with no credentials stores receipts without sending them (the sender says so
 * plainly), so "running" also needs at least one active, credentialed till.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";
import { readiness } from "@/cashier/api/taxSettings";
import { cn } from "@/lib/utils";

const READINESS_KEYS = [
  "einvoice.eta_enabled",
  "einvoice.settings_confirmed",
  "business.tax_id",
  "business.legal_name",
  "business.trade_name",
  "einvoice.branch_code",
  "einvoice.activity_code",
  "einvoice.branch_governate",
  "einvoice.branch_region_city",
  "einvoice.branch_street",
  "einvoice.branch_building_number",
];

/** A till the sender can actually use: active, and the authority gave it credentials. */
export function tillIsSendable(till) {
  return till?.status === "active" && till?.credentials_configured === true;
}

/** The panel's verdict from the saved readiness and the tills on record. Pure, tested. */
export function connectionState(readinessResult, tills) {
  const state = readinessResult?.state ?? "off";
  if (state === "off") return { state: "off", reasons: [] };
  const reasons = [...(readinessResult?.reasons ?? [])];
  if (!((tills ?? []).some(tillIsSendable))) {
    reasons.push("noTill");
  }
  return reasons.length > 0 ? { state: "blocked", reasons } : { state: "running", reasons: [] };
}

const TONE = {
  running: "border-emerald-200 bg-emerald-50 text-emerald-800",
  blocked: "border-amber-300 bg-amber-50 text-amber-900",
  off: "border-border bg-muted/40 text-muted-foreground",
};

export function StatusCard({ status, t }) {
  const titleKey =
    status.state === "running"
      ? "settings.einvoice.connection.running"
      : status.state === "blocked"
        ? "settings.einvoice.connection.blocked"
        : "settings.einvoice.connection.off";
  return (
    <div className={cn("rounded-xl border p-3", TONE[status.state])} data-state={status.state} data-testid="eta-status">
      <p className="text-[14px] font-bold">{t(titleKey)}</p>
      {status.state === "running" && (
        <p className="mt-0.5 text-[12.5px]">{t("settings.einvoice.connection.runningBody")}</p>
      )}
      {status.state === "off" && (
        <p className="mt-0.5 text-[12.5px]">{t("settings.einvoice.connection.offBody")}</p>
      )}
      {status.reasons?.length > 0 && (
        <ul className="mt-1 list-disc space-y-0.5 break-words pe-4 text-[12.5px] leading-6">
          {status.reasons.map((r) =>
            r === "noTill" ? (
              <li key={r}>{t("settings.einvoice.connection.noTill")}</li>
            ) : (
              <li key={r}>{r}</li>
            ),
          )}
        </ul>
      )}
    </div>
  );
}

export function TillsTable({ tills, t }) {
  if (!tills?.length) {
    return <p className="py-2 text-[13px] text-muted-foreground">{t("settings.einvoice.tills.empty")}</p>;
  }
  return (
    <ul className="divide-y divide-border">
      {tills.map((till) => (
        <li key={till.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2 text-[13px]">
          <span className="min-w-32 font-semibold">{till.device_name}</span>
          <span className="font-mono text-[12px] text-muted-foreground" dir="ltr">
            {till.device_serial}
          </span>
          <span className="text-muted-foreground">
            {t("settings.einvoice.tills.status")}: {t(`settings.einvoice.tills.status.${till.status}`, till.status)}
          </span>
          <span className="text-muted-foreground">
            {t("settings.einvoice.tills.environment")}:{" "}
            {t(
              till.environment === "prod"
                ? "settings.einvoice.tills.prod"
                : "settings.einvoice.tills.preprod",
            )}
          </span>
          <span>
            {t("settings.einvoice.tills.credentials")}:{" "}
            {till.credentials_configured
              ? t("settings.einvoice.tills.configured")
              : t("settings.einvoice.tills.notConfigured")}
          </span>
          <span>
            {t("settings.einvoice.tills.callbackKey")}:{" "}
            {till.notification_key_configured
              ? t("settings.einvoice.tills.configured")
              : t("settings.einvoice.tills.notConfigured")}
          </span>
        </li>
      ))}
    </ul>
  );
}

export default function EtaConnectionPanel({ plain = false } = {}) {
  const t = useT();
  const { lang } = useI18n();
  const [values, setValues] = React.useState(null);
  const [tills, setTills] = React.useState(null);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    let alive = true;
    (async () => {
      const [eff, devices] = await Promise.all([
        api(`/settings/effective?keys=${READINESS_KEYS.join(",")}`),
        api("/einvoice/devices"),
      ]);
      if (!alive) return;
      const flat = {};
      for (const key of READINESS_KEYS) flat[key] = eff?.[key]?.value;
      setValues(flat);
      setTills(devices?.items ?? []);
    })()
      .catch((e) => alive && setError(e?.message || ""))
      .finally(() => alive && setValues((v) => v ?? {}));
    return () => {
      alive = false;
    };
  }, []);

  const loading = values === null && tills === null;
  const status = connectionState(readiness(values ?? {}, lang), tills ?? []);

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-6 text-[13px] text-muted-foreground" role="status">
        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />{" "}
        {t("settings.einvoice.tills.loading")}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <StatusCard status={status} t={t} />
      <SettingCard plain={plain} title={t("settings.einvoice.tills.title")} desc={t("settings.einvoice.tills.desc")}>
        {error ? (
          <p role="alert" className="py-2 text-[13px] text-destructive">
            {t("settings.einvoice.tills.loadError")}
          </p>
        ) : (
          <TillsTable tills={tills ?? []} t={t} />
        )}
        <p className="mt-3 text-[12px] text-muted-foreground">
          {t("settings.einvoice.tills.credentialsNote")}
        </p>
      </SettingCard>
    </div>
  );
}
