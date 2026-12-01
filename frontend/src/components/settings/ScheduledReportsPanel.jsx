/** Section 14's Scheduled reports page: a report the shop asks for on a clock.
 *
 * Before this page the row was pending for an honest reason: `/analytics/*` answered a question
 * and forgot it, so a schedule editor would have stored a cron that no worker read. The producer
 * now exists (`ReportScheduleService` plus the per-tenant `analytics.report_schedules` job), so
 * this page edits the real thing: a report kind, a five-field cron, and the window each run covers.
 *
 * Three deliberate choices:
 *
 * - The next run is READ from the server, never computed here. Two cron parsers (one in the
 *   browser, one in the worker) would eventually disagree, and the page would promise a moment the
 *   engine never fires.
 * - UTC is stated, not implied. A cron carries no timezone, and a schedule that silently shifts
 *   twice a year is worse than one that says which clock it runs on.
 * - A failed run is shown with its reason. A schedule that quietly stops producing is the defect
 *   this page exists to prevent, so `last_status` and the stored error are rendered, never hidden
 *   behind an empty cell a merchant cannot tell from a quiet week.
 */
import React from "react";
import { Loader2 } from "lucide-react";
import { useT } from "@/lib/i18n";
import { api } from "@/lib/api";
import { Badge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { SettingCard } from "@/components/settings/SettingsShell";

/** The analytics router serves these under the settings write/read pair. Pinned so a test can
 *  catch a page that calls a path no route serves. */
export const REPORT_SCHEDULES_ENDPOINT = "/analytics/report-schedules";
export const REPORT_RUNS_ENDPOINT = "/analytics/report-runs";
export const reportScheduleEndpoint = (id) => `${REPORT_SCHEDULES_ENDPOINT}/${id}`;

/** The reports the engine can actually produce — the same three the service accepts. */
export const REPORT_KINDS = ["revenue_summary", "stock_health", "daily_series"];

const MAX_RUNS_SHOWN = 10;

/** A list endpoint may answer a bare array or an `{items}` envelope; both are real. */
export function asItems(res) {
  if (Array.isArray(res)) return res;
  return Array.isArray(res?.items) ? res.items : [];
}

/** How one schedule reads on the page. Pure, so every state is testable without a browser. */
export function describeScheduleRow(schedule, t) {
  const kind = schedule?.report_kind || "";
  const known = REPORT_KINDS.includes(kind);
  const failed = schedule?.last_status === "failed";
  return {
    kindLabel: known
      ? t(`settings.analytics.scheduled.kind.${kind}`)
      : kind || t("settings.analytics.scheduled.unknownKind"),
    cron: schedule?.cron || "—",
    isEnabled: Boolean(schedule?.enabled),
    nextRun: schedule?.next_run_at || t("settings.analytics.scheduled.notScheduled"),
    lastRun: schedule?.last_run_at || t("settings.analytics.scheduled.never"),
    failed,
    lastStatus: failed
      ? t("settings.analytics.scheduled.status.failed")
      : schedule?.last_status
        ? t("settings.analytics.scheduled.status.completed")
        : "—",
  };
}

/** The create body, with the period sent as a number and nothing invented for empty fields. */
export function buildCreateBody(form) {
  return {
    name: (form?.name ?? "").trim(),
    report_kind: form?.report_kind || REPORT_KINDS[0],
    cron: (form?.cron ?? "").trim(),
    period_days: Number(form?.period_days || 7),
  };
}

const EMPTY_FORM = { name: "", report_kind: REPORT_KINDS[0], cron: "0 8 * * 1", period_days: 7 };

function Window({ run }) {
  const t = useT();
  const since = run?.period_since ? String(run.period_since).slice(0, 10) : "—";
  const until = run?.period_until ? String(run.period_until).slice(0, 10) : "—";
  return (
    <span className="num text-muted-foreground">
      {t("settings.analytics.scheduled.window", { since, until })}
    </span>
  );
}

export default function ScheduledReportsPanel() {
  const t = useT();
  const [state, setState] = React.useState({
    loading: true,
    schedules: [],
    runs: [],
    error: "",
  });
  const [form, setForm] = React.useState(EMPTY_FORM);
  const [busyId, setBusyId] = React.useState("");
  const [creating, setCreating] = React.useState(false);
  const [notice, setNotice] = React.useState("");
  const [actionError, setActionError] = React.useState("");

  const load = React.useCallback(async () => {
    try {
      const [schedules, runs] = await Promise.all([
        api(REPORT_SCHEDULES_ENDPOINT),
        api(`${REPORT_RUNS_ENDPOINT}?limit=${MAX_RUNS_SHOWN}`),
      ]);
      setState({
        loading: false,
        schedules: asItems(schedules),
        runs: asItems(runs),
        error: "",
      });
    } catch (err) {
      setState({ loading: false, schedules: [], runs: [], error: err?.message || "" });
    }
  }, []);

  React.useEffect(() => {
    load();
  }, [load]);

  const create = async () => {
    setCreating(true);
    setNotice("");
    setActionError("");
    try {
      await api(REPORT_SCHEDULES_ENDPOINT, { method: "POST", body: buildCreateBody(form) });
      setForm(EMPTY_FORM);
      setNotice(t("settings.analytics.scheduled.created"));
      await load();
    } catch (err) {
      // The service refuses an expression it cannot compute and names the field; show its
      // reason rather than a generic failure.
      setActionError(err?.message || t("settings.analytics.scheduled.createError"));
    } finally {
      setCreating(false);
    }
  };

  const toggle = async (schedule) => {
    setBusyId(schedule.id);
    setNotice("");
    setActionError("");
    try {
      await api(reportScheduleEndpoint(schedule.id), {
        method: "PATCH",
        body: { enabled: !schedule.enabled },
      });
      setNotice(
        schedule.enabled
          ? t("settings.analytics.scheduled.paused")
          : t("settings.analytics.scheduled.resumed"),
      );
      await load();
    } catch (err) {
      setActionError(err?.message || t("settings.analytics.scheduled.toggleError"));
    } finally {
      setBusyId("");
    }
  };

  const remove = async (schedule) => {
    setBusyId(schedule.id);
    setNotice("");
    setActionError("");
    try {
      await api(reportScheduleEndpoint(schedule.id), { method: "DELETE" });
      setNotice(t("settings.analytics.scheduled.deleted"));
      await load();
    } catch (err) {
      setActionError(err?.message || t("settings.analytics.scheduled.deleteError"));
    } finally {
      setBusyId("");
    }
  };

  return (
    <div className="space-y-4">
      <SettingCard
        title={t("settings.analytics.scheduled.title")}
        desc={t("settings.analytics.scheduled.desc")}
      >
        {notice ? (
          <p role="status" className="mb-2 text-[13px] text-emerald-600">
            {notice}
          </p>
        ) : null}
        {actionError ? (
          <p role="alert" className="mb-2 text-[13px] text-destructive">
            {actionError}
          </p>
        ) : null}

        {state.loading ? (
          <div className="flex items-center gap-2 py-4 text-[13px] text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />{" "}
            {t("settings.analytics.scheduled.loading")}
          </div>
        ) : state.error ? (
          <p role="alert" className="text-[13px] text-destructive">
            {t("settings.analytics.scheduled.loadError")}
          </p>
        ) : state.schedules.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {t("settings.analytics.scheduled.empty")}
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {state.schedules.map((schedule) => {
              const info = describeScheduleRow(schedule, t);
              const busy = busyId === schedule.id;
              return (
                <li key={schedule.id} className="space-y-1 py-3" data-testid="report-schedule-row">
                  <div className="flex flex-wrap items-center gap-2 text-[13px]">
                    <span className="font-medium">{schedule.name}</span>
                    <Badge tone="muted">{info.kindLabel}</Badge>
                    <Badge tone={info.isEnabled ? "success" : "muted"}>
                      {info.isEnabled
                        ? t("settings.analytics.scheduled.active")
                        : t("settings.analytics.scheduled.pausedState")}
                    </Badge>
                    <span className="num text-muted-foreground" dir="ltr">
                      {info.cron}
                    </span>
                    <span className="text-muted-foreground">
                      {t("settings.analytics.scheduled.nextRun")}: {info.nextRun}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted-foreground">
                    <span>
                      {t("settings.analytics.scheduled.lastRun")}: {info.lastRun}
                    </span>
                    <span>
                      {t("settings.analytics.scheduled.lastStatus")}: {info.lastStatus}
                    </span>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => toggle(schedule)}
                    >
                      {schedule.enabled
                        ? t("settings.analytics.scheduled.pause")
                        : t("settings.analytics.scheduled.resume")}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() => remove(schedule)}
                    >
                      {t("settings.analytics.scheduled.delete")}
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </SettingCard>

      <SettingCard
        title={t("settings.analytics.scheduled.createTitle")}
        desc={t("settings.analytics.scheduled.createDesc")}
      >
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="text-[12px] text-muted-foreground">
            {t("settings.analytics.scheduled.nameLabel")}
            <input
              className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-[13px]"
              value={form.name}
              onChange={(e) => setForm((prev) => ({ ...prev, name: e.target.value }))}
            />
          </label>
          <label className="text-[12px] text-muted-foreground">
            {t("settings.analytics.scheduled.kindLabel")}
            <select
              className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-[13px]"
              value={form.report_kind}
              onChange={(e) => setForm((prev) => ({ ...prev, report_kind: e.target.value }))}
            >
              {REPORT_KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {t(`settings.analytics.scheduled.kind.${kind}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[12px] text-muted-foreground">
            {t("settings.analytics.scheduled.cronLabel")}
            <input
              className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-[13px] num"
              dir="ltr"
              value={form.cron}
              onChange={(e) => setForm((prev) => ({ ...prev, cron: e.target.value }))}
            />
          </label>
          <label className="text-[12px] text-muted-foreground">
            {t("settings.analytics.scheduled.periodLabel")}
            <input
              type="number"
              min={1}
              max={365}
              className="mt-1 h-8 w-full rounded-md border border-input bg-background px-2 text-[13px] num"
              value={form.period_days}
              onChange={(e) => setForm((prev) => ({ ...prev, period_days: e.target.value }))}
            />
          </label>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Button size="sm" disabled={creating} onClick={create}>
            {creating
              ? t("settings.analytics.scheduled.creating")
              : t("settings.analytics.scheduled.create")}
          </Button>
          <span className="text-[12px] text-muted-foreground">
            {t("settings.analytics.scheduled.cronHelp")}
          </span>
        </div>
      </SettingCard>

      <SettingCard
        title={t("settings.analytics.scheduled.runsTitle")}
        desc={t("settings.analytics.scheduled.runsDesc")}
      >
        {state.runs.length === 0 ? (
          <p className="text-[13px] text-muted-foreground">
            {t("settings.analytics.scheduled.runsEmpty")}
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {state.runs.map((run) => (
              <li key={run.id} className="space-y-1 py-2 text-[13px]" data-testid="report-run-row">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={run.status === "failed" ? "destructive" : "success"}>
                    {run.status === "failed"
                      ? t("settings.analytics.scheduled.status.failed")
                      : t("settings.analytics.scheduled.status.completed")}
                  </Badge>
                  <span className="font-medium">{run.report_kind}</span>
                  <Window run={run} />
                  <span className="text-[12px] text-muted-foreground">{run.produced_at || "—"}</span>
                </div>
                {run.error ? (
                  <p role="alert" className="text-[12px] text-destructive">
                    {run.error}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </SettingCard>

      <p className="text-[12px] text-muted-foreground">
        {t("settings.analytics.scheduled.whereToEdit")}
      </p>
    </div>
  );
}
