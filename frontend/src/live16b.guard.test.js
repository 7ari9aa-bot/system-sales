import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live16-b inbox/channel defects", () => {
  test("channel status loading is unknown, never false-disconnected/eject", () => {
    const provider = read("./pages/inbox/InboxProvider.jsx");
    const switcher = read("./components/inbox/ChannelSwitcher.jsx");
    expect(provider).toContain("statusLoading: true");
    expect(switcher).toContain("disabled={statusLoading || locked}");
    expect(switcher).toContain("channel-status-loading");
    expect(switcher).not.toMatch(/const locked = !ch\.connected;/);
  });
  test("channel stays in URL (webchat refresh/share)", () => {
    expect(read("./pages/inbox/InboxProvider.jsx")).toContain("navigate(inboxPathFor(id, location.search), { replace: true })");
  });
  test("filters wrap instead of clipping", () => {
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain("\"flex flex-wrap gap-1\"");
    expect(ws).not.toContain("overflow-x-auto scrollbar-thin");
  });
  test("empty state uses a messages icon, not sparkles", () => {
    expect(read("./components/inbox/ChannelChat.jsx")).toContain("chat-empty-icon");
    expect(read("./pages/inbox/InboxWorkspace.jsx")).not.toContain("Sparkles");
  });
  test("facebook posts: loading from first paint + create-post composer", () => {
    expect(read("./hooks/useFacebookPosts.js")).toContain("useState(enabled)");
    const page = read("./pages/facebook/FacebookPostsPage.jsx");
    expect(page).toContain('data-testid="fb-create-post"');
    expect(page).toContain("FacebookNewPostDialog");
  });
  test("webchat URL is shown and copyable", () => {
    const settings = read("./pages/settings/redesign/ChannelsSettings.jsx");
    expect(settings).toContain("rd-webchat-url");
    expect(settings).toContain("/api/v1/webchat/");
  });
});
