import { describe, expect, it } from "vitest";
import { groupNotifications } from "./notificationGrouping";

describe("groupNotifications (bell = page grouping)", () => {
  it("date-bands rows and collapses exact duplicates with ids/count/unread", () => {
    const now = new Date(2026, 11, 10, 12);
    const row = (id, created_at, read_at = null) => ({
      id, kind: "low_stock", title_ar: "مخزون قليل", body_ar: "اتصل بـ +20 110 836 6545",
      action_url: "/products", created_at, read_at,
    });
    const groups = groupNotifications([
      row(1, new Date(2026, 11, 10, 9).toISOString(), "2026-12-10T10:00:00Z"),
      row(2, new Date(2026, 11, 10, 8).toISOString()),
      row(3, new Date(2026, 11, 9, 8).toISOString()),
    ], now);
    expect(groups.map((g) => g.id)).toEqual(["today", "yesterday"]);
    expect(groups[0].rows).toHaveLength(1);
    expect(groups[0].rows[0]).toMatchObject({ count: 2, ids: [1, 2], unread: true });
  });
});
