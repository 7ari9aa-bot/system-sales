import { readFileSync } from "node:fs";
import { describe, expect, test } from "vitest";
import { channelFromSearch, inboxPathFor } from "./pages/inbox/channelFromSearch";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8");

describe("live17-b inbox defects", () => {
  test("original shape: no unified all-channels, facebook/instagram own pages", () => {
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).toContain('channelFromSearch(location.search) || "whatsapp"');
    expect(channelFromSearch("?channel=all")).toBeNull();
    expect(read("./components/inbox/ChannelSwitcher.jsx")).not.toContain('data-testid="channel-all"');
    expect(read("./pages/inbox/InboxWorkspace.jsx")).not.toContain('data-testid="row-channel"');
  });
  test("disconnected channel is locked in the original rail", () => {
    const sw = read("./components/inbox/ChannelSwitcher.jsx");
    expect(sw).toContain("disabled={statusLoading || locked}");
    expect(sw).not.toContain("channel-label-");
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
    expect(page).toContain("<EmptyThread lang={lang} requests={showingRequests} notConnected={igNotConnected} />");
    expect(page).toContain("ربط ماسنجر أو فيسبوك وحده لا يربط إنستجرام");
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
