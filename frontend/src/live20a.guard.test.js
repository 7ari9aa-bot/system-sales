import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { inboxPathFor } from "./pages/inbox/channelFromSearch";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
const readBackend = (path) => readFileSync(new URL(`../../backend/${path}`, import.meta.url), "utf8");

describe("live20-a data truth roots stay fixed", () => {
  it("dashboard unread uses the inbox definition (non-archived, marked counts)", () => {
    const analytics = readBackend("app/modules/marketing/analytics.py");
    expect(analytics).toContain("archived_at IS NULL) AS unread_messages");
    expect(analytics).toContain("marked_unread AND unread_count = 0");
    expect(readBackend("app/modules/conversations/inbox.py")).toContain("c.marked_unread AND c.unread_count = 0");
  });
  it("channel switch drops conversation/customer and stale filter answers cannot land", () => {
    expect(inboxPathFor("whatsapp", "?channel=messenger&conversation=abc&customer=9&filter=unread"))
      .toBe("/inbox?channel=whatsapp");
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).toContain("channelRequestRef");
    expect(provider).toContain('!["closed", "resolved", "waiting_approval", "approval"]');
  });
  it("notification kind counts are totals on bell and page alike", () => {
    const header = read("./components/dashboard/Header.jsx");
    expect(header).toContain("({summary.total})");
    expect(header).toContain("({entry.total})");
    expect(header).not.toContain("entry.unread ?? entry.total");
  });
  it("low-stock unread rows are superseded, not accumulated daily", () => {
    const worker = readBackend("app/workers/scheduler_worker.py");
    expect(worker).toContain('Notification.kind == "low_stock"');
    expect(worker).toContain("Notification.read_at.is_(None)");
  });
  it("AI usage default window is month-to-date, never decreasing rolling 30d", () => {
    const obs = readBackend("app/modules/ai/routers/observability.py");
    expect(obs).toContain("today.replace(day=1)");
    expect(obs).not.toContain("days: Annotated[int, Query(ge=1, le=365)] = 30");
    // The old pages/Usage.jsx label check is gone with the page itself: it was
    // unrouted (/usage redirects to /settings/agents), so the label it pinned
    // rendered nowhere. The backend window above is the live behaviour.
  });
});
