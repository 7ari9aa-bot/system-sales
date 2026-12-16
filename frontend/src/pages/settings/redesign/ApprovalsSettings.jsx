/**
 * Approval requests — its own page (P3, 2026-12-16). Pending
 * change-request approvals used to sit on top of the shop page;
 * approvals are not shop data, so they live here at
 * /settings/approvals (owner-only, as before). Unlike the old
 * section, the page says so plainly when nothing is pending.
 */
import React from "react";
import { useI18n, useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import SettingsShell from "@/components/settings/SettingsShell";
import ChangeRequestList from "@/components/settings/ChangeRequestList";
import { DenseGroup } from "./RedesignRows";

export function ApprovalsSettings() {
  const t = useT();
  const { lang } = useI18n();
  const [requests, setRequests] = React.useState(null);
  const [error, setError] = React.useState("");

  const load = React.useCallback(() => {
    api("/settings/change-requests")
      .then((reqs) => setRequests(Array.isArray(reqs) ? reqs : []))
      .catch((e) => {
        setRequests([]);
        setError(e?.message || "");
      });
  }, []);

  React.useEffect(load, [load]);

  const pending = (requests || []).filter((r) => r.status === "pending_approval");

  const act = (id, verb) => {
    setError("");
    api(`/settings/change-requests/${id}/${verb}`, { method: "POST", body: {} })
      .then(load)
      .catch((e) => {
        setError(e?.message || "");
        load();
      });
  };

  return (
    <SettingsShell title={t("rd.shop.approvals")} subtitle={t("rd.shop.approvalsDesc")}>
      <DenseGroup id="settings-approvals" title={t("rd.shop.approvals")} desc={t("rd.shop.approvalsDesc")}>
        <div className="px-4 py-3">
          {error ? <p role="alert" className="mb-2 text-[13px] text-destructive">{error}</p> : null}
          {requests === null ? (
            <p className="text-[13px] text-muted-foreground">{t("settings.data.loading")}</p>
          ) : pending.length === 0 ? (
            <p data-testid="approvals-empty" className="text-[13px] text-muted-foreground">
              {t("rd.approvals.empty", "لا توجد طلبات بانتظار الاعتماد.")}
            </p>
          ) : (
            <ChangeRequestList
              changeRequests={pending}
              onApprove={(id) => act(id, "approve")}
              onReject={(id) => act(id, "reject")}
              isAr={lang === "ar"}
            />
          )}
        </div>
      </DenseGroup>
    </SettingsShell>
  );
}

export default ApprovalsSettings;
