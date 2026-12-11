import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("inbox restore", () => {
  it("no right gutter; connect buttons only for the open channel", () => {
    expect(read("./components/dashboard/DashboardLayout.jsx")).not.toContain("pr-24");
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain("isAllChannels || ch.id === activeChannel");
    expect(ws).not.toContain("channels.filter((ch) => !ch.connected).map");
  });
});
