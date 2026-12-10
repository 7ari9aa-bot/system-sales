import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
const src = readFileSync(new URL("./ProfileCard.jsx", import.meta.url), "utf8");
describe("profile support tile", () => {
  it("navigates to real /support page, not dead mailto", () => {
    expect(src).toContain('path: "/support", onSelect: go("/support")');
    expect(src).not.toContain("mailto:support@fihrist.world");
  });
});
