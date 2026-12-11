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
  it("empty connect buttons render once per viewport; filters use server counts", () => {
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain('data-testid="empty-connect-list" className="flex flex-wrap justify-center gap-2 pt-1 lg:hidden"');
    expect(ws).toContain("mine: acc.mine + (c?.mine || 0)");
    expect(ws).not.toContain("localCount");
    expect(ws).toContain("n === null || n === 0");
  });
  it("channel names are not truncated and voice gutter starts at md", () => {
    const sw = read("./components/inbox/ChannelSwitcher.jsx");
    expect(sw).not.toContain("max-w-full truncate");
    expect(sw).toContain("w-[60px]");
    expect(read("./components/dashboard/DashboardLayout.jsx")).toContain('isInbox && "md:pr-24"');
  });
});
