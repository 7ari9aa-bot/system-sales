// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

const setActiveChannel = vi.fn();
let data = {
  lang: "en", canAct: true, unreadMessages: 3, unanswered: 1, pageName: "Fihrist", pageAvatar: "",
  live: {}, pageError: null,
  posts: [{ id: "p1", comments: [{ id: "c1", author: "Sara", text: "How much?", timeLabel: "1h", commentedAt: new Date().toISOString() }] }],
};
vi.mock("./useFacebookData", () => ({
  useFacebookData: () => data,
  needsAnswer: (c) => Boolean(c && c.text && !c.isPage),
}));
vi.mock("@/pages/inbox/InboxProvider", () => ({
  InboxProvider: ({ children }) => children,
  useInbox: () => ({ channels: [], unreadByChannel: {}, setActiveChannel, activeChannel: "facebook", t: (k) => k }),
}));
vi.mock("@/components/inbox/ChannelSwitcher", () => ({ default: () => null }));
vi.mock("@/components/facebook/FacebookNewPostDialog", () => ({ default: () => null }));
vi.mock("@/lib/facebookApi", () => ({
  fetchPageActivity: () => Promise.resolve({
    unread: 2,
    items: [{ id: "a1", kind: "reaction", summary: "New reaction", occurred_at: new Date().toISOString(), read: false, parent_id: "p1" }],
  }),
  markPageActivityRead: () => Promise.resolve({ marked: 1 }),
}));
import FacebookLayout from "./FacebookLayout";

const renderLayout = (path = "/facebook/posts") => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["facebook", "activity"], {
    unread: 2,
    items: [{ id: "a1", kind: "reaction", summary: "New reaction", occurred_at: new Date().toISOString(), read: false, parent_id: "p1" }],
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}><FacebookLayout /></MemoryRouter>
    </QueryClientProvider>,
  );
};
afterEach(cleanup);

describe("Messenger on the Facebook screen", () => {
  it("is no longer a tab in the main navigation", () => {
    const { container } = renderLayout();
    const nav = container.querySelector("nav").innerHTML;
    expect(nav).not.toContain("/facebook/messages");
    expect(nav).not.toContain('aria-label="Messages"');
  });
  it("is a small Messenger button next to the Page name that opens the Messenger channel", () => {
    renderLayout();
    expect(screen.getByTestId("fb-messenger-link").getAttribute("aria-label")).toBe("Messenger");
  });
  it("keeps the unread count on that button", () => {
    renderLayout();
    expect(screen.getByTestId("fb-messenger-link").textContent).toContain("3");
  });
});

describe("the Facebook top bar", () => {
  it("slides one underline under the active tab", () => {
    renderLayout("/facebook/reels");
    const underline = screen.getByTestId("fb-tab-underline");
    expect(parseFloat(underline.style.insetInlineStart)).toBeCloseTo(100 / 3, 3);
    expect(screen.getByLabelText("Reels and Stories").getAttribute("aria-current")).toBe("page");
  });
  it("opens a 360px notifications panel from the bell, with type badges and a see-all link", () => {
    renderLayout();
    // Waiting comments (1) + unread Page events (2) share the bell count.
    expect(screen.getByTestId("fb-notifications-bell").textContent).toContain("3");
    fireEvent.click(screen.getByTestId("fb-notifications-bell"));
    const panel = screen.getByTestId("fb-notifications-panel");
    expect(panel.className).toContain("w-[360px]");
    expect(panel.textContent).toContain("Sara");
    expect(panel.textContent).toContain("New reaction");
    expect(screen.getByTestId("fb-notif-badge-comment")).toBeTruthy();
    expect(screen.getByTestId("fb-notif-badge-reaction")).toBeTruthy();
    expect(screen.getByTestId("fb-notif-see-all").getAttribute("href")).toBe("/facebook/activity");
    expect(screen.getByTestId("fb-notif-mark-all")).toBeTruthy();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByTestId("fb-notifications-panel")).toBeNull();
  });
  it("the Page avatar opens a real Page-tools menu, not a dead button", () => {
    renderLayout();
    fireEvent.click(screen.getByTestId("fb-profile-button"));
    const menu = screen.getByTestId("fb-profile-menu");
    const hrefs = [...menu.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    expect(hrefs).toEqual(["/facebook/posts", "/facebook/reels", "/facebook/activity", "/facebook/insights", "/settings/channels"]);
    expect(menu.textContent).toContain("Fihrist");
  });
});
