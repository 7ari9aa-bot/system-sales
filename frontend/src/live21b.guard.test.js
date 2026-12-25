import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { inboxPathFor, inboxPathWithListState } from "@/pages/inbox/channelFromSearch";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("live21-b inbox", () => {
  it("channel switch is one navigate; q/filter do not ride along", () => {
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain("onSelect={setActiveChannel}");
    expect(ws).not.toContain("setActiveId(null); setMobileChatOpen(false); setFilter");
    expect(inboxPathFor("messenger", "?channel=all&q=abc&filter=unread")).toBe("/inbox?channel=messenger");
    // Clear-all composes from the synchronous list-state ref, not stale closures.
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).toContain("listStateRef.current = { ...listStateRef.current, ...next }");
    expect(inboxPathWithListState("?q=abc&filter=unread", { filter: "all", query: "", folder: "primary" })).toBe("/inbox");
  });
  it("original empty state has no connect buttons or filter counts", () => {
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).not.toContain("empty-connect-list");
    expect(ws).not.toContain("mine: acc.mine");
    expect(ws).toContain('t("inbox.noConversations")');
  });
  it("original channel rail is icon-only 40px tiles, voice SAFE_GUTTER at lg", () => {
    const sw = read("./components/inbox/ChannelSwitcher.jsx");
    expect(sw).toContain("h-10 w-10");
    expect(sw).not.toContain("w-[60px]");
    expect(read("./components/dashboard/DashboardLayout.jsx")).not.toContain("lg:h-dvh lg:pr-24"); // HAMED 2026-12-25: no right void beside channel rail
  });
});
