/**
 * Plan & billing — ONE page (P3, 2026-12-16): «خطتي والفواتير» and
 * «مقارنة الخطط» were two pages with two names for one function
 * (/settings/plan + /settings/plans). They are now two
 * tabs of /settings/plan; both old addresses redirect here, and the
 * compare tab keeps the ?plan=&channel= context plan locks pass in.
 * The tab lives in the URL (?tab=compare) so links land on the right
 * half and the back button works.
 */
import React from "react";
import { useSearchParams } from "react-router-dom";
import { useT } from "@/lib/i18n";
import SettingsShell from "@/components/settings/SettingsShell";
import { AdvancedBillingSettings } from "./AdvancedBillingSettings";
import { PlansSettings } from "./PlansSettings";

export const PLAN_TABS = ["mine", "compare"];

export function planTabFromSearch(searchParams) {
  return searchParams.get("tab") === "compare" ? "compare" : "mine";
}

export function PlanSettings() {
  const t = useT();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = planTabFromSearch(searchParams);

  const selectTab = (next) => {
    const params = new URLSearchParams(searchParams);
    if (next === "compare") params.set("tab", "compare");
    else params.delete("tab");
    setSearchParams(params, { replace: true });
  };

  return (
    <SettingsShell title={t("settings.redesign.nav.plan")} subtitle={t("rd.plan.desc")}>
      <div role="tablist" aria-label={t("settings.redesign.nav.plan")} className="flex flex-wrap gap-2">
        {PLAN_TABS.map((id) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            data-testid={`rd-plan-tab-${id}`}
            onClick={() => selectTab(id)}
            className={
              tab === id
                ? "rs-btn rs-btn-primary"
                : "rs-btn border border-border bg-[var(--st-surface)]"
            }
          >
            {t(id === "compare" ? "rd.plan.tabCompare" : "rd.plan.tabMine")}
          </button>
        ))}
      </div>
      {tab === "compare" ? (
        <PlansSettings embedded />
      ) : (
        <>
          <AdvancedBillingSettings embedded />
          <AdvancedBillingSettings embedded page="invoices" />
          <AdvancedBillingSettings embedded page="renewal" />
        </>
      )}
    </SettingsShell>
  );
}

export default PlanSettings;
