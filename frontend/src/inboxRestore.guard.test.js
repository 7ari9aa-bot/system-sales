import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");
describe("inbox original shape", () => {
  it("no right gutter; 52px icon rail; facebook own page; no all-channels", () => {
    expect(read("./components/dashboard/DashboardLayout.jsx")).not.toContain("pr-24");
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain("grid-cols-[minmax(0,1fr)_52px]");
    expect(ws).toContain('navigate("/facebook/posts"');
    expect(ws).not.toContain("empty-connect-list");
    const sw = read("./components/inbox/ChannelSwitcher.jsx");
    expect(sw).toContain("h-10 w-10");
    expect(sw).not.toContain("channel-all");
    expect(sw).not.toContain("channel-label-");
  });
});
