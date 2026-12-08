// N10: the Arabic channel-setup note dropped bare English technical
// names mid-sentence ("إعداد رابط Callback وApp Secret وVerify Token
// في Meta Developer Console") — the product names stay, but the Arabic
// reader must get Arabic words first, with the technical name in
// parentheses.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../../../lib/i18n/ar.js", import.meta.url), "utf8");

describe("channel setup note keeps technical terms away from owners", () => {
  it("does not drop bare English terms into the Arabic sentence", () => {
    expect(src).not.toContain("إعداد رابط Callback وApp Secret وVerify Token");
  });

  it("keeps technical names out of the owner-facing Arabic entirely", () => {
    // Stronger than a gloss: owners never see Callback/App Secret/Verify
    // Token at all (HAMED's rule — webhooks are not owner surface).
    expect(src).not.toContain("(Callback)");
    expect(src).not.toContain("(App Secret)");
    expect(src).not.toContain("(Verify Token)");
  });
});
