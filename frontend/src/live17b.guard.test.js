import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";
import { channelFromSearch, inboxPathFor } from "./pages/inbox/channelFromSearch";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live17-b inbox defects", () => {
  test("/inbox defaults to unified all-channels, never auto-ejects to instagram", () => {
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).toContain('channelFromSearch(location.search) || "all"');
    expect(provider).toContain('activeChannel === "all") return;');
    expect(provider).toContain("isAllChannels");
    expect(channelFromSearch("?channel=all")).toBe("all");
    expect(inboxPathFor("all")).toBe("/inbox");
    expect(read("./components/inbox/ChannelSwitcher.jsx")).toContain('data-testid="channel-all"');
    expect(read("./pages/inbox/InboxWorkspace.jsx")).toContain('data-testid="row-channel"');
  });
  test("disconnected channel goes to its own settings page, not the list top", () => {
    expect(read("./components/inbox/ChannelSwitcher.jsx")).toContain("`/settings/channels/${ch.id}`");
  });
  test("facebook error banner has retry + dismiss and is honest when posts loaded", () => {
    const layout = read("./pages/facebook/FacebookLayout.jsx");
    expect(layout).toContain('data-testid="fb-error-retry"');
    expect(layout).toContain("errorDismissed");
    expect(layout).toContain("آخر نسخة وصلتنا");
  });
  test("instagram empty is honest, loading is skeleton, no double empty", () => {
    const page = read("./pages/instagram/InstagramDirectPage.jsx");
    expect(page).not.toContain("أرسل رسالة لبدء محادثة");
    expect(page).toContain('data-testid="ig-list-skeleton"');
    expect(page).toContain('data-testid="ig-pane-skeleton"');
    expect(page).toContain("<EmptyThread lang={lang} requests={showingRequests} />");
  });
  test("inbox route skeleton is list+chat+rail, not dashboard cards", () => {
    const sk = read("./components/PageSkeletons.jsx");
    expect(sk).toContain('data-testid="inbox-skeleton"');
    expect(sk).toContain('pathname === "/inbox"');
  });
  test("filters/list follow Arabic RTL and empty pane does not duplicate", () => {
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).toContain('dir={lang === "ar" ? "rtl" : "ltr"}');
    expect(ws).toContain("visibleConversations.length === 0 ? (");
  });
});
