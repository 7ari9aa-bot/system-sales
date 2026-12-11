import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("live18 inbox roots stay fixed", () => {
  it("instagram/facebook open inside the unified inbox, never eject", () => {
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).not.toContain('navigate("/instagram/direct/inbox"); return; }');
    expect(provider).not.toContain('navigate("/facebook/posts"); return; }');
    const workspace = read("./pages/inbox/InboxWorkspace.jsx");
    expect(workspace).not.toContain('navigate("/facebook/posts"');
    expect(workspace).not.toContain("if (isFacebook) return null");
  });
  it("facebook conversations load their messages like every channel", () => {
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).not.toContain('if (activeChannel === "facebook")');
  });
  it("no blank aria-hidden chat pane", () => {
    expect(read("./pages/inbox/InboxWorkspace.jsx")).not.toContain(
      '<div aria-hidden="true" className="hidden bg-card lg:block" />',
    );
    expect(read("./pages/instagram/InstagramDirectPage.jsx")).not.toContain(
      '<div aria-hidden="true" className="h-full" />',
    );
  });
  it("channel follows the URL on back/forward", () => {
    const provider = read("./pages/inbox/InboxProvider.jsx");
    expect(provider).toContain("channelFromSearch(location.search)");
    expect(provider).toContain("inboxPathWithConversation(location.search, id)");
  });
});
