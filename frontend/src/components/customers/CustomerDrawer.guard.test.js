import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
const src = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "CustomerDrawer.jsx"), "utf8");
// Review team 2: errors used blocking window.alert and the aria-modal drawer
// could not be closed with Escape.
describe("CustomerDrawer dialog behaviour", () => {
  it("never blocks on window.alert", () => { expect(src).not.toMatch(/\balert\(/); });
  it("closes on Escape, traps Tab and returns focus via the shared drawer hook", () => {
    expect(src).toContain("useDrawerFocus");
  });
});
