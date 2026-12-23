/**
 * EinvoiceReceiptsSettings — /settings/einvoice/receipts in the redesign
 * shell (P1 declutter, 2026-12-16). The receipts queue was the last page
 * rendered by the old SettingsSection system inside the new shell; it now
 * has its own redesign page like every other settings screen. The queue
 * itself (counters, groups, deadline maths) stays in EtaReceiptsPanel —
 * this page only gives it the redesign header and frame.
 */
import React from "react";
import { useT } from "@/lib/i18n";
import EtaReceiptsPanel from "@/components/settings/EtaReceiptsPanel";
import "@/components/ds/ds.css";
import { RedesignPage } from "./RedesignRows";

export default function EinvoiceReceiptsSettings() {
  const t = useT();
  return (
    <div className="v2-page">
      <RedesignPage
        columns={false}
        title={t("settings.einvoice.receipts.title")}
        sub={t("settings.einvoice.receipts.desc")}
      >
        <EtaReceiptsPanel plain heading={false} />
      </RedesignPage>
    </div>
  );
}
