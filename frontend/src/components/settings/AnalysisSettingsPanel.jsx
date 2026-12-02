/** Section 14's Analysis settings page: the defaults the engine applies, and who decided each.
 *
 * This page was pending because there was no stored analysis configuration to edit: periods,
 * groupings and thresholds were arguments of the analytics calls, so a form here would have
 * written rows nothing read. What DID decide every report before a single row was counted were
 * two numbers baked into the code: the trailing window (`days=30` on the route) and the unit
 * count at which a variant counts as low (a constant in the stock read model). Both are now
 * registry values, so the page can show them and the engine reads them.
 *
 * Two rules keep it from becoming the duplicate editor the map forbids:
 *
 * 1. The report window is edited HERE, on `analytics.default_window_days`, by the registry key
 *    editor above the panel. The stock rule is NOT edited here: `inventory.safety_stock_default`
 *    has one home in section 09, so this page shows the value the engine will use and links to
 *    the page that owns it.
 * 2. Every row carries its SOURCE. "30, default" is a different fact from "30, set by the shop",
 *    and a page that showed only the number would let a factory default read as a decision.
 */
import React from "react";
import { Link } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { SettingCard } from "@/components/settings/SettingsShell";

export const ANALYSIS_SETTINGS_ENDPOINT = "/analytics/analysis-settings";

/** Where the stock rule is really edited: one home, and it is not this page. */
export const STOCK_RULE_HOME = "/settings/inventory/stock-limits";

/** Which layer answered. An unknown source is shown as it arrived, never dressed as a choice. */
export function sourceLabel(source, t) {
  if (source === "default") return t("settings.analytics.analysis.sourceDefault");
  if (source === "tenant") return t("settings.analytics.analysis.sourceTenant");
  if (source === "caller") return t("settings.analytics.analysis.sourceCaller");
  if (source === "deployment") return t("settings.analytics.analysis.sourceDeployment");
  if (source === "fallback") return t("settings.analytics.analysis.sourceFallback");
  return source || t("settings.analytics.analysis.sourceUnknown");
}

/** The rows the panel renders, built from the payload rather than a second copy of the rules. */
export function describeDefaults(data) {
  if (!data || typeof data !== "object") return [];
  const rows = [];
  if (data.window_days !== undefined) {
    rows.push({
      id: "window",
      labelKey: "settings.analytics.analysis.window",
      hintKey: "settings.analytics.analysis.windowHint",
      value: `${data.window_days}`,
      unitKey: "settings.analytics.analysis.days",
      source: data.window_days_source,
      key: data.window_days_key,
      editableHere: true,
    });
  }
  if (data.low_stock_threshold !== undefined) {
    rows.push({
      id: "stock",
      labelKey: "settings.analytics.analysis.lowStock",
      hintKey: "settings.analytics.analysis.lowStockHint",
      value: `${data.low_stock_threshold}`,
      unitKey: "settings.analytics.analysis.units",
      source: data.low_stock_threshold_source,
      key: data.low_stock_key,
      editableHere: false,
    });
  }
  if (data.timezone) {
    rows.push({
      id: "timezone",
      labelKey: "settings.analytics.analysis.timezone",
      hintKey: "settings.analytics.analysis.timezoneHint",
      value: data.timezone,
      unitKey: null,
      source: data.timezone_source,
      key: null,
      editableHere: false,
    });
  }
  return rows;
}

export default function AnalysisSettingsPanel() {
  const t = useT();
  const [state, setState] = React.useState({ loading: true, data: null, error: "" });

  React.useEffect(() => {
    let alive = true;
    api(ANALYSIS_SETTINGS_ENDPOINT)
      .then((data) => alive && setState({ loading: false, data, error: "" }))
      .catch((e) => alive && setState({ loading: false, data: null, error: e?.message || "" }));
    return () => {
      alive = false;
    };
  }, []);

  const rows = describeDefaults(state.data);

  return (
    <SettingCard
      title={t("settings.analytics.analysis.title")}
      description={t("settings.analytics.analysis.desc")}
    >
      {state.loading && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" />
          {t("settings.analytics.loading")}
        </p>
      )}
      {!state.loading && state.error && (
        <p className="text-sm text-destructive">{t("settings.analytics.loadError")}</p>
      )}
      {!state.loading && !state.error && rows.length === 0 && (
        <p className="text-sm text-muted-foreground">{t("settings.analytics.analysis.empty")}</p>
      )}
      {rows.length > 0 && (
        <dl className="divide-y divide-border">
          {rows.map((row) => (
            <div key={row.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-3">
              <dt className="text-sm font-medium">{t(row.labelKey)}</dt>
              <dd className="num text-sm font-semibold">
                {row.value}
                {row.unitKey ? ` ${t(row.unitKey)}` : ""}
              </dd>
              <span className="rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground">
                {sourceLabel(row.source, t)}
              </span>
              <p className="w-full text-xs text-muted-foreground">{t(row.hintKey)}</p>
              {row.editableHere && row.key && (
                <p className="w-full text-xs text-muted-foreground">
                  {t("settings.analytics.analysis.keyLabel")}: <code>{row.key}</code>
                </p>
              )}
              {!row.editableHere && row.id === "stock" && (
                <p className="w-full text-xs">
                  <Link className="text-primary underline" to={STOCK_RULE_HOME}>
                    {t("settings.analytics.analysis.stockWhereToEdit")}
                  </Link>
                </p>
              )}
            </div>
          ))}
        </dl>
      )}
      <p className="mt-3 text-xs text-muted-foreground">{t("settings.analytics.analysis.footer")}</p>
    </SettingCard>
  );
}
