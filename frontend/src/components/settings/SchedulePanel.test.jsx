/** Section 15's Schedules page.
 *
 * The page shows what the server computed, so the thing worth pinning is the reading: a workflow
 * with no expression is event-driven, a workflow with an expression but the switch off is scheduled
 * but silent, and neither may render as "scheduled" or as an empty cell a merchant cannot tell from
 * a broken one.
 *
 * The endpoint is pinned too: these pages shipped calling `/automation`, a path no route serves
 * (the router is mounted at `/workflows`), so every list on section 15 was a 404 dressed as an
 * empty page.
 */
import { describe, expect, test } from "vitest";
import { WORKFLOWS_ENDPOINT, describeSchedule, scheduleEndpoint } from "./SchedulePanel";

const t = (key) => key;

describe("describeSchedule", () => {
  test("an expression the engine holds reads as scheduled, with the server's next run", () => {
    const info = describeSchedule(
      {
        name: "Daily stock check",
        schedule: {
          cron: "0 9 * * *",
          enabled: true,
          timezone: "UTC",
          next_run_at: "2026-12-02T09:00:00+00:00",
          last_run_at: "2026-12-01T09:00:00+00:00",
        },
      },
      t,
    );
    expect(info.isScheduled).toBe(true);
    expect(info.expression).toBe("0 9 * * *");
    expect(info.nextRun).toBe("2026-12-02T09:00:00+00:00");
    expect(info.lastRun).toBe("2026-12-01T09:00:00+00:00");
  });

  test("no expression reads as event-driven, never as an empty schedule", () => {
    const info = describeSchedule({ name: "On order", schedule: { cron: null, enabled: false } }, t);
    expect(info.isScheduled).toBe(false);
    expect(info.expression).toBe("settings.automation.schedules.eventOnly");
    expect(info.nextRun).toBe("—");
    expect(info.lastRun).toBe("—");
  });

  test("an expression with the switch off is stored but not firing", () => {
    const info = describeSchedule(
      { name: "Paused", schedule: { cron: "0 9 * * 1", enabled: false, next_run_at: null } },
      t,
    );
    expect(info.isScheduled).toBe(false);
    expect(info.expression).toBe("0 9 * * 1");
  });

  test("a workflow row without a schedule object does not throw", () => {
    const info = describeSchedule({ name: "Old row" }, t);
    expect(info.isScheduled).toBe(false);
    expect(info.expression).toBe("settings.automation.schedules.eventOnly");
    expect(info.timezone).toBe("UTC");
  });

  test("the timezone is stated, never implied", () => {
    const info = describeSchedule({ schedule: { cron: "* * * * *", enabled: true } }, t);
    expect(info.timezone).toBe("UTC");
  });
});

describe("the automation endpoints", () => {
  test("the page reads the path the router is actually mounted at", () => {
    expect(WORKFLOWS_ENDPOINT).toBe("/workflows");
    expect(scheduleEndpoint("abc")).toBe("/workflows/abc/schedule");
  });
});
