import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { inboxPathFor, inboxPathWithListState, listStateFromSearch } from "./pages/inbox/channelFromSearch";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("live19-a inbox roots stay fixed", () => {
  it("channel deep link renders that channel, never redirects stripping it", () => {
    expect(read("./App.jsx")).toContain('<Route path="/settings/channels/:channel" element={<redesignLazyPages.channels />} />');
    const routes = read("./components/settings/redesign/settingsRedesignRoutes.jsx");
    expect(routes).not.toContain('{ from: "/settings/channels/:channel"');
    expect(routes).toContain('{ path: "/settings/channels/:channel", element: page(pages.channels) }');
    const page = read("./pages/settings/redesign/ChannelsSettings.jsx");
    expect(page).toContain("useParams()");
    expect(page).toContain("scrollIntoView");
  });
  it("filter/search/folder live in the URL and channel switch clears them", () => {
    expect(listStateFromSearch("?filter=unread&q=سارة&folder=requests")).toEqual({ filter: "unread", query: "سارة", folder: "requests" });
    expect(listStateFromSearch("?filter=nope&folder=nope")).toEqual({ filter: "all", query: "", folder: "primary" });
    expect(inboxPathWithListState("?channel=messenger", { filter: "unread", query: "x", folder: "primary" }))
      .toBe("/inbox?channel=messenger&filter=unread&q=x");
    expect(inboxPathFor("telegram", "?channel=messenger&filter=unread&q=x&folder=requests&customer=9"))
      .toBe("/inbox?channel=telegram");
    expect(read("./pages/inbox/InboxProvider.jsx")).toContain("inboxPathWithListState");
  });
  it("original rail is icon-only; filters have no counts; no connect buttons", () => {
    expect(read("./components/inbox/ChannelSwitcher.jsx")).not.toContain("channel-label-");
    const ws = read("./pages/inbox/InboxWorkspace.jsx");
    expect(ws).not.toContain("disabled={disabled}");
    expect(ws).not.toContain("empty-connect-list");
    expect(ws).toContain("noConnectedChannels");
  });
});
