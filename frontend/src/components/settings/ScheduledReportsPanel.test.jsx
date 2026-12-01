/** Section 14's Scheduled reports page.
 *
 * The page exists because the row was pending for a real reason: nothing produced a report on a
 * clock, so a schedule editor would have stored a cron no worker read. The producer now exists
 * (`ReportScheduleService` plus the per-tenant `analytics.report_schedules` job), and what is worth
 * pinning here is the reading:
 *
 * - a schedule that failed says so, with its own status, instead of showing a blank cell a merchant
 *   cannot tell from a quiet week;
 * - the next run is the SERVER's instant, never recomputed in the browser (two cron parsers would
 *   eventually disagree and the page would promise a moment the engine never fires);
 * - a kind the page does not know renders as unknown rather than an empty badge;
 * - the create body trims the name and sends the period as a number, so the form's string does not
 *   reach a column typed `Integer`.
 *
 * The endpoints are pinned too: a page that calls a path no route serves is a 404 dressed as an
 * empty page, which is exactly the defect section 15 shipped once.
 */
import { describe, expect, test } from "vitest";
import {
  REPORT_KINDS,
  REPORT_RUNS_ENDPOINT,
  REPORT_SCHEDULES_ENDPOINT,
  asItems,
  buildCreateBody,
  describeScheduleRow,
  reportScheduleEndpoint,
} from "./ScheduledReportsPanel";
import en from "@/lib/i18n/en";
import ar from "@/lib/i18n/ar";

const t = (key) => key;

describe("endpoints", () => {
  test("the page calls the routes the analytics router actually serves", () => {
    expect(REPORT_SCHEDULES_ENDPOINT).toBe("/analytics/report-schedules");
    expect(REPORT_RUNS_ENDPOINT).toBe("/analytics/report-runs");
    expect(reportScheduleEndpoint("abc")).toBe("/analytics/report-schedules/abc");
  });

  test("the kinds the page offers are the three the service accepts", () => {
    expect(REPORT_KINDS).toEqual(["revenue_summary", "stock_health", "daily_series"]);
  });
});

describe("describeScheduleRow", () => {
  test("a healthy schedule shows the server's next run and its last completed result", () => {
    const info = describeScheduleRow(
      {
        report_kind: "revenue_summary",
        cron: "0 8 * * 1",
        enabled: true,
        next_run_at: "2026-12-07T08:00:00+00:00",
        last_run_at: "2026-11-30T08:00:00+00:00",
        last_status: "completed",
      },
      t,
    );
    expect(info.isEnabled).toBe(true);
    expect(info.cron).toBe("0 8 * * 1");
    expect(info.nextRun).toBe("2026-12-07T08:00:00+00:00");
    expect(info.lastRun).toBe("2026-11-30T08:00:00+00:00");
    expect(info.failed).toBe(false);
    expect(info.lastStatus).toBe("settings.analytics.scheduled.status.completed");
    expect(info.kindLabel).toBe("settings.analytics.scheduled.kind.revenue_summary");
  });

  test("a failed run reads as failed, so a schedule that stopped producing is visible", () => {
    const info = describeScheduleRow(
      { report_kind: "stock_health", cron: "0 8 * * *", enabled: true, last_status: "failed" },
      t,
    );
    expect(info.failed).toBe(true);
    expect(info.lastStatus).toBe("settings.analytics.scheduled.status.failed");
  });

  test("a schedule that never ran says never, not an empty cell", () => {
    const info = describeScheduleRow({ report_kind: "daily_series", cron: "0 8 * * *" }, t);
    expect(info.lastRun).toBe("settings.analytics.scheduled.never");
    expect(info.nextRun).toBe("settings.analytics.scheduled.notScheduled");
    expect(info.lastStatus).toBe("—");
    expect(info.isEnabled).toBe(false);
  });

  test("a kind the page does not know renders as unknown, not as an empty badge", () => {
    const info = describeScheduleRow({ report_kind: "invented_report", cron: "0 8 * * *" }, t);
    expect(info.kindLabel).toBe("invented_report");
  });

  test("a row with no kind at all does not throw", () => {
    const info = describeScheduleRow({}, t);
    expect(info.kindLabel).toBe("settings.analytics.scheduled.unknownKind");
    expect(info.cron).toBe("—");
  });
});

describe("buildCreateBody", () => {
  test("the name is trimmed and the window is sent as a number", () => {
    expect(
      buildCreateBody({
        name: "  Weekly revenue ",
        report_kind: "revenue_summary",
        cron: " 0 8 * * 1 ",
        period_days: "7",
      }),
    ).toEqual({
      name: "Weekly revenue",
      report_kind: "revenue_summary",
      cron: "0 8 * * 1",
      period_days: 7,
    });
  });

  test("an empty form still sends a legal body rather than an empty kind", () => {
    expect(buildCreateBody({})).toEqual({
      name: "",
      report_kind: "revenue_summary",
      cron: "",
      period_days: 7,
    });
  });
});

describe("asItems", () => {
  test("both shapes a list endpoint may answer are read", () => {
    expect(asItems([{ id: 1 }])).toEqual([{ id: 1 }]);
    expect(asItems({ items: [{ id: 2 }] })).toEqual([{ id: 2 }]);
    expect(asItems(null)).toEqual([]);
  });
});

describe("copy", () => {
  test("every string the page asks for exists in both languages", () => {
    const keys = Object.keys(en).filter((key) => key.startsWith("settings.analytics.scheduled."));
    expect(keys.length).toBeGreaterThan(20);
    for (const key of keys) {
      expect(en[key]).toBeTruthy();
      expect(ar[key]).toBeTruthy();
      // A value that is the key itself is the defect: the page would print the key.
      expect(en[key]).not.toBe(key);
      expect(ar[key]).not.toBe(key);
    }
  });

  test("the section 14 page titles exist, so the header is never a raw key", () => {
    for (const page of ["dashboards", "metrics-and-indicators", "reports", "scheduled-reports"]) {
      const key = `settings.analytics.pages.${page}.title`;
      expect(en[key]).toBeTruthy();
      expect(ar[key]).toBeTruthy();
    }
  });
});
