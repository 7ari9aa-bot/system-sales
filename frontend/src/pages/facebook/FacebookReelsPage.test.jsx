// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

let data = { lang: "en", canAct: false, pageName: "Fihrist", pageAvatar: "" };
vi.mock("./useFacebookData", () => ({ useFacebookData: () => data }));
import FacebookReelsPage from "./FacebookReelsPage";

const reels = [
  { id: "r1", description: "First reel", picture: "https://example.com/1.jpg", permalink: "/reel/1", length: 65, updated_at: new Date().toISOString() },
  { id: "r2", description: "Second reel", picture: "https://example.com/2.jpg", permalink: "https://www.facebook.com/reel/2", length: 30, updated_at: new Date().toISOString() },
];
const stories = [
  { id: "s1", type: "photo", status: "PUBLISHED", url: "https://example.com/s1.jpg", created_at: new Date().toISOString() },
  { id: "s2", type: "video", status: "ARCHIVED", url: "https://example.com/s2.mp4", created_at: new Date().toISOString() },
];
const renderPage = (seed = false) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (seed) {
    client.setQueryData(["facebook-reels"], reels);
    client.setQueryData(["facebook-stories"], stories);
  }
  return render(<QueryClientProvider client={client}><FacebookReelsPage /></QueryClientProvider>);
};
afterEach(cleanup);

describe("the Reels and Stories page", () => {
  it("on the demo account says there is no Page and offers no publish button", () => {
    data = { lang: "en", canAct: false, pageName: "Fihrist", pageAvatar: "" };
    const { container } = renderPage();
    expect(container.textContent).toContain("no connected Facebook Page");
    expect(container.textContent).not.toContain("New reel");
    expect(container.textContent).not.toContain("New story");
  });
  it("on a real account has both tabs and a publish button, and starts on Reels", () => {
    data = { lang: "en", canAct: true, pageName: "Fihrist", pageAvatar: "" };
    renderPage();
    expect(screen.getByRole("tablist")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "Reels" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("New reel")).toBeTruthy();
    expect(screen.queryByText("New story")).toBeNull();
  });
  it("plays on a dark 9:16 stage whose rail only holds wired actions", () => {
    data = { lang: "en", canAct: true, pageName: "Fihrist", pageAvatar: "" };
    const { container } = renderPage(true);
    const player = screen.getByTestId("fb-reel-player");
    expect(player.querySelector(".aspect-\\[9\\/16\\]")).toBeTruthy();
    expect(player.textContent).toContain("First reel");
    expect(screen.getByTestId("fb-reel-open").getAttribute("href")).toBe("https://www.facebook.com/reel/1");
    expect(screen.getByTestId("fb-reel-play").getAttribute("href")).toBe("https://www.facebook.com/reel/1");
    expect(screen.getByTestId("fb-reel-share")).toBeTruthy();
    expect(screen.getByTestId("fb-reel-copy")).toBeTruthy();
    // The API gives no like/comment for a Reel, so the rail must not pretend otherwise.
    expect(container.textContent).not.toMatch(/Like|Comment/);
    // Picking a thumbnail from the grid moves the stage to that Reel.
    fireEvent.click(screen.getAllByTestId("fb-reel-thumb")[1]);
    expect(screen.getByTestId("fb-reel-player").textContent).toContain("Second reel");
    expect(screen.getByTestId("fb-reel-open").getAttribute("href")).toBe("https://www.facebook.com/reel/2");
  });
  it("shows stories in gradient rings that open the story", () => {
    data = { lang: "en", canAct: true, pageName: "Fihrist", pageAvatar: "" };
    renderPage(true);
    fireEvent.click(screen.getByRole("tab", { name: "Stories" }));
    const rings = screen.getAllByTestId("fb-story-ring");
    expect(rings).toHaveLength(2);
    expect(rings[0].querySelector(".fb-story-ring")).toBeTruthy();
    expect(rings[0].getAttribute("href")).toBe("https://example.com/s1.jpg");
    expect(screen.getByText("New story")).toBeTruthy();
  });
  it("speaks Arabic", () => {
    data = { lang: "ar", canAct: true, pageName: "Fihrist", pageAvatar: "" };
    const { container } = renderPage(true);
    expect(container.textContent).toContain("الريلز والستوري");
    expect(container.textContent).toContain("ريل جديد");
    expect(screen.getByTestId("fb-reel-open").getAttribute("aria-label")).toBe("فتح على فيسبوك");
  });
});
