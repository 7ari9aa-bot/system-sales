import { describe, expect, it } from "vitest";
import { channelFromSearch } from "./channelFromSearch";

describe("?channel= on /inbox", () => {
  it("opens a known channel", () => {
    expect(channelFromSearch("?channel=messenger")).toBe("messenger");
    expect(channelFromSearch("?x=1&channel=telegram")).toBe("telegram");
  });
  it("ignores unknown or missing channels, so a bad link cannot break the inbox", () => {
    expect(channelFromSearch("?channel=nope")).toBeNull();
    expect(channelFromSearch("")).toBeNull();
    expect(channelFromSearch(undefined)).toBeNull();
  });
});

import { conversationFromSearch, inboxPathFor, inboxPathWithConversation } from "./channelFromSearch";
describe("leaving a channel page for the inbox", () => {
  it("carries the chosen channel in the link", () => {
    expect(inboxPathFor("messenger")).toBe("/inbox?channel=messenger");
    expect(inboxPathFor("telegram")).toBe("/inbox?channel=telegram");
  });
});

describe("deep links survive a channel switch (live18)", () => {
  it("drops the previous channel's customer/conversation (live20)", () => {
    expect(inboxPathFor("instagram", "?customer=9&conversation=abc"))
      .toBe("/inbox?channel=instagram");
    expect(inboxPathFor("all", "?channel=facebook&customer=9")).toBe("/inbox");
    expect(inboxPathFor("facebook")).toBe("/inbox?channel=facebook");
  });
  it("reads and writes the open conversation in the address", () => {
    expect(conversationFromSearch("?channel=instagram&conversation=abc")).toBe("abc");
    expect(conversationFromSearch("?channel=instagram")).toBeNull();
    expect(inboxPathWithConversation("?channel=instagram", "abc"))
      .toBe("/inbox?channel=instagram&conversation=abc");
    expect(inboxPathWithConversation("?channel=instagram&conversation=abc", null))
      .toBe("/inbox?channel=instagram");
  });
});
