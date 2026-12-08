import { describe, expect, it } from "vitest";
import { internalActionUrl } from "./notificationActionUrl";

// A notification row's action_url is server data rendered into navigate().
// Only same-app absolute paths may deep-link; anything else (external,
// protocol-relative, javascript:) must not navigate.
describe("internalActionUrl", () => {
  it("accepts same-app paths", () => {
    expect(internalActionUrl("/inbox?conversation=1")).toBe("/inbox?conversation=1");
    expect(internalActionUrl("/settings/agents")).toBe("/settings/agents");
  });
  it("rejects external and dangerous targets", () => {
    for (const bad of ["https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)", "inbox", "", null, undefined, 42]) {
      expect(internalActionUrl(bad)).toBeNull();
    }
  });
});
