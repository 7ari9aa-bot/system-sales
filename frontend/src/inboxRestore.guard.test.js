import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("inbox original shape", () => {
  it("voice SAFE_GUTTER at lg; 60px icon rail (status dot + unread); facebook own page; no all-channels", () => {
    // 2026-12-15 live review: lg:pr-24 reserves the voice-circle strip
    // (FloatingVoiceCall.gutter.test.jsx pins the same contract).
    expect(read("./components/dashboard/DashboardLayout.jsx")).not.toContain("lg:h-dvh lg:pr-24"); // HAMED 2026-12-25: no right void beside channel rail
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain("grid-cols-[minmax(0,1fr)_60px]");
    expect(ws).toContain('navigate("/facebook/posts"');
    expect(ws).not.toContain("empty-connect-list");
    const sw = read("./components/inbox/ChannelSwitcher.jsx");
    expect(sw).toContain("h-10 w-10");
    expect(sw).not.toContain("channel-all");
    expect(sw).not.toContain("channel-label-");
  });
});
