/** Section 15's Schedules page: the automation engine's time trigger.
 *
 * Before this page the engine fired on events only, so the map's Schedules row was pending for an
 * honest reason: a schedule editor would have written rows no worker read. The engine now has a
 * time trigger (`workflows.schedule_cron`, polled once a minute by the `automation.schedules`
 * job), so this page edits the real thing: the expression, whether it fires, and the next run the
 * server computed from it.
 *
 * Two deliberate choices:
 *
 * - The next run is READ, never computed here. Two cron parsers (one in the browser, one in the
 *   worker) would eventually disagree, and the page would promise a time the engine does not fire.
 * - UTC is stated, not implied. A cron expression carries no timezone, and a schedule silently
 *   shifting twice a year is worse than a schedule that says which clock it runs on.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { Badge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { SettingCard } from "@/components/settings/SettingsShell";

//: The automation router is mounted at /workflows (backend/app/modules/automation/router.py).
//: Exported so a test can pin it: these pages shipped calling /automation, a path no route serves.
export const WORKFLOWS_ENDPOINT = "/workflows";
export const scheduleEndpoint = (id) => `${WORKFLOWS_ENDPOINT}/${id}/schedule`;

const MAX_WORKFLOWS = 20;

/** How one workflow's schedule reads on the page. Pure, so the three states are testable. */
export function describeSchedule(workflow, t) {
  const schedule = workflow?.schedule ?? {};
  const cron = schedule.cron || "";
  return {
    cron,
    isScheduled: Boolean(cron) && schedule.enabled !== false,
    expression: cron || t("settings.automation.schedules.eventOnly"),
    nextRun: schedule.next_run_at || "—",
    lastRun: schedule.last_run_at || "—",
    timezone: schedule.timezone || "UTC",
  };
}

export default function SchedulesPanel() {
  const t = useT();
  const [state, setState] = React.useState({ loading: true, workflows: [], error: "" });
  const [drafts, setDrafts] = React.useState({});
  const [busyId, setBusyId] = React.useState("");
  const [rowError, setRowError] = React.useState({});
  const [notice, setNotice] = React.useState("");

  const load = React.useCallback(async () => {
    try {
      const res = await api(WORKFLOWS_ENDPOINT);
      const rows = Array.isArray(res) ? res : (res?.items ?? []);
      setState({ loading: false, workflows: rows.slice(0, MAX_WORKFLOWS), error: "" });
    } catch (e) {
      setState({ loading: false, workflows: [], error: e?.message || "" });
    }
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  const save = async (workflow, value) => {
    const cron = (value ?? "").trim();
    setBusyId(workflow.id);
    setNotice("");
    setRowError((prev) => ({ ...prev, [workflow.id]: "" }));
    try {
      await api(scheduleEndpoint(workflow.id), {
        method: "PUT",
        body: { cron: cron || null, enabled: Boolean(cron) },
      });
      setDrafts((prev) => ({ ...prev, [workflow.id]: "" }));
      setNotice(t("settings.automation.schedules.saved"));
      await load();
    } catch (err) {
      // The server refuses an expression it cannot compute; show its reason rather than a
      // generic failure, because the reason names the field that is wrong.
      setRowError((prev) => ({
        ...prev,
        [workflow.id]: err?.message || t("settings.automation.schedules.saveError"),
      }));
    } finally {
      setBusyId("");
    }
  };

  return (
    <SettingCard
      title={t("settings.automation.schedules.title")}
      desc={t("settings.automation.schedules.desc")}
    >
      {notice ? (
        <p role="status" className="mb-2 text-[13px] text-emerald-600">
          {notice}
        </p>
      ) : null}
      {state.loading ? (
        <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> {t("settings.automation.schedules.loading")}
        </div>
      ) : state.error ? (
        <p role="alert" className="text-[13px] text-destructive">
          {t("settings.automation.schedules.loadError")}
        </p>
      ) : state.workflows.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          {t("settings.automation.schedules.empty")}
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {state.workflows.map((workflow) => {
            const info = describeSchedule(workflow, t);
            const draft = drafts[workflow.id] ?? "";
            const busy = busyId === workflow.id;
            return (
              <li key={workflow.id} className="space-y-2 py-3" data-testid="schedule-row">
                <div className="flex flex-wrap items-center gap-2 text-[13px]">
                  <span className="font-medium">{workflow.name}</span>
                  <Badge tone="muted">{workflow.status}</Badge>
                  <span className="num text-muted-foreground">{info.expression}</span>
                  {info.isScheduled ? (
                    <span className="text-muted-foreground">
                      {t("settings.automation.schedules.nextRun")}: {info.nextRun}
                    </span>
                  ) : null}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    aria-label={t("settings.automation.schedules.inputLabel")}
                    className="h-8 w-56 rounded-md border border-input bg-background px-2 text-[13px] num"
                    dir="ltr"
                    placeholder={t("settings.automation.schedules.placeholder")}
                    value={draft}
                    onChange={(e) =>
                      setDrafts((prev) => ({ ...prev, [workflow.id]: e.target.value }))
                    }
                  />
                  <Button size="sm" disabled={busy} onClick={() => save(workflow, draft)}>
                    {busy
                      ? t("settings.automation.schedules.saving")
                      : t("settings.automation.schedules.save")}
                  </Button>
                  {info.cron ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => save(workflow, "")}
                    >
                      {t("settings.automation.schedules.clear")}
                    </Button>
                  ) : null}
                  {info.lastRun !== "—" ? (
                    <span className="text-[12px] text-muted-foreground">
                      {t("settings.automation.schedules.lastRun")}: {info.lastRun}
                    </span>
                  ) : null}
                </div>
                {rowError[workflow.id] ? (
                  <p role="alert" className="text-[12px] text-destructive">
                    {rowError[workflow.id]}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 text-[12px] text-muted-foreground">
        {t("settings.automation.schedules.whereToEdit")}
      </p>
    </SettingCard>
  );
}
