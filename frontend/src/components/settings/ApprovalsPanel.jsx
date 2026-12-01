/** Section 15's Approvals page: the workflow gate a person has to answer.
 *
 * Before this page the row was pending for an honest reason: a workflow definition was steps and
 * conditions with no gate that waits for a person, so an approval page would have listed rows
 * nothing could create. The engine now parks an execution on `awaiting` when it reaches an
 * `approval` step and writes a `workflow_approvals` row, so this page shows the real queue and the
 * decision really continues the run.
 *
 * Three deliberate choices:
 *
 * - The decision is two buttons and a sentence, never an editable status field. An approval that
 *   can be flipped back to pending is not a decision, and the service refuses a second answer on
 *   the same gate.
 * - The decided rows stay reachable. "Who approved this" is the question that follows every
 *   approval, so the filter reads the server's own status values instead of hiding history.
 * - The note is optional and sent with the decision. Rejecting a gate without saying why leaves the
 *   person who wrote the workflow with a cancelled run and no reason.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { Badge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { SettingCard } from "@/components/settings/SettingsShell";

//: Mounted at /workflow-approvals by its own router: /workflows/{id} would swallow this prefix.
export const APPROVALS_ENDPOINT = "/workflow-approvals";

const FILTERS = ["pending", "approved", "rejected"];

/** How one gate reads on the page. Pure, so the states are testable without a fetch. */
export function describeApproval(approval) {
  return {
    id: approval?.id || "",
    stepName: approval?.step_name || "",
    stepIndex: approval?.step_index ?? 0,
    workflowId: approval?.workflow_id || "",
    status: approval?.status || "pending",
    note: approval?.note || "",
    requestedAt: approval?.requested_at || "",
    decidedAt: approval?.decided_at || "",
    decidedBy: approval?.decided_by_user_id || "",
  };
}

export default function ApprovalsPanel() {
  const t = useT();
  const [filter, setFilter] = React.useState("pending");
  const [state, setState] = React.useState({ loading: true, rows: [], error: "" });
  const [notes, setNotes] = React.useState({});
  const [busyId, setBusyId] = React.useState("");
  const [rowError, setRowError] = React.useState({});
  const [notice, setNotice] = React.useState("");

  const load = React.useCallback(async (status) => {
    setState((prev) => ({ ...prev, loading: true }));
    try {
      const res = await api(`${APPROVALS_ENDPOINT}?status=${encodeURIComponent(status)}`);
      const rows = Array.isArray(res) ? res : (res?.items ?? []);
      setState({ loading: false, rows, error: "" });
    } catch (e) {
      setState({ loading: false, rows: [], error: e?.message || "" });
    }
  }, []);

  React.useEffect(() => {
    load(filter);
  }, [filter, load]);

  const decide = async (approval, decision) => {
    setBusyId(approval.id);
    setNotice("");
    setRowError((prev) => ({ ...prev, [approval.id]: "" }));
    try {
      await api(`${APPROVALS_ENDPOINT}/${approval.id}/decide`, {
        method: "POST",
        body: { decision, note: (notes[approval.id] ?? "").trim() || null },
      });
      setNotes((prev) => ({ ...prev, [approval.id]: "" }));
      setNotice(
        decision === "approve"
          ? t("settings.automation.approvals.approved")
          : t("settings.automation.approvals.rejected")
      );
      await load(filter);
    } catch (err) {
      // The service refuses a second answer or a workflow that is no longer active; show its
      // reason, because it names the state the page is looking at.
      setRowError((prev) => ({
        ...prev,
        [approval.id]: err?.message || t("settings.automation.approvals.decisionError"),
      }));
    } finally {
      setBusyId("");
    }
  };

  return (
    <SettingCard
      title={t("settings.automation.approvals.title")}
      desc={t("settings.automation.approvals.desc")}
    >
      <div className="mb-3 flex flex-wrap gap-1" role="tablist">
        {FILTERS.map((value) => (
          <Button
            key={value}
            size="sm"
            variant={filter === value ? "default" : "outline"}
            role="tab"
            aria-selected={filter === value}
            onClick={() => setFilter(value)}
          >
            {t(`settings.automation.approvals.filter.${value}`)}
          </Button>
        ))}
      </div>
      {notice ? (
        <p role="status" className="mb-2 text-[13px] text-emerald-600">
          {notice}
        </p>
      ) : null}
      {state.loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.automation.approvals.loading")}
        </div>
      ) : state.error ? (
        <p role="alert" className="text-[13px] text-destructive">
          {t("settings.automation.approvals.loadError")}
        </p>
      ) : state.rows.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          {t(`settings.automation.approvals.empty.${filter}`)}
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {state.rows.map((row) => {
            const info = describeApproval(row);
            const busy = busyId === info.id;
            const pending = info.status === "pending";
            return (
              <li key={info.id} className="space-y-2 py-3" data-testid="approval-row">
                <div className="flex flex-wrap items-center gap-2 text-[13px]">
                  <span className="font-medium">{info.stepName}</span>
                  <Badge tone={pending ? "warning" : "muted"}>{info.status}</Badge>
                  <span className="text-muted-foreground">
                    {t("settings.automation.approvals.step")} {info.stepIndex + 1}
                  </span>
                  <span className="num text-[12px] text-muted-foreground">
                    {info.workflowId.slice(0, 8)}
                  </span>
                </div>
                <div className="text-[12px] text-muted-foreground">
                  {t("settings.automation.approvals.requestedAt")}: {info.requestedAt || "—"}
                  {info.decidedAt
                    ? ` · ${t("settings.automation.approvals.decidedAt")}: ${info.decidedAt}`
                    : ""}
                </div>
                {info.note ? (
                  <p className="text-[12px] text-muted-foreground">{info.note}</p>
                ) : null}
                {pending ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      aria-label={t("settings.automation.approvals.noteLabel")}
                      className="h-8 w-64 rounded-md border border-input bg-background px-2 text-[13px]"
                      placeholder={t("settings.automation.approvals.notePlaceholder")}
                      value={notes[info.id] ?? ""}
                      onChange={(e) =>
                        setNotes((prev) => ({ ...prev, [info.id]: e.target.value }))
                      }
                    />
                    <Button size="sm" disabled={busy} onClick={() => decide(row, "approve")}>
                      {busy
                        ? t("settings.automation.approvals.deciding")
                        : t("settings.automation.approvals.approve")}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => decide(row, "reject")}
                    >
                      {t("settings.automation.approvals.reject")}
                    </Button>
                  </div>
                ) : null}
                {rowError[info.id] ? (
                  <p role="alert" className="text-[12px] text-destructive">
                    {rowError[info.id]}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 text-[12px] text-muted-foreground">
        {t("settings.automation.approvals.whereToEdit")}
      </p>
    </SettingCard>
  );
}
